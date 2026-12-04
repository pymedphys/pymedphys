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


# Both angles of a step across 180 degrees have at least this magnitude, in
# degrees.
_CROSSING_MARGIN = 175.0


def angle_dd2dcm(angle):
    angle = np.asarray(angle)
    diff = np.diff(angle)
    # The readers return angles in (-180, 180]. A machine passes 180 degrees
    # by at most a few degrees, so a large step is normally a long turn through 0
    # and keeps the sign of its difference. Only a step whose two ends lie
    # within 5 degrees of 180, on opposite sides, crosses 180 degrees. It is
    # a jump of nearly 360 degrees in this range, and the direction is that
    # of the shorter turn. The margin assumes that control points of a
    # collimator or gantry that turns through 180 are less than 10 degrees
    # apart there. A turn of exactly 180 degrees keeps the sign of its
    # difference.
    crossing = (
        (np.abs(angle[:-1]) >= _CROSSING_MARGIN)
        & (np.abs(angle[1:]) >= _CROSSING_MARGIN)
        & (angle[:-1] * angle[1:] < 0)
    )
    diff = np.where(crossing, np.where(diff > 0, diff - 360, diff + 360), diff)
    diff = np.append(diff, 0)
    movement = (np.empty_like(angle)).astype(str)  # pylint: disable = no-member

    movement[diff > 0] = "CW"
    movement[diff < 0] = "CC"
    # A change of a whole turn, such as from 180 to -180 degrees, the two
    # signed forms of one angle, is no motion.
    movement[np.remainder(diff, 360) == 0] = "NONE"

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
    gantry_tol = np.min([min_diff / 2 - 0.1, 3])

    return gantry_tol
