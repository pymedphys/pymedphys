# Copyright (C) 2026 Matthew Jennings
# Copyright (C) 2026 Marchant Van der Walt

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Conversion of IEC 61217 angles, from 0 up to 360, to bipolar angles.

A bipolar angle lies between -180 and 180: an IEC angle above 180 becomes the
angle minus 360, and an IEC angle of exactly 180 becomes 180 or -180, taking
its sign from its nearest neighbour at another angle. Its magnitude stays 180:
a nearest neighbour at 0 gives no sign, and the angle stays 180.
"""

from pymedphys._imports import numpy as np
from pymedphys._imports import pytest

import pymedphys
from pymedphys._utilities.transforms import convert_IEC_angle_to_bipolar


@pytest.mark.parametrize(
    "iec, bipolar",
    [
        ([350.0, 10.0], [-10.0, 10.0]),
        ([176.0, 178.0, 180.0], [176.0, 178.0, 180.0]),
        ([180.0, 182.0, 184.0], [-180.0, -178.0, -176.0]),
        ([180.0, 180.0], [180.0, 180.0]),
        # A nearest neighbour at 0 gives no sign, so 180 stays 180. It became 0.
        ([0.0, 180.0], [0.0, 180.0]),
        ([180.0, 0.0], [180.0, 0.0]),
        ([180.0, 360.0], [180.0, 0.0]),
        ([180.0, 180.0, 0.0], [180.0, 180.0, 0.0]),
    ],
)
def test_convert_iec_angle_to_bipolar(iec, bipolar):
    converted = convert_IEC_angle_to_bipolar(np.array(iec))

    assert np.array_equal(converted, bipolar)


@pytest.mark.parametrize(
    "iec",
    [
        [170.0, 180.0, 190.0],
        # Two nearest neighbours at the same distance, one at 0 and one not,
        # leave the angle ambiguous, as before.
        [90.0, 180.0, 0.0],
        [0.0, 180.0, 270.0],
        [0.0, 180.0, 180.0, 180.0, 90.0],
    ],
)
def test_ambiguous_angles_raise(iec):
    with pytest.raises(ValueError, match="180 or"):
        convert_IEC_angle_to_bipolar(np.array(iec))


def _static_tel_segment(gantry, monitor_units):
    leaf_rows = "\n".join([",".join(["0.00"] * 10)] * 16)
    flag_rows = "\n".join([",".join(["2"] * 6)] * 13)

    return "\n".join(
        [
            leaf_rows,
            flag_rows,
            "2,2",
            f"0.0,{gantry:.1f}",
            "0.0",
            "0.0,0.0,0.0,0.0",
            f"{monitor_units:.1f},0.0,0.0,0.0",
            "0.0,10.0,0.0,0.0",
        ]
    )


def test_monaco_beam_at_180_after_one_at_0(tmp_path):
    # Monaco's static beams are converted together, so the second beam of this
    # AP/PA pair, whose nearest segment at another angle is in the beam at 0,
    # read as 0.
    tel_path = tmp_path / "tel.1"
    tel_path.write_text(
        "\n".join([_static_tel_segment(0.0, 50.0), _static_tel_segment(180.0, 50.0)]),
        encoding="utf-8",
    )

    delivery = pymedphys.Delivery.from_monaco(tel_path)

    assert np.array_equal(delivery.gantry, [0.0, 0.0, 180.0, 180.0])


def test_unsigned_integer_angles_are_converted_before_subtraction():
    angles = np.array([0, 180, 180, 360], dtype=np.uint16)
    np.testing.assert_array_equal(
        convert_IEC_angle_to_bipolar(angles), [0, 180, 180, 0]
    )
    np.testing.assert_array_equal(angles, [0, 180, 180, 360])
