# Copyright (C) 2026 Matthew Jennings
# Copyright (C) 2026 Marchant Van der Walt
# Copyright (C) 2019 Cancer Care Associates and Simon Biggs

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Preserve physical rotation directions when converting RT Plan angles."""

from decimal import Decimal, localcontext

from pymedphys._imports import numpy as np

from pymedphys._base.delivery import GANTRY_ANGLE_ROUND_OFF
from pymedphys._dicom import rtplan as _pmp_rtplan
from pymedphys._dicom.delivery import utilities
from pymedphys._utilities.controlpoints import find_relevant_control_points
from pymedphys._utilities.transforms import convert_IEC_angle_to_bipolar


def refuse_collimator_half_turns(monitor_units, collimator):
    """Refuse a collimator half-turn while monitor units are delivered.

    Delivery records angles alone, which cannot establish the direction
    of a half-turn.
    """
    delivered = np.diff(np.asarray(monitor_units, dtype=float)) > 0
    # DICOM permits equivalent encodings separated by whole turns.
    changes = np.diff(np.asarray(collimator, dtype=float))
    half_turn = np.isclose(
        np.remainder(changes, 360), 180, rtol=0, atol=GANTRY_ANGLE_ROUND_OFF
    )
    if np.any(delivered & half_turn):
        raise ValueError(
            "The collimator turns by 180 degrees between two control points "
            "while monitor units are delivered. Its direction cannot be told "
            "from the angles, so it cannot be written."
        )


def _wrap_dicom_angle(angle):
    # Retain the precision of the DICOM Decimal String. For example, binary
    # remainder on 872.2 introduces digits that cannot fit the 16-character VR.
    value = Decimal(str(angle))
    if not value.is_finite():
        raise ValueError("DICOM rotation angles must be finite.")
    with localcontext() as context:
        context.prec = max(context.prec, value.adjusted() + 1)
        wrapped = value % 360
        return float(wrapped + 360 if wrapped < 0 else wrapped)


def _refuse_changed_beam_off_paths(angles, directions, monitor_units, device):
    directions = np.asarray(directions, dtype=object)
    direction_signs = np.select([directions == "CC", directions == "CW"], [1, -1])
    if device == "gantry":
        direction_signs = -direction_signs
    if not np.any(direction_signs):
        return

    # The writer drops intermediate points surrounded by zero MU. Compare
    # the original directed travel with the step between surviving points.
    retained = np.flatnonzero(find_relevant_control_points(monitor_units))
    retained_angles = angles[retained]
    # Use the IEC encodings the writer compares after adding a turn to
    # negative angles.
    encoded = np.where(retained_angles < 0, retained_angles + 360, retained_angles)
    equivalent = utilities.equivalent_orientations(encoded[:-1], encoded[1:])
    signed_steps = np.diff(angles)
    for start, end, same_orientation in zip(
        retained[:-1], retained[1:], equivalent, strict=True
    ):
        # Equivalent endpoints are written with NONE, even when their
        # signed representations differ by a full turn.
        change = 0.0 if same_orientation else angles[end] - angles[start]
        if monitor_units[start] != monitor_units[end] or abs(change) > 180:
            # Irradiating intervals and ambiguous signed jumps have their
            # own export checks.
            continue

        source_signs = direction_signs[start:end]
        directed_steps = np.remainder(source_signs * signed_steps[start:end], 360)
        contrary_direction = (source_signs != 0) & (source_signs != np.sign(change))
        if (
            np.any(contrary_direction)
            or np.sum(directed_steps) > abs(change) + GANTRY_ANGLE_ROUND_OFF
        ):
            raise ValueError(
                f"Delivery cannot retain the declared beam-off {device} path "
                "between the control points it would export."
            )


def read_bipolar_angles(
    control_points, angle_keyword, direction_keyword, monitor_units
):
    angles = _pmp_rtplan.get_cp_attribute_leaning_on_prior(
        control_points, angle_keyword
    )
    equivalent = utilities.equivalent_orientations(angles[:-1], angles[1:])
    is_collimator = angle_keyword == "BeamLimitingDeviceAngle"
    device = "collimator" if is_collimator else "gantry"
    source_angles = angles
    angles = np.array(angles, dtype=float)
    if not np.all(np.isfinite(angles)):
        raise ValueError("DICOM rotation angles must be finite.")
    extended = (angles < -180) | (angles > 360)
    if np.any(extended):
        for index in np.flatnonzero(extended):
            angles[index] = _wrap_dicom_angle(source_angles[index])
        # Equivalent source endpoints can differ by round-off after wrapping.
        for index in np.flatnonzero(equivalent):
            angles[index + 1] = angles[index]

    bipolar_angles = convert_IEC_angle_to_bipolar(angles)
    direction = None
    directions = []
    for index, (point, same_orientation) in enumerate(
        zip(control_points[:-1], equivalent, strict=True)
    ):
        direction = point.get(direction_keyword, direction)
        directions.append(direction)
        if direction not in ("CW", "CC"):
            continue

        # PS3.3 C.8.8.14.8 defines equal orientations with CW or CC as a
        # full revolution. Delivery stores angles and cannot represent it.
        if same_orientation:
            raise ValueError(
                f"{direction_keyword} specifies a full revolution between "
                "equivalent angles. Delivery cannot represent that motion."
            )

        signed_step = bipolar_angles[index + 1] - bipolar_angles[index]
        increasing = "CC" if is_collimator else "CW"
        # A contrary source direction denotes the long route. Export
        # cannot recover it from the signed angles once the tag is lost.
        if 0 < abs(signed_step) < 180 and (signed_step > 0) != (
            direction == increasing
        ):
            raise ValueError(
                f"{direction_keyword} specifies a long {device} rotation "
                "that Delivery would read as a short step. Delivery cannot "
                "represent the directed path."
            )

    _refuse_changed_beam_off_paths(bipolar_angles, directions, monitor_units, device)
    return bipolar_angles


def refuse_lost_waypoints(recorded, beam_by_control_point):
    """Only discard beam-off samples on the path that will be written.

    Between different template beams there is no DICOM segment to encode.
    Within one beam, the observed path must progress monotonically along
    the directed step between the retained endpoints.
    """
    retained = np.flatnonzero(find_relevant_control_points(recorded.mu))
    gaps = (np.diff(retained) > 1) & (np.diff(beam_by_control_point) == 0)
    for index in np.flatnonzero(gaps):
        start, end = retained[index : index + 2]
        for device in ("gantry", "collimator"):
            path = np.asarray(getattr(recorded, device)[start : end + 1])
            # Apply exactly the writer's ambiguity and stationary alias
            # rules to each step before comparing it with the proposed
            # replacement. Modulo progress alone can hide a long rewind.
            try:
                _, directions = utilities.angle_dd2dcm(path, device)
                _, replacement = utilities.angle_dd2dcm(path[[0, -1]], device)
            except ValueError as error:
                raise ValueError(
                    f"Cannot reduce the recorded beam-off {device} path. {error}"
                ) from error

            # Both lists end in NONE. Any other direction must agree,
            # and the combined travel cannot include an extra revolution.
            moving = np.asarray(directions[:-1]) != "NONE"
            steps = np.diff(path.astype(float))
            if (
                set(directions) != set(replacement)
                or np.sum(np.abs(steps[moving])) >= 360
            ):
                raise ValueError(
                    f"Writing only the retained control points would change the "
                    f"recorded beam-off {device} path."
                )
