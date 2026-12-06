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
    diff = np.diff(values)
    bipolar = np.abs(values) <= 180
    equivalent = np.remainder(diff, 360) == 0
    # Signed endpoints alone cannot distinguish the short crossing from the
    # long way through zero. Equal orientations are aliases in angle-only
    # data. The RT Plan reader separately rejects explicit revolutions.
    if np.any(bipolar[:-1] & bipolar[1:] & (np.abs(diff) > 180) & ~equivalent):
        raise ValueError(
            f"Cannot determine the {device} rotation direction for a step of "
            "more than 180 degrees between signed angles. Use a continuous "
            "angle trajectory from a source that establishes the direction."
        )

    movement = np.full(angle.shape, "NONE", dtype="<U4")
    movement[:-1] = np.select(
        [(diff > 0) & ~equivalent, (diff < 0) & ~equivalent],
        [increasing, decreasing],
        default="NONE",
    )

    # Copy, so that adding 360 to negative angles leaves the caller's array
    # unchanged.
    if angle.dtype.kind in "iu" and angle.dtype.itemsize < 2:
        converted_angle = angle.astype(np.int16)
    else:
        converted_angle = angle.copy()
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
