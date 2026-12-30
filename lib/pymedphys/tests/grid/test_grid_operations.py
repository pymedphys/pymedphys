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

"""Grid operations keep physical locations attached to samples."""

import math
import pickle
import sys

from pymedphys._imports import numpy as np
from pymedphys._imports import pytest

from pymedphys import Grid

from ._grid_fixtures import X, Y, Z, make_grid, physical, stored_values


def test_rearrange_and_select_preserve_values_and_fixed_positions():
    grid = make_grid(coordinate_system="DICOM patient")
    plane = grid.isel(y=slice(1, None), z=-1).transpose("x", "y").ascending()
    assert plane.dims == ("x", "y")
    assert plane.fixed_coords == {"z": Z[-1]}
    assert plane.coordinate_system == grid.coordinate_system
    assert np.shares_memory(plane.values, grid.values)
    assert not plane.values.flags.writeable
    np.testing.assert_array_equal(plane.values, stored_values()[-1, 1:, ::-1].T)
    np.testing.assert_array_equal(plane.coords["x"], X[::-1])
    np.testing.assert_array_equal(plane.coords["y"], Y[1:])
    line = plane.isel(x=np.int64(2))
    assert line.fixed_coords == {"x": X[-3], "z": Z[-1]}
    point = line.isel(y=0)
    assert point.dims == ()
    assert point.values.shape == ()
    assert point.values.item() == physical(Z[-1], Y[1], X[-3])
    assert point.sample().item() == point.values.item()
    assert np.shares_memory(point.values, grid.values)
    restored = pickle.loads(pickle.dumps(point))
    assert restored.fixed_coords == point.fixed_coords
    assert restored.sample().item() == point.values.item()


def test_drop_fixed_requires_an_explicit_choice():
    grid = make_grid().isel(z=0, y=1)
    assert grid.drop_fixed("z").fixed_coords == {"y": Y[1]}
    assert grid.fixed_coords == {"z": Z[0], "y": Y[1]}
    assert not grid.drop_fixed("z", "y").fixed_coords
    for names in [(), ("x",), ("y", "y")]:
        with pytest.raises(ValueError):
            grid.drop_fixed(*names)
    with pytest.raises(ValueError):
        grid.isel(x=0).drop_fixed("x", "y", "z")


@pytest.mark.parametrize(
    "indexers,error",
    [
        ({"t": 0}, ValueError),
        ({"z": True}, TypeError),
        ({"z": [0]}, TypeError),
        ({"z": slice(2, 2)}, ValueError),
        ({"y": slice(None, None, 0)}, ValueError),
        ({"x": 4}, IndexError),
    ],
)
def test_invalid_selections(indexers, error):
    with pytest.raises(error):
        make_grid().isel(**indexers)


def test_replacing_values_retains_geometry_and_requires_the_same_shape():
    grid = make_grid(coordinate_system="DICOM patient").isel(y=2)
    mask = grid.values > 0
    new = grid.with_values(mask)
    assert new.fixed_coords == grid.fixed_coords
    assert new.coordinate_system == grid.coordinate_system
    assert new.dims == grid.dims
    np.testing.assert_array_equal(new.values, mask)
    assert np.shares_memory(new.values, mask)
    with pytest.raises(ValueError):
        grid.with_values(mask.T)


def test_reorder_like_rearranges_without_relabelling_or_interpolating():
    grid = make_grid()
    target = grid.transpose("x", "z", "y").isel(x=slice(None, None, -1))
    actual = grid.reorder_like(target)
    assert actual.dims == target.dims
    expected = stored_values()[:, :, ::-1].transpose(2, 0, 1)
    np.testing.assert_array_equal(actual.values, expected)
    assert np.shares_memory(actual.values, grid.values)
    shifted = Grid(np.zeros_like(grid.values), {**grid.coords, "x": X + 0.125})
    with pytest.raises(ValueError, match="along 'x'"):
        grid.reorder_like(shifted)
    aligned = grid.reorder_like(shifted, atol=0.125)
    np.testing.assert_array_equal(aligned.coords["x"], X)
    np.testing.assert_array_equal(aligned.values, stored_values())
    with pytest.raises(ValueError, match="fixed|Fixed"):
        grid.isel(y=0).reorder_like(grid.isel(y=1))
    with pytest.raises(ValueError, match="system"):
        grid.reorder_like(grid.with_coordinate_system("DICOM patient"))
    with pytest.raises(ValueError):
        grid.reorder_like(grid.isel(x=slice(1, None)))
    with pytest.raises(ValueError):
        grid.reorder_like(grid, atol=-1)
    with pytest.raises(TypeError):
        grid.reorder_like(grid, atol=np.timedelta64(1, "ns"))
    with pytest.raises(ValueError):
        grid.reorder_like(grid, atol=10**400)


def test_meshgrid_and_pointwise_sampling_on_uneven_descending_coords():
    grid = make_grid().transpose("x", "z", "y")
    sparse_coordinates = grid.meshgrid()
    assert sparse_coordinates["x"].shape == (4, 1, 1)
    assert sparse_coordinates["z"].shape == (1, 2, 1)
    assert sparse_coordinates["y"].shape == (1, 1, 3)
    np.testing.assert_allclose(grid.sample(**sparse_coordinates), grid.values)
    z, y, x = np.array([-1.5, 1]), np.array([41.0, 44]), np.array([5.0, -2])
    pairs = grid.sample(y=y, x=x, z=z)
    assert pairs.shape == (2,)
    np.testing.assert_allclose(pairs, physical(z, y, x))
    zz, yy, xx = np.ix_(z, y, x)
    combinations = grid.sample(z=zz, x=xx, y=yy)
    assert combinations.shape == (2, 2, 2)
    np.testing.assert_allclose(combinations, physical(zz, yy, xx))
    assert grid.sample(z=1, x=-2, y=44).item() == pytest.approx(physical(1, 44, -2))
    plane = grid.isel(z=0)
    np.testing.assert_allclose(grid.sample(**plane.meshgrid()), plane.values)
    np.testing.assert_allclose(plane.sample(x=x, y=y), physical(Z[0], y, x))
    with pytest.raises(ValueError, match="fixed"):
        plane.sample(x=x, y=y, z=Z[1])


def test_sampling_rejects_missing_extra_masked_and_invalid_positions():
    grid = Grid([[1.0]], {"x": [3], "y": [5]})
    assert grid.sample(x=3, y=5).item() == 1
    for positions in ({"y": 5}, {"x": 3, "y": 5, "t": 0}):
        with pytest.raises(ValueError):
            grid.sample(**positions)
    for x in (2, np.nan, np.inf):
        with pytest.raises(ValueError):
            grid.sample(x=x, y=5)
    for x in ([True, 3], np.ma.array([3], mask=[True]), "3"):
        with pytest.raises(TypeError):
            grid.sample(x=x, y=5)


def test_sampling_only_uses_corners_with_positive_weight():
    grid = Grid([4.0, np.nan, 9.0], {"x": [4, 1, -1]})
    np.testing.assert_equal(grid.sample(**grid.meshgrid()), grid.values)
    plane = Grid([[4.0, 8.0], [np.nan, np.nan]], {"z": [3, 1], "x": [-2, 2]})
    assert plane.sample(z=3, x=0).item() == 6
    assert np.isnan(plane.sample(z=2, x=0).item())


@pytest.mark.parametrize("reverse", [False, True])
def test_sampling_distinguishes_an_exact_plane_from_a_point_just_inside(reverse):
    grid = Grid([[np.nan, 1, 3], [4, 8, 10]], {"z": [-1, 0], "x": [1, 3, 6]})
    if reverse:
        grid = grid.isel(z=slice(None, None, -1))
    # The separation from z = 0 is positive even though 1 - 2**-54 rounds to 1.
    z = np.array([0, -(2.0**-54)])
    np.testing.assert_equal(grid.sample(z=z, x=2), [6, np.nan])
    assert grid.sample(z=z[1], x=3).item() == pytest.approx(8)


@pytest.mark.parametrize("bad", [np.inf, -np.inf, np.nan])
def test_sample_one_free_dimension_preserves_shape_and_nodes(bad):
    line = Grid([[bad, 10.0, 30.0]], {"z": [5], "x": [-1, 0, 1]}).isel(z=0)
    scalar = line.sample(x=0.0)
    assert scalar.shape == () and scalar.item() == 10.0
    query = [[0, 0.5], [1.0, 0.25]]
    np.testing.assert_array_equal(line.sample(x=query), [[10, 20], [30, 15]])
    np.testing.assert_array_equal(
        line.sample(x=[0, 1], z=[[5], [5]]), [[10, 30], [10, 30]]
    )


@pytest.mark.parametrize("reverse", [False, True])
def test_sampling_keeps_near_endpoint_and_extreme_span(reverse):
    for values, coords, query, expected in [
        ([2**54, 0], [-1.0, 0.0], -(2.0**-54), 1.0),
        ([10.0, 30.0], [-1.0e308, 1.0e308], 0.0, 20.0),
        ([103.0, 103.0], [0.0, 1.0], 0.123, 103.0),
        ([0.0, 1.5 * 2.0**1023], [0.0, 2.0**1023], 3 * 2.0**-100, 4.5 * 2.0**-100),
    ]:
        source = Grid(values, {"x": coords})
        if reverse:
            source = source.isel(x=slice(None, None, -1))
        assert source.sample(x=query).item() == expected
        assert source.interp(x=query).values.item() == expected


@pytest.mark.parametrize("dtype", [np.int64, np.uint64])
def test_query_cannot_round_onto_a_grid_position(dtype):
    upper = 2**53
    grid = Grid([1, 2], {"x": [upper - 2, upper]})
    plane = grid.sel(x=upper)
    assert grid.sample(x=dtype(upper)).item() == 2
    for query in (dtype(upper + 1), np.iinfo(dtype).max):
        for target in (grid, plane):
            for operation in (target.sel, target.sample, target.interp):
                with pytest.raises(ValueError, match="represent.*exactly"):
                    operation(x=dtype(query))
            with pytest.raises(ValueError, match="represent.*exactly"):
                target.sample(x=np.array([[upper, query]], dtype=dtype))
    # A rounded value between samples is equally misleading.
    larger = Grid([0, 4], {"x": [upper, upper + 4]})
    assert larger.sample(x=dtype(upper + 2)).item() == 2
    with pytest.raises(ValueError, match="represent.*exactly"):
        larger.interp(x=np.array([upper, upper + 3], dtype=dtype))


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("extent,query", [(1.0, 2.0**-55), (1.0e308, 1.0)])
def test_signed_linear_field_near_zero(reverse, extent, query):
    coords = np.array([-extent, extent])
    field = Grid(coords, {"x": coords})
    if reverse:
        field = field.isel(x=slice(None, None, -1))
    # f(x) = x, even where both distances to the neighbours round to extent.
    points = [-query, 0.0, query]
    np.testing.assert_array_equal(field.sample(x=points), points)
    np.testing.assert_array_equal(field.interp(x=points).values, points)
    assert field.sample(x=query).item() == query


def test_finite_interpolation_stays_in_the_closed_interval():
    high = sys.float_info.max
    low = np.nextafter(high, 0.0)
    field = Grid([[high, -high], [low, -low]], {"x": [0, 0.4], "y": [1, 2]})
    # At one quarter, the nearest representable values are the first pair.
    with np.errstate(over="raise"):
        np.testing.assert_array_equal(field.interp(x=0.1).values, [high, -high])
        np.testing.assert_array_equal(field.sample(x=0.1, y=[1, 2]), [high, -high])


def test_complex_interpolation_preserves_both_signed_components():
    coords = np.array([-1.0e308, 1.0e308])
    grid = Grid(coords * (1 - 1j), {"x": coords})
    assert grid.interp(x=1).values.item() == 1 - 1j
    assert grid.sample(x=-1).item() == -1 + 1j


@pytest.mark.parametrize("reverse", [False, True])
def test_opposite_integer_samples_retain_their_low_bit(reverse):
    grid = Grid(np.array([2**53 + 1, -(2**53)], dtype=np.int64), {"x": [-1, 1]})
    if reverse:
        grid = grid.isel(x=slice(None, None, -1))
    # f(x) = 1/2 - (2**53 + 1/2) * x. The outer results at
    # plus or minus 2**-55 round to 1/4 and 3/4, respectively.
    points = [-(2.0**-55), 0.0, 2.0**-55]
    expected = [0.75, 0.5, 0.25]
    np.testing.assert_array_equal(grid.sample(x=points), expected)
    np.testing.assert_array_equal(grid.interp(x=points).values, expected)


def test_span_that_ties_the_rounded_overflow_limit():
    maximum = sys.float_info.max
    step = math.ulp(maximum)
    # The width is exactly halfway between max and 2**1024. Adding
    # the negative endpoint to max rounds onto the positive endpoint.
    grid = Grid([1.0, 3.0], {"x": [-1.5 * step, maximum - step]})
    with np.errstate(over="raise"):
        expected = np.nextafter(2.0, 3.0)
        assert grid.sample(x=maximum / 2).item() == expected
        assert grid.interp(x=maximum / 2).values.item() == expected


def test_wide_query_cannot_round_onto_an_endpoint():
    grid = Grid([1, 4], {"x": [0, 1]})
    one = np.longdouble(1)
    beyond = np.nextafter(one, np.longdouble(2))
    assert grid.sample(x=one).item() == 4
    for operation in (grid.sel, grid.sample, grid.interp):
        with pytest.raises(ValueError):
            operation(x=beyond)

    # On systems with a wider long double this list can stack losslessly,
    # then lose the last integer when converted to float64 for lookup.
    frame = Grid([2, 4], {"x": [0, 2**53]})
    for operation in (frame.sample, frame.interp):
        with pytest.raises(ValueError):
            operation(x=[np.longdouble(0), 2**53 + 1])


@pytest.mark.parametrize("transpose", [False, True])
def test_integer_cancellation_in_a_batch_does_not_depend_on_other_positions(transpose):
    values = np.array([[2**53 + 1, 7], [-(2**53), 10]], dtype=np.int64)
    grid = Grid(values, {"x": [-1, 1], "y": [0, 1]})
    if transpose:
        grid = grid.transpose("y", "x")
    x = 2.0**-55
    # The first column interpolates to 0.25 and the second to 8.5
    # before rounding. At y = 1/4 these combine to 2.3125.
    assert grid.sample(x=x, y=0).item() == 0.25
    expected = [0.25, 2.3125]
    np.testing.assert_array_equal(grid.sample(x=x, y=[0, 0.25]), expected)
    np.testing.assert_array_equal(grid.interp(x=x, y=[0, 0.25]).values, expected)
    target = Grid([[0, 0]], {"x": [x], "y": [0, 0.25]})
    np.testing.assert_array_equal(grid.resample_like(target).values, [expected])
