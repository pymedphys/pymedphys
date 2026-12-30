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
        ((30.5, 30.7), 0.0),
        ((-179, 180), 0.4),
        ((181, -180), 0.4),
        ((0, 359.8), 0.0),
        ((10, -540, 901), 0.4),
    ],
)
def test_gantry_tolerance_from_template_beam_angles(gantry_angles, expected):
    tolerance = utilities.gantry_tol_from_gantry_angles(gantry_angles)

    assert tolerance == pytest.approx(expected)


def test_gantry_tolerance_refuses_spacing_below_the_inclusive_boundary():
    with pytest.raises(ValueError, match="at least 0.2 degrees"):
        utilities.gantry_tol_from_gantry_angles((30.5, 30.699999))


@pytest.mark.parametrize(
    "angles, converted, gantry_direction, collimator_direction",
    [
        ([179.0, 181.0], ["179.0", "181.0"], "CW", "CC"),
        ([181.0, 179.0], ["181.0", "179.0"], "CC", "CW"),
        ([174.0, 181.0], ["174.0", "181.0"], "CW", "CC"),
        ([177.0, 179.0], ["177.0", "179.0"], "CW", "CC"),
        ([179.0, 177.0], ["179.0", "177.0"], "CC", "CW"),
        ([190.0, 380.0], ["190.0", "380.0"], "CW", "CC"),
        ([180.0, -180.0], ["180.0", "180.0"], "NONE", "NONE"),
    ],
)
def test_angles_with_a_continuous_path_use_the_device_viewpoint(
    angles, converted, gantry_direction, collimator_direction
):
    for device, direction in (
        ("gantry", gantry_direction),
        ("collimator", collimator_direction),
    ):
        angles_out, movement = utilities.angle_dd2dcm(angles, device)

        assert angles_out == converted
        assert movement == [direction, "NONE"]


@pytest.mark.parametrize("device", ["gantry", "collimator"])
@pytest.mark.parametrize(
    "angles", [[179, -179], [-179, 179], [174, -179], [-179, 174], [-170, 20]]
)
def test_signed_endpoints_cannot_establish_the_direction(angles, device):
    with pytest.raises(
        ValueError, match=f"Cannot determine the {device} rotation direction"
    ):
        utilities.angle_dd2dcm(angles, device)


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


def test_converting_negative_int8_angles_keeps_the_endpoints():
    angles, movement = utilities.angle_dd2dcm(np.array([-90, -89], dtype=np.int8))

    assert angles == ["270", "271"]
    assert movement == ["CW", "NONE"]


def test_large_unsigned_angle_cannot_be_cast_to_a_different_orientation():
    with pytest.raises(ValueError, match="exactly representable"):
        utilities.angle_dd2dcm(np.array([0, np.iinfo(np.uint64).max], dtype=np.uint64))
