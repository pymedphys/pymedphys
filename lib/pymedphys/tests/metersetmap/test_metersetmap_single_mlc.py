# Copyright (C) 2026 Marchant Van der Walt
# Copyright (C) 2018 Simon Biggs

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.


# pylint: disable=C0103,C1801


"""Testing of a single mlc pair."""

from pymedphys._imports import numpy as np

from pymedphys._metersetmap.metersetmap import single_mlc_pair


def test_minimal_variance_with_resolution():
    mlc_left = (-2.3, 3.1)
    mlc_right = (0, 7.7)

    x_coarse, metersetmap_coarse = single_mlc_pair(mlc_left, mlc_right, 1)
    x_fine, metersetmap_fine = single_mlc_pair(mlc_left, mlc_right, 0.01)

    reference = np.argmin(np.abs(x_fine[None, :] - x_coarse[:, None]), axis=0)

    average_metersetmap_fine = []
    for i in range(2, len(x_coarse) - 2):
        average_metersetmap_fine.append(np.mean(metersetmap_fine[reference == i]))

    average_metersetmap_fine = np.array(average_metersetmap_fine)

    assert np.allclose(average_metersetmap_fine, metersetmap_coarse[2:-2], 0.1)


def test_stationary_partial_occlusion():
    _, metersetmap = single_mlc_pair((-1, -1), (2.7, 2.7), 1)

    assert np.allclose(metersetmap, [0.5, 1, 1, 1, 0.2])


def test_large_travel():
    x, metersetmap = single_mlc_pair((-400, 400), (400, 400))

    linear = (x + 400) / 800
    linear[-1] = 0.5

    assert np.allclose(linear, metersetmap, atol=0.001)


def test_tips_crossing_during_a_control_point():
    """Tips that cross while moving close a pixel but do not subtract from it."""
    # The left tip moves from x = -1 to 1 mm while the right tip stays at
    # x = 0, so the tips overlap for the second half of the control point.
    # The pixel from -1.5 to -0.5 mm starts half open and closes linearly a
    # quarter of the way through: a mean open fraction of 0.5 / 2 / 4. The
    # pixel from -0.5 to 0.5 mm stays half open for the first quarter, closes
    # linearly by halfway and stays closed while the tips overlap:
    # 0.5 / 4 + 0.5 / 2 / 4.
    x, metersetmap = single_mlc_pair((-1, 1), (0, 0), min_step_per_pixel=1000)

    assert np.allclose(x, [-1, 0])
    assert np.allclose(metersetmap, [0.0625, 0.1875], atol=0.001)
