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
        # Otherwise half the spacing of the closest beams, less 0.1 degree,
        # up to that maximum.
        ((0.0, 90.0), 3.0),
        ((0.0, 4.0, 90.0), 1.9),
    ],
)
def test_gantry_tolerance_from_template_beam_angles(gantry_angles, expected):
    tolerance = utilities.gantry_tol_from_gantry_angles(gantry_angles)

    assert tolerance == pytest.approx(expected)


@pytest.mark.parametrize(
    "angles, converted, directions",
    [
        # A turn across 180 degrees is a jump of nearly 360 degrees between
        # bipolar angles. The shorter turn is the one made.
        ([179.0, -179.0, -177.0], ["179.0", "181.0", "183.0"], ["CW", "CW", "NONE"]),
        ([-179.0, 179.0, 177.0], ["181.0", "179.0", "177.0"], ["CC", "CC", "NONE"]),
        ([178.0, -180.0], ["178.0", "180.0"], ["CW", "NONE"]),
        ([-178.0, 180.0], ["182.0", "180.0"], ["CC", "NONE"]),
        # Opposite sides of 180 degrees, less than 10 degrees apart, cross 180
        # degrees whichever way the step is read, so -179 to 179 is the
        # 2 degree turn back, the mirror of 179 to -179.
        ([-179.0, 179.0], ["181.0", "179.0"], ["CC", "NONE"]),
        ([-176.0, 175.0], ["184.0", "175.0"], ["CC", "NONE"]),
        # A 7 degree crossing, with ends 6 and 1 degrees from 180.
        ([174.0, -179.0], ["174.0", "181.0"], ["CW", "NONE"]),
        ([-179.0, 174.0], ["181.0", "174.0"], ["CC", "NONE"]),
        ([180.0, -178.0], ["180.0", "182.0"], ["CW", "NONE"]),
        ([180.0, 178.0], ["180.0", "178.0"], ["CC", "NONE"]),
        # Controls: turns that do not cross 180 degrees, long ones included,
        # and the turns of exactly 180 degrees, whose direction the angles
        # do not tell, keep the sign of the change.
        ([-100.0, 70.0, 0.0], ["260.0", "70.0", "0.0"], ["CW", "CC", "NONE"]),
        # A step above 180 degrees that does not cross 180 degrees is a long
        # turn through 0: 190 degrees clockwise, 349 degrees clockwise.
        ([-170.0, 20.0, 0.0], ["190.0", "20.0", "0.0"], ["CW", "CC", "NONE"]),
        ([-179.0, 170.0, 0.0], ["181.0", "170.0", "0.0"], ["CW", "CC", "NONE"]),
        ([-120.0, 120.0, 0.0], ["240.0", "120.0", "0.0"], ["CW", "CC", "NONE"]),
        ([120.0, -120.0, 0.0], ["120.0", "240.0", "0.0"], ["CC", "CW", "NONE"]),
        ([-90.0, 90.0, -90.0], ["270.0", "90.0", "270.0"], ["CW", "CC", "NONE"]),
        ([0.0, 180.0, 0.0], ["0.0", "180.0", "0.0"], ["CW", "CC", "NONE"]),
        (
            [-90.0, 0.0, 90.0, 90.0],
            ["270.0", "0.0", "90.0", "90.0"],
            ["CW", "CW", "NONE", "NONE"],
        ),
        ([5.0], ["5.0"], ["NONE"]),
    ],
)
def test_the_gantry_direction_is_that_of_the_shorter_turn(
    angles, converted, directions
):
    for as_type in (list, np.array):
        angles_out, movement = utilities.angle_dd2dcm(as_type(angles))

        assert angles_out == converted
        assert movement == directions


def _opposite(directions):
    return [
        {"CW": "CC", "CC": "CW"}.get(direction, direction) for direction in directions
    ]


def test_the_collimator_direction_is_the_gantrys_the_other_way_round():
    # DICOM views the collimator from the radiation source, so an increasing
    # collimator angle is counter-clockwise there (IEC 61217 and PS3.3
    # C.8.8.14), whereas an increasing gantry angle is clockwise.
    for angles, expected in [
        ([177.0, 179.0, 179.0], ["CC", "NONE", "NONE"]),
        ([179.0, 177.0, 177.0], ["CW", "NONE", "NONE"]),
        ([179.0, -179.0, -179.0], ["CC", "NONE", "NONE"]),
        ([-179.0, 179.0, 179.0], ["CW", "NONE", "NONE"]),
        ([174.0, -179.0, -179.0], ["CC", "NONE", "NONE"]),
        ([-170.0, 20.0, 20.0], ["CC", "NONE", "NONE"]),
    ]:
        _, collimator = utilities.angle_dd2dcm(angles, "collimator")
        _, gantry = utilities.angle_dd2dcm(angles, "gantry")

        assert collimator == expected
        assert gantry == _opposite(expected)


@pytest.mark.parametrize("dtype", [np.int16, np.int32, np.float32])
def test_angles_of_a_narrow_type_do_not_overflow(dtype):
    # 180 and 183 degrees are on one side of 180: the 3 degree turn increases
    # the angle. Their difference is taken in floating point.
    angles = np.array([180, 183], dtype=dtype)

    _, gantry = utilities.angle_dd2dcm(angles, "gantry")
    _, collimator = utilities.angle_dd2dcm(angles, "collimator")

    assert gantry == ["CW", "NONE"]
    assert collimator == ["CC", "NONE"]


def test_an_unknown_device_is_refused():
    with pytest.raises(ValueError, match="gantry"):
        utilities.angle_dd2dcm([0.0, 1.0], "table")


@pytest.mark.parametrize(
    "angles, expected",
    [
        # A step from or to 0 is never a turn across 180 degrees.
        ([0, 179], ["CW", "NONE"]),
        ([-179, 0], ["CW", "NONE"]),
        ([179, 0], ["CC", "NONE"]),
        ([0, -179], ["CC", "NONE"]),
        # Across 180 degrees, the short turn.
        ([179, -179], ["CW", "NONE"]),
        ([-179, 179], ["CC", "NONE"]),
    ],
)
def test_the_gantry_direction_at_zero_and_across_180(angles, expected):
    _, gantry = utilities.angle_dd2dcm(angles, "gantry")

    assert gantry == expected
