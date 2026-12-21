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


def test_float16_std_promotes_before_squaring_with_missing_samples():
    rows = np.array([[0, 600], [np.nan, np.nan]], dtype=np.float16)
    grid = Grid(rows, {"y": [0, 1], "x": [0, 1]})
    tiny = Grid(np.array([0, 2**-13, np.nan], dtype=np.float16), {"x": [0, 1, 2]})
    with pytest.warns(UserWarning, match="2 of 4"):
        np.testing.assert_equal(grid.std("x").values, [300, np.nan])
    with pytest.warns(UserWarning, match="1 of 3"):
        assert tiny.std() == 2**-14
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        np.testing.assert_equal(grid.std("x", skipna=True).values, [300, np.nan])
        np.testing.assert_equal(grid.std("x", skipna=False).values, [300, np.nan])
        assert tiny.std(skipna=True) == 2**-14
        assert np.isnan(tiny.std(skipna=False))


def test_complex_reductions_use_magnitude_for_population_std():
    grid = Grid([1 + 2j, 3 + 4j, np.nan], {"x": [1, 2, 3]})
    assert grid.sum(skipna=True) == 4 + 6j
    assert grid.mean(skipna=True) == 2 + 3j
    deviation = grid.std(skipna=True)
    assert np.isrealobj(deviation)
    assert deviation == pytest.approx(np.sqrt(2))
    assert np.isnan(grid.std(skipna=False))
    for operation in (grid.min, grid.max, grid.min_point, grid.max_point):
        with pytest.raises(TypeError, match="real"):
            operation()


def test_missing_groups_leave_warning_filters_untouched(monkeypatch):
    grid = Grid([[1, 3], [np.nan, np.nan]], {"y": [1, 2], "x": [1, 2]})

    def forbidden(*_args, **_kwargs):
        pytest.fail("Reductions must not change global warning filters.")

    with monkeypatch.context() as patch:
        patch.setattr(warnings, "catch_warnings", forbidden)
        result = grid.mean("x", skipna=True)
    np.testing.assert_equal(result.values, [2, np.nan])


def test_extremum_disappearing_before_lookup_raises(monkeypatch):
    values = np.array([1, 8])
    grid = Grid(values, {"x": [0, 1]})
    original = Grid._reduce  # pylint: disable=protected-access

    def change_after_reduction(self, *args, **kwargs):
        result = original(self, *args, **kwargs)
        values[1] = 3
        return result

    monkeypatch.setattr(Grid, "_reduce", change_after_reduction)
    with pytest.raises(RuntimeError, match="changed"):
        grid.max_point()
