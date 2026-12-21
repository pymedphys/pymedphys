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

import inspect
import sys
import warnings

from pymedphys._imports import numpy as np
from pymedphys._imports import pytest

import pymedphys
from pymedphys._metersetmap.metersetmap import calc_metersetmap_return_grid
from pymedphys._trf.decode import constants, delivery as trf_delivery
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
    np.testing.assert_array_equal(maps[0].values + maps[1].values, whole.values)
    # Both fields are open over the cell centred on jaw -0.5 and MLC 0 mm.
    assert whole.values[6, 20] == 32
    assert (maps[0].values[6, 20], maps[1].values[6, 20]) == (20, 12)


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


def test_trf_delivery_produces_a_named_map(monkeypatch):
    # Exercise the path from a decoded TRF table, without reading a file.
    table = {
        "Step Dose/Actual Value (Mu)": [0, 7],
        constants.GANTRY_NAME: [0, 0],
        constants.COLLIMATOR_NAME: [0, 0],
    }
    for name in constants.Y1_LEAF_BANK_NAMES + constants.Y2_LEAF_BANK_NAMES:
        table[name] = [3, 3]
    for name in constants.JAW_NAMES:
        table[name] = [2, 2]
    monkeypatch.setattr(trf_delivery, "read_trf", lambda _: (None, table))

    delivery = pymedphys.Delivery.from_trf("example.trf")
    field = delivery.metersetmap_grid()
    assert field.dims == ("jaw", "mlc")
    # A 6 mm by 4 mm static opening, with leaf edges through cell centres.
    assert field.values[200, 200] == 7
    assert field.values[200, 203] == 3.5
    assert field.values[203, 200] == 0


@pytest.mark.parametrize("options", [{"spacing": 2}, {"grid_resolution": 2}])
def test_display_single_cell_uses_supplied_width(options):
    plt = pytest.importorskip("matplotlib.pyplot")
    field = pymedphys.Grid(
        np.arange(6).reshape(2, 3), {"jaw": [-3, -1], "mlc": [4, 6, 8]}
    )
    cell = field.isel(jaw=slice(1, 2), mlc=slice(2, 3))
    with pytest.raises(ValueError, match="spacing"):
        pymedphys.metersetmap.display(cell)

    figure, axes = plt.subplots()
    try:
        pymedphys.metersetmap.display(cell, **options)
        plotted = axes.collections[0]
        np.testing.assert_array_equal(plotted.get_array(), [[5]])
        np.testing.assert_array_equal(
            plotted.get_coordinates(), [[[7, -2], [9, -2]], [[7, 0], [9, 0]]]
        )
        assert axes.yaxis_inverted()
    finally:
        plt.close(figure)


@pytest.mark.parametrize("previous", [None, 1, 2])
def test_display_refuses_both_spacing_arguments(previous):
    field = pymedphys.Grid([[1]], {"jaw": [1], "mlc": [2]})
    display = pymedphys.metersetmap.display
    with pytest.raises(TypeError, match="spacing and grid_resolution"):
        display(field, spacing=1, grid_resolution=previous)
    with pytest.raises(TypeError, match="spacing and grid_resolution"):
        display(field, None, previous, spacing=1)


def test_display_checks_explicit_spacing_against_every_interval():
    uneven = pymedphys.Grid(np.zeros((2, 3)), {"jaw": [0, 1], "mlc": [0, 1, 3]})
    uniform = pymedphys.Grid(np.zeros((2, 3)), {"jaw": [0, 2], "mlc": [0, 2, 4]})
    for field in (uneven, uniform):
        with pytest.raises(ValueError, match="common"):
            pymedphys.metersetmap.display(field, spacing=1)
    with pytest.raises(TypeError, match="Grid"):
        pymedphys.metersetmap.display(uniform.coords, uniform.values, spacing=2)


@pytest.mark.parametrize("max_leaf_gap", [12, 40])
def test_legacy_meshgrids_keep_mlc_horizontal_and_jaw_vertical(max_leaf_gap):
    # Both a square and a rectangular map with asymmetric apertures.
    widths = (3, 4, 4)
    mlc = np.full((2, 3, 2), [4, 3])
    jaw = np.full((2, 2), [2, 3])
    xx, yy, values = calc_metersetmap_return_grid(
        [0, 12], mlc, jaw, max_leaf_gap=max_leaf_gap, leaf_pair_widths=widths
    )
    half_gap = max_leaf_gap // 2
    shape = (13, max_leaf_gap + 1)
    np.testing.assert_array_equal(
        xx, np.broadcast_to(np.arange(-half_gap, half_gap + 1), shape)
    )
    np.testing.assert_array_equal(yy, np.broadcast_to(np.arange(-6, 7)[:, None], shape))
    # The cell at (-4, 3) mm is half open in both directions. The cell
    # at (3, -4) mm lies outside the jaw opening.
    assert values[9, half_gap - 4] == 3
    assert values[2, half_gap + 3] == 0


@pytest.mark.parametrize("name", ["calculate", "grid", "display"])
def test_mudensity_alias_leaves_the_live_function_intact(name):
    active = getattr(pymedphys.metersetmap, name)
    legacy = getattr(pymedphys.mudensity, name)
    assert active.__name__ == active.__qualname__
    assert legacy.__name__ == f"pymedphys.mudensity.{name}"
    assert inspect.signature(active) == inspect.signature(legacy)
    assert inspect.unwrap(active) is inspect.unwrap(legacy)


def test_only_mudensity_calls_warn():
    delivery = _delivery((4, 4, 4))
    geometry = dict(max_leaf_gap=40, leaf_pair_widths=(4, 4, 4))
    args = (delivery.mu, delivery.mlc, delivery.jaw)
    with warnings.catch_warnings():
        warnings.simplefilter("error", DeprecationWarning)
        coords = pymedphys.metersetmap.grid(**geometry)
        values = pymedphys.metersetmap.calculate(*args, **geometry)

    with pytest.warns(DeprecationWarning, match=r"pymedphys\.mudensity\.grid"):
        legacy_coords = pymedphys.mudensity.grid(**geometry)
    with pytest.warns(DeprecationWarning, match=r"pymedphys\.mudensity\.calculate"):
        legacy_values = pymedphys.mudensity.calculate(*args, **geometry)
    for dim in ("jaw", "mlc"):
        np.testing.assert_array_equal(legacy_coords[dim], coords[dim])
    np.testing.assert_array_equal(legacy_values, values)


def test_only_mudensity_display_warns():
    plt = pytest.importorskip("matplotlib.pyplot")
    field = pymedphys.Grid(
        np.arange(6).reshape(2, 3), {"jaw": [0, 1], "mlc": [0, 1, 2]}
    )
    figure, (active, legacy) = plt.subplots(ncols=2)
    try:
        plt.sca(active)
        with warnings.catch_warnings():
            warnings.simplefilter("error", DeprecationWarning)
            pymedphys.metersetmap.display(field)
        plt.sca(legacy)
        with pytest.warns(DeprecationWarning, match=r"pymedphys\.mudensity\.display"):
            pymedphys.mudensity.display(field)
        np.testing.assert_array_equal(
            legacy.collections[0].get_array(), active.collections[0].get_array()
        )
    finally:
        plt.close(figure)


def _moving_cell(**changes):
    # The perpendicular open fractions are t and 1-t at the centre.
    inputs = dict(
        mu=[0, 60],
        mlc=[[[0.5, -0.5]], [[0.5, 0.5]]],
        jaw=[[0.5, 0.5], [0.5, -0.5]],
        max_leaf_gap=4,
        leaf_pair_widths=[1],
    )
    return pymedphys.metersetmap.calculate_grid(**(inputs | changes))


@pytest.mark.parametrize("steps", [0, -1, 10.5, True, np.timedelta64(7, "ns")])
def test_step_count_is_a_positive_integer(steps):
    with pytest.raises((TypeError, ValueError), match="min_step_per_pixel"):
        _moving_cell(min_step_per_pixel=steps)


def test_no_silent_conversion_of_time_or_missing_leaf_positions():
    with pytest.raises(TypeError, match="Monitor units"):
        _moving_cell(mu=np.array([0, 60], dtype="timedelta64[s]"))
    with pytest.raises(TypeError, match="MLC"):
        _moving_cell(mlc=[np.ma.array([[0.5, -0.5]], mask=[[0, 1]]), [[0.5, 0.5]]])


@pytest.mark.parametrize("steps", [10, 100, 1000])
def test_perpendicular_motion_converges_to_ten_mu(steps):
    # 60 times the integral of t(1-t) is 10. Averaging j/(N-1)*(1-j/(N-1))
    # over j = 0,...,N-1 underestimates it by 10/(N-1) MU.
    value = _moving_cell(min_step_per_pixel=steps).values[1, 2]
    assert value == pytest.approx(
        10 - 10 / (steps - 1), abs=60 * steps * sys.float_info.epsilon, rel=0
    )
