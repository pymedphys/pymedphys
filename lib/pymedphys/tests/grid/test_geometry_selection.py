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

"""Geometry and selection by physical position."""

from pymedphys._imports import numpy as np
from pymedphys._imports import pytest

from pymedphys import Grid

from ._grid_fixtures import make_grid


def test_properties_describe_samples_and_preserve_fixed_bounds():
    source = make_grid()
    assert source.shape == (2, 3, 4)
    assert (source.ndim, source.size, source.dtype) == (3, 24, np.dtype("float64"))
    assert source.bounds == {"z": (-7.5, 2.5), "y": (40.0, 46.0), "x": (-6.0, 12.0)}
    assert source.spacing == {"z": 10.0, "y": None, "x": None}
    assert not source.is_uniform
    assert source.ascending().spacing == source.spacing
    assert source.transpose("x", "z", "y").bounds == source.bounds
    plane = source.isel(z=1, y=slice(1, 2), x=slice(0, 2))
    assert plane.spacing == {"y": None, "x": 3}
    assert plane.bounds["z"] == (2.5, 2.5)
    assert plane.is_uniform
    point = plane.isel(x=1, y=0)
    assert (point.shape, point.size, point.ndim) == ((), 1, 0)
    assert point.is_uniform and not point.spacing
    with pytest.raises(TypeError):
        point.bounds["z"] = (0, 1)
    with pytest.raises(TypeError):
        plane.spacing["y"] = 10


@pytest.mark.parametrize("offset,uniform", [(0.000009, True), (0.000011, False)])
def test_uniformity_uses_the_first_ascending_interval(offset, uniform):
    grid = Grid([1, 2, 3], {"u": [2 + offset, 1, 0]})
    assert grid.is_uniform is uniform
    assert grid.spacing == grid.ascending().spacing


def test_exact_and_nearest_selection_keep_the_actual_location():
    grid = make_grid()
    plane = grid.sel(z=2.5)
    assert np.shares_memory(grid.values, plane.values)
    for source in [grid, grid.ascending().transpose("x", "y", "z")]:
        # Both 3 and 9 are exactly 3 units from 6. Pick the lower coordinate.
        point = source.sel(z=2.5, x=6, y=43, method="nearest", tolerance=3)
        assert point.fixed_coords == {"z": 2.5, "x": 3, "y": 42.5}
        assert point.values.item() == grid.values[1, 1, 2]
        with pytest.raises(ValueError, match="tolerance"):
            source.sel(x=6, method="nearest", tolerance=2.99)
    assert plane.sel(z=2.5).fixed_coords == plane.fixed_coords
    with pytest.raises(ValueError, match="fixed"):
        plane.sel(z=2, method="nearest", tolerance=100)
    with pytest.raises(ValueError, match="outside"):
        grid.sel(x=13, method="nearest")
    with pytest.raises(ValueError, match="exact"):
        grid.sel(x=6)


def test_selection_accepts_names_that_collide_with_options():
    grid = Grid([[1, 2], [3, 4]], {"method": [0, 2], "tolerance": [1, 5]})
    point = grid.sel({"method": 1, "tolerance": 5}, method="nearest")
    assert point.values.item() == 2
    with pytest.raises(ValueError):
        grid.sel({"x": 0}, x=0)


@pytest.mark.parametrize(
    "options,error",
    [
        ({"x": True}, TypeError),
        ({"x": np.nan}, ValueError),
        ({"x": [3]}, TypeError),
        ({"w": 2}, ValueError),
        ({"x": 3, "method": "linear"}, ValueError),
        ({"x": 3, "tolerance": 0.1}, ValueError),
        ({"x": 3, "method": "nearest", "tolerance": -1}, ValueError),
        ({"x": 3, "method": "nearest", "tolerance": np.inf}, ValueError),
    ],
)
def test_bad_selections(options, error):
    with pytest.raises(error):
        make_grid().sel(**options)


def test_uniformity_when_a_step_exceeds_float64():
    grid = Grid([1, 2], {"x": [1e308, -1e308]})
    assert grid.is_uniform and grid.spacing == {"x": np.inf}
    uneven = Grid([1, 2, 3], {"x": [-1e308, 1e308, 1.1e308]})
    assert not uneven.is_uniform and uneven.spacing == {"x": None}
