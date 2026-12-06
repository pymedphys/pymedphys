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

from pymedphys._imports import numpy as np


MAX_GANTRY_TOLERANCE = 3
_GANTRY_ANGLE_ROUND_OFF = 1e-12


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
    # The tolerance stays below half the spacing of neighbouring beams, so
    # that each control point matches only one beam. A single beam has no
    # neighbour, so it gets the 3 degree maximum.
    min_diff = np.min(np.diff(sorted(gantry_angles)), initial=np.inf)
    # Subtracting decimal angles can leave their spacing slightly below
    # the inclusive 0.2 degree boundary. Allow only numerical round-off.
    if math.isclose(min_diff, 0.2, rel_tol=0, abs_tol=_GANTRY_ANGLE_ROUND_OFF):
        return _GANTRY_ANGLE_ROUND_OFF
    if min_diff < 0.2:
        raise ValueError(
            "Template beam gantry angles must be at least 0.2 degrees apart."
        )

    return min(min_diff / 2 - 0.1, MAX_GANTRY_TOLERANCE)
