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


def test_partial_jaws():
    """Partial jaw location should give a fractional result."""
    _, metersetmap = calc_single_control_point(
        MLC, JAW, leaf_pair_widths=LEAF_PAIR_WIDTHS
    )

    assert np.allclose(np.round(metersetmap, 2), REFERENCE_METERSETMAP)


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

    y = grid["jaw"]
    row_in_open_pair = np.zeros(len(y), dtype=bool)
    for lower, upper, is_open in zip(pair_edges[:-1], pair_edges[1:], pair_is_open):
        if is_open:
            row_in_open_pair |= (y > lower) & (y < upper)
    row_in_field = (y > lower_jaw_edge) & (y < upper_jaw_edge)

    x = grid["mlc"]
    half_pixel = grid_resolution / 2
    # The fraction of each pixel's width between the open leaf tips
    open_fraction = np.clip(
        (np.minimum(x + half_pixel, 10) - np.maximum(x - half_pixel, -10))
        / grid_resolution,
        0,
        1,
    )
    expected = np.outer(row_in_open_pair & row_in_field, open_fraction)

    rows_differing = y[~np.all(np.isclose(metersetmap, expected), axis=1)]
    assert rows_differing.tolist() == []
