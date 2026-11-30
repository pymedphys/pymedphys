# Copyright (C) 2026 Chen-Yang Su
# Copyright (C) 2026 Marchant Van der Walt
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

"""Conversion of delivery angles and MLC positions to DICOM strings."""

from pymedphys._imports import numpy as np
from pymedphys._imports import pytest

from pymedphys._dicom.delivery import utilities


def test_angles_from_a_list_are_converted():
    angles, movement = utilities.angle_dd2dcm([-90.0, 0.0, 90.0, 90.0])

    assert angles == ["270.0", "0.0", "90.0", "90.0"]
    assert movement == ["CW", "CW", "NONE", "NONE"]
    # Plain strings, so DICOM datasets hold str rather than numpy.str_ values.
    assert {type(value) for value in angles + movement} == {str}


def test_angle_conversion_leaves_the_input_array_unchanged():
    angles = np.array([-90.0, -45.0, 10.0])

    converted, _ = utilities.angle_dd2dcm(angles)

    assert converted == ["270.0", "315.0", "10.0"]
    np.testing.assert_array_equal(angles, [-90.0, -45.0, 10.0])


def test_mlc_positions_from_nested_lists_are_converted():
    # One control point, two leaf pairs of (bank A, bank B) positions.
    mlc = [[[1.0, 2.0], [3.0, 4.0]]]

    assert utilities.mlc_dd2dcm(mlc) == [["-4.0", "-2.0", "3.0", "1.0"]]


@pytest.mark.parametrize(
    "gantry_angles, expected",
    [
        # A single beam has no neighbour, so it gets the 3 degree maximum.
        ((90.0,), 3.0),
        # Otherwise half the spacing of the closest beams on the circle,
        # less 0.1 degree, up to that maximum.
        ((0.0, 90.0), 3.0),
        ((0.0, 180.0), 3.0),
        ((0.0, 4.0, 90.0), 1.9),
        ((0.0, 2.0), 0.9),
        ((179.0, -179.0), 0.9),
        ((-179.0, 180.0), 0.4),
        # Exact 0.2 degree spacing across +/-180 and 0/360 gives 0.0 tolerance,
        # while a narrower 0.19 degree spacing yields a negative tolerance.
        ((179.9, 180.1), 0.0),
        ((179.9, -179.9), 0.0),
        ((359.9, 0.1), 0.0),
        ((179.9, 180.09), -0.005),
    ],
)
def test_gantry_tolerance_from_template_beam_angles(gantry_angles, expected):
    tolerance = utilities.gantry_tol_from_gantry_angles(gantry_angles)

    assert tolerance == pytest.approx(expected)
    if expected == 0.0:
        assert tolerance == 0.0
