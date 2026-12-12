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
    expected = pymedphys.metersetmap.calculate(
        *inputs, grid_resolution=spacing, **options
    )
    coords = pymedphys.metersetmap.grid(grid_resolution=spacing, **options)

    result = pymedphys.metersetmap.calculate_grid(*inputs, spacing=spacing, **options)

    assert result.dims == ("jaw", "mlc")
    assert result.coordinate_system is None
    for name in result.dims:
        np.testing.assert_array_equal(result.coords[name], coords[name])
    np.testing.assert_array_equal(result.values, expected)
    assert result.values.shape[0] != result.values.shape[1]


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
        np.testing.assert_array_equal(named.collections[0].get_array(), values)
    finally:
        plt.close(figure)


@pytest.mark.parametrize(
    "option,value,error",
    [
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
    options["grid_resolution"] = options.pop("spacing")
    with pytest.raises(error):
        pymedphys.metersetmap.calculate(*args, **options)
    with pytest.raises(error):
        pymedphys.metersetmap.grid(**options)
