# Copyright (C) 2026 Marchant Van der Walt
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

# pylint: disable = too-many-lines
# One function, convert_plan, builds the whole RT Plan, so the module is long.


import math
import os
import re
import time

from pymedphys._imports import pydicom
from pymedphys._pinnacle.pinnacle_exceptions import (
    MissingCTImageError,
    MissingTrialBeamsError,
    UnsupportedBeamError,
)

from .constants import (
    GImplementationClassUID,
    GTransferSyntaxUID,
    Manufacturer,
    RTPLANModality,
    RTPlanSOPClassUID,
    RTStructSOPClassUID,
)

# How far (mm) a leaf pair's edge may be from the next one's: the rounding of the
# values in the machine file, which have a few decimal places. The small
# addition keeps a seam of exactly this size from failing on binary round-off.
_ADJACENCY_TOLERANCE_MM = 0.01 + 1e-9


def _leaf_position_boundaries(
    leaf_pairs, number_of_leaf_pairs, beam_number, machine_found=True
):
    """Return the Leaf Position Boundaries of a machine's MLC in mm.

    An MLC of N leaf pairs has N + 1 boundaries, the edges of its leaf
    pairs (PS3.3 C.8.8.14). Pinnacle gives each leaf pair of a machine's
    MLC by its YCenterPosition and Width in cm, and gives the leaf
    positions of a control point in the order of the machine's list.

    In the Pinnacle 16.0 test data the k-th Pinnacle row of a control point
    is the k-th leaf pair of Pinnacle's own RT Plan, counting from the most
    negative Y. Its 80 leaf pairs are 5 mm wide and centred on the central
    axis, so the data does not show whether a row is the machine list's row
    or whether Pinnacle's Y axis is the DICOM one. For a table that is
    symmetric about Y = 0 every such reading gives the same boundaries, so
    only a symmetric table, listed from the most negative Y, is accepted.
    A table of rows that differ in width on either side of the axis, or
    that is centred off the axis, is refused.

    The leaf count alone does not identify the MLC: a Varian Millennium 120
    and a Varian HD120 both have 60 leaf pairs, 5 and 2.5 mm wide, over
    different spans. Without the machine's leaf pairs no boundaries are
    written.

    Parameters
    ----------
    leaf_pairs : list of dict or None
        The MultiLeaf LeafPairList of the beam's machine in
        plan.Pinnacle.Machines, or None if it has none.
    number_of_leaf_pairs : int
        The number of leaf pairs in the beam's MLC positions.
    beam_number : int
        The beam's number, for messages.
    machine_found : bool, optional
        Whether the beam's machine is the machine record in
        plan.Pinnacle.Machines, for messages.

    Returns
    -------
    list of float
        The number_of_leaf_pairs + 1 boundaries, in increasing order.

    Raises
    ------
    ValueError
        If there are no leaf pairs, the leaf pairs differ in number from
        the MLC's, are not listed from the most negative Y, are not
        adjacent, or are not symmetric about Y = 0.
    """
    if not leaf_pairs:
        if not machine_found:
            raise ValueError(
                f"The machine of beam {beam_number} was not found in "
                "plan.Pinnacle.Machines by its name and version, so the Leaf "
                "Position Boundaries of its MLC are unknown. Export the plan "
                "again from a Pinnacle archive whose machine record is the "
                "beam's machine."
            )
        raise ValueError(
            "plan.Pinnacle.Machines gives no MLC leaf pairs for the machine "
            f"of beam {beam_number}, so the Leaf Position Boundaries of its "
            f"MLC are unknown, and its {number_of_leaf_pairs} leaf pairs do "
            "not identify the MLC. Export the plan again from a Pinnacle "
            "archive whose machine record has the MLC's leaf pairs."
        )

    if len(leaf_pairs) != number_of_leaf_pairs:
        raise ValueError(
            f"The MLC of the machine of beam {beam_number} in "
            "plan.Pinnacle.Machines has a different number of leaf pairs from "
            "the beam's control points"
        )

    # In mm, in the order of the machine's list
    centres_and_widths = [
        (10 * pair["YCenterPosition"], 10 * pair["Width"]) for pair in leaf_pairs
    ]
    if any(
        later[0] <= earlier[0]
        for earlier, later in zip(centres_and_widths, centres_and_widths[1:])
    ):
        raise UnsupportedBeamError(
            f"The MLC leaf pairs of the machine of beam {beam_number} in "
            "plan.Pinnacle.Machines are not listed from the most negative Y, "
            "in increasing order, so which leaf positions belong to which "
            "Leaf Position Boundaries is not verified"
        )
    boundaries = [centre - width / 2 for centre, width in centres_and_widths]
    last_centre, last_width = centres_and_widths[-1]
    boundaries.append(last_centre + last_width / 2)

    # Each leaf pair must end where the next begins, within 0.01 mm for
    # the rounding of the values in the file
    for (_, width), lower, upper in zip(centres_and_widths, boundaries, boundaries[1:]):
        if width <= 0 or abs(upper - lower - width) > _ADJACENCY_TOLERANCE_MM:
            raise ValueError(
                f"The MLC leaf pairs of the machine of beam {beam_number} in "
                "plan.Pinnacle.Machines are not adjacent, so Leaf Position "
                "Boundaries cannot describe them"
            )

    # The row order of an asymmetric table is not verified
    if any(
        abs(centre + opposite_centre) > _ADJACENCY_TOLERANCE_MM
        or abs(width - opposite_width) > _ADJACENCY_TOLERANCE_MM
        for (centre, width), (opposite_centre, opposite_width) in zip(
            centres_and_widths, reversed(centres_and_widths)
        )
    ):
        raise UnsupportedBeamError(
            f"The MLC leaf pairs of the machine of beam {beam_number} in "
            "plan.Pinnacle.Machines are not symmetric about the central axis, "
            "so which leaf positions belong to which Leaf Position Boundaries "
            "is not verified. RT Plan export supports only an MLC whose leaf "
            "pairs are symmetric about Y = 0."
        )

    # Rounding removes floating-point error, which could make a value
    # longer than the 16 characters of a DS (PS3.5 Table 6.2-1)
    return [round(boundary, 5) for boundary in boundaries]


# The jaw names of the machines in the Pinnacle test data, by the key
# of their machine in plan.Pinnacle.Machines
_EXPECTED_JAW_NAMES = {
    "RightJawName": "X1",
    "LeftJawName": "X2",
    "TopJawName": "Y1",
    "BottomJawName": "Y2",
}


def _leaf_pair_count(beam_number, number_of_positions, leaf_pair_count):
    """Return the number of leaf pairs that a control point's MLC positions give.

    A beam's MLC has one number of leaf pairs N, and each of its control
    points gives 2N positions (PS3.3 C.8.8.14).

    Parameters
    ----------
    beam_number : int
        The beam's number, for the error message.
    number_of_positions : int
        The number of MLC leaf positions of the control point.
    leaf_pair_count : int or None
        The number of leaf pairs of the beam's earlier control points, or
        None for its first.

    Raises
    ------
    UnsupportedBeamError
        If the control point gives no positions or an odd number of them,
        or a different number of leaf pairs from the beam's earlier
        control points.
    """
    if number_of_positions == 0 or number_of_positions % 2:
        raise UnsupportedBeamError(
            f"Beam {beam_number}: a control point gives {number_of_positions} "
            "MLC leaf positions, not two for each leaf pair. "
            "RT Plan export does not support this beam."
        )
    pairs = number_of_positions // 2
    if leaf_pair_count is not None and pairs != leaf_pair_count:
        raise UnsupportedBeamError(
            f"Beam {beam_number}: its control points give {leaf_pair_count} "
            f"and {pairs} MLC leaf pairs. "
            "RT Plan export does not support this beam."
        )
    return pairs


# The only multi-control-point beam type whose weights were compared with
# Pinnacle's own RT Plan: the VMAT arc of the repository's Pinnacle 16.0 test
# data, whose "SetBeamType" is "Dynamic Arc".
_ARC_BEAM_TYPE = "DYNAMIC ARC"

# How far the weights of an arc may sum from 1. Pinnacle writes each weight
# with 6 significant digits at most, so rounding moves a weight by at most
# 5e-6 of its value, and a sum of fractions of 1 by at most 5e-6, whatever
# the number of control points.
_ARC_WEIGHT_TOLERANCE = 1e-5

# A control point step of 180 degrees or more has no shortest way round.
_AMBIGUOUS_STEP = 180


def _value_changes(cp_values, key):
    """Return whether a value differs between a beam's control points."""
    return any(values[key] != cp_values[0][key] for values in cp_values)


def _gantry_rotation_directions(beam_number, angles, cp_manager):
    """Return the Gantry Rotation Direction of each DICOM control point.

    DICOM gives the direction of the segment after a control point, and
    ends an arc with NONE (PS3.3 C.8.8.14.5). Increasing gantry angle is
    clockwise. A segment's direction is that of its shortest turn. It is
    written only where it agrees with the Pinnacle plan's own
    "GantryIsCCW" and "GantryIsCW" flags, which a native Pinnacle export of
    the repository's arc (decreasing angles, GantryIsCCW 1) confirms for
    counter-clockwise. A gantry that does not move gets NONE throughout.

    Parameters
    ----------
    beam_number : int
        The beam's number, for the error message.
    angles : list of float
        The gantry angle of each DICOM control point, in degrees.
    cp_manager : dict
        The beam's control point manager, which may hold the flags.

    Raises
    ------
    UnsupportedBeamError
        If the gantry turns in both directions, turns by 180 degrees or
        more between control points, or turns against the beam's flags.
    """
    turns = []
    for start, end in zip(angles, angles[1:]):
        step = (end - start + 180) % 360 - 180
        if abs(step) < 1e-9:
            step = 0
        elif abs(abs(step) - _AMBIGUOUS_STEP) < 1e-9:
            raise UnsupportedBeamError(
                f"Beam {beam_number}: the gantry turns {_AMBIGUOUS_STEP} degrees "
                "between control points, so its direction cannot be determined. "
                "RT Plan export does not support this beam."
            )
        turns.append(step)

    moving = {"CW" if step > 0 else "CC" for step in turns if step}
    if not moving:
        return ["NONE"] * len(angles)
    if len(moving) > 1:
        raise UnsupportedBeamError(
            f"Beam {beam_number}: the gantry turns both ways. "
            "RT Plan export does not support this beam."
        )
    (direction,) = moving

    flagged = set()
    if cp_manager.get("GantryIsCCW") == 1:
        flagged.add("CC")
    if cp_manager.get("GantryIsCCW") == 0:
        flagged.add("CW")
    if cp_manager.get("GantryIsCW") == 1:
        flagged.add("CW")
    if flagged and flagged != {direction}:
        raise UnsupportedBeamError(
            f"Beam {beam_number}: the gantry angles turn {direction}, but the "
            "plan's GantryIsCCW and GantryIsCW flags do not. "
            "RT Plan export does not support this beam."
        )

    return ["NONE" if step == 0 else direction for step in turns] + ["NONE"]


def _arc_cumulative_weights(beam_number, weights):
    """Return an arc's cumulative meterset weights as DICOM Decimal Strings.

    Each Pinnacle weight is the fraction of the beam's MU delivered from
    its control point to the next, so the last is 0 and the weights sum to
    1. The sum may differ from 1 by the rounding of the weights, and the
    cumulative weights are scaled by it so that they keep the weights'
    proportions and end at the Final Cumulative Meterset Weight of 1.

    Parameters
    ----------
    beam_number : int
        The beam's number, for the error message.
    weights : list
        The Weight of each Pinnacle control point.

    Returns
    -------
    list of str
        One value for each control point, of at most 16 bytes, from "0" to
        exactly "1", that never decrease.

    Raises
    ------
    UnsupportedBeamError
        If a weight is negative or not finite, the last is not 0, or the
        sum is further from 1 than the rounding of the weights explains.
    """
    values = [float(weight) for weight in weights]
    if not all(math.isfinite(value) and value >= 0 for value in values):
        raise UnsupportedBeamError(
            f"Beam {beam_number}: a control point weight is negative or not "
            "finite. RT Plan export does not support this beam."
        )
    total = math.fsum(values)
    if values[-1] != 0 or abs(total - 1) > _ARC_WEIGHT_TOLERANCE:
        raise UnsupportedBeamError(
            f"Beam {beam_number}: the control point weights are not fractions "
            "of the beam's MU that end at 0 and sum to 1. "
            "RT Plan export does not support this beam."
        )

    cumulative = ["0"]
    for index in range(1, len(values) - 1):
        text = pydicom.valuerep.format_number_as_ds(
            round(math.fsum(values[:index]) / total, 8)
        )
        if "." in text and "e" not in text.lower():
            text = text.rstrip("0").rstrip(".")
        cumulative.append(text)
    cumulative.append("1")
    return cumulative


def _add_control_point_values(control_point, cp_values, index, gantry_direction="NONE"):
    """Add a Pinnacle control point's values to a later DICOM control point.

    A beam's first control point gives every value, and a value that
    changes at any control point of the beam is given at every one (PS3.3
    C.8.8.14.5). The MLC positions are given at every control point.

    Parameters
    ----------
    control_point : pydicom.dataset.Dataset
        The DICOM control point, with an empty Beam Limiting Device
        Position Sequence.
    cp_values : list of dict
        For each Pinnacle control point of the beam, its angles by
        attribute keyword and its jaw and leaf positions by RT Beam
        Limiting Device Type.
    index : int
        The index of the Pinnacle control point that the DICOM control
        point encodes.
    gantry_direction : str, optional
        The Gantry Rotation Direction of the control point, written with
        the gantry angle where the gantry angle changes during the beam.
    """
    values = cp_values[index]
    for keyword in ("GantryAngle", "BeamLimitingDeviceAngle", "PatientSupportAngle"):
        if _value_changes(cp_values, keyword):
            setattr(control_point, keyword, values[keyword])
    if _value_changes(cp_values, "GantryAngle"):
        control_point.GantryRotationDirection = gantry_direction

    for device_type in ("ASYMX", "ASYMY", "MLCX"):
        if device_type == "MLCX" or _value_changes(cp_values, device_type):
            device = pydicom.dataset.Dataset()
            device.RTBeamLimitingDeviceType = device_type
            device.LeafJawPositions = values[device_type]
            control_point.BeamLimitingDevicePositionSequence.append(device)


def convert_plan(plan, export_path):
    # Check that the plan has a primary image, as we can't create a meaningful RTPLAN without it:
    if not plan.primary_image:
        plan.logger.error("No primary image found for plan. Unable to generate RTPLAN.")
        raise MissingCTImageError("Plan has no primary image associated with it.")

    # TODO Fix the RTPLAN export functionality and remove this warning
    plan.logger.warning(
        "RTPLAN export functionality is currently not validated and not stable. Use with caution."
    )

    patient_info = plan.pinnacle.patient_info
    plan_info = plan.plan_info
    trial_info = plan.trial_info
    image_info = plan.primary_image.image_info[0]
    machine_info = plan.machine_info

    patient_position = plan.patient_position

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
    ds.OperatorsName = ""
    ds.ManufacturerModelName = plan_info.get("ToolType", "")
    ds.SoftwareVersions = [plan_info["PinnacleVersionDescription"]]
    ds.PhysiciansOfRecord = patient_info["RadiationOncologist"]
    ds.PatientName = patient_info["FullName"]
    ds.PatientBirthDate = patient_info["DOB"]
    ds.PatientID = patient_info["MedicalRecordNumber"]
    ds.PatientSex = patient_info["Gender"][0]

    ds.StudyInstanceUID = image_info["StudyInstanceUID"]
    ds.SeriesInstanceUID = planInstanceUID
    ds.StudyID = plan.primary_image.image["StudyID"]

    ds.FrameOfReferenceUID = image_info["FrameUID"]
    ds.PositionReferenceIndicator = ""

    ds.RTPlanLabel = f"{plan.plan_info['PlanName']}.0"
    ds.RTPlanName = plan.plan_info["PlanName"]
    ds.RTPlanDescription = plan.pinnacle.patient_info["Comment"]
    ds.RTPlanDate = ds.StudyDate
    ds.RTPlanTime = ds.StudyTime

    # ds.PlanIntent = "" #Not sure where to get this informationd, will likely
    # be 'CURATIVE' or 'PALLIATIVE'
    ds.RTPlanGeometry = "PATIENT"
    # Figure out what goes in DoseReferenceSequence... Should be like a target volume and
    # reference point I think...
    # ds.DoseReferenceSequence = pydicom.sequence.Sequence()
    # figure out where to get this information
    # ds.ToleranceTableSequence = pydicom.sequence.Sequence()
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

    num_fractions = 0
    beam_count = 0
    beam_list = trial_info["BeamList"] if trial_info["BeamList"] else []
    if len(beam_list) == 0:
        plan.logger.warning("No Beams found in Trial. Unable to generate RTPLAN.")
        raise MissingTrialBeamsError("No Beams found in Trial.")

    for beam in beam_list:
        beam_count = beam_count + 1

        plan.logger.info("Exporting Plan for beam: %s", beam["Name"])

        ds.PatientSetupSequence.append(pydicom.dataset.Dataset())
        ds.PatientSetupSequence[beam_count - 1].PatientPosition = patient_position
        ds.PatientSetupSequence[beam_count - 1].PatientSetupNumber = beam_count

        ds.FractionGroupSequence[0].ReferencedBeamSequence.append(
            pydicom.dataset.Dataset()
        )
        ds.FractionGroupSequence[0].ReferencedBeamSequence[
            beam_count - 1
        ].ReferencedBeamNumber = beam_count
        ds.BeamSequence.append(pydicom.dataset.Dataset())
        # figure out what to put here
        ds.BeamSequence[beam_count - 1].Manufacturer = Manufacturer
        ds.BeamSequence[beam_count - 1].BeamNumber = beam_count
        ds.BeamSequence[beam_count - 1].TreatmentDeliveryType = "TREATMENT"
        ds.BeamSequence[beam_count - 1].ReferencedPatientSetupNumber = beam_count
        ds.BeamSequence[beam_count - 1].SourceAxisDistance = "1000"
        ds.BeamSequence[beam_count - 1].FinalCumulativeMetersetWeight = "1"
        ds.BeamSequence[beam_count - 1].PrimaryDosimeterUnit = "MU"
        ds.BeamSequence[
            beam_count - 1
        ].PrimaryFluenceModeSequence = pydicom.sequence.Sequence()
        ds.BeamSequence[beam_count - 1].PrimaryFluenceModeSequence.append(
            pydicom.dataset.Dataset()
        )
        ds.BeamSequence[beam_count - 1].PrimaryFluenceModeSequence[
            0
        ].FluenceMode = "STANDARD"

        ds.BeamSequence[beam_count - 1].BeamName = beam["FieldID"]
        ds.BeamSequence[beam_count - 1].BeamDescription = beam["Name"]

        if "Photons" in beam["Modality"]:
            ds.BeamSequence[beam_count - 1].RadiationType = "PHOTON"
        elif "Electrons" in beam["Modality"]:
            ds.BeamSequence[beam_count - 1].RadiationType = "ELECTRON"
        else:
            ds.BeamSequence[beam_count - 1].RadiationType = ""

        if "STATIC" in beam["SetBeamType"].upper():
            ds.BeamSequence[beam_count - 1].BeamType = beam["SetBeamType"].upper()
        else:
            ds.BeamSequence[beam_count - 1].BeamType = "DYNAMIC"

        ds.BeamSequence[beam_count - 1].TreatmentMachineName = beam[
            "MachineNameAndVersion"
        ].partition(":")[0]

        isocenter = None
        for point in plan.points:
            if point["Name"] == beam.get("IsocenterName"):
                isocenter = plan.convert_point(point)
                break

        if not isocenter:
            plan.logger.warning(
                "No point matches the isocentre of beam %s; using the plan's isocentre",
                beam_count,
            )
            isocenter = plan.iso_center

        doserefpt = None
        for point in plan.points:
            if point["Name"] == beam["PrescriptionPointName"]:
                doserefpt = plan.convert_point(point)
                plan.logger.debug("Dose reference point found: %s", point["Name"])

        if not doserefpt:
            plan.logger.debug("No dose reference point, setting to isocenter")
            doserefpt = isocenter

        plan.logger.debug("Dose reference point: %s", doserefpt)

        ds.FractionGroupSequence[0].ReferencedBeamSequence[
            beam_count - 1
        ].BeamDoseSpecificationPoint = doserefpt

        ds.BeamSequence[
            beam_count - 1
        ].ControlPointSequence = pydicom.sequence.Sequence()

        cp_manager = {}
        if "CPManagerObject" in beam["CPManager"]:
            cp_manager = beam["CPManager"]["CPManagerObject"]
        else:
            cp_manager = beam["CPManager"]

        numctrlpts = cp_manager["NumberOfControlPoints"]
        currentmeterset = 0.0
        metersetweight = ["0"]
        plan.logger.debug("Number of control points: %s", numctrlpts)

        cp_values = []
        leaf_pair_count = None
        for cp in cp_manager["ControlPointList"]:
            metersetweight.append(cp["Weight"])

            points = cp["MLCLeafPositions"]["RawData"]["Points[]"].split(",")
            leaf_pair_count = _leaf_pair_count(beam_count, len(points), leaf_pair_count)
            p_count = 0
            leafpositions1 = []
            leafpositions2 = []
            # Pinnacle lists the leaf pairs in the order of its machine's
            # LeafPairList, from the most negative Y, each as the position of
            # the second bank's leaf (X2, the Left jaw's side) and then of
            # the first bank's leaf (X1, the Right jaw's side), the first
            # negated (PS3.3 Table C.8-50)
            for p in points:
                leafpoint = float(p.strip())
                if p_count % 2 == 0:
                    leafpositions2.append(leafpoint * 10)
                else:
                    leafpositions1.append(-leafpoint * 10)
                p_count += 1

                if p_count == len(points):
                    leafpositions = leafpositions1 + leafpositions2

            cp_values.append(
                {
                    "GantryAngle": cp["Gantry"],
                    "BeamLimitingDeviceAngle": cp["Collimator"],
                    "PatientSupportAngle": cp["Couch"],
                    # Pinnacle's X1 and Y1 jaws are the Right and Top jaws and its
                    # X2 and Y2 jaws are the Left and Bottom jaws, as the jaw names
                    # of every machine in the test data give (a machine that names
                    # them otherwise is refused below)
                    "ASYMX": [-cp["RightJawPosition"] * 10, cp["LeftJawPosition"] * 10],
                    "ASYMY": [-cp["TopJawPosition"] * 10, cp["BottomJawPosition"] * 10],
                    "MLCX": leafpositions,
                }
            )
            numwedges = 0
            if (
                cp["WedgeContext"]["WedgeName"] == "No Wedge"
                or cp["WedgeContext"]["WedgeName"] == ""
            ):
                # wedgeflag = False
                plan.logger.debug("Wedge is no name")
                numwedges = 0
            elif (
                "edw" in cp["WedgeContext"]["WedgeName"]
                or "EDW" in cp["WedgeContext"]["WedgeName"]
            ):
                plan.logger.debug("Wedge present")
                wedgetype = "DYNAMIC"
                # wedgeflag = True
                numwedges = 1
                wedgeangle = cp["WedgeContext"]["Angle"]
                wedgeinorout = ""
                wedgeinorout = cp["WedgeContext"]["Orientation"]
                if wedgeinorout == "WedgeBottomToTop":
                    wedgename = (
                        f"{cp['WedgeContext']['WedgeName'].upper()}{wedgeangle}IN"
                    )
                    wedgeorientation = (
                        "0"  # temporary until I find out what to put here
                    )
                elif wedgeinorout == "WedgeTopToBottom":
                    wedgename = (
                        f"{cp['WedgeContext']['WedgeName'].upper()}{wedgeangle}OUT"
                    )
                    wedgeorientation = "180"
                plan.logger.debug("Wedge name = %s", wedgename)
            elif "UP" in cp["WedgeContext"]["WedgeName"]:
                plan.logger.debug("Wedge present")
                wedgetype = "STANDARD"
                # wedgeflag = True
                numwedges = 1
                wedgeangle = cp["WedgeContext"]["Angle"]
                wedgeinorout = ""
                wedgeinorout = cp["WedgeContext"]["Orientation"]
                if int(wedgeangle) == 15:
                    numberinname = "30"
                elif int(wedgeangle) == 45:
                    numberinname = "20"
                elif int(wedgeangle) == 30:
                    numberinname = "30"
                elif int(wedgeangle) == 60:
                    numberinname = "15"
                if wedgeinorout == "WedgeRightToLeft":
                    wedgename = f"W{int(wedgeangle)}R{numberinname}"
                    wedgeorientation = (
                        "90"  # temporary until I find out what to put here
                    )
                elif wedgeinorout == "WedgeLeftToRight":
                    wedgename = f"W{int(wedgeangle)}L{numberinname}"
                    wedgeorientation = "270"
                elif wedgeinorout == "WedgeTopToBottom":
                    wedgename = f"W{int(wedgeangle)}OUT{numberinname}"
                    wedgeorientation = (
                        "180"  # temporary until I find out what to put here
                    )
                elif wedgeinorout == "WedgeBottomToTop":
                    wedgename = f"W{int(wedgeangle)}IN{numberinname}"
                    wedgeorientation = (
                        "0"  # temporary until I find out what to put here
                    )
                plan.logger.debug("Wedge name = %s", wedgename)

        # The first DICOM control point gives the first Pinnacle control
        # point's values; _add_control_point_values gives the later ones.
        gantryangle = cp_values[0]["GantryAngle"]
        colangle = cp_values[0]["BeamLimitingDeviceAngle"]
        psupportangle = cp_values[0]["PatientSupportAngle"]
        x1, x2 = cp_values[0]["ASYMX"]
        y1, y2 = cp_values[0]["ASYMY"]
        leafpositions = cp_values[0]["MLCX"]

        # Get the prescription for this beam
        prescription = [
            p
            for p in trial_info["PrescriptionList"]
            if p["Name"] == beam["PrescriptionName"]
        ][0]

        # Get the machine name and version and energy name for this beam
        machinenameandversion = beam["MachineNameAndVersion"].split(": ")
        machinename = machinenameandversion[0]
        machineversion = machinenameandversion[1]
        machineenergyname = beam["MachineEnergyName"]

        beam_energy = re.findall(r"[-+]?\d*\.\d+|\d+", beam["MachineEnergyName"])[0]

        # Find the DosePerMuAtCalibration parameter and the MLC leaf pairs
        # from the machine data
        dose_per_mu_at_cal = -1
        leaf_pairs = None
        machine_found = (
            machine_info["Name"] == machinename
            and machine_info["VersionTimestamp"] == machineversion
        )
        if machine_found:
            leaf_pairs = (machine_info.get("MultiLeaf") or {}).get("LeafPairList")
            for key, name in _EXPECTED_JAW_NAMES.items():
                if key not in machine_info:
                    raise ValueError(
                        f"The machine of beam {beam_count} in "
                        f"plan.Pinnacle.Machines does not give its {key}. "
                        "Which IEC jaw each Pinnacle jaw is has not been "
                        "verified without it, so RT Plan export does not "
                        "support this machine."
                    )
                if machine_info[key] != name:
                    raise ValueError(
                        f"The machine of beam {beam_count} in "
                        f"plan.Pinnacle.Machines names its {key} "
                        f"{machine_info[key]!r}, not {name!r}. Which IEC jaw "
                        "that jaw is has not been verified, so RT Plan "
                        "export does not support this machine."
                    )
            for energy in machine_info["PhotonEnergyList"]:
                if energy["Name"] == machineenergyname:
                    dose_per_mu_at_cal = energy["PhysicsData"]["OutputFactor"][
                        "DosePerMuAtCalibration"
                    ]
                    plan.logger.debug(
                        "Using DosePerMuAtCalibration of: %s", dose_per_mu_at_cal
                    )

        # The leaf positions above are in the order of the machine's rows,
        # from the most negative Y, so leaf pair k of the exported MLC is
        # the machine's row k, between boundaries k and k + 1.
        bounds = _leaf_position_boundaries(
            leaf_pairs, leaf_pair_count, beam_count, machine_found
        )

        prescripdose = beam["MonitorUnitInfo"]["PrescriptionDose"]
        normdose = beam["MonitorUnitInfo"]["NormalizedDose"]

        if normdose == 0:
            ds.FractionGroupSequence[0].ReferencedBeamSequence[
                beam_count - 1
            ].BeamMeterset = 0
        else:
            ds.FractionGroupSequence[0].ReferencedBeamSequence[
                beam_count - 1
            ].BeamDose = prescripdose / 100
            ds.FractionGroupSequence[0].ReferencedBeamSequence[
                beam_count - 1
            ].BeamMeterset = prescripdose / (normdose * dose_per_mu_at_cal)

        # Which Pinnacle control point each DICOM control point encodes, and
        # what is verified for the beam. Anything else is refused.
        beam_type = beam["SetBeamType"].upper()
        step_and_shoot = "STEP" in beam_type and "SHOOT" in beam_type
        if len(cp_values) != numctrlpts:
            raise UnsupportedBeamError(
                f"Beam {beam_count}: its number of control points does not "
                "match its control point list."
            )
        if step_and_shoot:
            dicom_indices = [j // 2 for j in range(2 * numctrlpts)]
        elif numctrlpts == 1:
            dicom_indices = [0, 0]
        elif beam_type == _ARC_BEAM_TYPE:
            dicom_indices = list(range(numctrlpts))
        else:
            raise UnsupportedBeamError(
                f"Beam {beam_count}: RT Plan export supports step and shoot, "
                "static and Dynamic Arc beams, not other beams with several "
                "control points."
            )
        for keyword, axis in (
            ("BeamLimitingDeviceAngle", "collimator"),
            ("PatientSupportAngle", "couch"),
        ):
            if _value_changes(cp_values, keyword):
                raise UnsupportedBeamError(
                    f"Beam {beam_count}: the {axis} angle changes during the "
                    "beam, and its direction of rotation is not verified. "
                    "RT Plan export does not support this beam."
                )
        gantry_directions = _gantry_rotation_directions(
            beam_count,
            [cp_values[index]["GantryAngle"] for index in dicom_indices],
            cp_manager,
        )
        gantryrotdir = gantry_directions[0]
        arc_weights = None
        if beam_type == _ARC_BEAM_TYPE and numctrlpts > 1 and not step_and_shoot:
            arc_weights = _arc_cumulative_weights(beam_count, metersetweight[1:])

        plan.logger.debug(
            "Beam MU: %s",
            ds.FractionGroupSequence[0]
            .ReferencedBeamSequence[beam_count - 1]
            .BeamMeterset,
        )

        doserate = 0
        if "DoseRate" in beam:  # TODO What to do if DoseRate isn't available in Beam?
            doserate = beam["DoseRate"]
        if step_and_shoot:
            plan.logger.debug("Using Step & Shoot")

            ds.BeamSequence[beam_count - 1].NumberOfControlPoints = numctrlpts * 2
            ds.BeamSequence[beam_count - 1].SourceToSurfaceDistance = beam["SSD"] * 10

            if numwedges > 0:
                ds.BeamSequence[
                    beam_count - 1
                ].WedgeSequence = pydicom.sequence.Sequence()
                ds.BeamSequence[beam_count - 1].WedgeSequence.append(
                    pydicom.dataset.Dataset()
                )  # I am assuming only one wedge per beam (which makes sense because you can't change it during beam)
                ds.BeamSequence[beam_count - 1].WedgeSequence[
                    0
                ].WedgeNumber = 1  # might need to change this
                ds.BeamSequence[beam_count - 1].WedgeSequence[0].WedgeType = wedgetype
                ds.BeamSequence[beam_count - 1].WedgeSequence[0].WedgeAngle = wedgeangle
                ds.BeamSequence[beam_count - 1].WedgeSequence[0].WedgeID = wedgename
                ds.BeamSequence[beam_count - 1].WedgeSequence[
                    0
                ].WedgeOrientation = wedgeorientation
                ds.BeamSequence[beam_count - 1].WedgeSequence[0].WedgeFactor = ""

            metercount = 1
            for j in range(0, numctrlpts * 2):
                ds.BeamSequence[beam_count - 1].ControlPointSequence.append(
                    pydicom.dataset.Dataset()
                )
                ds.BeamSequence[beam_count - 1].ControlPointSequence[
                    j
                ].ControlPointIndex = j
                ds.BeamSequence[beam_count - 1].ControlPointSequence[
                    j
                ].BeamLimitingDevicePositionSequence = pydicom.sequence.Sequence()
                ds.BeamSequence[beam_count - 1].ControlPointSequence[
                    j
                ].ReferencedDoseReferenceSequence = pydicom.sequence.Sequence()
                ds.BeamSequence[beam_count - 1].ControlPointSequence[
                    j
                ].ReferencedDoseReferenceSequence.append(pydicom.dataset.Dataset())
                if j % 2 == 1:  # odd number control point
                    currentmeterset = currentmeterset + float(
                        metersetweight[metercount]
                    )
                    metercount = metercount + 1

                ds.BeamSequence[beam_count - 1].ControlPointSequence[
                    j
                ].CumulativeMetersetWeight = currentmeterset
                ds.BeamSequence[beam_count - 1].ControlPointSequence[
                    j
                ].ReferencedDoseReferenceSequence[
                    0
                ].CumulativeDoseReferenceCoefficient = currentmeterset
                ds.BeamSequence[beam_count - 1].ControlPointSequence[
                    j
                ].ReferencedDoseReferenceSequence[0].ReferencedDoseReferenceNumber = "1"

                if j == 0:  # first control point beam meterset always zero
                    ds.BeamSequence[beam_count - 1].ControlPointSequence[
                        j
                    ].NominalBeamEnergy = beam_energy
                    ds.BeamSequence[beam_count - 1].ControlPointSequence[
                        j
                    ].DoseRateSet = doserate

                    ds.BeamSequence[beam_count - 1].ControlPointSequence[
                        j
                    ].GantryRotationDirection = "NONE"
                    ds.BeamSequence[beam_count - 1].ControlPointSequence[
                        j
                    ].GantryAngle = gantryangle
                    ds.BeamSequence[beam_count - 1].ControlPointSequence[
                        j
                    ].BeamLimitingDeviceAngle = colangle
                    ds.BeamSequence[beam_count - 1].ControlPointSequence[
                        j
                    ].BeamLimitingDeviceRotationDirection = "NONE"
                    ds.BeamSequence[beam_count - 1].ControlPointSequence[
                        j
                    ].SourceToSurfaceDistance = beam["SSD"] * 10

                    if numwedges > 0:
                        ds.BeamSequence[beam_count - 1].ControlPointSequence[
                            j
                        ].WedgePositionSequence = pydicom.sequence.Sequence()
                        ds.BeamSequence[beam_count - 1].ControlPointSequence[
                            j
                        ].WedgePositionSequence.append(pydicom.dataset.Dataset())
                        ds.BeamSequence[beam_count - 1].ControlPointSequence[
                            j
                        ].WedgePositionSequence[0].WedgePosition = "IN"
                        ds.BeamSequence[beam_count - 1].ControlPointSequence[
                            j
                        ].WedgePositionSequence[0].ReferencedWedgeNumber = "1"

                    ds.BeamSequence[beam_count - 1].ControlPointSequence[
                        j
                    ].BeamLimitingDevicePositionSequence.append(
                        pydicom.dataset.Dataset()
                    )  # This will be the x jaws
                    ds.BeamSequence[beam_count - 1].ControlPointSequence[
                        j
                    ].BeamLimitingDevicePositionSequence.append(
                        pydicom.dataset.Dataset()
                    )  # this will be the y jaws
                    ds.BeamSequence[beam_count - 1].ControlPointSequence[
                        j
                    ].BeamLimitingDevicePositionSequence[
                        0
                    ].RTBeamLimitingDeviceType = "ASYMX"
                    ds.BeamSequence[beam_count - 1].ControlPointSequence[
                        j
                    ].BeamLimitingDevicePositionSequence[0].LeafJawPositions = [x1, x2]
                    ds.BeamSequence[beam_count - 1].ControlPointSequence[
                        j
                    ].BeamLimitingDevicePositionSequence[
                        1
                    ].RTBeamLimitingDeviceType = "ASYMY"
                    ds.BeamSequence[beam_count - 1].ControlPointSequence[
                        j
                    ].BeamLimitingDevicePositionSequence[1].LeafJawPositions = [y1, y2]

                    ds.BeamSequence[beam_count - 1].ControlPointSequence[
                        j
                    ].BeamLimitingDevicePositionSequence.append(
                        pydicom.dataset.Dataset()
                    )  # this will be the MLC
                    ds.BeamSequence[beam_count - 1].ControlPointSequence[
                        j
                    ].BeamLimitingDevicePositionSequence[
                        2
                    ].RTBeamLimitingDeviceType = "MLCX"
                    ds.BeamSequence[beam_count - 1].ControlPointSequence[
                        j
                    ].BeamLimitingDevicePositionSequence[
                        2
                    ].LeafJawPositions = leafpositions
                    ds.BeamSequence[beam_count - 1].ControlPointSequence[
                        j
                    ].SourceToSurfaceDistance = beam["SSD"] * 10
                    ds.BeamSequence[beam_count - 1].ControlPointSequence[
                        j
                    ].BeamLimitingDeviceRotationDirection = "NONE"
                    ds.BeamSequence[beam_count - 1].ControlPointSequence[
                        j
                    ].PatientSupportAngle = psupportangle
                    ds.BeamSequence[beam_count - 1].ControlPointSequence[
                        j
                    ].PatientSupportRotationDirection = "NONE"
                    ds.BeamSequence[beam_count - 1].ControlPointSequence[
                        j
                    ].IsocenterPosition = isocenter
                    ds.BeamSequence[beam_count - 1].ControlPointSequence[
                        j
                    ].GantryRotationDirection = gantryrotdir
                else:
                    # Segment i opens at control point 2i and closes at 2i + 1
                    _add_control_point_values(
                        ds.BeamSequence[beam_count - 1].ControlPointSequence[j],
                        cp_values,
                        j // 2,
                        gantry_directions[j],
                    )
                ds.BeamSequence[
                    beam_count - 1
                ].NumberOfWedges = (
                    numwedges  # this is temporary value, will read in from file later
                )
                ds.BeamSequence[
                    beam_count - 1
                ].NumberOfCompensators = "0"  # Also temporary
                ds.BeamSequence[beam_count - 1].NumberOfBoli = "0"
                ds.BeamSequence[beam_count - 1].NumberOfBlocks = "0"  # Temp
                ds.BeamSequence[
                    beam_count - 1
                ].BeamLimitingDeviceSequence = pydicom.sequence.Sequence()
                ds.BeamSequence[beam_count - 1].BeamLimitingDeviceSequence.append(
                    pydicom.dataset.Dataset()
                )
                ds.BeamSequence[beam_count - 1].BeamLimitingDeviceSequence.append(
                    pydicom.dataset.Dataset()
                )
                ds.BeamSequence[beam_count - 1].BeamLimitingDeviceSequence.append(
                    pydicom.dataset.Dataset()
                )
                ds.BeamSequence[beam_count - 1].BeamLimitingDeviceSequence[
                    0
                ].RTBeamLimitingDeviceType = "ASYMX"
                ds.BeamSequence[beam_count - 1].BeamLimitingDeviceSequence[
                    1
                ].RTBeamLimitingDeviceType = "ASYMY"
                ds.BeamSequence[beam_count - 1].BeamLimitingDeviceSequence[
                    2
                ].RTBeamLimitingDeviceType = "MLCX"
                ds.BeamSequence[beam_count - 1].BeamLimitingDeviceSequence[
                    0
                ].NumberOfLeafJawPairs = "1"
                ds.BeamSequence[beam_count - 1].BeamLimitingDeviceSequence[
                    1
                ].NumberOfLeafJawPairs = "1"
                ds.BeamSequence[beam_count - 1].BeamLimitingDeviceSequence[
                    2
                ].NumberOfLeafJawPairs = leaf_pair_count
                ds.BeamSequence[beam_count - 1].BeamLimitingDeviceSequence[
                    2
                ].LeafPositionBoundaries = bounds
        else:
            plan.logger.debug("Not using Step & Shoot")
            # A static beam's only control point opens and closes its field.
            # Each control point of a dynamic beam, such as an arc, is one
            # DICOM control point, and its Pinnacle weight is the fraction of
            # the beam's MU delivered from it to the next.
            numdicomctrlpts = 2 if numctrlpts == 1 else numctrlpts
            ds.BeamSequence[beam_count - 1].NumberOfControlPoints = numdicomctrlpts
            ds.BeamSequence[beam_count - 1].SourceToSurfaceDistance = beam["SSD"] * 10
            if numwedges > 0:
                ds.BeamSequence[
                    beam_count - 1
                ].WedgeSequence = pydicom.sequence.Sequence()
                ds.BeamSequence[beam_count - 1].WedgeSequence.append(
                    pydicom.dataset.Dataset()
                )
                # I am assuming only one wedge per beam (which makes sense
                # because you can't change it during beam)
                ds.BeamSequence[beam_count - 1].WedgeSequence[0].WedgeNumber = 1
                # might need to change this
                ds.BeamSequence[beam_count - 1].WedgeSequence[0].WedgeType = wedgetype
                ds.BeamSequence[beam_count - 1].WedgeSequence[0].WedgeAngle = wedgeangle
                ds.BeamSequence[beam_count - 1].WedgeSequence[0].WedgeID = wedgename
                ds.BeamSequence[beam_count - 1].WedgeSequence[
                    0
                ].WedgeOrientation = wedgeorientation
                ds.BeamSequence[beam_count - 1].WedgeSequence[0].WedgeFactor = ""
            for j in range(0, numdicomctrlpts):
                ds.BeamSequence[beam_count - 1].ControlPointSequence.append(
                    pydicom.dataset.Dataset()
                )
                ds.BeamSequence[beam_count - 1].ControlPointSequence[
                    j
                ].ControlPointIndex = j
                ds.BeamSequence[beam_count - 1].ControlPointSequence[
                    j
                ].BeamLimitingDevicePositionSequence = pydicom.sequence.Sequence()
                ds.BeamSequence[beam_count - 1].ControlPointSequence[
                    j
                ].ReferencedDoseReferenceSequence = pydicom.sequence.Sequence()
                ds.BeamSequence[beam_count - 1].ControlPointSequence[
                    j
                ].ReferencedDoseReferenceSequence.append(pydicom.dataset.Dataset())
                ds.BeamSequence[beam_count - 1].ControlPointSequence[
                    j
                ].CumulativeMetersetWeight = (
                    metersetweight[j] if arc_weights is None else arc_weights[j]
                )
                if j == 0:  # first control point beam meterset always zero
                    ds.BeamSequence[beam_count - 1].ControlPointSequence[
                        j
                    ].NominalBeamEnergy = beam_energy
                    ds.BeamSequence[beam_count - 1].ControlPointSequence[
                        j
                    ].DoseRateSet = doserate

                    ds.BeamSequence[beam_count - 1].ControlPointSequence[
                        j
                    ].GantryRotationDirection = "NONE"
                    ds.BeamSequence[beam_count - 1].ControlPointSequence[
                        j
                    ].GantryAngle = gantryangle
                    ds.BeamSequence[beam_count - 1].ControlPointSequence[
                        j
                    ].BeamLimitingDeviceAngle = colangle
                    ds.BeamSequence[beam_count - 1].ControlPointSequence[
                        j
                    ].SourceToSurfaceDistance = beam["SSD"] * 10
                    ds.BeamSequence[beam_count - 1].ControlPointSequence[
                        j
                    ].ReferencedDoseReferenceSequence[
                        0
                    ].CumulativeDoseReferenceCoefficient = "0"
                    ds.BeamSequence[beam_count - 1].ControlPointSequence[
                        j
                    ].ReferencedDoseReferenceSequence[
                        0
                    ].ReferencedDoseReferenceNumber = "1"
                    if numwedges > 0:
                        WedgePosition1 = pydicom.dataset.Dataset()
                        ds.BeamSequence[beam_count - 1].ControlPointSequence[
                            j
                        ].WedgePositionSequence = pydicom.sequence.Sequence()
                        ds.BeamSequence[beam_count - 1].ControlPointSequence[
                            j
                        ].WedgePositionSequence.append(WedgePosition1)
                        ds.BeamSequence[beam_count - 1].ControlPointSequence[
                            j
                        ].WedgePositionSequence[0].WedgePosition = "IN"
                        ds.BeamSequence[beam_count - 1].ControlPointSequence[
                            j
                        ].WedgePositionSequence[0].ReferencedWedgeNumber = "1"
                    ds.BeamSequence[beam_count - 1].ControlPointSequence[
                        j
                    ].BeamLimitingDevicePositionSequence.append(
                        pydicom.dataset.Dataset()
                    )  # This will be the x jaws
                    ds.BeamSequence[beam_count - 1].ControlPointSequence[
                        j
                    ].BeamLimitingDevicePositionSequence.append(
                        pydicom.dataset.Dataset()
                    )  # this will be the y jaws
                    ds.BeamSequence[beam_count - 1].ControlPointSequence[
                        j
                    ].BeamLimitingDevicePositionSequence[
                        0
                    ].RTBeamLimitingDeviceType = "ASYMX"
                    ds.BeamSequence[beam_count - 1].ControlPointSequence[
                        j
                    ].BeamLimitingDevicePositionSequence[0].LeafJawPositions = [x1, x2]
                    ds.BeamSequence[beam_count - 1].ControlPointSequence[
                        j
                    ].BeamLimitingDevicePositionSequence[
                        1
                    ].RTBeamLimitingDeviceType = "ASYMY"
                    ds.BeamSequence[beam_count - 1].ControlPointSequence[
                        j
                    ].BeamLimitingDevicePositionSequence[1].LeafJawPositions = [y1, y2]
                    ds.BeamSequence[beam_count - 1].ControlPointSequence[
                        j
                    ].BeamLimitingDevicePositionSequence.append(
                        pydicom.dataset.Dataset()
                    )  # this will be the MLC
                    ds.BeamSequence[beam_count - 1].ControlPointSequence[
                        j
                    ].BeamLimitingDevicePositionSequence[
                        2
                    ].RTBeamLimitingDeviceType = "MLCX"
                    ds.BeamSequence[beam_count - 1].ControlPointSequence[
                        j
                    ].BeamLimitingDevicePositionSequence[
                        2
                    ].LeafJawPositions = leafpositions
                    ds.BeamSequence[beam_count - 1].ControlPointSequence[
                        j
                    ].SourceToSurfaceDistance = beam["SSD"] * 10
                    ds.BeamSequence[beam_count - 1].ControlPointSequence[
                        j
                    ].BeamLimitingDeviceRotationDirection = "NONE"
                    ds.BeamSequence[beam_count - 1].ControlPointSequence[
                        j
                    ].PatientSupportAngle = psupportangle
                    ds.BeamSequence[beam_count - 1].ControlPointSequence[
                        j
                    ].PatientSupportRotationDirection = "NONE"
                    ds.BeamSequence[beam_count - 1].ControlPointSequence[
                        j
                    ].IsocenterPosition = isocenter
                    ds.BeamSequence[beam_count - 1].ControlPointSequence[
                        j
                    ].GantryRotationDirection = gantryrotdir
                    ds.BeamSequence[beam_count - 1].NumberOfWedges = numwedges

                    ds.BeamSequence[
                        beam_count - 1
                    ].NumberOfCompensators = (
                        "0"  # this is temporary value, will read in from file later
                    )
                    ds.BeamSequence[beam_count - 1].NumberOfBoli = "0"  # Also temporary
                    ds.BeamSequence[beam_count - 1].NumberOfBlocks = "0"  # Temp
                else:
                    _add_control_point_values(
                        ds.BeamSequence[beam_count - 1].ControlPointSequence[j],
                        cp_values,
                        min(j, numctrlpts - 1),
                        gantry_directions[j],
                    )
                    ds.BeamSequence[beam_count - 1].ControlPointSequence[
                        j
                    ].ReferencedDoseReferenceSequence[
                        0
                    ].CumulativeDoseReferenceCoefficient = "1"
                    ds.BeamSequence[beam_count - 1].ControlPointSequence[
                        j
                    ].ReferencedDoseReferenceSequence[
                        0
                    ].ReferencedDoseReferenceNumber = "1"

                ds.BeamSequence[
                    beam_count - 1
                ].BeamLimitingDeviceSequence = pydicom.sequence.Sequence()
                ds.BeamSequence[beam_count - 1].BeamLimitingDeviceSequence.append(
                    pydicom.dataset.Dataset()
                )
                ds.BeamSequence[beam_count - 1].BeamLimitingDeviceSequence.append(
                    pydicom.dataset.Dataset()
                )
                ds.BeamSequence[beam_count - 1].BeamLimitingDeviceSequence.append(
                    pydicom.dataset.Dataset()
                )
                ds.BeamSequence[beam_count - 1].BeamLimitingDeviceSequence[
                    0
                ].RTBeamLimitingDeviceType = "ASYMX"
                ds.BeamSequence[beam_count - 1].BeamLimitingDeviceSequence[
                    1
                ].RTBeamLimitingDeviceType = "ASYMY"
                ds.BeamSequence[beam_count - 1].BeamLimitingDeviceSequence[
                    2
                ].RTBeamLimitingDeviceType = "MLCX"
                ds.BeamSequence[beam_count - 1].BeamLimitingDeviceSequence[
                    0
                ].NumberOfLeafJawPairs = "1"
                ds.BeamSequence[beam_count - 1].BeamLimitingDeviceSequence[
                    1
                ].NumberOfLeafJawPairs = "1"
                ds.BeamSequence[beam_count - 1].BeamLimitingDeviceSequence[
                    2
                ].NumberOfLeafJawPairs = leaf_pair_count
                ds.BeamSequence[beam_count - 1].BeamLimitingDeviceSequence[
                    2
                ].LeafPositionBoundaries = bounds
            numwedges = 0

        # Get the prescription for this beam
        prescription = [
            p
            for p in trial_info["PrescriptionList"]
            if p["Name"] == beam["PrescriptionName"]
        ][0]
        num_fractions = prescription["NumberOfFractions"]

    ds.FractionGroupSequence[0].FractionGroupNumber = 1
    ds.FractionGroupSequence[0].NumberOfFractionsPlanned = num_fractions
    ds.FractionGroupSequence[0].NumberOfBeams = beam_count
    ds.FractionGroupSequence[0].NumberOfBrachyApplicationSetups = "0"

    # Save the RTPlan Dicom File
    output_file = os.path.join(export_path, RPfilename)
    plan.logger.info("Creating Plan file: %s", output_file)
    ds.save_as(output_file, enforce_file_format=True)
