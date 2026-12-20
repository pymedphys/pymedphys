# Copyright (C) 2026 Matthew Jennings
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


from collections import namedtuple
from decimal import Decimal
from fractions import Fraction

from pymedphys._imports import numpy as np

from pymedphys._base.delivery import GANTRY_ANGLE_ROUND_OFF, gantry_separation
from pymedphys._utilities.transforms import convert_IEC_angle_to_bipolar

Point = namedtuple("Point", ("x", "y", "z"))


class DICOMEntryMissing(ValueError):
    pass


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


def _treatment_beams(plan):
    # PS3.3 C.8.8.14. Treatment Delivery Type is optional. A SETUP beam
    # describes machine positions for imaging or measurements only.
    beams = [
        beam
        for beam in plan.get("BeamSequence", [])
        if beam.get("TreatmentDeliveryType") != "SETUP"
    ]
    if not beams:
        raise DICOMEntryMissing("No treatment beam was found within the plan.")
    for beam in beams:
        # Sampling also supports geometry-only inputs without a declared
        # trajectory. If a count or index is supplied, check the full path.
        if "NumberOfControlPoints" in beam or any(
            "ControlPointIndex" in point
            for point in beam.get("ControlPointSequence", ())
        ):
            validated_control_points(beam)
    return beams


def require_gantries_be_zero(plan):
    beams = _treatment_beams(plan)
    for beam in beams:
        points = beam.get("ControlPointSequence")
        if not points or points[0].get("GantryAngle") is None:
            raise DICOMEntryMissing("Each treatment beam needs an initial GantryAngle.")
    gantry_angles = set(get_gantry_angles_from_beams(beams))
    if gantry_angles != {0.0}:
        raise ValueError("Only Gantry angles equal to 0.0 are currently supported")


def _require_no_tilt(points):
    # PS3.3 C.8.8.14.12. A surface point alone cannot establish that
    # positive patient y follows the central axis on a tilted table.
    for component in ("TableTopPitch", "TableTopRoll", "GantryPitch"):
        angle = f"{component}Angle"
        direction = f"{component}RotationDirection"
        if any(point.get(angle, 0) != 0 for point in points) or any(
            point.get(direction, "NONE") != "NONE" for point in points[:-1]
        ):
            raise ValueError(f"Dose sampling requires stationary {angle} at zero.")


def _require_hfs_setup(plan, beam):
    # PS3.3 C.8.8.12. Patient Setup Sequence describes patient positioning.
    # Its items are distinct from the non-treatment beams marked SETUP.
    setups = plan.get("PatientSetupSequence", [])
    number = beam.get("ReferencedPatientSetupNumber")
    if number is not None:
        setups = [item for item in setups if item.get("PatientSetupNumber") == number]
        if len(setups) != 1:
            raise ValueError("The referenced patient setup must be unique and present.")
    if any(item.get("PatientPosition") != "HFS" for item in setups):
        raise ValueError("Dose sampling requires an HFS patient setup.")


def _patient_point(raw, keyword) -> Point:
    values = np.asarray(raw, dtype=float)
    if values.shape != (3,) or not np.all(np.isfinite(values)):
        raise ValueError(f"{keyword} must contain three finite coordinates.")
    return Point(*values.tolist())


def _exact_decimal(value):
    # Fraction(Decimal) uses the stored digits independently of the
    # caller's Decimal context. Bound the exponent before constructing
    # powers of ten, including for an underflowing DS such as 1e-999999.
    number = Decimal(str(value))
    if (
        not number.is_finite()
        or not np.isfinite(float(number))
        or (number and not float(number))
    ):
        raise ValueError("Expected a finite DICOM value representable as a float.")
    return Fraction(number) if number else Fraction(0)


def plan_angles(values):
    """Reduce extended DICOM angles before comparing their orientations."""
    angles = np.array(values, dtype=float)
    if not np.all(np.isfinite(angles)):
        raise ValueError("DICOM rotation angles must be finite.")
    for index in np.flatnonzero((angles < -180) | (angles > 360)):
        angles[index] = float(_exact_decimal(values[index]) % 360)
    return angles


def _entrance_y(iso_y, ssd, sad):
    return _exact_decimal(iso_y) + _exact_decimal(ssd) - _exact_decimal(sad)


def _check_vertical_entrance(beam, surface):
    # The same patient point must follow from both descriptions of the
    # ray when present. Compare the decimal coordinates in mm directly.
    iso = ssd = None
    sad = beam.get("SourceAxisDistance")
    for point in beam.ControlPointSequence:
        if "IsocenterPosition" in point:
            iso = _patient_point(point.IsocenterPosition, "IsocenterPosition")
        ssd = point.get("SourceToSurfaceDistance", ssd)
        if iso is None:
            continue
        if (iso.x, iso.z) != (surface.x, surface.z):
            raise ValueError(
                "SurfaceEntryPoint and IsocenterPosition must agree exactly in x "
                "and z. Check the coordinates in the planning system."
            )
        if sad is not None and ssd is not None:
            if not all(np.isfinite(float(v)) and float(v) > 0 for v in (sad, ssd)):
                raise ValueError("Source distances must be finite and positive.")
            if _exact_decimal(surface.y) != _entrance_y(iso.y, ssd, sad):
                raise ValueError(
                    "SurfaceEntryPoint y must equal isocentre y plus "
                    "SourceToSurfaceDistance minus SourceAxisDistance exactly. "
                    "Check for independent rounding in the planning system."
                )


def get_surface_entry_point_with_fallback(plan) -> Point:
    """Find the shared entrance for vertical treatment beams in HFS geometry."""
    require_gantries_be_zero(plan)
    beams = _treatment_beams(plan)
    for beam in beams:
        _require_hfs_setup(plan, beam)
        _require_no_tilt(beam.ControlPointSequence)

    # Missing geometry in one beam must never invalidate a known entrance
    # in another. Use distances only when *all* treatment points omit it.
    points = [point for beam in beams for point in beam.ControlPointSequence]
    if any("SurfaceEntryPoint" in point for point in points):
        surface = get_surface_entry_point(plan)
        for beam in beams:
            _check_vertical_entrance(beam, surface)
        return surface

    iso = _patient_point(
        get_single_value_from_control_points(plan, "IsocenterPosition"),
        "IsocenterPosition",
    )
    source_to_surface = get_single_value_from_control_points(
        plan, "SourceToSurfaceDistance"
    )
    source_to_axis = get_single_value_from_beams(plan, "SourceAxisDistance")

    for distance in (source_to_surface, source_to_axis):
        if not np.isfinite(float(distance)) or float(distance) <= 0:
            raise ValueError("Source distances must be finite and positive.")
    return Point(
        iso.x, float(_entrance_y(iso.y, source_to_surface, source_to_axis)), iso.z
    )


def get_single_value_from_control_points(plan, keyword):
    """Get a named keyword from all control points.

    Require one consistent value, present from the start of every beam.
    """

    values = set()

    for beam in _treatment_beams(plan):
        # Control point inheritance starts afresh in each beam. In
        # particular a SETUP beam cannot supply a missing treatment SSD.
        if (
            not beam.get("ControlPointSequence")
            or keyword not in beam.ControlPointSequence[0]
        ):
            raise DICOMEntryMissing(f"{keyword} was not found for every treatment beam")
        for control_point in beam.ControlPointSequence:
            try:
                value = getattr(control_point, keyword)
            except AttributeError:
                continue
            if value is None:
                raise DICOMEntryMissing(f"{keyword} is empty.")

            try:
                values.add(value)
            except TypeError:
                values.add(tuple(value))

    if not values:
        raise DICOMEntryMissing(f"{keyword} was not found within the plan")

    if len(values) > 1:
        raise ValueError(f"More than one disagreeing {keyword} found")

    return values.pop()


def get_single_value_from_beams(plan, keyword):
    """Get a named keyword from all beams.

    Require one consistent value, present from the start of every beam.
    """

    values = set()

    for beam in _treatment_beams(plan):
        if beam.get(keyword) is None:
            raise DICOMEntryMissing(f"{keyword} was not found for every beam")
        value = getattr(beam, keyword)

        try:
            values.add(value)
        except TypeError:
            values.add(tuple(value))

    if not values:
        raise DICOMEntryMissing(f"{keyword} was not found within the plan")

    if len(values) > 1:
        raise ValueError(f"More than one disagreeing {keyword} found")

    return values.pop()


def get_surface_entry_point(plan) -> Point:
    """
    Parameters
    ----------
    plan : pydicom.Dataset


    Returns
    -------
    surface_entry_point : Point("x", "y", "z")
        Patient surface entry point coordinates (x,y,z) in the
        Patient-Based Coordinate System described in
        Section C.7.6.2.1.1 [1]_ (mm).


    References
    ----------
    .. [1] https://dicom.innolitics.com/ciods/rt-plan/rt-beams/300a00b0/300a0111/300a012e
    """
    return _patient_point(
        get_single_value_from_control_points(plan, "SurfaceEntryPoint"),
        "SurfaceEntryPoint",
    )


def get_metersets_from_dicom(dicom_dataset, fraction_group):
    fraction_group_sequence = dicom_dataset.FractionGroupSequence

    fraction_group_numbers = [
        fraction_group.FractionGroupNumber for fraction_group in fraction_group_sequence
    ]

    fraction_group_index = fraction_group_numbers.index(fraction_group)
    fraction_group = fraction_group_sequence[fraction_group_index]

    beam_metersets = tuple(
        float(referenced_beam.BeamMeterset)
        for referenced_beam in fraction_group.ReferencedBeamSequence
    )

    return beam_metersets


def get_cp_attribute_leaning_on_prior(control_point_sequence, attribute):
    current_result = None
    results = []
    for control_point in control_point_sequence:
        try:
            current_result = getattr(control_point, attribute)

        # If a subsequent control point doesn't record an
        # angle then leave current_angle as what it was in the
        # previous iteration of the loop
        except AttributeError:
            if current_result is None:
                raise

        results.append(current_result)

    return results


def get_gantry_angles_from_dicom(dicom_dataset):
    return get_gantry_angles_from_beams(dicom_dataset.BeamSequence)


def get_gantry_angles_from_beams(beams):
    """Return the stationary orientation of each beam in traversal order."""
    beam_gantry_angles = []
    for beam in beams:
        points = beam.ControlPointSequence
        angles = get_cp_attribute_leaning_on_prior(points, "GantryAngle")
        angles = plan_angles(angles)
        # CW or CC with physically coincident endpoints specifies a full
        # turn, even when only the first point states the direction.
        if (
            not angles.size
            or not np.all(
                gantry_separation(angles[0], angles) <= GANTRY_ANGLE_ROUND_OFF
            )
            or any(
                point.get("GantryRotationDirection") not in (None, "NONE")
                for point in points[:-1]
            )
        ):
            raise ValueError(
                "Only a single gantry angle per beam is currently supported"
            )

        beam_gantry_angles.append(convert_IEC_angle_to_bipolar([angles[0]])[0])

    return tuple(beam_gantry_angles)


def get_leaf_jaw_positions_for_type(
    beam_limiting_device_position_sequences, rt_beam_limiting_device_type
):
    leaf_jaw_positions = []

    for sequence in beam_limiting_device_position_sequences:
        matching_type = [
            item
            for item in sequence
            if item.RTBeamLimitingDeviceType == rt_beam_limiting_device_type
        ]

        # After the first control point, a plan lists only the devices whose
        # positions change during the beam (PS3.3 C.8.8.14), so a device
        # that is left out keeps the positions it was last given.
        if not matching_type and leaf_jaw_positions:
            leaf_jaw_positions.append(leaf_jaw_positions[-1])
            continue

        if len(matching_type) != 1:
            raise ValueError(
                "Expected exactly one item per control point for a given collimator"
            )

        leaf_jaw_positions.append(matching_type[0].LeafJawPositions)

    return leaf_jaw_positions


def get_fraction_group_index(dicom_dataset, fraction_group_number):
    fraction_group_numbers = [
        fraction_group.FractionGroupNumber
        for fraction_group in dicom_dataset.FractionGroupSequence
    ]

    if fraction_group_numbers.count(fraction_group_number) != 1:
        raise ValueError(
            "The requested Fraction Group Number must identify exactly one group."
        )
    return fraction_group_numbers.index(fraction_group_number)


def get_referenced_beam_sequence(dicom_dataset, fraction_group_number):
    fraction_group_index = get_fraction_group_index(
        dicom_dataset, fraction_group_number
    )

    fraction_group = dicom_dataset.FractionGroupSequence[fraction_group_index]
    referenced_beam_sequence = fraction_group.ReferencedBeamSequence

    beam_numbers = [
        referenced_beam.ReferencedBeamNumber
        for referenced_beam in referenced_beam_sequence
    ]

    return beam_numbers, referenced_beam_sequence


def get_beam_indices_of_fraction_group(dicom_dataset, fraction_group_number):
    beam_numbers, _ = get_referenced_beam_sequence(dicom_dataset, fraction_group_number)

    beam_sequence_numbers = [
        beam_sequence.BeamNumber for beam_sequence in dicom_dataset.BeamSequence
    ]

    beam_indexes = [
        beam_sequence_numbers.index(beam_number) for beam_number in beam_numbers
    ]

    return beam_indexes


def get_fraction_group_beam_sequence_and_meterset(dicom_dataset, fraction_group_number):
    beam_numbers, referenced_beam_sequence = get_referenced_beam_sequence(
        dicom_dataset, fraction_group_number
    )

    metersets = [
        referenced_beam.BeamMeterset for referenced_beam in referenced_beam_sequence
    ]

    beam_sequence_number_mapping = {
        beam.BeamNumber: beam for beam in dicom_dataset.BeamSequence
    }

    beam_sequence = [
        beam_sequence_number_mapping[beam_number] for beam_number in beam_numbers
    ]

    return beam_sequence, metersets
