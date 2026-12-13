# Copyright (C) 2026 Marchant Van der Walt
# Copyright (C) 2026 Matthew Jennings
# Copyright (C) 2025-2026 Matthew Ward
# Copyright (C) 2019 South Western Sydney Local Health District,
# University of New South Wales

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

# This work is derived from:
# https://github.com/AndrewWAlexander/Pinnacle-tar-DICOM
# which is released under the following license:

# Copyright (c) [2017] [Colleen Henschel, Andrew Alexander]

# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:

# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.

# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.


import math
import os
import re
import time
from fractions import Fraction
from pathlib import Path

from pymedphys._imports import numpy as np
from pymedphys._imports import pydicom
from pymedphys._pinnacle.pinnacle_exceptions import (
    MissingBeamDoseError,
    MissingCTImageError,
    MissingTrialBeamsError,
)

from pymedphys._dicom.compat import format_decimal_string

from ._geometry import _first_pixel_mm, _patient_position
from ._metadata import _check_image_uids, _set_study_attributes, _series_uid
from .constants import (
    GImplementationClassUID,
    GTransferSyntaxUID,
    Manufacturer,
    RTDOSEModality,
    RTDoseSOPClassUID,
    RTPlanSOPClassUID,
)


def construct_dose_from_binary(binary_data, array):
    """Decode the big-endian file into an array indexed [x, y, z].

    In the file, x changes fastest, then y in descending order, then z
    in ascending order. This helper returns descending y and z.
    """
    if len(binary_data) != 4 * array.size:
        raise ValueError("Binary dose size differs from the declared dose dimensions.")
    stored = np.frombuffer(binary_data, dtype=">f4").reshape(array.shape[::-1])
    array[...] = stored[::-1].transpose(2, 1, 0)
    return array


def read_binary_data(binary_file):
    """Read the dose bytes, distinguishing absent files from empty beams.

    Returns
    -------
    bytes, False, or None
        The file contents if any byte is nonzero, False for empty or
        zero-filled files, and None if the file does not exist. Missing
        files must abort the export rather than omit a potentially valid
        beam's contribution to the summed dose.
    """
    if not os.path.isfile(binary_file):
        return None

    with open(binary_file, "rb") as binary_stream:
        data = binary_stream.read()

    if not any(data):
        return False

    return data


def trilinear_interpolation(idx, grid):
    """
    Return trilinear interpolated value for a voxel with index idx within the grid

    Voxel centres, including those of the first and last voxel along each axis,
    return the stored value. An index outside the grid on any axis raises a
    ValueError, rather than reading across to the opposite side of the grid.
    """

    if any(not 0 <= f <= size - 1 for f, size in zip(idx, grid.shape, strict=True)):
        raise ValueError("Prescription point is outside the dose grid.")

    int_idx = [math.floor(f) for f in idx]
    frac_idx = [float(f - i) for f, i in zip(idx, int_idx, strict=True)]

    l1 = [[[0 for x in range(2)] for x in range(2)] for x in range(2)]
    for x in range(0, 2):
        for y in range(0, 2):
            for z in range(0, 2):
                # The neighbour past the last voxel has zero weight
                l1[x][y][z] = grid[
                    min(int_idx[0] + x, grid.shape[0] - 1),
                    min(int_idx[1] + y, grid.shape[1] - 1),
                    min(int_idx[2] + z, grid.shape[2] - 1),
                ]

    l2 = [[0 for x in range(2)] for x in range(2)]
    for y in range(0, 2):
        for z in range(0, 2):
            l2[y][z] = l1[0][y][z] * (1 - frac_idx[0]) + l1[1][y][z] * frac_idx[0]

    l3 = [0 for x in range(2)]
    for z in range(0, 2):
        l3[z] = l2[0][z] * (1 - frac_idx[1]) + l2[1][z] * frac_idx[1]

    return l3[0] * (1 - frac_idx[2]) + l3[1] * frac_idx[2]


def _prescription_index(trial, point):
    """Map the native point in cm to the array from construct_dose_from_binary.

    The point and grid use the same Pinnacle coordinate system. Retain their
    decimal precision through the bounds check. Rounding either to a DICOM
    point first can shift an exact boundary point outside, or the reverse.
    """
    indices = []
    for axis in "XYZ":
        size = trial[f"DoseGrid .Dimension .{axis}"]
        spacing = Fraction(str(trial[f"DoseGrid .VoxelSize .{axis}"]))
        origin = Fraction(str(trial[f"DoseGrid .Origin .{axis}"]))
        coordinate = Fraction(str(point[f"{axis}Coord"]))
        index = (coordinate - origin) / spacing
        indices.append(index if axis == "X" else size - 1 - index)
    return indices


def _read_beam_data(plan, beam):
    """Read the dose file referred to by one native beam."""
    match = re.search(r"\d+", beam["DoseVolume"])
    if not match:
        raise ValueError("Missing Pinnacle dose volume number.")
    name = f"plan.Trial.binary.{match.group().zfill(3)}"
    return read_binary_data(os.path.join(plan.path, name))


def _normalise_beam(plan, beam, binary_data):
    """Return the dose grid and its calibration at the unique prescription point."""
    trial_info = plan.trial_info
    dimensions = tuple(int(trial_info[f"DoseGrid .Dimension .{a}"]) for a in "XYZ")
    spacing = [float(trial_info[f"DoseGrid .VoxelSize .{a}"]) for a in "XYZ"]
    if min(dimensions) < 1 or not all(math.isfinite(v) and v > 0 for v in spacing):
        raise ValueError("Dose dimensions and spacing must be finite and positive.")

    # Missing or ambiguous normalisation data must never silently drop
    # an irradiating beam from a PLAN dose.
    prescriptions = [
        p
        for p in trial_info["PrescriptionList"]
        if p["Name"] == beam["PrescriptionName"]
    ]
    points = [p for p in plan.points if p["Name"] == beam["PrescriptionPointName"]]
    if len(prescriptions) != 1 or len(points) != 1:
        raise ValueError(
            "Expected one prescription and one prescription point per beam."
        )

    dose_grid = construct_dose_from_binary(binary_data, np.empty(dimensions))
    if not np.isfinite(dose_grid).all() or np.any(dose_grid < 0):
        raise ValueError("Beam dose must be finite and non-negative.")
    idx = _prescription_index(trial_info, points[0])
    cgy_mu = trilinear_interpolation(idx, dose_grid)
    if cgy_mu <= 0:
        raise ValueError("Dose per MU at the prescription point must be positive.")
    beam_mu = beam["MonitorUnitInfo"]["PrescriptionDose"] / cgy_mu
    fractions = prescriptions[0]["NumberOfFractions"]
    if fractions <= 0 or not math.isfinite(beam_mu) or beam_mu < 0:
        raise ValueError("Invalid fraction count or monitor units.")

    return dose_grid, beam_mu, fractions, points[0]


def _check_referenced_plan(plan, dose, export_path):
    """Verify an accompanying generated plan by identity, never by name alone."""
    path = Path(export_path) / f"RP.{plan.plan_inst_uid}.dcm"
    if not path.is_file():
        plan.logger.warning(
            "Missing referenced RT Plan in the output directory. Do not use "
            "this as a complete set. Export the same trial with RTPLAN and "
            "verify the referenced SOP Instance UID before combining objects."
        )
        return
    generated = pydicom.dcmread(path, stop_before_pixels=True)
    expected = {
        "SOPClassUID": RTPlanSOPClassUID,
        "SOPInstanceUID": plan.plan_inst_uid,
        "StudyInstanceUID": dose.StudyInstanceUID,
        "FrameOfReferenceUID": dose.FrameOfReferenceUID,
        "PatientID": dose.PatientID,
    }
    if (
        any(generated.get(k) != value for k, value in expected.items())
        or generated.file_meta.get("MediaStorageSOPInstanceUID") != plan.plan_inst_uid
        or generated.file_meta.get("MediaStorageSOPClassUID") != RTPlanSOPClassUID
    ):
        raise ValueError("RT Plan identity differs from the expected dose reference.")


def convert_dose(plan, export_path):
    # Check that the plan has a primary image, as we can't create a meaningful RTDOSE without it:
    if not plan.primary_image:
        plan.logger.error("No primary image found for plan. Unable to generate RTDOSE.")
        raise MissingCTImageError("Plan has no primary image associated with it.")

    supported_orientations = ("HFS", "HFP", "FFS", "FFP")

    patient_info = plan.pinnacle.patient_info
    plan_info = plan.plan_info
    trial_info = plan.trial_info
    _check_image_uids(plan.primary_image.image_info)
    image_info = plan.primary_image.image_info[0]

    patient_position = _patient_position(plan)

    if patient_position not in supported_orientations:
        raise NotImplementedError(
            f"{patient_position} orientation not supported. Only: "
            f"{supported_orientations}"
        )

    # Get the UID for the Dose and the Plan
    doseInstanceUID = plan.dose_inst_uid
    planInstanceUID = plan.plan_inst_uid

    # Populate required values for file meta information
    file_meta = pydicom.dataset.FileMetaDataset()
    file_meta.MediaStorageSOPClassUID = RTDoseSOPClassUID
    file_meta.TransferSyntaxUID = GTransferSyntaxUID
    file_meta.MediaStorageSOPInstanceUID = doseInstanceUID
    file_meta.ImplementationClassUID = GImplementationClassUID

    # Create the pydicom.dataset.FileDataset instance (initially no data elements, but
    # file_meta supplied)
    RDfilename = f"RD.{file_meta.MediaStorageSOPInstanceUID}.dcm"
    ds = pydicom.dataset.FileDataset(
        RDfilename, {}, file_meta=file_meta, preamble=b"\x00" * 128
    )
    ds.SpecificCharacterSet = "ISO_IR 100"
    ds.InstanceCreationDate = time.strftime("%Y%m%d")
    ds.InstanceCreationTime = time.strftime("%H%M%S")

    ds.SOPClassUID = RTDoseSOPClassUID  # RT Dose Storage
    ds.SOPInstanceUID = doseInstanceUID
    datetimesplit = plan_info["ObjectVersion"]["WriteTimeStamp"].split()
    # Read more accurate date from trial file if it is available
    trial_info = plan.trial_info
    if trial_info:
        datetimesplit = trial_info["ObjectVersion"]["WriteTimeStamp"].split()

    ds.StudyDate = datetimesplit[0].replace("-", "")
    ds.StudyTime = datetimesplit[1].replace(":", "")
    ds.AccessionNumber = ""
    ds.Modality = RTDOSEModality
    ds.Manufacturer = Manufacturer
    ds.ManufacturerModelName = plan_info.get("ToolType", "")
    ds.SoftwareVersions = [plan_info["PinnacleVersionDescription"]]
    ds.PhysiciansOfRecord = patient_info["RadiationOncologist"]
    ds.PatientName = patient_info["FullName"]
    ds.PatientBirthDate = patient_info["DOB"]
    ds.PatientID = patient_info["MedicalRecordNumber"]
    _set_study_attributes(ds, patient_info)

    spacing = [float(trial_info[f"DoseGrid .VoxelSize .{axis}"]) for axis in "XYZ"]
    if not all(math.isfinite(value) and value > 0 for value in spacing):
        raise ValueError("Each dose grid spacing must be finite and positive.")
    ds.SliceThickness = format_decimal_string(spacing[2] * 10)
    ds.SeriesInstanceUID = _series_uid(plan, doseInstanceUID)
    ds.InstanceNumber = "1"

    ds.StudyInstanceUID = image_info["StudyInstanceUID"]
    ds.FrameOfReferenceUID = image_info["FrameUID"]
    ds.StudyID = plan.primary_image.image["StudyID"]

    ds.Columns, ds.Rows, ds.NumberOfFrames = (
        int(trial_info[f"DoseGrid .Dimension .{axis}"]) for axis in "XYZ"
    )
    ds.PixelSpacing = [
        format_decimal_string(spacing[1] * 10),
        format_decimal_string(spacing[0] * 10),
    ]
    x, y, z = [float(trial_info[f"DoseGrid .Origin .{axis}"]) for axis in "XYZ"]
    # DICOM frames run from inferior to superior for all four orientations.
    # The most inferior plane is the highest native z for head first only.
    if patient_position in ("HFS", "HFP"):
        z += (ds.NumberOfFrames - 1) * spacing[2]
    ds.ImageOrientationPatient, ds.ImagePositionPatient = _first_pixel_mm(
        patient_position, x, y, z, ds.Rows, spacing[1]
    )
    ds.PositionReferenceIndicator = ""
    ds.SamplesPerPixel = 1
    ds.PhotometricInterpretation = "MONOCHROME2"
    ds.BitsAllocated = 16
    ds.BitsStored = 16
    ds.HighBit = 15
    ds.PixelRepresentation = 0
    ds.DoseUnits = "GY"
    ds.DoseType = "PHYSICAL"
    ds.DoseSummationType = "PLAN"

    # Since DoseSummationType is PLAN, only need to reference RTPLAN here, no need to
    # reference fraction group.
    ds.ReferencedRTPlanSequence = pydicom.sequence.Sequence()
    ds.ReferencedRTPlanSequence.append(pydicom.dataset.Dataset())
    ds.ReferencedRTPlanSequence[0].ReferencedSOPClassUID = RTPlanSOPClassUID
    ds.ReferencedRTPlanSequence[0].ReferencedSOPInstanceUID = planInstanceUID

    ds.TissueHeterogeneityCorrection = "IMAGE"

    # Offsets are positive along row x column (DICOM PS3.3 C.8.8.3.2). That
    # points inferiorly for feet first orientations, so their offsets decrease.
    slice_direction = -1 if patient_position in ("FFS", "FFP") else 1
    ds.GridFrameOffsetVector = [
        format_decimal_string(slice_direction * frame * spacing[2] * 10)
        for frame in range(ds.NumberOfFrames)
    ]
    ds.FrameIncrementPointer = ds.data_element("GridFrameOffsetVector").tag

    summed_pixel_values = np.zeros((ds.NumberOfFrames, ds.Rows, ds.Columns))

    # For each beam in the trial, convert the dose from the Pinnacle binary
    # file and sum together
    beam_list = trial_info["BeamList"] if trial_info["BeamList"] else []
    if len(beam_list) == 0:
        plan.logger.warning("No Beams found in Trial. Unable to generate RTDOSE.")
        raise MissingTrialBeamsError("No Beams found in Trial.")

    empty_beams = 0
    for beam in beam_list:
        plan.logger.info("Exporting beam dose.")

        binary_data = _read_beam_data(plan, beam)
        if binary_data is None:
            plan.logger.warning("Dose file not found: a beam file is missing.")
            plan.logger.error("Skipping generating RTDOSE")
            return

        if binary_data is False:
            plan.logger.warning(
                "Skipping beam with empty or zero dose. This may produce a "
                "partial dose. Check the source and every beam before use."
            )
            empty_beams += 1
            if empty_beams == len(beam_list):
                plan.logger.error(
                    "All beams in plan are missing dose. Unable to generate RTDOSE."
                )
                raise MissingBeamDoseError("All beams in plan are missing dose.")
            continue

        dose_grid, beam_mu, fractions, _ = _normalise_beam(plan, beam, binary_data)

        # Convert to DICOM storage order, indexed [slice, row, column].
        frames = dose_grid.transpose(2, 1, 0)
        if patient_position in ("FFS", "FFP"):
            frames = frames[::-1]
        summed_pixel_values += fractions * frames * beam_mu / 100

    # Keep the existing peak count. Quantise with the actual DS written,
    # which may differ from the computed scale after the 16-character limit.
    peak = float(summed_pixel_values.max())
    ds.DoseGridScaling = format_decimal_string(peak / 16384 if peak else 1)
    counts = np.rint(summed_pixel_values / float(ds.DoseGridScaling))
    ds.PixelData = counts.astype("<u2").tobytes()

    _check_referenced_plan(plan, ds, export_path)
    # Save the RTDose Dicom File
    output_file = os.path.join(export_path, RDfilename)
    plan.logger.info("Creating RT Dose file.")
    ds.save_as(output_file)
