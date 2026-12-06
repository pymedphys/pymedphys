# Copyright (C) 2026 Matthew Jennings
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


"""Regression testing of the single control point function."""

from pymedphys import metersetmap as pmp_metersetmap
from pymedphys._imports import numpy as np
from pymedphys._imports import pytest

from pymedphys._metersetmap.metersetmap import calc_single_control_point

MLC = [[[1, 1], [2, 2]], [[2, 2], [3, 3]]]
JAW = [[1.5, 1.2], [1.5, 1.2]]
LEAF_PAIR_WIDTHS = [2, 2]

REFERENCE_METERSETMAP = [
    [0.0, 0.07, 0.43, 0.5, 0.43, 0.07, 0.0],
    [0.0, 0.14, 0.86, 1.0, 0.86, 0.14, 0.0],
    [0.14, 0.86, 1.0, 1.0, 1.0, 0.86, 0.14],
    [0.03, 0.17, 0.2, 0.2, 0.2, 0.17, 0.03],
]

# Three 5 mm leaf pairs centred at y = -5, 0 and 5 mm. The outer pairs are
# open from x = -5 to 5 mm. The middle pair is closed with its left tip at
# x = 1.2 mm and its right tip at x = 0.8 mm, so the tips overlap by 0.4 mm,
# as the logged positions of a closed pair can.
OVERLAPPING_TIPS = [[5, 5], [-1.2, 0.8], [5, 5]]
OVERLAPPING_TIPS_LEAF_PAIR_WIDTHS = [5, 5, 5]


def _open_fraction(pixel_centres, lower_edge, upper_edge):
    """Fraction of each 1 mm pixel that lies between the two edges."""
    open_length = np.minimum(pixel_centres + 0.5, upper_edge) - np.maximum(
        pixel_centres - 0.5, lower_edge
    )

    return np.maximum(open_length, 0)


def test_partial_jaws():
    """Partial jaw location should give a fractional result."""
    _, metersetmap = calc_single_control_point(
        MLC, JAW, leaf_pair_widths=LEAF_PAIR_WIDTHS
    )

    assert np.allclose(np.round(metersetmap, 2), REFERENCE_METERSETMAP)


def test_overlapping_leaf_tips_close_the_pair():
    """Leaf tips that overlap block their whole leaf pair.

    Every point along the pair is behind one leaf or the other, so none of
    the pair is open. The outer pairs are unaffected.
    """
    mlc = [OVERLAPPING_TIPS, OVERLAPPING_TIPS]
    jaw = [[7.5, 7.5], [7.5, 7.5]]

    grid, metersetmap = calc_single_control_point(
        mlc, jaw, leaf_pair_widths=OVERLAPPING_TIPS_LEAF_PAIR_WIDTHS
    )

    expected = (
        _open_fraction(grid["jaw"], -7.5, 7.5)[:, None]
        * _open_fraction(grid["mlc"], -5, 5)[None, :]
    )
    expected[np.abs(grid["jaw"]) < 2.5, :] = 0  # rows of the middle pair

    assert np.allclose(metersetmap, expected)


def test_overlapping_jaws_and_leaf_tips_let_nothing_through():
    """Jaws that overlap over leaf tips that overlap give zero.

    The open fractions of the jaws and of the leaves are multiplied, so where
    both overlap they must not both be negative and give a positive value.
    """
    mlc = [OVERLAPPING_TIPS, OVERLAPPING_TIPS]
    # The lower jaw's edge is at y = 1.2 mm and the upper jaw's edge is at
    # y = 0.8 mm, so the jaws overlap by 0.4 mm over the middle pair.
    jaw = [[-1.2, 0.8], [-1.2, 0.8]]

    _, metersetmap = calc_single_control_point(
        mlc, jaw, leaf_pair_widths=OVERLAPPING_TIPS_LEAF_PAIR_WIDTHS
    )

    assert metersetmap.size > 0
    assert np.all(metersetmap == 0)


@pytest.mark.parametrize(
    ("closed_leaf", "closed_jaw"),
    [
        pytest.param([1.5, 1.5], [-1.1, 0.9], id="empty-jaw-grid"),
        pytest.param([-0.6, 0.4], [2, 2], id="empty-mlc-grid"),
        pytest.param([1.5, 1.5], [-0.7, 0.3], id="jaws-cross-within-one-pixel"),
    ],
)
def test_closed_interval_preserves_the_full_map_and_open_interval_mu(
    closed_leaf, closed_jaw
):
    geometry = {"leaf_pair_widths": (4,), "max_leaf_gap": 8}
    open_leaf = [1.5, 1.5]
    open_jaw = [2, 2]

    closed_map = pmp_metersetmap.calculate(
        [0, 7],
        [[closed_leaf], [closed_leaf]],
        [closed_jaw, closed_jaw],
        **geometry,
    )
    mixed_map = pmp_metersetmap.calculate(
        [0, 3, 3, 10],
        [[open_leaf], [open_leaf], [closed_leaf], [closed_leaf]],
        [open_jaw, open_jaw, closed_jaw, closed_jaw],
        **geometry,
    )

    # The open aperture spans four 1 mm jaw rows and three 1 mm leaf columns.
    expected = np.zeros((6, 9))
    np.testing.assert_array_equal(closed_map, expected)
    expected[1:5, 3:6] = 3
    np.testing.assert_array_equal(mixed_map, expected)
