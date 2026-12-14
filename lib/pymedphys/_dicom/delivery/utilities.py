# Copyright (C) 2026 Matthew Jennings
# Copyright (C) 2026 Marchant Van der Walt
# Copyright (C) 2019 Cancer Care Associates

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.


import math
from decimal import Decimal

from pymedphys._imports import numpy as np
from pymedphys._imports import pydicom
from pymedphys._dicom.utilities.derived import identify_derived_instance

from pymedphys._dicom.compat import format_decimal_string

from pymedphys._base.delivery import GANTRY_ANGLE_ROUND_OFF, gantry_separation

MAX_GANTRY_TOLERANCE = 3


def decimal_string(value):
    """Encode a finite value in the 16 bytes allowed by PS3.5 Table 6.2-1."""
    if not math.isfinite(value):
        raise ValueError("DICOM delivery values must be finite.")
    text = str(value)
    if len(text) > 16:
        return format_decimal_string(value)
    return text


def _device_positions(values):
    # Preserve the shortest round-trip spelling of float32. Promote integers
    # before negation so that unsigned and minimum signed positions cannot wrap.
    values = np.asarray(values)
    if values.dtype.kind != "f":
        values = np.asarray(values, dtype=float)
    return values


def jaw_dd2dcm(jaw):
    return [
        [decimal_string(-second), decimal_string(first)]
        for first, second in _device_positions(jaw)
    ]


def mlc_dd2dcm(mlc):
    dicom_mlc_format = []
    for control_point in _device_positions(mlc):
        banks = np.hstack([-control_point[::-1, 1], control_point[::-1, 0]])
        dicom_mlc_format.append([decimal_string(value) for value in banks])

    return dicom_mlc_format


def equivalent_orientations(start, end):
    """Compare orientations with allowance for floating-point round-off."""
    start = np.asarray(start, dtype=float)
    end = np.asarray(end, dtype=float)
    distance = np.abs(end - start)
    remainder = np.remainder(distance, 360)
    distance_to_turn = np.minimum(remainder, 360 - remainder)
    roundoff = (
        np.spacing(np.abs(start)) + np.spacing(np.abs(end)) + np.spacing(distance)
    )
    # Apply the round-off allowance around full turns, so a small movement
    # between distinct nearby angles stays a movement.
    return (distance == 0) | ((distance >= 180) & (distance_to_turn <= roundoff))


# The direction written for an increasing angle. The gantry angle increases
# clockwise viewed from the isocentre towards the gantry, which is how DICOM
# views the gantry (PS3.3 C.8.8.14). The collimator angle increases clockwise
# viewed from the isocentre towards the radiation source (IEC 61217), and
# DICOM views the collimator from the radiation source, so it increases
# counter-clockwise there.
_INCREASING = {"gantry": ("CW", "CC"), "collimator": ("CC", "CW")}


def angle_dd2dcm(angle, device="gantry"):
    if device not in _INCREASING:
        raise ValueError(f"The device must be 'gantry' or 'collimator', not {device}.")
    increasing, decreasing = _INCREASING[device]

    angle = np.asarray(angle)
    # Differences are taken in floating point, because those of integer
    # angles can overflow.
    values = angle.astype(float)
    if not np.all(np.isfinite(values)):
        raise ValueError(f"The {device} angles must be finite.")
    diff = np.diff(values)
    # Copy, so that adding 360 to negative angles leaves the caller's array
    # unchanged.
    if angle.dtype.kind in "iu":
        # Preserve integer spelling for exact angles. A larger value can
        # round to a different orientation before we determine its direction.
        if np.any(angle > 2**53) or np.any(angle < -(2**53)):
            raise ValueError("Integer rotation angles must be exactly representable.")
        converted_angle = angle.astype(np.int64)
    else:
        converted_angle = values.copy()
    converted_angle[converted_angle < 0] = converted_angle[converted_angle < 0] + 360

    encoded_angles = [decimal_string(value) for value in converted_angle]

    wrapped = (values >= -180) & (values <= 360)
    equivalent = equivalent_orientations(encoded_angles[:-1], encoded_angles[1:])
    # Signed, unsigned, and mixed endpoints can wrap at 180 or zero.
    # Beyond these ranges the source supplies a continuous trajectory.
    # PS3.3 C.8.8.14.8 allows at most one revolution per segment.
    ambiguous = wrapped[:-1] & wrapped[1:] & (np.abs(diff) > 180)
    if np.any((ambiguous | (np.abs(diff) > 360)) & ~equivalent):
        raise ValueError(
            f"Cannot determine the {device} rotation direction for a step of "
            "more than 180 degrees. Use a continuous "
            "angle trajectory from a source that establishes the direction."
        )

    movement = np.full(angle.shape, "NONE", dtype="<U4")
    movement[:-1] = np.select(
        [(diff > 0) & ~equivalent, (diff < 0) & ~equivalent],
        [increasing, decreasing],
        default="NONE",
    )

    return encoded_angles, movement.tolist()


def gantry_tol_from_gantry_angles(gantry_angles):
    # The tolerance stays below half the spacing of neighbouring beams, so
    # that each control point matches only one beam. A single beam has no
    # neighbour, so it gets the 3 degree maximum.
    angles = np.asarray(gantry_angles, dtype=float)
    if not np.all(np.isfinite(angles)):
        raise ValueError("Template beam gantry angles must be finite.")
    first, second = np.triu_indices(len(angles), k=1)
    min_diff = np.min(gantry_separation(angles[first], angles[second]), initial=np.inf)
    if min_diff <= GANTRY_ANGLE_ROUND_OFF:
        raise ValueError(
            "Delivery.to_dicom found more than one template beam at "
            "the same gantry orientation."
        )
    # Subtracting decimal angles can leave their spacing slightly below
    # the inclusive 0.2 degree boundary. Allow only numerical round-off.
    if math.isclose(min_diff, 0.2, rel_tol=0, abs_tol=GANTRY_ANGLE_ROUND_OFF):
        return 0.0
    if min_diff < 0.2:
        raise ValueError(
            "Template beam gantry angles must be at least 0.2 degrees apart."
        )

    return min(min_diff / 2 - 0.1, MAX_GANTRY_TOLERANCE)


def validated_control_points(beam):
    """Check structure before inferring motion or inheriting positions."""
    points = beam.get("ControlPointSequence")
    # PS3.3 Table C.8-50 requires the count, at least two items, and
    # indices starting at zero. Also reject gaps, repeats and reordering
    # so two endpoints cannot silently replace a missing trajectory.
    if (
        not points
        or len(points) < 2
        or beam.get("NumberOfControlPoints") != len(points)
    ):
        raise ValueError(
            "Incomplete control point sequence. Check NumberOfControlPoints."
        )
    if any(point.get("ControlPointIndex") != i for i, point in enumerate(points)):
        raise ValueError("Expected consecutive control point indices starting at zero.")
    return points


def meterset_from_weights(beam, meterset):
    """Validate and scale one irradiating beam per DICOM PS3.3 C.8.8.14.1."""
    raw_weights = [
        point.get("CumulativeMetersetWeight") for point in beam.ControlPointSequence
    ]
    if any(weight in (None, "") for weight in raw_weights):
        raise ValueError(
            "Cumulative Meterset weight not set within DICOM RT plan file. "
            "Check that the planning system calculated the dose before export."
        )

    final = beam.get("FinalCumulativeMetersetWeight")
    if final in (None, "") or float(final) == 0:
        raise ValueError(
            "A beam with a non-zero Beam Meterset (300A,0086) requires a "
            "positive Final Cumulative Meterset Weight (300A,010E)."
        )
    declared_final = Decimal(str(final))
    final = float(final)
    weights = np.asarray(raw_weights, dtype=float)
    valid_scale = math.isfinite(final) and final > 0
    if (
        not valid_scale
        or not np.all(np.isfinite(weights))
        or weights[0] != 0
        or weights[-1] != final
        or np.any(np.diff(weights) < 0)
    ):
        raise ValueError(
            "Cumulative Meterset Weights must be finite and non-decreasing "
            "from zero to the positive Final Cumulative Meterset Weight."
        )

    # Divide first so the intermediate product cannot overflow.
    mu = weights / final * float(meterset)
    # A DS can retain more digits than a float. Check the encoded endpoints
    # and preserve the distinction between a genuine hold and a small step.
    exact = [Decimal(str(weight)) for weight in raw_weights]
    if (
        exact[0] != 0
        or exact[-1] != declared_final
        or any(
            b < a or (b > a and step == 0)
            for a, b, step in zip(exact[:-1], exact[1:], np.diff(mu), strict=True)
        )
    ):
        raise ValueError(
            "Cumulative Meterset Weights cannot represent these intervals."
        )
    return mu


def check_device_sequences(
    beam_limiting_device_position_sequences, beam_limiting_device_sequence
):
    """Validate the control points that leave out a beam limiting device.

    After the first control point, an RT Plan lists only the devices
    whose positions change during the beam (PS3.3 C.8.8.14), so
    ``pymedphys.Delivery.from_dicom`` gives a device that is left out
    the positions it was last given. That reading holds only for a list
    of devices that the beam defines. An extra device could change the
    aperture even when both supported devices are present.

    Parameters
    ----------
    beam_limiting_device_position_sequences
        The ``BeamLimitingDevicePositionSequence`` that applies at each
        control point of a beam, in control point order.
    beam_limiting_device_sequence
        The ``BeamLimitingDeviceSequence`` of that beam.

    Raises
    ------
    ValueError
        If a control point that leaves out one of the beam's devices
        has an empty ``BeamLimitingDevicePositionSequence``, or lists a
        device that the beam does not define.

    """
    defined_types = {
        item.RTBeamLimitingDeviceType for item in beam_limiting_device_sequence
    }

    for index, sequence in enumerate(beam_limiting_device_position_sequences):
        listed_types = {item.RTBeamLimitingDeviceType for item in sequence}

        if len(listed_types) != len(sequence):
            raise ValueError("Duplicate beam limiting device positions.")
        if defined_types == listed_types:
            continue
        if defined_types < listed_types:
            raise ValueError(
                "An undeclared beam limiting device could change the aperture."
            )

        if not listed_types:
            raise ValueError(
                "The Beam Limiting Device Position Sequence of control point "
                f"{index}, counting from 0, is empty. A control point at "
                "which no beam limiting device moves leaves the sequence out."
            )

        if not listed_types <= defined_types:
            raise ValueError(
                f"Control point {index}, counting from 0, leaves out a beam "
                "limiting device and lists one that the Beam Limiting Device "
                "Sequence of its beam does not define."
            )


def check_device_motion(beam):
    """Validate positions as recorded, before inheritance or jaw clipping.

    PS3.3 C.8.8.14.5 requires every position of a changing device.
    Table C.8-50 permits STATIC repositioning only between exposures.
    """
    points = beam.ControlPointSequence
    previous = {}
    moving = set()
    omitted = set()
    for index, point in enumerate(points):
        items = point.get("BeamLimitingDevicePositionSequence")
        if "BeamLimitingDevicePositionSequence" in point and not items:
            raise ValueError("Beam limiting device position sequence is empty.")
        positions = {
            item.RTBeamLimitingDeviceType: item.LeafJawPositions for item in items or ()
        }
        omitted.update(previous.keys() - positions.keys())
        for device, value in positions.items():
            if device in previous and not np.array_equal(value, previous[device]):
                moving.add(device)
                if (
                    beam.get("BeamType") == "STATIC"
                    and point.CumulativeMetersetWeight
                    != points[index - 1].CumulativeMetersetWeight
                ):
                    raise ValueError("A STATIC beam changes aperture during exposure.")
        previous.update(positions)
    if moving & omitted:
        raise ValueError("A moving device needs positions at every control point.")


def has_motion_during_irradiation(points):
    """PS3.3 C.8.8.14 permits repositioning between static segments."""

    def device_positions(point):
        return {
            item.RTBeamLimitingDeviceType: tuple(item.LeafJawPositions)
            for item in point.BeamLimitingDevicePositionSequence
        }

    return any(
        first.CumulativeMetersetWeight != last.CumulativeMetersetWeight
        and (
            first.GantryRotationDirection != "NONE"
            or first.BeamLimitingDeviceRotationDirection != "NONE"
            or device_positions(first) != device_positions(last)
        )
        for first, last in zip(points[:-1], points[1:], strict=True)
    )


def finalise_control_points(points, template):
    """Apply inheritance after motion has been evaluated on complete points."""
    # A fixed ray cannot have multiple intersections with the same
    # surface. Check even the points that rebuilding would discard.
    intersections = (
        "SurfaceEntryPoint",
        "SourceToSurfaceDistance",
        "ExternalContourEntryPoint",
        "SourceToExternalContourDistance",
    )
    inconsistent = any(
        key in point and not np.array_equal(point.get(key), template[0].get(key))
        for point in template[1:]
        for key in intersections
    )
    if inconsistent or not np.all(
        equivalent_orientations(
            template[0].GantryAngle, [p.GantryAngle for p in points]
        )
    ):
        for point in points:
            for keyword in intersections:
                if keyword in point:
                    delattr(point, keyword)

    # PS3.3 C.8.8.14.5. Movement anywhere in the beam (including a
    # hold) requires a position at every point. Fixed devices inherit.
    initial = {
        item.RTBeamLimitingDeviceType: item.LeafJawPositions
        for item in points[0].BeamLimitingDevicePositionSequence
    }
    moving = {
        item.RTBeamLimitingDeviceType
        for point in points[1:]
        for item in point.BeamLimitingDevicePositionSequence
        if not np.array_equal(
            item.LeafJawPositions, initial[item.RTBeamLimitingDeviceType]
        )
    }
    for point in points[1:]:
        if moving:
            point.BeamLimitingDevicePositionSequence = [
                item
                for item in point.BeamLimitingDevicePositionSequence
                if item.RTBeamLimitingDeviceType in moving
            ]
        else:
            del point.BeamLimitingDevicePositionSequence


def check_beam_instructions(beam, reference):
    """Reject instructions that need reassessment by the planning team."""
    # PS3.3 C.8.8.13, note 7. MU and nominal dose rate alone cannot
    # validate a protective time limit, particularly across holds.
    if "BeamDeliveryDurationLimit" in reference:
        raise ValueError(
            "BeamDeliveryDurationLimit requires independent reassessment "
            "before rebuilding this beam."
        )
    # PS3.3 Table C.8-50. An acquisition may specify an exposure in
    # MU or a window in the template's cumulative meterset weights.
    # Delivery cannot establish a safe replacement for either.
    if beam.get("PlannedVerificationImageSequence"):
        raise ValueError(
            "PlannedVerificationImageSequence requires independent "
            "reassessment before rebuilding this beam."
        )


def require_stationary_template_geometry(points):
    """Refuse motion that copying the initial and final points cannot retain.

    These attributes have no corresponding trajectory in Delivery.
    Omitted attributes inherit their previous value (PS3.3 C.8.8.14).
    """
    geometry = (
        "PatientSupportAngle",
        "TableTopEccentricAngle",
        "TableTopEccentricAxisDistance",
        "TableTopVerticalPosition",
        "TableTopLongitudinalPosition",
        "TableTopLateralPosition",
        "TableTopPitchAngle",
        "TableTopRollAngle",
        "IsocenterPosition",
        "GantryPitchAngle",
    )
    directions = (
        "PatientSupportRotationDirection",
        "TableTopEccentricRotationDirection",
        "TableTopPitchRotationDirection",
        "TableTopRollRotationDirection",
        "GantryPitchRotationDirection",
    )
    for index, point in enumerate(points):
        for keyword in ("NominalBeamEnergy", "DoseRateSet"):
            if keyword in point and point.get(keyword) != points[0].get(keyword):
                raise ValueError(
                    f"The recorded delivery cannot reproduce a changing {keyword}. "
                    "Supply a template with a constant setting for this beam."
                )
        changed = index and any(
            key in point and not np.array_equal(point.get(key), points[0].get(key))
            for key in geometry
        )
        # The writer can copy the last template point onto intermediate
        # points. Its direction would then apply to an irradiation interval.
        directed = any(point.get(key) not in (None, "", "NONE") for key in directions)
        wedge_changed = (
            index
            and "WedgePositionSequence" in point
            and (point.WedgePositionSequence != points[0].get("WedgePositionSequence"))
        )
        if changed or directed or wedge_changed:
            raise ValueError(
                "The template contains unsupported motion outside the recorded "
                "gantry, collimator, jaw, or leaf positions."
            )


def finalise_exported_plan(plan, assignments):
    """Invalidate the source metadata once all beams have been assembled."""
    # Finalise once, after copying the fraction group and every beam.
    # An approval of the template cannot certify this delivery.
    plan.SOPClassUID = pydicom.uid.RTPlanStorage
    plan.ApprovalStatus = "UNAPPROVED"
    # PS3.3 C.8.8.9 requires last-modified date and time (Type 2).
    # RT Assertions may attest to QA of the old plan (CID 9584).
    plan.RTPlanDate = ""
    plan.RTPlanTime = ""
    if 0x00440110 in plan:
        del plan[0x00440110]  # Also remove implicit VR unknown to pydicom.
    for keyword in ("ReviewerName", "ReviewDate", "ReviewTime"):
        if keyword in plan:
            delattr(plan, keyword)
    _discard_template_dose(plan, assignments)
    identify_derived_instance(plan, "PyMedPhys delivery")


def _discard_template_dose(plan, assignments):
    """Delivery records MU and positions, not a recalculation of dose."""
    group = plan.FractionGroupSequence[0]
    for node in (plan, group):
        if "ReferencedDoseSequence" in node:
            del node.ReferencedDoseSequence

    for index in assignments:
        reference = group.ReferencedBeamSequence[index]
        for key in (
            "BeamDose",
            "BeamDoseType",
            "AlternateBeamDose",
            "AlternateBeamDoseType",
        ):
            if key in reference:
                delattr(reference, key)
        beam = plan.BeamSequence[index]
        # Beam verification refers to the old control point indices. Keep
        # the separate prescription and control point coefficient sequences.
        if "ReferencedDoseReferenceSequence" in beam:
            del beam.ReferencedDoseReferenceSequence
        for node in (beam, *beam.ControlPointSequence):
            if "ReferencedDoseSequence" in node:
                del node.ReferencedDoseSequence
    if "BeamDoseMeaning" in group and not any(
        "BeamDose" in ref for ref in group.ReferencedBeamSequence
    ):
        del group.BeamDoseMeaning
