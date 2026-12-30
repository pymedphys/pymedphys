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

from pymedphys._imports import numpy as np

from pymedphys._base.delivery import GANTRY_ANGLE_ROUND_OFF, gantry_separation
from pymedphys._dicom import rtplan as _pmp_rtplan
from pymedphys._dicom.delivery import utilities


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


def possible_irradiation_steps(beam, steps):
    """Use increases in cumulative meterset weight to locate irradiation."""
    if not steps:
        return steps

    try:
        weights = utilities.meterset_from_weights(beam, 1.0)
    except (TypeError, ValueError):
        # Missing, inconsistent or indistinguishable weights cannot exclude
        # an interval from the set of possible irradiation angles.
        return steps

    return tuple(
        step for step, change in zip(steps, np.diff(weights), strict=True) if change > 0
    )


def same_orientation(first, last):
    """Check whether two angles encode the same physical gantry orientation."""
    return gantry_separation(first, last) <= GANTRY_ANGLE_ROUND_OFF


def static_gantry_angle(steps):
    """Return the orientation of a stationary beam that can be matched."""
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

    # All control points must agree physically. The sign at 180 degrees
    # and the number of turns in the encoding do not affect matching.
    return initial_angle


def possible_gantry_overlap(steps, measured_angles):
    """Find measured points near any directed path that the beam can use."""
    overlap = np.zeros_like(measured_angles, dtype=bool)
    tolerance = utilities.MAX_GANTRY_TOLERANCE + GANTRY_ANGLE_ROUND_OFF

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
