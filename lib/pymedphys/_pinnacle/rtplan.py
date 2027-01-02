# Copyright (C) 2026-2027 Matthew Jennings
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
import time

from pymedphys._imports import pydicom
from pymedphys._pinnacle.pinnacle_exceptions import (
    MissingCTImageError,
    MissingTrialBeamsError,
)

from pymedphys._dicom.compat import format_decimal_string

from ._geometry import _patient_position
from ._metadata import (
    _check_image_uids,
    _check_single_values,
    _plan_label,
    _plan_name,
    _series_uid,
    _set_description,
    _set_study_attributes,
)
from .constants import (
    GImplementationClassUID,
    GTransferSyntaxUID,
    Manufacturer,
    RTPLANModality,
    RTPlanSOPClassUID,
    RTStructSOPClassUID,
)


from .rtdose import _normalise_beam, _read_beam_data


def _positive(value) -> bool:
    return isinstance(value, (int, float)) and math.isfinite(value) and value > 0


def _beam_machine(machines, beam: dict) -> dict:
    """Return the beam's machine from a plan that has one machine or several.

    The order of two records that differ must not decide the calibration.
    """
    if isinstance(machines, dict):
        return machines
    matches = [
        machine
        for machine in machines
        if isinstance(machine, dict)
        and beam["MachineNameAndVersion"]
        == f"{machine.get('Name')}: {machine.get('VersionTimestamp')}"
    ]
    if not matches or any(machine != matches[0] for machine in matches):
        raise ValueError("Missing or inconsistent Pinnacle machine calibration.")
    return matches[0]


def _calibrated_energy(machine: dict, beam: dict) -> float:
    """Require one matching machine, version, and calibrated photon energy."""
    try:
        name = machine["Name"]
        version = machine["VersionTimestamp"]
        if (
            not name
            or not version
            or beam["MachineNameAndVersion"] != f"{name}: {version}"
        ):
            raise ValueError
        (energy,) = (
            item
            for item in machine["PhotonEnergyList"]
            if item["Name"] == beam["MachineEnergyName"]
        )
        output = energy["PhysicsData"]["OutputFactor"]["DosePerMuAtCalibration"]
        nominal = energy["Value"]
        if not all(
            _positive(v)
            for v in (output, nominal, beam["MonitorUnitInfo"]["NormalizedDose"])
        ):
            raise ValueError
    except (TypeError, KeyError, ValueError):
        raise ValueError(
            "Missing, inconsistent, or invalid Pinnacle machine calibration."
        ) from None
    return nominal


def _static_point(beam: dict) -> dict:
    """Identify a single open or MLC-shaped static photon aperture."""
    manager = beam["CPManager"]
    manager = manager.get("CPManagerObject", manager)
    if (
        beam["Modality"] != "Photons"
        or beam["SetBeamType"] != "Static"
        or manager["NumberOfControlPoints"] != 1
        or len(manager["ControlPointList"]) != 1
    ):
        raise ValueError(
            "RT Plan export supports only static photon beams with a single "
            "native control point. Omit RTPLAN to export other objects."
        )
    cp = manager["ControlPointList"][0]
    if (
        cp["Weight"] != 1
        or cp["WedgeContext"]["WedgeName"] not in ("", "No Wedge")
        or beam["DynamicBlocks"]
        or beam["Compensator"]["IsValid"]
        or beam["RelyOnBolusNames"] not in ("", "&")
    ):
        raise ValueError("Unsupported static beam weight or beam modifiers.")
    if (
        beam["MonitorUnitsValid"] != 1
        or beam["MonitorUnitsApproximate"] != 0
        or beam["UsePoiForPrescriptionPoint"] != 1
        or beam["SpecifyDosePerMuAtPrescriptionPoint"] != 0
    ):
        raise ValueError("Missing or unsupported Pinnacle monitor unit information.")
    return cp


def _device(kind: str, values: list, boundaries=None):
    """Create paired device definition and position in DICOM units."""
    device = pydicom.dataset.Dataset()
    device.RTBeamLimitingDeviceType = kind
    device.NumberOfLeafJawPairs = len(values) // 2
    if boundaries is not None:
        device.LeafPositionBoundaries = [format_decimal_string(v) for v in boundaries]
    position = pydicom.dataset.Dataset()
    position.RTBeamLimitingDeviceType = kind
    position.LeafJawPositions = [format_decimal_string(v) for v in values]
    return device, position


def _mlc(machine: dict, cp: dict):
    """Require the 80-pair, 5 mm MLC geometry verified against native DICOM."""
    model = machine["MultiLeaf"]
    pairs = model["LeafPairList"]
    if (
        model["AlignedWithLeftRightJaw"] != 1
        or model["NegateLeafCoordinates"] != 0
        or model["ReplacesJaw"] != 1
        or len(pairs) != 80
    ):
        raise ValueError("Unsupported Pinnacle MLC configuration.")
    # The native list is ordered by increasing Y centre. In the verified
    # model, each pair encodes the positive X bank then the negated negative
    # X bank. DICOM encodes all negative X positions before positive X.
    for i, pair in enumerate(pairs):
        if (
            pair["YCenterPosition"] != -19.75 + i * 0.5
            or pair["Width"] != 0.5
            or pair["NegateLeafCoordinate"] != 0
        ):
            raise ValueError("Unsupported Pinnacle MLC leaf geometry.")
    text = cp["MLCLeafPositions"]["RawData"]["Points[]"]
    values = [float(v) * 10 for v in text.split(",")]
    if len(values) != 2 * len(pairs):
        raise ValueError("Inconsistent MLC leaf position count.")
    negative = [-v for v in values[1::2]]
    positive = values[::2]
    if any(x > y for x, y in zip(negative, positive, strict=True)):
        raise ValueError("Crossed MLC leaf positions.")
    return _device("MLCX", negative + positive, range(-200, 201, 5))


def _aperture(machine: dict, beam: dict, cp: dict):
    """Only symmetric native jaw conventions have static reference data."""
    if (
        cp["LeftJawPosition"] != cp["RightJawPosition"]
        or cp["BottomJawPosition"] != cp["TopJawPosition"]
        or not _positive(cp["LeftJawPosition"])
        or not _positive(cp["BottomJawPosition"])
    ):
        raise ValueError("Unsupported Pinnacle jaw geometry.")
    devices = []
    for axis, width in (("X", cp["LeftJawPosition"]), ("Y", cp["BottomJawPosition"])):
        devices.append(_device(axis, [-10 * width, 10 * width]))
    if beam["UseMLC"] == 1:
        devices.append(_mlc(machine, cp))
    elif beam["UseMLC"] != 0:
        raise ValueError("Unknown Pinnacle MLC setting.")
    return devices


def _beam_meterset(plan, beam, machine):
    """Use the dose's binary normalisation and the native machine precision."""
    data = _read_beam_data(plan, beam)
    if data is None:
        raise ValueError(
            "A beam dose file is missing. RT Plan export requires every beam grid."
        )
    _, mu, fractions, _ = _normalise_beam(plan, beam, data)
    # NormalizedDose times DosePerMuAtCalibration can disagree with the
    # actual dose per MU at the prescription point. Use the same physics
    # as the dose export first, then round to the machine's MU precision.
    places = machine["MonitorUnitDecimalPlaces"]
    if places not in (0, 1):
        raise ValueError("Unsupported machine monitor unit precision.")
    meterset = round(float(mu), int(places))
    if meterset <= 0:
        raise ValueError("Expected a positive beam meterset.")
    return meterset, fractions


def _add_static_beam(plan, ds, beam, machine, number: int) -> int:
    machine = _beam_machine(machine, beam)
    energy = _calibrated_energy(machine, beam)
    cp = _static_point(beam)
    devices = _aperture(machine, beam, cp)
    meterset, fractions = _beam_meterset(plan, beam, machine)
    centres = [p for p in plan.points if p["Name"] == beam["IsocenterName"]]
    if len(centres) != 1:
        raise ValueError("Expected a unique Pinnacle isocentre.")
    if beam.get("SSDValid") != 1:
        raise ValueError("Missing or unverified Pinnacle source distance.")
    if not all(
        _positive(value) for value in (machine["SAD"], beam["SSD"], beam["DoseRate"])
    ):
        raise ValueError("Invalid source distance or dose rate.")

    setup = pydicom.dataset.Dataset()
    setup.PatientPosition = plan.patient_position
    setup.PatientSetupNumber = number
    ds.PatientSetupSequence.append(setup)

    ref = pydicom.dataset.Dataset()
    ref.ReferencedBeamNumber = number
    # PS3.3 C.8.8.13 retired Beam Dose Specification Point. A Pinnacle
    # prescription marker determines the MU but does not establish a
    # clinical TARGET. Its coordinates are preserved in the RTSTRUCT.
    ref.BeamDose = format_decimal_string(
        beam["MonitorUnitInfo"]["PrescriptionDose"] / 100
    )
    ref.BeamMeterset = format_decimal_string(meterset)
    ds.FractionGroupSequence[0].ReferencedBeamSequence.append(ref)

    item = pydicom.dataset.Dataset()
    item.BeamNumber = number
    item.BeamName = beam["FieldID"]
    item.BeamDescription = beam["Name"]
    item.BeamType = "STATIC"
    item.RadiationType = "PHOTON"
    item.TreatmentDeliveryType = "TREATMENT"
    item.TreatmentMachineName = machine["Name"]
    item.ReferencedPatientSetupNumber = number
    item.SourceAxisDistance = format_decimal_string(machine["SAD"] * 10)
    item.PrimaryDosimeterUnit = "MU"
    item.NumberOfWedges = 0
    item.NumberOfCompensators = 0
    item.NumberOfBoli = 0
    item.NumberOfBlocks = 0
    item.BeamLimitingDeviceSequence = [device for device, _ in devices]

    first = pydicom.dataset.Dataset()
    first.ControlPointIndex = 0
    first.CumulativeMetersetWeight = "0"
    first.NominalBeamEnergy = format_decimal_string(energy)
    first.DoseRateSet = format_decimal_string(beam["DoseRate"])
    first.SourceToSurfaceDistance = format_decimal_string(beam["SSD"] * 10)
    first.GantryAngle = format_decimal_string(cp["Gantry"])
    first.GantryRotationDirection = "NONE"
    first.BeamLimitingDeviceAngle = format_decimal_string(cp["Collimator"])
    first.BeamLimitingDeviceRotationDirection = "NONE"
    first.PatientSupportAngle = format_decimal_string(cp["Couch"])
    first.PatientSupportRotationDirection = "NONE"
    first.IsocenterPosition = [
        format_decimal_string(v) for v in plan.convert_point(centres[0])
    ]
    first.BeamLimitingDevicePositionSequence = [position for _, position in devices]
    # The last point inherits the complete aperture. There is no validated
    # DoseReferenceSequence, so omit the optional references at both points.
    last = pydicom.dataset.Dataset()
    last.ControlPointIndex = 1
    last.CumulativeMetersetWeight = "1"
    item.NumberOfControlPoints = 2
    item.FinalCumulativeMetersetWeight = "1"
    item.ControlPointSequence = [first, last]
    ds.BeamSequence.append(item)
    return fractions


def convert_plan(plan, export_path):
    # Check that the plan has a primary image, as we can't create a meaningful RTPLAN without it:
    if not plan.primary_image:
        plan.logger.error("No primary image found for plan. Unable to generate RTPLAN.")
        raise MissingCTImageError("Plan has no primary image associated with it.")

    plan.logger.warning("Experimental RT Plan export. Do not use for treatment.")

    patient_info = plan.pinnacle.patient_info
    plan_info = plan.plan_info
    trial_info = plan.trial_info
    _check_image_uids(plan.primary_image.image_info)
    image_info = plan.primary_image.image_info[0]

    patient_position = _patient_position(plan)
    beam_list = trial_info["BeamList"]
    if not beam_list:
        raise MissingTrialBeamsError("No Beams found in Trial.")
    if patient_position not in ("HFS", "HFP", "FFS", "FFP"):
        raise ValueError("Unsupported Pinnacle patient position.")
    try:
        machine_info = plan.machine_info
    except FileNotFoundError:
        raise ValueError("Missing Pinnacle machine calibration.") from None

    # Get the UID for the Plan
    planInstanceUID = plan.plan_inst_uid

    # Populate required values for file meta information
    file_meta = pydicom.dataset.FileMetaDataset()
    file_meta.MediaStorageSOPClassUID = RTPlanSOPClassUID
    file_meta.TransferSyntaxUID = GTransferSyntaxUID
    file_meta.MediaStorageSOPInstanceUID = planInstanceUID
    file_meta.ImplementationClassUID = GImplementationClassUID

    # Create the pydicom.dataset.FileDataset instance (initially no data elements, but
    # file_meta supplied)
    RPfilename = f"RP.{file_meta.MediaStorageSOPInstanceUID}.dcm"
    ds = pydicom.dataset.FileDataset(
        RPfilename, {}, file_meta=file_meta, preamble=b"\x00" * 128
    )

    ds.SpecificCharacterSet = "ISO_IR 100"
    ds.InstanceCreationDate = time.strftime("%Y%m%d")
    ds.InstanceCreationTime = time.strftime("%H%M%S")

    ds.SOPClassUID = RTPlanSOPClassUID  # RT Plan Storage
    ds.SOPInstanceUID = planInstanceUID

    datetimesplit = plan_info["ObjectVersion"]["WriteTimeStamp"].split()

    # Read more accurate date from trial file if it is available
    trial_info = plan.trial_info
    if trial_info:
        datetimesplit = trial_info["ObjectVersion"]["WriteTimeStamp"].split()

    ds.StudyDate = datetimesplit[0].replace("-", "")
    ds.StudyTime = datetimesplit[1].replace(":", "")
    ds.AccessionNumber = ""
    ds.Modality = RTPLANModality
    ds.Manufacturer = Manufacturer
    ds.ManufacturerModelName = plan_info.get("ToolType", "")
    ds.SoftwareVersions = [plan_info["PinnacleVersionDescription"]]
    ds.PhysiciansOfRecord = patient_info["RadiationOncologist"]
    ds.PatientName = patient_info["FullName"]
    ds.PatientBirthDate = patient_info["DOB"]
    ds.PatientID = patient_info["MedicalRecordNumber"]
    _set_study_attributes(ds, patient_info)

    ds.StudyInstanceUID = image_info["StudyInstanceUID"]
    ds.SeriesInstanceUID = _series_uid(plan, planInstanceUID)
    ds.StudyID = plan.primary_image.image["StudyID"]

    ds.FrameOfReferenceUID = image_info["FrameUID"]
    ds.PositionReferenceIndicator = ""

    label = _plan_label(plan)
    ds.RTPlanLabel = f"{label}.0"
    ds.RTPlanName = _plan_name(plan, "LO") or label
    _set_description(ds, "RTPlanDescription", plan)
    ds.RTPlanDate = ds.StudyDate
    ds.RTPlanTime = ds.StudyTime

    # ds.PlanIntent = "" #Not sure where to get this informationd, will likely
    # be 'CURATIVE' or 'PALLIATIVE'
    ds.RTPlanGeometry = "PATIENT"
    ds.FractionGroupSequence = pydicom.sequence.Sequence()
    ds.BeamSequence = pydicom.sequence.Sequence()
    ds.PatientSetupSequence = pydicom.sequence.Sequence()  # need one per beam
    ds.ReferencedStructureSetSequence = pydicom.sequence.Sequence()
    ReferencedStructureSet1 = pydicom.dataset.Dataset()
    ds.ReferencedStructureSetSequence.append(ReferencedStructureSet1)
    ds.ReferencedStructureSetSequence[0].ReferencedSOPClassUID = RTStructSOPClassUID
    ds.ReferencedStructureSetSequence[0].ReferencedSOPInstanceUID = plan.struct_inst_uid
    ds.ApprovalStatus = "UNAPPROVED"  # find out where to get this information

    ds.FractionGroupSequence.append(pydicom.dataset.Dataset())
    ds.FractionGroupSequence[0].ReferencedBeamSequence = pydicom.sequence.Sequence()

    try:
        fractions = {
            _add_static_beam(plan, ds, beam, machine_info, number)
            for number, beam in enumerate(beam_list, 1)
        }
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError("Incomplete or unsupported Pinnacle beam data.") from exc
    if len(fractions) != 1:
        raise ValueError("All beams must share one fraction count.")
    group = ds.FractionGroupSequence[0]
    group.FractionGroupNumber = 1
    group.NumberOfFractionsPlanned = fractions.pop()
    group.NumberOfBeams = len(beam_list)
    group.NumberOfBrachyApplicationSetups = 0
    plan.logger.info("Creating RT Plan file.")
    _check_single_values(ds)
    ds.save_as(os.path.join(export_path, RPfilename), enforce_file_format=True)
