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

"""Named reductions and extrema on sample locations."""

import warnings

from pymedphys._imports import numpy as np
from pymedphys._imports import pytest

from pymedphys import Grid


def _field():
    coords = {"z": [-2, 2], "y": [-3, 0, 5], "x": [9, 4, 1, -1]}
    z, y, x = np.meshgrid(*coords.values(), indexing="ij")
    return Grid(100 + 10 * z + 2 * y + x, coords, coordinate_system="DICOM patient")


def test_reductions_are_named_and_keep_only_surviving_coordinates():
    field = _field()
    assert field.max() == 139 and field.min() == 73
    assert field.sum() == 2510 and field.mean() == pytest.approx(2510 / 24)
    assert field.sum(dim=field.dims) == 2510
    profile = field.transpose("x", "z", "y").mean(dim=("y", "x"))
    assert profile.dims == ("z",)
    assert profile.coordinate_system == field.coordinate_system
    assert not profile.fixed_coords
    np.testing.assert_allclose(profile.values, [1015 / 12, 1495 / 12])
    line = field.isel(z=0).max(dim="y")
    assert line.fixed_coords == {"z": -2}
    np.testing.assert_array_equal(line.values, [99, 94, 91, 89])
    assert not line.values.flags.writeable
    assert Grid([2, 4], {"q": [7, 8]}).std() == 1
    assert Grid([2, 2, 2, 0], {"z": [0, 1, 2, 10]}).mean() == 1.5
    assert field.max_point().mean() == 139
    assert field.min_point().min_point().values.item() == 73


@pytest.mark.parametrize("method", ["min", "max", "mean", "sum", "std"])
def test_nan_policy_is_explicit_per_call_and_per_output_group(method):
    grid = Grid(
        [[np.nan, 1, 3], [np.nan, np.nan, np.nan]], {"x": [1, 2], "y": [7, 8, 9]}
    )
    op = getattr(grid, method)
    with pytest.warns(UserWarning, match="4 of 6") as caught:
        result = op(dim="y")
    assert len(caught) == 1
    expected = {"min": 1, "max": 3, "mean": 2, "sum": 4, "std": 1}[method]
    np.testing.assert_equal(result.values, [expected, np.nan])
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert op(skipna=True) == expected
        assert np.isnan(op(skipna=False))
        assert np.isnan(getattr(grid.isel(x=1), method)(skipna=True))
    with pytest.raises(TypeError, match="skipna"):
        op(skipna=1)


def test_extrema_keep_physical_positions_and_resolve_ties_consistently():
    grid = _field()
    assert grid.max_point().fixed_coords == {"x": 9, "y": 5, "z": 2}
    assert grid.min_point().fixed_coords == {"x": -1, "y": -3, "z": -2}
    tied = Grid([[0.0, 5.0, 5.0], [5.0, 0.0, np.nan]], {"y": [1, 3], "x": [30, 20, 10]})
    for source in [
        tied,
        tied.ascending().transpose("x", "y").isel(y=slice(None, None, -1)),
    ]:
        with pytest.warns(UserWarning, match="1 of 6"):
            point = source.max_point()
        assert point.fixed_coords == {"x": 10, "y": 1}
        assert np.shares_memory(point.values, source.values)
        assert source.min_point(skipna=True).fixed_coords == {"x": 30, "y": 1}
        with pytest.raises(ValueError):
            source.min_point(skipna=False)
    with pytest.raises(ValueError):
        tied.isel(y=1, x=2).max_point(skipna=True)


def test_reduction_validation_and_integer_overflow():
    for dim in [(), ("y", "y"), "t", "z", 0, ["x"]]:
        with pytest.raises((ValueError, TypeError)):
            _field().isel(z=0).mean(dim)
    with pytest.raises(TypeError):
        Grid(["a", "b"], {"x": [1, 2]}).max()
    with pytest.raises(OverflowError):
        Grid(np.array([2**63 - 1, 1], dtype=np.int64), {"x": [0, 1]}).sum()
    assert Grid([2**63 - 1, 1, -1], {"x": [0, 1, 2]}).sum() == 2**63 - 1
    assert Grid(np.array([1e8, 1, -1e8], dtype=np.float32), {"x": [1, 2, 3]}).sum() == 1
