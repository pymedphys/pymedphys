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
from pymedphys._utilities.constants.mlctypes import A_LEAF_TYPE, AGILITY, BRAINLAB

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
    named = pmp_metersetmap.calculate_grid(
        [0, 3, 3, 10],
        [[open_leaf], [open_leaf], [closed_leaf], [closed_leaf]],
        [open_jaw, open_jaw, closed_jaw, closed_jaw],
        **geometry,
    )
    np.testing.assert_array_equal(named.values, expected)


@pytest.mark.parametrize("dtype", [np.int8, np.float64])
def test_sweeping_leaf_exposes_the_centre_for_half_the_interval(dtype):
    # Left edge moves from -100 to +100 mm, with right edge fixed at +100.
    # The mean width is 100 mm and jaw height is 2 mm. At 1 mm spacing
    # and 100 MU the integral is 20,000 MU mm**2.
    mlc = np.array([[[100, 100]], [[-100, 100]]], dtype=dtype)
    jaw = [[1, 1], [1, 1]]
    options = dict(leaf_pair_widths=(2,), max_leaf_gap=200)
    grid = pmp_metersetmap.calculate_grid([0, 100], mlc, jaw, spacing=1, **options)
    values = pmp_metersetmap.calculate([0, 100], mlc, jaw, grid_resolution=1, **options)
    np.testing.assert_array_equal(grid.values, values)
    np.testing.assert_allclose(grid.sel(mlc=0).values[1:-1], [50, 50])
    assert np.sum(values) == pytest.approx(20_000)
    coords, partial = calc_single_control_point(
        mlc, jaw, delivered_mu=100, leaf_pair_widths=(2,)
    )
    assert np.sum(partial) == pytest.approx(20_000)
    assert np.max(partial[:, coords["mlc"] == 0]) == pytest.approx(50)


def test_unsigned_closing_motion_integrates_the_correct_aperture():
    # Width and height both decrease from 4 mm to 2 mm at the same rate.
    # Full coverage at the centre is independent of the time discretisation.
    mlc = np.array([[[2, 2]], [[1, 1]]], dtype=np.uint8)
    jaw = np.array([[2, 2], [1, 1]], dtype=np.uint8)
    options = dict(leaf_pair_widths=(4,), max_leaf_gap=4)
    grid = pmp_metersetmap.calculate_grid([0, 100], mlc, jaw, spacing=1, **options)
    values = pmp_metersetmap.calculate([0, 100], mlc, jaw, grid_resolution=1, **options)
    np.testing.assert_array_equal(grid.values, values)
    np.testing.assert_array_equal(grid.sel(mlc=0).values[2:4], [100, 100])
    # Ten samples including both ends, with side length 4 - 2*i/9.
    expected = sum((4 - 2 * i / 9) ** 2 for i in range(10)) * 10
    assert np.sum(values) == pytest.approx(expected)


@pytest.mark.parametrize(
    "leaf_pair_widths, grid_resolution",
    [
        pytest.param((10, 5, 5, 10), 1, id="10-5-5-10mm-pairs"),
        pytest.param(A_LEAF_TYPE, 1, id="A_LEAF_TYPE-1mm-grid"),
        pytest.param(A_LEAF_TYPE, 0.5, id="A_LEAF_TYPE-0.5mm-grid"),
        pytest.param(BRAINLAB, 0.5, id="BRAINLAB-0.5mm-grid"),
        # The leaf pairs that the MetersetMap GUI app uses
        pytest.param((10,) + (5,) * 78 + (10,), 1, id="gui-app-1mm-grid"),
        pytest.param(AGILITY, 1, id="AGILITY-1mm-grid"),
    ],
)
@pytest.mark.parametrize(
    "lower_half_closed", [False, True], ids=["open-field", "lower-half-closed"]
)
def test_rows_take_the_leaf_pair_that_contains_them(
    leaf_pair_widths, grid_resolution, lower_half_closed
):
    """Rows beside a change in leaf width take their own leaf pair's opening.

    Every other leaf pair is open from x = -10 to 10 mm and the rest are
    closed, so a row given a neighbouring pair's opening is wrong by the
    full MU.
    """
    widths = np.array(leaf_pair_widths, dtype=float)
    # The leaf pairs lie edge to edge along the jaw direction, centred on
    # the isocentre, with the first pair at the most negative position.
    pair_edges = np.concatenate([[0], np.cumsum(widths)]) - np.sum(widths) / 2
    pair_is_open = np.arange(len(widths)) % 2 == 0

    leaf_positions = np.zeros((len(widths), 2))
    leaf_positions[pair_is_open] = 10
    mlc = [leaf_positions, leaf_positions]

    # Both jaw edges are leaf pair edges, and so row edges: y = 0 is a pair
    # edge in each of these layouts. Every row is inside or outside the field.
    lower_jaw_edge = 0 if lower_half_closed else pair_edges[0]
    upper_jaw_edge = pair_edges[-1]
    jaw = [[-lower_jaw_edge, upper_jaw_edge]] * 2

    grid, metersetmap = calc_single_control_point(
        mlc, jaw, leaf_pair_widths=leaf_pair_widths, grid_resolution=grid_resolution
    )

    options = dict(leaf_pair_widths=leaf_pair_widths, max_leaf_gap=20)
    named = pmp_metersetmap.calculate_grid(
        [0, 1], mlc, jaw, spacing=grid_resolution, **options
    )
    legacy = pmp_metersetmap.calculate(
        [0, 1], mlc, jaw, grid_resolution=grid_resolution, **options
    )
    np.testing.assert_array_equal(named.values, legacy)
    for coords, values in ((grid, metersetmap), (named.coords, named.values)):
        y = coords["jaw"]
        row_in_open_pair = np.zeros(len(y), dtype=bool)
        for lower, upper, is_open in zip(pair_edges[:-1], pair_edges[1:], pair_is_open):
            if is_open:
                row_in_open_pair |= (y > lower) & (y < upper)
        row_in_field = (y > lower_jaw_edge) & (y < upper_jaw_edge)

        x = coords["mlc"]
        half_pixel = grid_resolution / 2
        # The fraction of each pixel's width between the open leaf tips
        open_fraction = np.clip(
            (np.minimum(x + half_pixel, 10) - np.maximum(x - half_pixel, -10))
            / grid_resolution,
            0,
            1,
        )
        expected = np.outer(row_in_open_pair & row_in_field, open_fraction)

        rows_differing = y[~np.all(np.isclose(values, expected), axis=1)]
        assert rows_differing.tolist() == []


def test_partially_covered_cell_entirely_inside_the_outer_wide_leaf_pair():
    # Outer strip y=5..15 mm, opening x=-2..2 mm. The lower jaw at
    # 5.25 mm uncovers 0.75 mm of the cell from 5 to 6 mm.
    leaves = [[0, 0], [0, 0], [0, 0], [2, 2]]
    geometry = dict(leaf_pair_widths=(10, 5, 5, 10), max_leaf_gap=4)
    inputs = ([0, 10], [leaves, leaves], [[-5.25, 15]] * 2)
    grid = pmp_metersetmap.calculate_grid(*inputs, spacing=1, **geometry)
    legacy = pmp_metersetmap.calculate(*inputs, grid_resolution=1, **geometry)
    np.testing.assert_array_equal(grid.values, legacy)
    assert grid.sel(jaw=5.5, mlc=0).values.item() == 7.5
