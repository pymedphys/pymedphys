# Copyright (C) 2026 Matthew Jennings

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

from pymedphys._imports import numpy as np

from pymedphys._dicom import rtplan as _pmp_rtplan
from pymedphys._dicom.delivery import utilities
from pymedphys._utilities.transforms import convert_IEC_angle_to_bipolar


def zero_meterset_gantry_steps(beam):
    """Read the gantry angles and direction of each control-point interval."""
    try:
        points = beam.ControlPointSequence
        angles = np.asarray(
            _pmp_rtplan.get_cp_attribute_leaning_on_prior(points, "GantryAngle"),
            dtype=float,
        )
    except (AttributeError, TypeError, ValueError):
        return ()

    if len(angles) < 2 or not np.all(np.isfinite(angles)):
        return ()

    directions = []
    direction = None
    for point in points[:-1]:
        direction = point.get("GantryRotationDirection", direction)
        directions.append(direction)

    return tuple(zip(angles[:-1], angles[1:], directions, strict=True))


def possible_irradiation_steps(points, steps):
    """Use increases in cumulative meterset weight to locate irradiation."""
    if not steps:
        return steps

    try:
        weights = np.asarray(
            [point.get("CumulativeMetersetWeight") for point in points], dtype=float
        )
    except (TypeError, ValueError):
        return steps

    changes = np.diff(weights)
    if (
        np.all(np.isfinite(weights))
        and weights[0] == 0
        and np.all(changes >= 0)
        and np.any(changes > 0)
    ):
        return tuple(
            step for step, change in zip(steps, changes, strict=True) if change > 0
        )

    # Empty, invalid, or constant weights cannot locate an irradiating step.
    return steps


def same_orientation(first, last):
    """Check whether two angles encode the same physical gantry orientation."""
    return abs(math.remainder(last - first, 360)) <= utilities.GANTRY_ANGLE_ROUND_OFF


def physical_separation(first, last):
    """The angle between two gantry orientations, from 0 to 180 degrees.

    DICOM allows a gantry angle to be stored with any number of whole turns,
    so the separation is taken modulo 360 degrees, whatever the stored values.
    """
    difference = np.asarray(first, dtype=float) - np.asarray(last, dtype=float)

    return np.abs(difference - 360 * np.rint(difference / 360))


def static_gantry_angle(steps):
    """Return the signed angle of a stationary beam that can be matched."""
    if not steps:
        return None

    initial_angle = steps[0][0]
    if not all(
        direction in (None, "NONE")
        and same_orientation(first, initial_angle)
        and same_orientation(last, initial_angle)
        for first, last, direction in steps
    ):
        return None

    # Import chooses the sign at 180 degrees using the entire sequence.
    angles = [initial_angle, *(last for _, last, _ in steps)]
    try:
        signed_angles = convert_IEC_angle_to_bipolar(angles)
    except ValueError:
        return None

    if (
        np.all(np.abs(signed_angles) <= 180)
        and np.ptp(signed_angles) <= utilities.GANTRY_ANGLE_ROUND_OFF
    ):
        return signed_angles[0]

    return None


def possible_gantry_overlap(steps, measured_angles):
    """Find measured points near any directed path that the beam can use."""
    overlap = np.zeros_like(measured_angles, dtype=bool)
    tolerance = utilities.MAX_GANTRY_TOLERANCE + utilities.GANTRY_ANGLE_ROUND_OFF

    # Missing geometry does not establish that the beam is somewhere else.
    if not steps:
        return ~overlap

    for first, last, direction in steps:
        if direction in ("CW", "CC"):
            start, end = (first, last) if direction == "CW" else (last, first)
            width = 360 if same_orientation(start, end) else (end - start) % 360
        elif direction in (None, "NONE") and same_orientation(first, last):
            start, width = first, 0
        else:
            # Distinct endpoints with no usable direction leave both paths possible.
            return np.ones_like(overlap)

        # Check each end of the circular window without shifting before
        # applying modulo, which can wrap a rounded boundary past the window.
        offset = (measured_angles - start) % 360
        overlap |= (offset <= width + tolerance) | (offset >= 360 - tolerance)

    return overlap
