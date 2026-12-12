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


"""Named MetersetMaps follow the geometry used to calculate their values."""

from pymedphys._imports import numpy as np
from pymedphys._imports import pytest

import pymedphys
from pymedphys._utilities.constants import A_LEAF_TYPE


def _delivery(leaf_pair_widths):
    mlc = np.empty((4, len(leaf_pair_widths), 2))
    mlc[0:2] = (4.0, 3.0)
    mlc[2:4] = (9.0, 5.0)
    jaws = [(3.0, 4.0)] * 4
    return pymedphys.Delivery(
        [0.0, 12.0, 12.0, 32.0], [15.0, 15.0, 90.0, 90.0], [0.0] * 4, mlc, jaws
    )


@pytest.mark.parametrize("spacing,max_leaf_gap", [(1, 400), (2, 40)])
def test_metersetmap_grid_uses_the_calculation_coordinates(spacing, max_leaf_gap):
    widths = (4, 4, 4) if max_leaf_gap == 40 else (10,) + (5,) * 78 + (10,)
    delivery = _delivery(widths)
    inputs = (delivery.monitor_units, delivery.mlc, delivery.jaw)
    options = {"max_leaf_gap": max_leaf_gap, "leaf_pair_widths": widths}

    # One extra jaw row lies beyond each end of the leaf bank. The MLC
    # centres include both ends of the specified gap.
    edge = sum(widths) / 2
    jaw = np.arange(-edge - spacing / 2, edge + spacing, spacing)
    mlc = np.arange(-max_leaf_gap / 2, max_leaf_gap / 2 + spacing, spacing)

    def fraction_open(centres, low, high):
        left = np.maximum(centres - spacing / 2, low)
        right = np.minimum(centres + spacing / 2, high)
        return np.maximum(0, right - left) / spacing

    # Both static fields share jaws. Weight the fraction of each cell
    # inside the rectangular apertures by the MU delivered to each field.
    expected = np.outer(
        fraction_open(jaw, -3, 4),
        12 * fraction_open(mlc, -4, 3) + 20 * fraction_open(mlc, -9, 5),
    )

    result = pymedphys.metersetmap.calculate_grid(*inputs, spacing=spacing, **options)

    assert result.dims == ("jaw", "mlc")
    assert result.coordinate_system is None
    coords = pymedphys.metersetmap.grid(grid_resolution=spacing, **options)
    for actual in (result.coords, coords):
        np.testing.assert_array_equal(actual["jaw"], jaw)
        np.testing.assert_array_equal(actual["mlc"], mlc)
    np.testing.assert_array_equal(result.values, expected)
    legacy = pymedphys.metersetmap.calculate(
        *inputs, grid_resolution=spacing, **options
    )
    np.testing.assert_array_equal(legacy, expected)


def test_delivery_metersetmap_grid_preserves_requested_angle_order():
    widths = (4, 4, 4)
    delivery = _delivery(widths)
    options = {"max_leaf_gap": 40, "leaf_pair_widths": widths}
    expected = delivery.metersetmap(
        gantry_angles=(90, 15), output_always_list=True, **options
    )

    maps = delivery.metersetmap_grid(gantry_angles=(90, 15), **options)
    single_beam = pymedphys.Delivery(*(component[:2] for component in delivery))
    singleton = single_beam.metersetmap_grid(gantry_angles=(15,), **options)
    whole = delivery.metersetmap_grid(**options)

    assert isinstance(maps, tuple) and len(maps) == 2
    assert isinstance(singleton, tuple) and len(singleton) == 1
    for result, array in zip(maps, expected, strict=True):
        np.testing.assert_array_equal(result.values, array)
    np.testing.assert_array_equal(singleton[0].values, expected[1])
    np.testing.assert_array_equal(whole.values, delivery.metersetmap(**options))


def test_display_follows_named_coordinates_in_a_reversed_transposed_grid():
    plt = pytest.importorskip("matplotlib.pyplot")
    values = np.arange(15).reshape(3, 5)
    coords = {"jaw": np.arange(-1.0, 2.0), "mlc": np.arange(-2.0, 3.0)}
    grid = pymedphys.Grid(
        values[::-1], {"jaw": coords["jaw"][::-1], "mlc": coords["mlc"]}
    )
    figure, (legacy, named) = plt.subplots(ncols=2)
    try:
        plt.sca(legacy)
        pymedphys.metersetmap.display(coords, values)
        plt.sca(named)
        pymedphys.metersetmap.display(grid.transpose("mlc", "jaw"))
        np.testing.assert_array_equal(
            named.collections[0].get_coordinates(),
            legacy.collections[0].get_coordinates(),
        )
        edges = named.collections[0].get_coordinates()
        np.testing.assert_equal(edges[0, :, 0], np.arange(-2.5, 3))
        np.testing.assert_equal(edges[:, 0, 1], np.arange(-1.5, 2))
        np.testing.assert_array_equal(named.collections[0].get_array(), values)
    finally:
        plt.close(figure)


@pytest.mark.parametrize(
    "option,value,error",
    [
        ("spacing", np.timedelta64(1, "ns"), TypeError),
        ("max_leaf_gap", np.timedelta64(40, "ns"), TypeError),
        ("leaf_pair_widths", (4, np.timedelta64(4, "ns"), 4), TypeError),
        ("spacing", True, TypeError),
        ("spacing", np.bool_(False), TypeError),
        ("spacing", 0, ValueError),
        ("spacing", -1, ValueError),
        ("spacing", np.nan, ValueError),
        ("spacing", np.inf, ValueError),
        ("max_leaf_gap", 41, ValueError),
        ("max_leaf_gap", False, TypeError),
        ("max_leaf_gap", np.inf, ValueError),
        ("leaf_pair_widths", (), ValueError),
        ("leaf_pair_widths", (4, True, 4), TypeError),
        ("leaf_pair_widths", (4, 0, 4), ValueError),
        ("leaf_pair_widths", (4, 4.5, 4), ValueError),
        ("leaf_pair_widths", (4, np.nan, 4), ValueError),
    ],
)
def test_grid_and_array_interfaces_reject_invalid_geometry(option, value, error):
    delivery = _delivery((4, 4, 4))
    args = (delivery.monitor_units, delivery.mlc, delivery.jaw)
    options = dict(max_leaf_gap=40, spacing=1, leaf_pair_widths=(4, 4, 4))
    options[option] = value
    with pytest.raises(error):
        pymedphys.metersetmap.calculate_grid(*args, **options)
    with pytest.raises(error):
        delivery.metersetmap_grid(**options)
    legacy = dict(
        grid_resolution=options["spacing"],
        max_leaf_gap=options["max_leaf_gap"],
        leaf_pair_widths=options["leaf_pair_widths"],
    )
    with pytest.raises(error):
        pymedphys.metersetmap.calculate(*args, **legacy)
    with pytest.raises(error):
        pymedphys.metersetmap.grid(**legacy)


@pytest.mark.parametrize("widths", [(4, 4, 4), (4, 4, 4, 4, 4)])
def test_each_mlc_pair_needs_a_width(widths):
    args = ([0, 10], np.full((2, 4, 2), 3.0), np.full((2, 2), 5.0))
    for calculate in (
        pymedphys.metersetmap.calculate,
        pymedphys.metersetmap.calculate_grid,
    ):
        with pytest.raises(ValueError, match="one width"):
            calculate(*args, leaf_pair_widths=widths, max_leaf_gap=40)


def test_decimal_spacing_includes_both_endpoints_once():
    result = pymedphys.metersetmap.calculate_grid(
        [0, 10],
        np.full((2, 2, 2), 0.2),
        np.full((2, 2), 0.2),
        max_leaf_gap=0.6,
        spacing=0.1,
        leaf_pair_widths=(0.3, 0.3),
    )
    np.testing.assert_allclose(result.coords["mlc"], np.arange(-3, 4) / 10)
    np.testing.assert_allclose(result.coords["jaw"], np.arange(-3.5, 4) / 10)
    assert result.values[3, 3] == 10
    for gap, width in [(0.60000001, 0.3), (0.6, 0.30000001)]:
        with pytest.raises(ValueError):
            pymedphys.metersetmap.grid(
                max_leaf_gap=gap, grid_resolution=0.1, leaf_pair_widths=(width,)
            )


def test_decimal_jaw_at_outer_leaf_edge():
    # A 0.4 mm by 0.9 mm aperture covers nine rows and four cell widths.
    # The two columns centred on the MLC edges are half open.
    mlc = np.full((2, 3, 2), 0.2)
    jaw = np.full((2, 2), 0.45)
    options = dict(max_leaf_gap=0.6, leaf_pair_widths=(0.3,) * 3)
    expected = np.zeros((11, 7))
    expected[1:-1] = [0, 5, 10, 10, 10, 5, 0]
    grid = pymedphys.metersetmap.calculate_grid(
        [0, 10], mlc, jaw, spacing=0.1, **options
    )
    array = pymedphys.metersetmap.calculate(
        [0, 10], mlc, jaw, grid_resolution=0.1, **options
    )
    np.testing.assert_allclose(grid.values, expected, rtol=0, atol=3e-14)
    np.testing.assert_allclose(array, expected, rtol=0, atol=3e-14)
    np.testing.assert_array_equal(jaw, 0.45)

    jaw[1, 0] = 0.451
    with pytest.raises(ValueError, match="jaw"):
        pymedphys.metersetmap.calculate_grid([0, 10], mlc, jaw, spacing=0.1, **options)


def test_display_rejects_unequal_spacing():
    grid = pymedphys.Grid(np.zeros((2, 2)), {"jaw": [0, 1], "mlc": [0, 1.000001]})
    with pytest.raises(ValueError, match="common"):
        pymedphys.metersetmap.display(grid)


@pytest.mark.parametrize("method", ["metersetmap", "metersetmap_grid"])
def test_angle_selection_cannot_drop_a_beam_on_interval(method):
    def split(mu):
        delivery = pymedphys.Delivery(
            mu, [0, 2, 4, 6], [0] * 4, np.full((4, 3, 2), 3.0), np.full((4, 2), 5.0)
        )
        return getattr(delivery, method)(
            gantry_angles=(0, 6), leaf_pair_widths=(4, 4, 4), max_leaf_gap=40
        )

    with pytest.raises(ValueError, match="MU"):
        split([0, 10, 20, 30])
    maps = split([0, 10, 10, 30])
    assert len(maps) == 2
    for item, expected in zip(maps, (10, 20), strict=True):
        values = item.values if isinstance(item, pymedphys.Grid) else item
        assert values[6, 20] == expected


@pytest.mark.parametrize(
    "widths,open_pair,low,high",
    [
        ((10, 5, 5, 10), 0, -15, -5),
        ((10, 5, 5, 10), 1, -5, 0),
        ((10, 5, 5, 10), 2, 0, 5),
        ((10, 5, 5, 10), 3, 5, 15),
        (A_LEAF_TYPE, 9, -110, -100),
        (A_LEAF_TYPE, 10, -100, -95),
        (A_LEAF_TYPE, 49, 95, 100),
        (A_LEAF_TYPE, 50, 100, 110),
    ],
)
def test_static_aperture_follows_physical_leaf_edges(widths, open_pair, low, high):
    mlc = np.zeros((2, len(widths), 2))
    mlc[:, open_pair, :] = 3
    extent = sum(widths) / 2
    args = ([0, 10], mlc, np.full((2, 2), extent))
    opts = dict(max_leaf_gap=40, leaf_pair_widths=widths)
    grid = pymedphys.metersetmap.calculate_grid(*args, **opts)
    centres = np.arange(-extent - 0.5, extent + 1)
    np.testing.assert_array_equal(grid.coords["jaw"], centres)
    np.testing.assert_array_equal(grid.coords["mlc"], np.arange(-20, 21))
    expected = np.where((centres > low) & (centres < high), 10, 0)
    np.testing.assert_array_equal(grid.values[:, 20], expected)
    legacy = pymedphys.metersetmap.calculate(*args, **opts)
    np.testing.assert_array_equal(legacy[:, 20], expected)
