# Copyright (C) 2026 Chen-Yang Su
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


def jaw_dd2dcm(jaw):
    jaw = np.array(jaw, copy=True)
    jaw[:, 1] = -jaw[:, 1]

    converted_jaw = jaw.astype(str)
    converted_jaw[:, 1] = jaw.astype(str)[:, 0]
    converted_jaw[:, 0] = jaw.astype(str)[:, 1]
    converted_jaw = converted_jaw.tolist()

    return converted_jaw


def mlc_dd2dcm(mlc):
    mlc = np.asarray(mlc)

    dicom_mlc_format = []
    for control_point in mlc:
        concatenated = np.hstack([-control_point[-1::-1, 1], control_point[-1::-1, 0]])
        dicom_mlc_format.append(concatenated.astype(str).tolist())

    return dicom_mlc_format


def angle_dd2dcm(angle):
    diff = np.append(np.diff(angle), 0)
    movement = (np.empty_like(angle)).astype(str)  # pylint: disable = no-member

    movement[diff > 0] = "CW"
    movement[diff < 0] = "CC"
    movement[diff == 0] = "NONE"

    # Copy, so that adding 360 to negative angles leaves the caller's array
    # unchanged.
    converted_angle = np.array(angle)
    converted_angle[converted_angle < 0] = converted_angle[converted_angle < 0] + 360

    converted_angle = converted_angle.astype(str).tolist()

    return converted_angle, movement.tolist()


def gantry_tol_from_gantry_angles(gantry_angles):
    # The tolerance stays below half the spacing of neighbouring beams on
    # the circle, including across the +/-180 degree boundary, so that each
    # control point matches only one beam. A single beam has no neighbour,
    # so it gets the 3 degree maximum. Decimal arithmetic avoids binary
    # round-off turning an exact 0.2-degree spacing into a negative tolerance.
    angles = [float(angle) for angle in gantry_angles]
    if len(angles) < 2:
        return 3.0

    if not all(math.isfinite(angle) for angle in angles):
        return float("nan")

    circle = Decimal("360")
    sorted_angles = sorted(
        (Decimal(str(angle)) % circle + circle) % circle for angle in angles
    )
    gaps = [
        upper - lower for lower, upper in zip(sorted_angles[:-1], sorted_angles[1:])
    ]
    gaps.append(sorted_angles[0] + circle - sorted_angles[-1])
    min_diff = min(gaps)
    gantry_tol = min(min_diff / Decimal("2") - Decimal("0.1"), Decimal("3"))

    return float(gantry_tol)
