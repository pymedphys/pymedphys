# Copyright (C) 2026 Marchant Van der Walt
# Copyright (C) 2026 Matthew Jennings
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
from decimal import ROUND_HALF_EVEN, Decimal, InvalidOperation

from pymedphys._imports import pydicom
from pymedphys._pinnacle.pinnacle_exceptions import (
    MissingCTImageError,
    MissingTrialBeamsError,
)

from pymedphys._dicom.compat import format_decimal_string

from ._geometry import _patient_position
from ._metadata import _check_image_uids, _set_study_attributes, _series_uid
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


def _check_monitor_units(beam: dict) -> None:
    if (
        beam["MonitorUnitsValid"] != 1
        or beam["MonitorUnitsApproximate"] != 0
        or beam["UsePoiForPrescriptionPoint"] != 1
        or beam["SpecifyDosePerMuAtPrescriptionPoint"] != 0
    ):
        raise ValueError("Missing or unsupported Pinnacle monitor unit information.")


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
            "native control point, and the verified Dynamic Arc. Omit RTPLAN "
            "to export other objects."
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
    _check_monitor_units(beam)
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


def _mlc_geometry(machine: dict) -> list:
    """Require the 80-pair, 5 mm MLC verified against native DICOM.

    Returns the Leaf Position Boundaries in mm, derived from the machine's
    leaf pairs: each pair is centred on its YCenterPosition and is Width
    wide, and each begins where the previous one ends.
    """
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
    # Pairs are adjacent (the check above), so the edges of pair i are its
    # centre minus and plus half its width. Millimetres are whole numbers
    # here, so they are exact in binary.
    edges = [round(10 * (p["YCenterPosition"] - p["Width"] / 2)) for p in pairs]
    edges.append(round(10 * (pairs[-1]["YCenterPosition"] + pairs[-1]["Width"] / 2)))
    return edges


def _mlc(machine: dict, cp: dict):
    boundaries = _mlc_geometry(machine)
    pairs = machine["MultiLeaf"]["LeafPairList"]
    text = cp["MLCLeafPositions"]["RawData"]["Points[]"]
    values = [float(v) * 10 for v in text.split(",")]
    if len(values) != 2 * len(pairs):
        raise ValueError("Inconsistent MLC leaf position count.")
    negative = [-v for v in values[1::2]]
    positive = values[::2]
    if any(x > y for x, y in zip(negative, positive, strict=True)):
        raise ValueError("Crossed MLC leaf positions.")
    return _device("MLCX", negative + positive, boundaries)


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


def _add_patient_setup(plan, ds, number: int) -> None:
    setup = pydicom.dataset.Dataset()
    setup.PatientPosition = plan.patient_position
    setup.PatientSetupNumber = number
    ds.PatientSetupSequence.append(setup)


def _add_referenced_beam(ds, beam: dict, number: int, meterset: float) -> None:
    ref = pydicom.dataset.Dataset()
    ref.ReferencedBeamNumber = number
    # PS3.3 C.8.8.13 retired Beam Dose Specification Point. A Pinnacle
    # prescription marker determines the MU but does not establish a
    # clinical TARGET. Its coordinates are preserved in the RTSTRUCT.
    # No Dose Reference Sequence is written either, so neither the beams
    # nor their control points reference one.
    ref.BeamDose = format_decimal_string(
        beam["MonitorUnitInfo"]["PrescriptionDose"] / 100
    )
    ref.BeamMeterset = format_decimal_string(meterset)
    ds.FractionGroupSequence[0].ReferencedBeamSequence.append(ref)


def _add_static_beam(plan, ds, beam, machine, number: int) -> int:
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

    _add_patient_setup(plan, ds, number)
    _add_referenced_beam(ds, beam, number, meterset)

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


# Dynamic Arc export. Only the beam of the public Pinnacle 16.0 test data
# (Zenodo 3940117, Pt1) was compared with a native DICOM RT Plan, so only
# that machine, energy, orientation and rotation direction are accepted.
# Anything else raises a ValueError rather than being exported unverified.
_ARC_BEAM_TYPE = "Dynamic Arc"
_ARC_MACHINE = ("Acc9_1", "2014-01-27 07:40:24")
_ARC_ENERGY = "X-6 MV"
_ARC_PATIENT_POSITION = "HFS"
# The machine's jaw names, which fix the sign convention of the jaw values
# written below: X1 is the Right jaw and Y1 is the Top jaw.
_ARC_JAW_NAMES = {
    "RightJawName": "X1",
    "LeftJawName": "X2",
    "TopJawName": "Y1",
    "BottomJawName": "Y2",
}
# Pinnacle stores each control point weight to six significant digits, so
# the weights of a complete arc sum to 1 within 5e-6 per rounding. The
# tolerance allows for the rounding of every weight of a long arc.
_ARC_WEIGHT_SUM_TOLERANCE = 1e-5
_CUMULATIVE_WEIGHT_DIGITS = 6


def _arc_unsupported(reason: str) -> ValueError:
    return ValueError(
        f"Unsupported Pinnacle Dynamic Arc: {reason} RT Plan export supports "
        "only the counterclockwise 6 MV arc of the machine verified against "
        "native DICOM. Omit RTPLAN to export other objects."
    )


def _jaw_mm(position_cm: float) -> int:
    """Convert a Pinnacle jaw position in cm to whole mm.

    Rounds to the nearest millimetre, with exact ties to the even value.
    The 720 jaw values of the verified arc (38 of them exact ties, such as
    5.55 cm) match the native DICOM only with this rule: rounding ties away
    from zero disagrees on 18 of them. The rule has been demonstrated for
    this machine only, which the machine check of ``_check_arc`` enforces.
    The decimal text of the value is used, so 5.55 cm is the tie 55.5 mm
    and not the nearest float.
    """
    try:
        millimetres = Decimal(repr(float(position_cm))) * 10
        return int(millimetres.quantize(Decimal(1), rounding=ROUND_HALF_EVEN))
    except (InvalidOperation, ValueError, OverflowError):
        raise _arc_unsupported("a jaw position is not a finite number.") from None


def _round_significant(value: float, digits: int = _CUMULATIVE_WEIGHT_DIGITS) -> float:
    """Round to ``digits`` significant digits, as the native DICOM weights are."""
    return float(f"{value:.{digits - 1}e}")


def _cumulative_meterset_weights(weights: list) -> list:
    """Return the Cumulative Meterset Weight of each arc control point.

    Pinnacle gives each control point the fraction of the beam's MU that
    is delivered from it to the next, so the last weight is 0 and the
    cumulative weight at point ``i`` is the sum of the weights before it.
    That raw prefix sum is rounded to six significant digits, which
    reproduces the native DICOM at point 80 of the verified arc, whose
    prefix 0.46534949 lies close to a rounding boundary (0.465349, not
    0.46535 that dividing by the weights' sum of 0.999999177 would give).
    The native values come from unrounded weights, so other points can
    differ in the last digit, by at most 1e-6.

    The first value is exactly 0 and the last exactly 1, the Final
    Cumulative Meterset Weight. The values never decrease and never exceed 1.
    """
    values = [float(w) for w in weights]
    if (
        len(values) < 2
        or not all(math.isfinite(w) and w >= 0 for w in values)
        or values[-1] != 0
        or abs(math.fsum(values) - 1) > _ARC_WEIGHT_SUM_TOLERANCE
    ):
        raise _arc_unsupported(
            "the control point weights are not fractions of the beam's MU "
            "that end at 0 and sum to 1."
        )
    cumulative = [0.0]
    for i in range(1, len(values) - 1):
        # A total slightly above 1 (within the tolerance) can push a prefix
        # past 1, so clamp to [previous value, 1] to keep the sequence
        # non-decreasing and never above the final weight.
        prefix = _round_significant(math.fsum(values[:i]))
        cumulative.append(min(1.0, max(cumulative[-1], prefix)))
    cumulative.append(1.0)
    return cumulative


def _arc_angles(gantry: list) -> list:
    """Return the gantry angles in [0, 360), refusing anything but a CCW arc.

    DICOM defines clockwise as increasing angle. The verified arc turns
    counterclockwise through 0 degrees in steps of 2 degrees. A clockwise
    arc has no native DICOM to compare with, so it is refused.
    """
    angles = [float(g) % 360 for g in gantry]
    for start, end in zip(angles, angles[1:]):
        step = (start - end) % 360
        if not 0 < step < 180:
            raise _arc_unsupported(
                "the gantry does not turn counterclockwise by less than 180 "
                "degrees between every pair of control points."
            )
    return angles


def _arc_leaf_values(cp: dict, leaf_pairs: int) -> list:
    """MLC positions in mm, as DICOM orders them: the negative X bank first."""
    values = []
    for text in cp["MLCLeafPositions"]["RawData"]["Points[]"].split(","):
        try:
            value = Decimal(text.strip()) * 10
        except InvalidOperation:
            value = None
        if value is None or not value.is_finite():
            raise _arc_unsupported("a leaf position is not a finite number.")
        values.append(float(value))
    if len(values) != 2 * leaf_pairs:
        raise _arc_unsupported("an MLC leaf position count is inconsistent.")
    negative = [-v for v in values[1::2]]
    positive = values[::2]
    if any(x > y for x, y in zip(negative, positive, strict=True)):
        raise _arc_unsupported("an MLC leaf pair is crossed.")
    return negative + positive


def _arc_points(plan, machine: dict, beam: dict):
    """Gate one Dynamic Arc and return its control points and trajectory."""
    observed = (
        beam["Modality"],
        beam["SetBeamType"],
        beam["UseMLC"],
        beam["MachineEnergyName"],
        (machine["Name"], machine["VersionTimestamp"]),
        plan.patient_position,
    )
    expected = (
        "Photons",
        _ARC_BEAM_TYPE,
        1,
        _ARC_ENERGY,
        _ARC_MACHINE,
        _ARC_PATIENT_POSITION,
    )
    if observed != expected:
        raise _arc_unsupported(
            "the beam, machine, energy, MLC use or patient position differs "
            "from the verified arc."
        )
    for key, name in _ARC_JAW_NAMES.items():
        if machine[key] != name:
            raise _arc_unsupported(f"the machine's {key} is not {name!r}.")
    manager = beam["CPManager"]
    manager = manager.get("CPManagerObject", manager)
    points = manager["ControlPointList"]
    if (
        manager["GantryIsCCW"] != 1
        or manager["NumberOfControlPoints"] != len(points)
        or len(points) < 2
    ):
        raise _arc_unsupported(
            "it is not a counterclockwise arc with a complete control point list."
        )
    if (
        beam["DynamicBlocks"]
        or beam["Compensator"]["IsValid"]
        or beam["RelyOnBolusNames"] not in ("", "&")
        or any(cp["WedgeContext"]["WedgeName"] not in ("", "No Wedge") for cp in points)
    ):
        raise _arc_unsupported("beam modifiers are present.")
    _check_monitor_units(beam)
    if any(
        cp["Collimator"] != points[0]["Collimator"] or cp["Couch"] != points[0]["Couch"]
        for cp in points
    ):
        raise _arc_unsupported("the collimator or couch angle changes.")
    return points, _arc_angles([cp["Gantry"] for cp in points])


def _add_arc_beam(plan, ds, beam, machine, number: int) -> int:
    energy = _calibrated_energy(machine, beam)
    points, angles = _arc_points(plan, machine, beam)
    boundaries = _mlc_geometry(machine)
    meterset, fractions = _beam_meterset(plan, beam, machine)
    centres = [p for p in plan.points if p["Name"] == beam["IsocenterName"]]
    if len(centres) != 1:
        raise ValueError("Expected a unique Pinnacle isocentre.")
    if not all(_positive(value) for value in (machine["SAD"], beam["DoseRate"])):
        raise ValueError("Invalid source distance or dose rate.")
    weights = _cumulative_meterset_weights([cp["Weight"] for cp in points])
    isocentre = [format_decimal_string(v) for v in plan.convert_point(centres[0])]

    # Pinnacle's X1 and Y1 jaws are its Right and Top jaws, and DICOM gives
    # the negative side first.
    controls = []
    for index, (cp, angle, weight) in enumerate(zip(points, angles, weights)):
        x_jaws = [-_jaw_mm(cp["RightJawPosition"]), _jaw_mm(cp["LeftJawPosition"])]
        y_jaws = [-_jaw_mm(cp["TopJawPosition"]), _jaw_mm(cp["BottomJawPosition"])]
        # Check after rounding to the millimetre: DICOM stores the rounded
        # values, so X1 < X2 and Y1 < Y2 must hold for those.
        if not (x_jaws[0] < x_jaws[1] and y_jaws[0] < y_jaws[1]):
            raise _arc_unsupported("the jaws are closed or crossed.")
        leaves = _arc_leaf_values(cp, len(boundaries) - 1)
        devices = [
            _device("ASYMX", x_jaws)[1],
            _device("ASYMY", y_jaws)[1],
            _device("MLCX", leaves)[1],
        ]
        control = pydicom.dataset.Dataset()
        control.ControlPointIndex = index
        control.CumulativeMetersetWeight = format_decimal_string(weight)
        control.GantryAngle = format_decimal_string(angle)
        control.GantryRotationDirection = "CC" if index < len(points) - 1 else "NONE"
        control.BeamLimitingDevicePositionSequence = devices
        controls.append(control)
    first = controls[0]
    first.NominalBeamEnergy = format_decimal_string(energy)
    first.DoseRateSet = format_decimal_string(beam["DoseRate"])
    first.BeamLimitingDeviceAngle = format_decimal_string(points[0]["Collimator"])
    first.BeamLimitingDeviceRotationDirection = "NONE"
    first.PatientSupportAngle = format_decimal_string(points[0]["Couch"])
    first.PatientSupportRotationDirection = "NONE"
    first.IsocenterPosition = isocentre
    # Pinnacle gives no source to surface distance for each control point,
    # and a single value would be wrong for most of the arc. The attribute
    # is optional (Type 3), so it is omitted. No Dose Reference Sequence is
    # written, so no control point references one, as in the static beams.

    _add_patient_setup(plan, ds, number)
    _add_referenced_beam(ds, beam, number, meterset)
    item = pydicom.dataset.Dataset()
    item.BeamNumber = number
    item.BeamName = beam["FieldID"]
    item.BeamDescription = beam["Name"]
    item.BeamType = "DYNAMIC"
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
    item.BeamLimitingDeviceSequence = [
        _device("ASYMX", [0, 0])[0],
        _device("ASYMY", [0, 0])[0],
        _device("MLCX", [0] * (2 * (len(boundaries) - 1)), boundaries)[0],
    ]
    item.NumberOfControlPoints = len(controls)
    item.FinalCumulativeMetersetWeight = "1"
    item.ControlPointSequence = controls
    ds.BeamSequence.append(item)
    return fractions


def _add_beam(plan, ds, beam, machine, number: int) -> int:
    """Export a static beam, or the verified Dynamic Arc, and refuse the rest."""
    if beam["SetBeamType"] == _ARC_BEAM_TYPE:
        try:
            return _add_arc_beam(plan, ds, beam, machine, number)
        except (KeyError, TypeError, AttributeError, IndexError) as exc:
            # An incomplete record is refused before anything is written
            raise _arc_unsupported("the beam or machine record is incomplete.") from exc
    return _add_static_beam(plan, ds, beam, machine, number)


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

    ds.RTPlanLabel = f"{plan.plan_info['PlanName']}.0"
    ds.RTPlanName = plan.plan_info["PlanName"]
    ds.RTPlanDescription = plan.pinnacle.patient_info["Comment"]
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
            _add_beam(plan, ds, beam, machine_info, number)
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
    ds.save_as(os.path.join(export_path, RPfilename), enforce_file_format=True)
