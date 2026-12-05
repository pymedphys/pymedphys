# Copyright (C) 2026 Marchant Van der Walt
# Copyright (C) 2024, 2026 Matthew Jennings

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

# pylint: disable=invalid-name, redefined-outer-name

import itertools

from pymedphys._imports import numba as nb, numpy as np, pytest

from pymedphys._interp import interp

INTERP_MULTIPLE_TEST = 5


@pytest.fixture
def setup_interp(plot=False):
    x_size = 11
    y_size = 6
    z_size = 31

    x = np.linspace(0, 10, x_size)
    y = np.linspace(10, 20, y_size)
    z = np.linspace(-20, 10, z_size)

    xi = np.linspace(0, 10, x_size * INTERP_MULTIPLE_TEST - 1)
    yi = np.linspace(10, 20, y_size * INTERP_MULTIPLE_TEST - 1)
    zi = np.linspace(-20, 10, z_size * INTERP_MULTIPLE_TEST - 1)

    X, Y, Z = np.meshgrid(x, y, z, indexing="ij")

    values = X**2 + Y**2 + Z**2
    values_interp = interp.interp((x, y, z), values, axes_interp=(xi, yi, zi))

    if plot:
        interp.plot_interp_comparison_heatmap(values, values_interp, 2, 0, 0)

    return (x, y, z), values, (xi, yi, zi), values_interp


def test_3d_minmax(setup_interp):
    _, values, _, values_interp = setup_interp

    assert np.isclose(values.min(), values_interp.min())
    assert np.isclose(values.max(), values_interp.max())


def test_3d_vs_scipy(setup_interp):
    axes_known, values, axes_interp, values_interp = setup_interp

    values_interp_linear_scipy = interp.interp_linear_scipy(
        axes_known, values, axes_interp=axes_interp
    )

    assert np.allclose(values_interp, values_interp_linear_scipy)


def test_keepdims(setup_interp):
    (x, y, z), values, (xi, yi, zi), values_interp = setup_interp

    # 3D
    values_interp_keepdims = interp.interp(
        (x, y, z), values, axes_interp=(xi, yi, zi), keep_dims=True
    )
    shape_expected = (xi.size, yi.size, zi.size)
    values_interp_reshaped_expected = values_interp.reshape(shape_expected)

    assert np.allclose(values_interp_keepdims, values_interp_reshaped_expected)

    # 2D
    values_interp_keepdims = interp.interp(
        (x, y), values[:, :, 0], axes_interp=(xi, yi), keep_dims=True
    )

    assert np.allclose(values_interp_keepdims, values_interp_reshaped_expected[:, :, 0])

    # 1D
    values_interp_keepdims = interp.interp(
        (x,), values[:, 0, 0], axes_interp=(xi,), keep_dims=True
    )

    assert np.allclose(values_interp_keepdims, values_interp_reshaped_expected[:, 0, 0])


def test_extrap(setup_interp):
    (x, y, z), values, (xi, yi, zi), _ = setup_interp

    # x_start
    xi = np.concatenate([[xi[0] - 1], xi])
    with pytest.raises(ValueError):
        interp.interp((x, y, z), values, axes_interp=(xi, yi, zi), bounds_error=True)
    values_interp = interp.interp(
        (x, y, z),
        values,
        axes_interp=(xi, yi, zi),
        keep_dims=True,
        bounds_error=False,
        extrap_fill_value=np.inf,
    )
    assert np.all(values_interp[0, :, :] == np.inf)

    # x_end
    xi = np.concatenate([xi, [xi[-1] + 1]])
    with pytest.raises(ValueError):
        interp.interp((x, y, z), values, axes_interp=(xi, yi, zi), bounds_error=True)
    values_interp = interp.interp(
        (x, y, z),
        values,
        axes_interp=(xi, yi, zi),
        keep_dims=True,
        bounds_error=False,
        extrap_fill_value=np.inf,
    )
    assert np.all(values_interp[-1, :, :] == np.inf)

    # y_start
    yi = np.concatenate([[yi[0] - 1], yi])
    with pytest.raises(ValueError):
        interp.interp((x, y, z), values, axes_interp=(xi, yi, zi), bounds_error=True)
    values_interp = interp.interp(
        (x, y, z),
        values,
        axes_interp=(xi, yi, zi),
        keep_dims=True,
        bounds_error=False,
        extrap_fill_value=np.inf,
    )
    assert np.all(values_interp[:, 0, :] == np.inf)

    # y_end
    yi = np.concatenate([yi, [yi[-1] + 1]])
    with pytest.raises(ValueError):
        interp.interp((x, y, z), values, axes_interp=(xi, yi, zi), bounds_error=True)
    values_interp = interp.interp(
        (x, y, z),
        values,
        axes_interp=(xi, yi, zi),
        keep_dims=True,
        bounds_error=False,
        extrap_fill_value=np.inf,
    )
    assert np.all(values_interp[:, -1, :] == np.inf)

    # z_start
    zi = np.concatenate([[zi[0] - 1], zi])
    with pytest.raises(ValueError):
        interp.interp((x, y, z), values, axes_interp=(xi, yi, zi), bounds_error=True)
    values_interp = interp.interp(
        (x, y, z),
        values,
        axes_interp=(xi, yi, zi),
        keep_dims=True,
        bounds_error=False,
        extrap_fill_value=np.inf,
    )
    assert np.all(values_interp[:, :, 0] == np.inf)

    # z_end
    zi = np.concatenate([zi, [zi[-1] + 1]])
    with pytest.raises(ValueError):
        interp.interp((x, y, z), values, axes_interp=(xi, yi, zi), bounds_error=True)
    values_interp = interp.interp(
        (x, y, z),
        values,
        axes_interp=(xi, yi, zi),
        keep_dims=True,
        bounds_error=False,
        extrap_fill_value=np.inf,
    )
    assert np.all(values_interp[:, :, -1] == np.inf)


def test_2d_vs_scipy(setup_interp):
    (x, y, _), values, (xi, yi, _), _ = setup_interp

    values_interp = interp.interp((x, y), values[:, :, 0], axes_interp=(xi, yi))

    values_interp_linear_scipy = interp.interp_linear_scipy(
        (x, y), values[:, :, 0], axes_interp=(xi, yi)
    )

    assert np.allclose(values_interp, values_interp_linear_scipy)


def test_1d_vs_scipy(setup_interp):
    (x, _, _), values, (xi, _, _), _ = setup_interp

    values_interp = interp.interp((x,), values[:, 0, 0], axes_interp=(xi,))

    values_interp_linear_scipy = interp.interp_linear_scipy(
        (x,), values[:, 0, 0], axes_interp=(xi,)
    )

    assert np.allclose(values_interp, values_interp_linear_scipy)


@pytest.mark.parametrize(
    "axis, message",
    [
        (np.array([3.0, 2.0, 1.0, 0.0]), "ascending"),
        (np.array([0.0, 1.0, 3.0, 4.0]), "evenly spaced"),
        (np.array([0.0]), "at least two"),
    ],
)
def test_axis_structure_is_checked_even_when_skipping_checks(axis, message):
    # Checking an axis is O(n) and the kernels silently return fill values
    # or wrong weights (or read out of bounds) when these assumptions fail.
    values = np.arange(axis.size, dtype=float)

    with pytest.raises(ValueError, match=message):
        interp.interp(
            (axis,),
            values,
            points_interp=np.array([[0.5]]),
            bounds_error=False,
            skip_checks=True,
        )


# Linear interpolation reproduces a linear field exactly, so these expected
# values do not depend on the implementation.
_LINEAR_FIELD_AXES = (
    np.linspace(0.0, 4.0, 5),
    np.linspace(10.0, 16.0, 4),
    np.linspace(-3.0, 3.0, 7),
)
_LINEAR_FIELD_COEFFICIENTS = (2.0, 3.0, -1.0)


def _linear_field(dimensions, points):
    coefficients = np.array(_LINEAR_FIELD_COEFFICIENTS[:dimensions])
    return np.asarray(points, dtype=float) @ coefficients


def _linear_field_grid(dimensions):
    axes = _LINEAR_FIELD_AXES[:dimensions]
    grids = np.meshgrid(*axes, indexing="ij")
    points = np.column_stack([grid.ravel() for grid in grids])
    return axes, _linear_field(dimensions, points).reshape(grids[0].shape)


@pytest.mark.parametrize(
    "points",
    [
        [[1.5, 12.0]],
        [[1.5, 12.0, 0.5]],
        [[1.5, 12.0, 0.5], [4.0, 10.0, -3.0]],
    ],
)
def test_fewer_points_than_dimensions(points):
    # interp read point i as if it were coordinate i, so it raised IndexError
    # whenever a query had fewer points than dimensions, such as one point.
    points = np.array(points)
    axes, values = _linear_field_grid(points.shape[1])

    values_interp = interp.interp(axes, values, points_interp=points)

    assert np.allclose(values_interp, _linear_field(points.shape[1], points))


@pytest.mark.parametrize("sizes", [(1, 1, 1), (2, 1, 1), (1, 2), (1, 0, 2)])
def test_short_query_axes_interp(sizes):
    axes, values = _linear_field_grid(len(sizes))
    axes_interp = tuple(
        np.linspace(1.0, 2.0, size) + offset
        for size, offset in zip(sizes, (0.0, 11.0, -1.0))
    )

    values_interp = interp.interp(axes, values, axes_interp=axes_interp, keep_dims=True)

    grids = np.meshgrid(*axes_interp, indexing="ij")
    expected = _linear_field(
        len(sizes), np.column_stack([grid.ravel() for grid in grids])
    ).reshape(sizes)
    assert values_interp.shape == sizes
    assert np.allclose(values_interp, expected)


def test_empty_query_returns_no_values():
    axes, values = _linear_field_grid(3)
    values_interp = interp.interp(axes, values, points_interp=np.empty((0, 3)))
    assert values_interp.shape == (0,)


@pytest.mark.parametrize("outside", [-1.0, 5.0], ids=["below", "above"])
def test_a_nan_query_does_not_hide_an_out_of_bounds_point(outside):
    axes, values = _linear_field_grid(3)
    points = np.array([[np.nan, 12.0, 0.5], [outside, 12.0, 0.5]])

    with pytest.raises(ValueError, match=r"points_interp\[:, 0\] must be within"):
        interp.interp(
            axes, values, points_interp=points, bounds_error=True, extrap_fill_value=-99
        )

    result = interp.interp(
        axes, values, points_interp=points, bounds_error=False, extrap_fill_value=-99
    )
    np.testing.assert_array_equal(result, [-99.0, -99.0])


def test_a_nan_query_returns_fill_with_bounds_checks_enabled():
    axes, values = _linear_field_grid(3)

    result = interp.interp(
        axes,
        values,
        points_interp=np.array([[np.nan, 12.0, 0.5]]),
        bounds_error=True,
        extrap_fill_value=-99,
    )

    np.testing.assert_array_equal(result, [-99.0])


@pytest.mark.parametrize("points", [0.5, [0.5], [1.5, 12.0, 0.5]])
def test_points_interp_must_have_one_row_per_point(points):
    axes, values = _linear_field_grid(3)

    with pytest.raises(ValueError, match=r"shape \(n, d\)"):
        interp.interp(axes, values, points_interp=np.array(points))


def _read_only(array):
    read_only = np.array(array)
    read_only.flags.writeable = False
    return read_only


def _multilinear(points):
    """A polynomial that is linear in each coordinate, at points shaped (n, d).

    Linear interpolation along each dimension reproduces such a polynomial
    exactly, cross terms included, so it gives the values to expect at any
    point without the use of an interpolator.
    """
    x, y = points[:, 0], points[:, 1]
    values = 1.0 + 2.0 * x - 3.0 * y + 0.25 * x * y
    if points.shape[1] == 3:
        z = points[:, 2]
        values = values + 0.5 * z - 0.125 * y * z + 0.75 * x * z + 0.0625 * x * y * z
    return values


def _multilinear_case(dimensions):
    """A grid, its values, query points and the values expected at them.

    The grid is off-centre, and each dimension has its own length, spacing
    and range, so coordinates taken in the wrong order cannot agree. The
    last points are each outside the grid along one dimension alone, where
    the fill value, here infinity, is expected.
    """
    axes = (
        -3.0 + 0.5 * np.arange(9),
        10.0 + 2.0 * np.arange(7),
        -20.0 + 1.25 * np.arange(6),
    )[:dimensions]
    nodes = np.column_stack(
        [mesh.ravel() for mesh in np.meshgrid(*axes, indexing="ij")]
    )
    values = _multilinear(nodes).reshape([axis.size for axis in axes])

    lower = np.array([axis[0] for axis in axes])
    upper = np.array([axis[-1] for axis in axes])
    fractions = np.array(
        [
            [0.13, 0.82, 0.47],
            [0.5, 0.25, 0.9],
            [0.99, 0.01, 0.33],
            [0.37, 0.61, 0.08],
        ]
    )[:, :dimensions]
    inside = np.vstack([lower, upper, lower + fractions * (upper - lower)])

    centre = (lower + upper) / 2
    outside = np.tile(centre, (2 * dimensions, 1))
    for dimension in range(dimensions):
        outside[2 * dimension, dimension] = lower[dimension] - 0.25
        outside[2 * dimension + 1, dimension] = upper[dimension] + 0.25

    points = np.vstack([inside, outside])
    expected = np.concatenate([_multilinear(inside), np.full(len(outside), np.inf)])

    return axes, values, points, expected


READ_ONLY_PATTERNS = [
    pattern
    for dimensions in (2, 3)
    for pattern in itertools.product((False, True), repeat=dimensions)
]


# One pattern for each number of dimensions, for paths in which the other
# patterns would repeat it.
MIXED_PATTERNS = [(True, False), (False, True, False)]


def _pattern_id(pattern):
    return "-".join("readonly" if read_only else "writable" for read_only in pattern)


def _with_read_only(axes, pattern):
    return tuple(
        _read_only(axis) if read_only else axis
        for axis, read_only in zip(axes, pattern)
    )


@pytest.mark.parametrize("pattern", READ_ONLY_PATTERNS, ids=_pattern_id)
def test_coordinates_may_mix_read_only_and_writable_arrays(pattern):
    # Numba gives a read-only array a type of its own, so a tuple that mixes
    # read-only and writable coordinates is a tuple of mixed types. Without
    # the checks the arrays reach the compiled kernel as they are, so each
    # pattern is a different input to the compiler.
    axes, values, points, expected = _multilinear_case(len(pattern))

    result = interp.interp(
        _with_read_only(axes, pattern),
        values,
        points_interp=points,
        bounds_error=False,
        extrap_fill_value=np.inf,
        skip_checks=True,
    )

    np.testing.assert_allclose(result, expected, rtol=1e-12, atol=1e-12)


@pytest.mark.parametrize("pattern", MIXED_PATTERNS, ids=_pattern_id)
def test_checks_copy_mixed_coordinates_before_the_kernel(pattern):
    # With its checks on, interp copies every axis into a new writable
    # float64 array, so every pattern reaches the kernel as the same input.
    axes, values, points, expected = _multilinear_case(len(pattern))

    result = interp.interp(
        _with_read_only(axes, pattern),
        values,
        points_interp=points,
        bounds_error=False,
        extrap_fill_value=np.inf,
    )

    np.testing.assert_allclose(result, expected, rtol=1e-12, atol=1e-12)


@pytest.mark.parametrize("pattern", MIXED_PATTERNS, ids=_pattern_id)
def test_dimension_specific_functions_take_mixed_coordinates(pattern):
    axes, values, points, expected = _multilinear_case(len(pattern))
    axes = _with_read_only(axes, pattern)
    interp_linear = {2: interp.interp_linear_2d, 3: interp.interp_linear_3d}[len(axes)]

    result = interp_linear(axes, values, points, extrap_fill_value=np.inf)

    np.testing.assert_allclose(result, expected, rtol=1e-12, atol=1e-12)


def test_interp_linear_2d_rejects_a_third_axis():
    # The 2D function must not interpolate on the first two of three axes.
    # Today Numba raises when it compiles the unpacking of the tuple; a
    # check written in Python would raise ValueError.
    axes, values, points, _ = _multilinear_case(2)
    third_axis = np.arange(4.0)

    with pytest.raises((nb.errors.TypingError, ValueError)):
        interp.interp_linear_2d((*axes, third_axis), values, points)


@pytest.mark.parametrize("dimensions", [2, 3])
def test_a_strided_coordinate_view_may_sit_beside_contiguous_ones(dimensions):
    # Every other value of a longer array is not contiguous in memory, which
    # also gives it a Numba type of its own.
    axes, values, points, expected = _multilinear_case(dimensions)
    padded = np.zeros(2 * axes[0].size)
    padded[::2] = axes[0]
    strided = padded[::2]
    assert not strided.flags.c_contiguous

    result = interp.interp(
        (strided, *axes[1:]),
        values,
        points_interp=points,
        bounds_error=False,
        extrap_fill_value=np.inf,
        skip_checks=True,
    )

    np.testing.assert_allclose(result, expected, rtol=1e-12, atol=1e-12)
