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


# Control points of a device that turns through 180 degrees are assumed to be
# less than this many degrees apart there.
_CROSSING_STEP = 10.0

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
    # angles can overflow, and so can the product of two of them.
    values = angle.astype(float)
    diff = np.diff(values)
    # The readers return angles in (-180, 180]. A large step is normally a
    # long turn through 0 and keeps the sign of its difference. A step on
    # opposite sides of 180 degrees whose angles are less than 10 degrees
    # apart once wrapped round is a turn across 180 degrees, a jump of more
    # than 350 degrees in this range, and its direction is that of the short
    # turn. This assumes that the control points of a device that turns
    # through 180 degrees are less than 10 degrees apart there. A longer
    # step cannot be told from a long turn through 0, and keeps the sign of
    # its difference, as does a turn of exactly 180 degrees.
    crossing = (
        (np.abs(diff) > 180)
        & (360 - np.abs(diff) < _CROSSING_STEP)
        & (values[:-1] * values[1:] < 0)
    )
    diff = np.where(crossing, np.where(diff > 0, diff - 360, diff + 360), diff)
    diff = np.append(diff, 0)
    movement = (np.empty_like(angle)).astype(str)  # pylint: disable = no-member

    movement[diff > 0] = increasing
    movement[diff < 0] = decreasing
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
