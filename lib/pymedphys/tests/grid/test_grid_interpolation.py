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

"""Interpolation over independent coordinate vectors."""

from pymedphys._imports import numpy as np
from pymedphys._imports import pytest

from pymedphys import Grid


def _field():
    coords = {"z": [-2, 2], "y": [-3, 0, 5], "x": [9, 4, 1, -1]}
    z, y, x = np.meshgrid(*coords.values(), indexing="ij")
    return Grid(100 + 10 * z + 2 * y + x, coords, coordinate_system="patient")


def test_interp_returns_a_cartesian_product_in_source_order():
    grid = _field()
    result = grid.interp(z=1, x=[0, 4], y=[3, -2])
    assert result.dims == ("y", "x")
    assert result.fixed_coords == {"z": 1}
    assert result.coordinate_system == "patient"
    np.testing.assert_allclose(result.values, [[116, 120], [106, 110]])
    np.testing.assert_array_equal(result.coords["y"], [3, -2])
    assert not result.values.flags.writeable
    point = grid.interp(z=1, y=0, x=4)
    assert point.shape == ()
    assert point.values.item() == 114
    assert point.interp().fixed_coords == {"z": 1, "y": 0, "x": 4}
    assert grid.interp(z=[1]).shape == (1, 3, 4)
    assert grid.interp(z=1).shape == (3, 4)
    assert grid.sample(z=1, x=[0, 4], y=[3, -2]).shape == (2,)


def test_resample_like_takes_geometry_only_and_can_restore_singleton_axes():
    grid = _field()
    target = Grid(
        np.zeros((2, 1, 2)),
        {"x": [-1, 7], "z": [1], "y": [3, -2]},
        coordinate_system="patient",
    )
    plane = grid.resample_like(target.isel(z=0))
    assert plane.dims == ("x", "y")
    assert plane.fixed_coords == {"z": 1}
    np.testing.assert_allclose(plane.values, [[115, 105], [123, 113]])
    restored = plane.resample_like(target)
    assert restored.dims == target.dims
    assert not restored.fixed_coords
    np.testing.assert_allclose(restored.values, plane.values[:, None, :])
    np.testing.assert_allclose(grid.resample_like(target).values, restored.values)
    point = plane.isel(x=0, y=0)
    np.testing.assert_allclose(grid.resample_like(point).values, 115)
    assert point.resample_like(target.isel(x=slice(1), y=slice(1))).shape == (1, 1, 1)


def test_multilinear_interpolation_on_a_permuted_irregular_grid():
    def field(*, x, y, z):
        return x * y * z + y * z + 2 * x

    source = _field().transpose("x", "z", "y")
    grid = source.with_values(field(**source.meshgrid()))
    result = grid.interp(x=[-1, 0, 1, 2, 3, 4, 8, 9], z=[0, 1], y=[4, -1])
    assert result.dims == ("x", "z", "y")
    positions = result.meshgrid()
    np.testing.assert_allclose(result.values, field(**positions), atol=1e-12)
    np.testing.assert_allclose(grid.sample(**positions), result.values, atol=1e-12)


def test_only_contributing_nan_samples_propagate():
    grid = Grid([4.0, np.nan, 9.0], {"x": [4, 1, -1]})
    result = grid.interp(x=[-1, 0, 1, 3, 4])
    np.testing.assert_equal(result.values, [9, np.nan, np.nan, np.nan, 4])


@pytest.mark.parametrize(
    "value", [[], [1, 1], [1, 0, 2], [[1]], [np.nan], -1.01, 10, True, [0, True]]
)
def test_invalid_target_coordinates(value):
    with pytest.raises((ValueError, TypeError)):
        _field().interp(x=value)


def test_resampling_refuses_incompatible_geometry():
    grid = _field()
    plane = grid.isel(z=0)
    with pytest.raises(ValueError, match="coordinate system"):
        grid.resample_like(Grid(grid.values, grid.coords))
    with pytest.raises(ValueError, match="names"):
        grid.resample_like(plane.drop_fixed("z"))
    with pytest.raises(ValueError, match="outside"):
        plane.resample_like(grid)
    with pytest.raises(ValueError, match="outside"):
        plane.resample_like(grid.isel(z=1))
    with pytest.raises(ValueError, match="outside"):
        grid.interp(z=[1]).interp(z=0)
    with pytest.raises(ValueError, match="Unknown"):
        grid.interp(unknown=0)
    with pytest.raises(TypeError):
        grid.resample_like(grid.values)
    with pytest.raises(TypeError):
        Grid(["left", "right"], {"x": [0, 1]}).interp(x=0.5)


def test_near_endpoint_keeps_the_far_samples_contribution():
    grid = Grid([2**54, 0], {"x": [-1, 0]})
    for source in (grid, grid.isel(x=slice(None, None, -1))):
        assert source.interp(x=-(2**-54)).values.item() == 1
        target = Grid([0], {"x": [-(2**-54)]})
        assert source.resample_like(target).values.item() == 1


@pytest.mark.parametrize("dtype", [np.int64, np.uint64])
def test_interpolating_an_exact_subset_preserves_large_integers(dtype):
    samples = np.array([2**53 + 1, 2**53 + 2, 2**53 + 3], dtype=dtype)
    grid = Grid(samples, {"x": [0, 1, 2]})
    for source in (grid, grid.isel(x=slice(None, None, -1))):
        assert source.interp(x=0).values.item() == 2**53 + 1
        subset = source.interp(x=[2, 0])
        assert subset.dtype == samples.dtype
        np.testing.assert_array_equal(subset.values, samples[[2, 0]])
        result = source.resample_like(subset)
        np.testing.assert_array_equal(result.values, samples[[2, 0]])


@pytest.mark.parametrize("dtype", [np.int64, np.uint64])
@pytest.mark.parametrize("large", [2**53 + 1, None])
def test_interpolation_refuses_rounding_a_coincident_integer(dtype, large):
    if large is None:
        large = np.iinfo(dtype).max
    values = np.array([[large, 2**53 + 2, 4], [1, 3, 5]], dtype=dtype)
    grid = Grid(values, {"y": [2, 0], "x": [0, 1, 2]})
    target = Grid(np.zeros((2, 2)), {"x": [0, 0.5], "y": [1, 2]})
    with pytest.raises(ValueError, match="exact integer"):
        grid.interp(**target.coords)
    with pytest.raises(ValueError, match="exact integer"):
        grid.resample_like(target)

    # The large value is outside this exact subset. Its neighbour is
    # representable in float64 even though it too exceeds 2**53.
    mixed = grid.interp(x=[0.5, 1], y=2)
    assert int(mixed.values[1]) == 2**53 + 2
    assert grid.interp(x=[0, 0.5], y=1).shape == (2,)
