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


def angle_dd2dcm(angle):
    values = np.asarray(angle, dtype=float)
    diff = np.diff(values)

    # Copy, so that adding 360 to negative angles leaves the caller's array
    # unchanged.
    converted_angle = np.array(angle)
    converted_angle[converted_angle < 0] = converted_angle[converted_angle < 0] + 360
    encoded_angles = converted_angle.astype(str)

    # The direction tag describes the endpoints actually written to DICOM.
    moving = ~equivalent_orientations(encoded_angles[:-1], encoded_angles[1:])
    movement = np.full(values.shape, "NONE", dtype="<U4")
    movement[:-1] = np.select(
        [(diff > 0) & moving, (diff < 0) & moving], ["CW", "CC"], default="NONE"
    )

    return encoded_angles.tolist(), movement.tolist()


def gantry_tol_from_gantry_angles(gantry_angles):
    # The tolerance stays below half the spacing of neighbouring beams, so
    # that each control point matches only one beam. A single beam has no
    # neighbour, so it gets the 3 degree maximum.
    min_diff = np.min(np.diff(sorted(gantry_angles)), initial=np.inf)
    gantry_tol = np.min([min_diff / 2 - 0.1, 3])

    return gantry_tol
