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

# pylint: disable=invalid-name, redefined-outer-name, too-many-lines

import fractions
import inspect
import itertools

from pymedphys._imports import numpy as np, pytest, scipy

from pymedphys import interpolate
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
    values_interp = interp.interp((x, y, z), values, coords_interp=(xi, yi, zi))

    if plot:
        interp.plot_interp_comparison_heatmap(values, values_interp, 2, 0, 0)

    return (x, y, z), values, (xi, yi, zi), values_interp


def test_3d_minmax(setup_interp):
    _, values, _, values_interp = setup_interp

    assert np.isclose(values.min(), values_interp.min())
    assert np.isclose(values.max(), values_interp.max())


def test_3d_vs_scipy(setup_interp):
    coords_known, values, coords_interp, values_interp = setup_interp

    values_interp_linear_scipy = interp.interp_linear_scipy(
        coords_known, values, coords_interp=coords_interp
    )

    np.testing.assert_allclose(
        values_interp, values_interp_linear_scipy, rtol=1e-12, atol=0
    )


def test_keepdims(setup_interp):
    (x, y, z), values, (xi, yi, zi), values_interp = setup_interp

    # 3D
    values_interp_keepdims = interp.interp(
        (x, y, z), values, coords_interp=(xi, yi, zi), keep_dims=True
    )
    shape_expected = (xi.size, yi.size, zi.size)
    values_interp_reshaped_expected = values_interp.reshape(shape_expected)

    assert np.allclose(values_interp_keepdims, values_interp_reshaped_expected)

    # 2D
    values_interp_keepdims = interp.interp(
        (x, y), values[:, :, 0], coords_interp=(xi, yi), keep_dims=True
    )

    assert np.allclose(values_interp_keepdims, values_interp_reshaped_expected[:, :, 0])

    # 1D
    values_interp_keepdims = interp.interp(
        (x,), values[:, 0, 0], coords_interp=(xi,), keep_dims=True
    )

    assert np.allclose(values_interp_keepdims, values_interp_reshaped_expected[:, 0, 0])


def test_extrap(setup_interp):
    (x, y, z), values, (xi, yi, zi), _ = setup_interp

    # x_start
    xi = np.concatenate([[xi[0] - 1], xi])
    with pytest.raises(ValueError):
        interp.interp((x, y, z), values, coords_interp=(xi, yi, zi), bounds_error=True)
    values_interp = interp.interp(
        (x, y, z),
        values,
        coords_interp=(xi, yi, zi),
        keep_dims=True,
        bounds_error=False,
        extrap_fill_value=np.inf,
    )
    assert np.all(values_interp[0, :, :] == np.inf)

    # x_end
    xi = np.concatenate([xi, [xi[-1] + 1]])
    with pytest.raises(ValueError):
        interp.interp((x, y, z), values, coords_interp=(xi, yi, zi), bounds_error=True)
    values_interp = interp.interp(
        (x, y, z),
        values,
        coords_interp=(xi, yi, zi),
        keep_dims=True,
        bounds_error=False,
        extrap_fill_value=np.inf,
    )
    assert np.all(values_interp[-1, :, :] == np.inf)

    # y_start
    yi = np.concatenate([[yi[0] - 1], yi])
    with pytest.raises(ValueError):
        interp.interp((x, y, z), values, coords_interp=(xi, yi, zi), bounds_error=True)
    values_interp = interp.interp(
        (x, y, z),
        values,
        coords_interp=(xi, yi, zi),
        keep_dims=True,
        bounds_error=False,
        extrap_fill_value=np.inf,
    )
    assert np.all(values_interp[:, 0, :] == np.inf)

    # y_end
    yi = np.concatenate([yi, [yi[-1] + 1]])
    with pytest.raises(ValueError):
        interp.interp((x, y, z), values, coords_interp=(xi, yi, zi), bounds_error=True)
    values_interp = interp.interp(
        (x, y, z),
        values,
        coords_interp=(xi, yi, zi),
        keep_dims=True,
        bounds_error=False,
        extrap_fill_value=np.inf,
    )
    assert np.all(values_interp[:, -1, :] == np.inf)

    # z_start
    zi = np.concatenate([[zi[0] - 1], zi])
    with pytest.raises(ValueError):
        interp.interp((x, y, z), values, coords_interp=(xi, yi, zi), bounds_error=True)
    values_interp = interp.interp(
        (x, y, z),
        values,
        coords_interp=(xi, yi, zi),
        keep_dims=True,
        bounds_error=False,
        extrap_fill_value=np.inf,
    )
    assert np.all(values_interp[:, :, 0] == np.inf)

    # z_end
    zi = np.concatenate([zi, [zi[-1] + 1]])
    with pytest.raises(ValueError):
        interp.interp((x, y, z), values, coords_interp=(xi, yi, zi), bounds_error=True)
    values_interp = interp.interp(
        (x, y, z),
        values,
        coords_interp=(xi, yi, zi),
        keep_dims=True,
        bounds_error=False,
        extrap_fill_value=np.inf,
    )
    assert np.all(values_interp[:, :, -1] == np.inf)


def test_2d_vs_scipy(setup_interp):
    (x, y, _), values, (xi, yi, _), _ = setup_interp

    values_interp = interp.interp((x, y), values[:, :, 0], coords_interp=(xi, yi))

    values_interp_linear_scipy = interp.interp_linear_scipy(
        (x, y), values[:, :, 0], coords_interp=(xi, yi)
    )

    np.testing.assert_allclose(
        values_interp, values_interp_linear_scipy, rtol=1e-12, atol=0
    )


def test_1d_vs_scipy(setup_interp):
    (x, _, _), values, (xi, _, _), _ = setup_interp

    values_interp = interp.interp((x,), values[:, 0, 0], coords_interp=(xi,))

    values_interp_linear_scipy = interp.interp_linear_scipy(
        (x,), values[:, 0, 0], coords_interp=(xi,)
    )

    np.testing.assert_allclose(
        values_interp, values_interp_linear_scipy, rtol=1e-12, atol=0
    )


@pytest.mark.parametrize(
    "function, current, previous",
    [
        (interpolate.interp, "coords_known", "axes_known"),
        (interpolate.interp_linear_1d, "coord_known", "axis_known"),
        (interpolate.interp_linear_2d, "coords_known", "axes_known"),
        (interpolate.interp_linear_3d, "coords_known", "axes_known"),
    ],
)
def test_public_coordinate_signatures_and_binding(function, current, previous):
    parameters = inspect.signature(function).parameters
    names = (current, "values", "points_interp", "extrap_fill_value")
    if function is interpolate.interp:
        names = (
            current,
            "values",
            "coords_interp",
            "points_interp",
            "keep_dims",
            "bounds_error",
            "extrap_fill_value",
            "skip_checks",
        )
        assert parameters["coords_interp"].default is None
    assert tuple(parameters) == names
    assert parameters[current].default is inspect.Parameter.empty
    assert current in inspect.getdoc(function)

    with pytest.raises(TypeError, match=current):
        function(values=None, points_interp=None)
    with pytest.raises(TypeError, match="unexpected keyword"):
        function(None, None, points_interp=None, unknown=None)
    with pytest.raises(TypeError, match=current):
        function(values=None, points_interp=None, **{current: None, previous: None})
    with pytest.raises(TypeError, match=current):
        function(None, None, points_interp=None, **{previous: None})


@pytest.mark.parametrize("known_name", ["coords_known", "axes_known"])
@pytest.mark.parametrize("query_name", ["coords_interp", "axes_interp"])
def test_coordinate_keyword_combinations(known_name, query_name):
    y = np.array([-2.0, 2.0])
    x = np.array([1.0, 3.0, 5.0])
    values = 10 * y[:, None] + x[None, :]
    known = {known_name: (y, x)}
    query = {query_name: (np.array([0.0, 1.0]), np.array([2.0, 3.0, 4.0]))}
    result = interpolate.interp(values=values, keep_dims=True, **known, **query)
    np.testing.assert_array_equal(result, [[2.0, 3.0, 4.0], [12.0, 13.0, 14.0]])

    scipy_result = interp.interp_linear_scipy(
        (y, x), values, query[query_name], keep_dims=True
    )
    np.testing.assert_array_equal(result, scipy_result)

    points = np.array([[0.0, 2.0], [1.0, 4.0]])
    result = interpolate.interp(
        values=values, points_interp=points, **known, **{query_name: None}
    )
    np.testing.assert_array_equal(result, [2.0, 14.0])
    np.testing.assert_array_equal(
        interpolate.interp((y, x), values, None, points), result
    )


def test_query_vector_binding_distinguishes_none_from_omission():
    coord = np.array([1.0, 3.0])
    points = np.array([[2.0]])
    args = ((coord,), coord)
    with pytest.raises(TypeError, match="coords_interp"):
        interpolate.interp(*args, None, points, axes_interp=None)
    with pytest.raises(TypeError, match="coords_interp"):
        interpolate.interp(
            *args, coords_interp=None, axes_interp=None, points_interp=points
        )
    for query in ({}, {"coords_interp": None}, {"axes_interp": None}):
        with pytest.raises(ValueError, match="Exactly one"):
            interpolate.interp(*args, **query)
    with pytest.raises(ValueError, match="Exactly one"):
        interpolate.interp(*args, axes_interp=(coord,), points_interp=points)
    with pytest.raises(ValueError, match="keep_dims"):
        interpolate.interp(*args, None, points, keep_dims=True)


@pytest.mark.parametrize("skip_checks", [False, True])
@pytest.mark.parametrize(
    "coord, message",
    [
        (np.array([3.0, 2.0, 1.0, 0.0]), "ascending"),
        (np.array([0.0, 1.0, 3.0, 4.0]), "evenly spaced"),
        (np.array([0.0]), "at least two"),
        (np.array([-1e308, 1e308]), "too large for float64"),
    ],
)
def test_coordinate_vectors_are_checked_even_when_skipping_checks(
    coord, message, skip_checks
):
    # Checking each vector costs O(n). An invalid vector can lead to
    # out-of-bounds reads or incorrect weights. interp also requires even spacing.
    values = np.arange(coord.size, dtype=float)

    with pytest.raises(ValueError, match=message):
        interp.interp(
            (coord,),
            values,
            points_interp=np.array([[0.5]]),
            bounds_error=False,
            skip_checks=skip_checks,
        )


def test_skipping_checks_tests_the_spacing_in_the_coords_dtype():
    # With skip_checks=True the coords reach the kernel uncast, so their width
    # there is formed in float32 and overflows, though float64 holds it.
    coord = np.array([-3e38, 3e38], dtype=np.float32)

    with pytest.raises(ValueError, match="too large for float32"):
        interp.interp(
            (coord,),
            np.array([20.0, 100.0]),
            points_interp=np.array([[0.0]]),
            skip_checks=True,
        )
    np.testing.assert_allclose(
        interp.interp(
            (coord,), np.array([20.0, 100.0]), points_interp=np.array([[0.0]])
        ),
        [60.0],
    )


# Linear interpolation reproduces a linear field exactly, so these expected
# values do not depend on the implementation.
_LINEAR_FIELD_COORDS = (
    np.linspace(0.0, 4.0, 5),
    np.linspace(10.0, 16.0, 4),
    np.linspace(-3.0, 3.0, 7),
)
_LINEAR_FIELD_COEFFICIENTS = (2.0, 3.0, -1.0)


def _linear_field(dimensions, points):
    coefficients = np.array(_LINEAR_FIELD_COEFFICIENTS[:dimensions])
    return np.asarray(points, dtype=float) @ coefficients


def _linear_field_grid(dimensions):
    coords = _LINEAR_FIELD_COORDS[:dimensions]
    grids = np.meshgrid(*coords, indexing="ij")
    points = np.column_stack([grid.ravel() for grid in grids])
    return coords, _linear_field(dimensions, points).reshape(grids[0].shape)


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
    coords, values = _linear_field_grid(points.shape[1])

    values_interp = interp.interp(coords, values, points_interp=points)

    assert np.allclose(values_interp, _linear_field(points.shape[1], points))


@pytest.mark.parametrize("sizes", [(1, 1, 1), (2, 1, 1), (1, 2), (1, 0, 2)])
def test_short_query_vectors(sizes):
    coords, values = _linear_field_grid(len(sizes))
    coords_interp = tuple(
        np.linspace(1.0, 2.0, size) + offset
        for size, offset in zip(sizes, (0.0, 11.0, -1.0))
    )

    values_interp = interp.interp(
        coords, values, coords_interp=coords_interp, keep_dims=True
    )

    grids = np.meshgrid(*coords_interp, indexing="ij")
    expected = _linear_field(
        len(sizes), np.column_stack([grid.ravel() for grid in grids])
    ).reshape(sizes)
    assert values_interp.shape == sizes
    assert np.allclose(values_interp, expected)


def test_empty_query_returns_no_values():
    coords, values = _linear_field_grid(3)
    values_interp = interp.interp(coords, values, points_interp=np.empty((0, 3)))
    assert values_interp.shape == (0,)


@pytest.mark.parametrize("outside", [-1.0, 5.0], ids=["below", "above"])
def test_a_nan_query_does_not_hide_an_out_of_bounds_point(outside):
    coords, values = _linear_field_grid(3)
    points = np.array([[np.nan, 12.0, 0.5], [outside, 12.0, 0.5]])

    with pytest.raises(ValueError, match=r"points_interp\[:, 0\] must be within"):
        interp.interp(
            coords,
            values,
            points_interp=points,
            bounds_error=True,
            extrap_fill_value=-99,
        )

    result = interp.interp(
        coords, values, points_interp=points, bounds_error=False, extrap_fill_value=-99
    )
    np.testing.assert_array_equal(result, [-99.0, -99.0])


def test_a_nan_query_returns_fill_with_bounds_checks_enabled():
    coords, values = _linear_field_grid(3)

    result = interp.interp(
        coords,
        values,
        points_interp=np.array([[np.nan, 12.0, 0.5]]),
        bounds_error=True,
        extrap_fill_value=-99,
    )

    np.testing.assert_array_equal(result, [-99.0])


@pytest.mark.parametrize("points", [0.5, [0.5], [1.5, 12.0, 0.5]])
def test_points_interp_must_have_one_row_per_point(points):
    coords, values = _linear_field_grid(3)

    with pytest.raises(ValueError, match=r"shape \(n, d\)"):
        interp.interp(coords, values, points_interp=np.array(points))


def _read_only(array):
    read_only = np.array(array)
    read_only.flags.writeable = False
    return read_only


def _multilinear(points):
    """A polynomial that is linear in each coordinate, at points shaped (n, d).

    Linear interpolation along each dimension reproduces such a polynomial
    exactly, cross terms included, on any grid, however its cells differ in
    width. So it gives the values to expect at any point without the use of
    an interpolator.
    """
    x = points[:, 0]
    values = 1.0 + 2.0 * x
    if points.shape[1] == 1:
        return values
    y = points[:, 1]
    values = values - 3.0 * y + 0.25 * x * y
    if points.shape[1] == 3:
        z = points[:, 2]
        values = values + 0.5 * z - 0.125 * y * z + 0.75 * x * z + 0.0625 * x * y * z
    return values


# Evenly spaced coords, off-centre, each with its own number of values,
# spacing and range, so that coordinates taken in the wrong order cannot
# agree.
EVEN_COORDS = (
    -3.0 + 0.5 * np.arange(9),
    10.0 + 2.0 * np.arange(7),
    -20.0 + 1.25 * np.arange(6),
)


def _grid_points(coords):
    """Every point of the grid that the coords describe, as rows of an (n, d) array."""
    meshgrid = np.meshgrid(*coords, indexing="ij")
    return np.column_stack([array.ravel() for array in meshgrid])


def _multilinear_case(dimensions):
    """A grid, its values, query points and the values expected at them.

    The grid's coords are the first ``dimensions`` of EVEN_COORDS. The
    last points are each outside the grid along one dimension alone, where
    the fill value, here infinity, is expected.
    """
    coords = EVEN_COORDS[:dimensions]
    nodes = _grid_points(coords)
    values = _multilinear(nodes).reshape([coord.size for coord in coords])

    lower = np.array([coord[0] for coord in coords])
    upper = np.array([coord[-1] for coord in coords])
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

    return coords, values, points, expected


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


def _with_read_only(coords, pattern):
    return tuple(
        _read_only(coord) if read_only else coord
        for coord, read_only in zip(coords, pattern)
    )


@pytest.mark.parametrize("pattern", READ_ONLY_PATTERNS, ids=_pattern_id)
@pytest.mark.parametrize("container", [list, tuple])
def test_coordinates_may_mix_read_only_and_writable_arrays(pattern, container):
    # Numba gives a read-only array a type of its own, so a tuple that mixes
    # read-only and writable coordinates is a tuple of mixed types. Without
    # the checks the arrays reach the compiled kernel as they are, so each
    # pattern is a different input to the compiler.
    coords, values, points, expected = _multilinear_case(len(pattern))

    result = interp.interp(
        container(_with_read_only(coords, pattern)),
        values,
        points_interp=points,
        bounds_error=False,
        extrap_fill_value=np.inf,
        skip_checks=True,
    )

    np.testing.assert_allclose(result, expected, rtol=1e-12, atol=1e-12)


@pytest.mark.parametrize("pattern", MIXED_PATTERNS, ids=_pattern_id)
def test_checks_copy_mixed_coordinates_before_the_kernel(pattern):
    # With its checks on, interp copies every vector into a new writable
    # float64 array, so every pattern reaches the kernel as the same input.
    coords, values, points, expected = _multilinear_case(len(pattern))

    result = interp.interp(
        _with_read_only(coords, pattern),
        values,
        points_interp=points,
        bounds_error=False,
        extrap_fill_value=np.inf,
    )

    np.testing.assert_allclose(result, expected, rtol=1e-12, atol=1e-12)


@pytest.mark.parametrize("pattern", MIXED_PATTERNS, ids=_pattern_id)
@pytest.mark.parametrize("container", [list, tuple])
def test_dimension_specific_functions_take_mixed_coordinates(pattern, container):
    coords, values, points, expected = _multilinear_case(len(pattern))
    coords = container(_with_read_only(coords, pattern))
    interp_linear = {2: interp.interp_linear_2d, 3: interp.interp_linear_3d}[
        len(coords)
    ]

    result = interp_linear(coords, values, points, extrap_fill_value=np.inf)

    np.testing.assert_allclose(result, expected, rtol=1e-12, atol=1e-12)


@pytest.fixture
def reject_kernel_call(monkeypatch):
    def unexpected(*_args, **_kwargs):
        pytest.fail("Invalid inputs reached the interpolation kernel")

    monkeypatch.setattr(interp, "_interp_validated", unexpected)


@pytest.mark.usefixtures("reject_kernel_call")
@pytest.mark.parametrize(
    "function, dimensions",
    [(interpolate.interp_linear_2d, 2), (interpolate.interp_linear_3d, 3)],
)
def test_dimension_specific_functions_require_exactly_one_vector_per_dimension(
    function,
    dimensions,
):
    coords, values, points, _ = _multilinear_case(dimensions)
    for wrong_count in (coords[:-1], (*coords, coords[0])):
        with pytest.raises(
            ValueError, match=f"Expected {dimensions} coordinate vectors"
        ):
            function(wrong_count, values, points)


@pytest.mark.usefixtures("reject_kernel_call")
@pytest.mark.parametrize("dimensions", [1, 2, 3])
@pytest.mark.parametrize(
    "coord, error, message",
    [
        ([0.0, 1.0], TypeError, "NumPy array"),
        (np.array([0.0, 1.0], dtype=complex), TypeError, "real coordinates"),
        (np.ma.array([0.0, 1.0], mask=[False, True]), TypeError, "unmasked"),
        (np.array([[0.0, 1.0]]), ValueError, "1D"),
        (np.array([]), ValueError, "at least two"),
        (np.array([0.0]), ValueError, "at least two"),
        (np.array([0.0, np.nan]), ValueError, "finite"),
        (np.array([0.0, np.inf]), ValueError, "finite"),
        (np.array([1.0, 1.0]), ValueError, "strictly ascending"),
        (np.array([1.0, 0.0]), ValueError, "strictly ascending"),
        (np.array([-1e308, 1e308]), ValueError, "too large for float64"),
    ],
)
def test_invalid_known_vectors_do_not_reach_the_kernel(
    dimensions, coord, error, message
):
    coords = (np.arange(2.0),) * (dimensions - 1) + (coord,)
    values = np.ones((2,) * (dimensions - 1) + (np.size(coord),))
    with pytest.raises(error, match=message):
        _interp_linear(coords, values, np.zeros((1, dimensions)))


@pytest.mark.usefixtures("reject_kernel_call")
@pytest.mark.parametrize("dimensions", [1, 2, 3])
def test_array_shapes_are_checked_before_compilation(dimensions):
    coords, values = _linear_field_grid(dimensions)
    points = np.zeros((1, dimensions))
    for wrong_values in (values[..., None], values[..., :-1]):
        with pytest.raises(ValueError, match="values"):
            _interp_linear(coords, wrong_values, points)
        for skip in (False, True):
            with pytest.raises(ValueError, match="values"):
                interpolate.interp(
                    coords, wrong_values, points_interp=points, skip_checks=skip
                )
    for wrong_points in (points[0], points[:, :-1], np.empty((0, dimensions + 1))):
        with pytest.raises(ValueError, match="points_interp"):
            _interp_linear(coords, values, wrong_points)
        for skip in (False, True):
            with pytest.raises(ValueError, match="points_interp"):
                interpolate.interp(
                    coords, values, points_interp=wrong_points, skip_checks=skip
                )


@pytest.mark.usefixtures("reject_kernel_call")
@pytest.mark.parametrize("dtype", [np.float16, np.complex128, object])
def test_dimension_specific_functions_reject_unsupported_dtypes(dtype):
    coords, values = _linear_field_grid(1)
    points = np.zeros((1, 1))
    with pytest.raises(TypeError, match="values"):
        interpolate.interp_linear_1d(coords[0], values.astype(dtype), points)
    with pytest.raises(TypeError, match="points_interp"):
        interpolate.interp_linear_1d(coords[0], values, points.astype(dtype))


def test_bounds_are_checked_before_integer_coordinates_are_rounded():
    origin = 2**53
    coord = np.array([origin + 4, origin + 8], dtype=np.int64)
    points = np.array([[origin + 3]], dtype=np.int64)
    assert float(points[0, 0]) == float(coord[0])
    with pytest.raises(ValueError, match="must be within"):
        interpolate.interp((coord,), np.array([1.0, 2.0]), points_interp=points)


@pytest.mark.parametrize("dimensions", [2, 3])
def test_a_strided_coordinate_view_may_sit_beside_contiguous_ones(dimensions):
    # Every other value of a longer array is not contiguous in memory, which
    # also gives it a Numba type of its own.
    coords, values, points, expected = _multilinear_case(dimensions)
    padded = np.zeros(2 * coords[0].size)
    padded[::2] = coords[0]
    strided = padded[::2]
    assert not strided.flags.c_contiguous

    result = interp.interp(
        (strided, *coords[1:]),
        values,
        points_interp=points,
        bounds_error=False,
        extrap_fill_value=np.inf,
        skip_checks=True,
    )

    np.testing.assert_allclose(result, expected, rtol=1e-12, atol=1e-12)


def _interp_linear(coords, values, points, extrap_fill_value=None):
    """Interpolate with the dimension-specific function for the coords given."""
    if len(coords) == 1:
        return interp.interp_linear_1d(coords[0], values, points, extrap_fill_value)
    interp_linear = {2: interp.interp_linear_2d, 3: interp.interp_linear_3d}[
        len(coords)
    ]
    return interp_linear(coords, values, points, extrap_fill_value)


def _probe_coordinates(coord, rng):
    """Coordinates that probe every cell of one dimension's coords.

    They are the coords themselves, and in each cell its centre, the points a
    millionth of its width inside each of its ends, and three random points.
    """
    lower, width = coord[:-1], np.diff(coord)
    fractions = np.concatenate([[0.5, 1e-6, 1 - 1e-6], rng.uniform(0.0, 1.0, 3)])
    inside = lower[:, None] + fractions[None, :] * width[:, None]
    return np.unique(np.concatenate([coord, inside.ravel()]))


# Coords whose neighbouring cells differ in width by factors of up to 2e9. The
# first cell of the first dimension is its narrowest, and of the second its
# widest. As in EVEN_COORDS, each dimension has its own number of values.
UNEVEN_COORDS = (
    np.array([-3.0, -3.0 + 1e-9, -1.0, 0.0, 0.5, 6.0]),
    np.array([10.0, 14.0, 14.0 + 2e-9, 14.5, 15.0]),
    np.array([-20.0, -19.0, -18.75, -18.75 + 1e-6, -17.0, -16.999, -12.0]),
)


@pytest.mark.parametrize(
    "dimensions, function, current, previous",
    [
        (1, interpolate.interp_linear_1d, "coord_known", "axis_known"),
        (2, interpolate.interp_linear_2d, "coords_known", "axes_known"),
        (3, interpolate.interp_linear_3d, "coords_known", "axes_known"),
    ],
)
def test_dimension_specific_keywords_and_positional_order(
    dimensions,
    function,
    current,
    previous,
):
    coords = UNEVEN_COORDS[:dimensions]
    known = coords[0] if dimensions == 1 else coords
    values = _multilinear(_grid_points(coords)).reshape([c.size for c in coords])
    points = np.array([[0.25, 11.0, -18.0], [-4.0, 11.0, -18.0]])[:, :dimensions].copy()
    expected = [_multilinear(points)[0], -123.0]
    for name in (current, previous):
        result = function(
            values=values,
            points_interp=points,
            extrap_fill_value=-123.0,
            **{name: known},
        )
        np.testing.assert_allclose(result, expected)
    np.testing.assert_allclose(function(known, values, points, -123.0), expected)


@pytest.mark.parametrize("dimensions", [1, 2, 3])
def test_each_cell_is_weighted_by_its_own_width(dimensions):
    # Linear interpolation reproduces a multilinear polynomial exactly
    # however the cells of the grid differ in width, so every point probed
    # must give the polynomial's value. Weighting a cell by the width of
    # another, such as the first, does not, and makes the values jump at
    # the ends of the cell.
    rng = np.random.default_rng(dimensions)
    coords = UNEVEN_COORDS[:dimensions]
    values = _multilinear(_grid_points(coords)).reshape(
        [coord.size for coord in coords]
    )
    points = _grid_points([_probe_coordinates(coord, rng) for coord in coords])

    result = _interp_linear(coords, values, points)

    np.testing.assert_allclose(
        result, _multilinear(points), rtol=0, atol=1e-12 * np.abs(values).max()
    )


@pytest.mark.parametrize("dimensions", [1, 2, 3])
def test_the_dimension_specific_functions_agree_with_scipy_on_uneven_coords(
    dimensions,
    monkeypatch,
):
    # test_1d_vs_scipy, test_2d_vs_scipy, and test_3d_vs_scipy compare evenly
    # spaced coords.
    rng = np.random.default_rng(10 * dimensions + 1)
    coords = UNEVEN_COORDS[:dimensions]
    values = rng.uniform(90.0, 110.0, [coord.size for coord in coords])
    points = _grid_points([_probe_coordinates(coord, rng) for coord in coords])

    checks = []
    # Exercise the checked public path and the private path gamma reuses.
    check_coords = interp._check_coords  # pylint: disable=protected-access

    def count_checks(known, *, require_uniform):
        checks.append(require_uniform)
        check_coords(known, require_uniform=require_uniform)

    monkeypatch.setattr(interp, "_check_coords", count_checks)
    result = _interp_linear(coords, values, points)
    assert checks == [False]

    expected = scipy.interpolate.RegularGridInterpolator(coords, values)(points)
    np.testing.assert_allclose(result, expected, rtol=1e-12, atol=0)

    # Gamma reuses the known vectors, values, and their validation across shells.
    repeated = interp._interp_validated(  # pylint: disable=protected-access
        coords_known=coords,
        values=values,
        points_interp=points,
        extrap_fill_value=np.nan,
    )
    np.testing.assert_array_equal(repeated, result)
    assert checks == [False]


@pytest.mark.parametrize("spacing", ["even", "uneven"])
@pytest.mark.parametrize("dimensions", [1, 2, 3])
def test_each_grid_point_gives_its_own_value(dimensions, spacing):
    rng = np.random.default_rng(20 * dimensions + (spacing == "uneven"))
    coords = {"even": EVEN_COORDS, "uneven": UNEVEN_COORDS}[spacing][:dimensions]
    shape = [coord.size for coord in coords]
    # Magnitudes from 1e-20 to 1e20, so that arithmetic which is not exact at
    # a grid point, such as fast-math's v0 + (v1 - v0) * w, shows up.
    values = rng.uniform(-1.0, 1.0, shape) * 10.0 ** rng.uniform(-20.0, 20.0, shape)

    result = _interp_linear(coords, values, _grid_points(coords))

    # A grid point lies in a cell with a weight of exactly 0 or 1 along each
    # axis, so its value is exact. A cell of zero width at the lowest corner
    # would give 0 / 0 there instead.
    np.testing.assert_array_equal(result, values.ravel())


@pytest.mark.parametrize("spacing", ["even", "uneven"])
@pytest.mark.parametrize("dimensions", [1, 2, 3])
def test_grid_points_keep_their_values_beside_extreme_values(dimensions, spacing):
    # Neighbouring values of opposite sign near the largest float64 overflow
    # if their difference is formed, which a weight of 0 must not do.
    coords = {"even": EVEN_COORDS, "uneven": UNEVEN_COORDS}[spacing][:dimensions]
    indices = np.indices([coord.size for coord in coords]).sum(axis=0)
    values = 1e308 * (1 - 2 * (indices % 2))

    result = _interp_linear(coords, values, _grid_points(coords))

    np.testing.assert_array_equal(result, values.ravel())


@pytest.mark.parametrize("skip_checks", [False, True])
def test_interp_keeps_a_stored_value_beside_extreme_values(skip_checks):
    result = interp.interp(
        (np.array([0.0, 1.0, 2.0]),),
        np.array([20.0, 1e308, -1e308]),
        points_interp=np.array([[1.0]]),
        skip_checks=skip_checks,
    )

    np.testing.assert_array_equal(result, [1e308])


@pytest.mark.parametrize("coordinate", [np.nan, np.inf, -np.inf])
@pytest.mark.parametrize("dimensions", [1, 2, 3])
def test_a_query_coordinate_that_is_not_finite_gets_the_fill_value(
    dimensions, coordinate
):
    coords = EVEN_COORDS[:dimensions]
    values = np.ones([coord.size for coord in coords])
    inside = [coord[1] for coord in coords]
    points = np.array(
        [inside[:k] + [coordinate] + inside[k + 1 :] for k in range(dimensions)]
    )

    result = _interp_linear(coords, values, points, extrap_fill_value=-7.0)

    np.testing.assert_array_equal(result, np.full(dimensions, -7.0))


@pytest.mark.parametrize("dimensions", [1, 2, 3])
def test_a_cell_nearly_as_wide_as_float64_allows_is_interpolated(dimensions):
    # The cell from 1 to 1e308 is finite, but the product of its width and a
    # difference of values overflows, so the weight must be formed first.
    coords = (np.array([0.0, 1.0, 1e308]),) * dimensions
    along_axis = np.array([18.0, 20.0, 100.0])
    values = sum(np.ix_(*[along_axis] * dimensions))
    midpoint = np.full((1, dimensions), 0.5 * 1e308)

    result = _interp_linear(coords, values, midpoint)

    np.testing.assert_allclose(result, [60.0 * dimensions], rtol=1e-15, atol=0)


@pytest.mark.parametrize(
    "dimensions, axis_index", [(1, 0), (2, 0), (2, 1), (3, 0), (3, 1), (3, 2)]
)
def test_a_point_just_below_a_cells_upper_end_keeps_the_lower_ends_share(
    dimensions, axis_index
):
    # One float64 step below 1 on [-1, 1], the lower end's weight is 2**-54.
    # Formed as 1 - w, with w rounded to 1, it would be 0. Here the lower
    # end's value of 2**54 contributes 1, the whole exact result.
    coords = (np.array([-1.0, 1.0]),) * dimensions
    values = np.zeros((2,) * dimensions)
    lower_end = [slice(None)] * dimensions
    lower_end[axis_index] = 0
    values[tuple(lower_end)] = 2.0**54
    point = np.zeros((1, dimensions))
    point[0, axis_index] = np.nextafter(1.0, 0.0)

    result = _interp_linear(coords, values, point)

    np.testing.assert_array_equal(result, [1.0])


@pytest.mark.parametrize("far_end", ["upper", "lower"])
@pytest.mark.parametrize(
    "dimensions, axis_index", [(1, 0), (2, 0), (2, 1), (3, 0), (3, 1), (3, 2)]
)
def test_a_far_ends_share_is_kept_where_its_weight_would_underflow(
    dimensions, axis_index, far_end
):
    # A point 2**-576 from one end of a cell 2**500 wide gives the far end a
    # weight of 2**-1076, which rounds to 0 in float64. The far end's value of
    # 2**1023 contributes 2**-53, the whole exact result, which float64
    # holds.
    coord = np.array([0.0, 2.0**500] if far_end == "upper" else [-(2.0**500), 0.0])
    coords = (coord,) * dimensions
    values = np.zeros((2,) * dimensions)
    far_face = [slice(None)] * dimensions
    far_face[axis_index] = 1 if far_end == "upper" else 0
    values[tuple(far_face)] = 2.0**1023
    point = np.zeros((1, dimensions))
    point[0, axis_index] = 2.0**-576 if far_end == "upper" else -(2.0**-576)

    result = _interp_linear(coords, values, point)

    np.testing.assert_array_equal(result, [2.0**-53])


@pytest.mark.parametrize("far_end", ["upper", "lower"])
@pytest.mark.parametrize(
    "dimensions, axis_index", [(1, 0), (2, 0), (2, 1), (3, 0), (3, 1), (3, 2)]
)
def test_both_ends_keep_their_shares_where_the_far_weight_is_subnormal(
    dimensions, axis_index, far_end
):
    # A point 3e-305 from one end of a cell 3e10 wide gives the far end a
    # weight of 1e-315, a subnormal float64 with about 28 significant bits.
    # The far value of 7e300 contributes about 7e-15 and the near value of
    # 2e-15 nearly all of its own, so both shares must be kept to float64
    # precision.
    width, distance = 3e10, 3e-305
    near_value, far_value = 2e-15, 7e300
    coord = np.array([0.0, width] if far_end == "upper" else [-width, 0.0])
    coords = (coord,) * dimensions
    values = np.full((2,) * dimensions, near_value)
    far_face = [slice(None)] * dimensions
    far_face[axis_index] = 1 if far_end == "upper" else 0
    values[tuple(far_face)] = far_value
    point = np.zeros((1, dimensions))
    point[0, axis_index] = distance if far_end == "upper" else -distance

    result = _interp_linear(coords, values, point)

    weight = fractions.Fraction(distance) / fractions.Fraction(width)
    expected = float(
        fractions.Fraction(near_value) * (1 - weight)
        + fractions.Fraction(far_value) * weight
    )
    np.testing.assert_allclose(result, [expected], rtol=1e-14, atol=0)


@pytest.mark.parametrize("dimensions", [2, 3])
def test_shares_are_kept_where_weights_would_underflow_along_every_axis(
    dimensions,
):
    # At 2**-576 along every axis of cells 2**500 wide, each far end's weight
    # is 2**-1076. The corners one step from the origin along a single axis
    # hold 2**1023 and contribute 2**-53 each; the others contribute less
    # than 2**-1074. Each axis's blend must apply its own power of two.
    coords = (np.array([0.0, 2.0**500]),) * dimensions
    values = np.full((2,) * dimensions, 2.0**1023)
    values[(0,) * dimensions] = 0.0
    point = np.full((1, dimensions), 2.0**-576)

    result = _interp_linear(coords, values, point)

    np.testing.assert_array_equal(result, [dimensions * 2.0**-53])


# The smallest positive float64. Every float64 below the smallest normal
# float64, about 2.2e-308, is a multiple of it.
SMALLEST_POSITIVE_FLOAT64 = 2.0**-1074


# Equal ends give the same values along every axis, so they need only one
# axis per number of dimensions; ends of 1 and 5 run along each axis.
TINY_MIDPOINT_CASES = [
    pytest.param(
        dimensions,
        axis_index,
        ends,
        midpoint,
        id=f"{dimensions}d-axis{axis_index}-{ends}",
    )
    for dimensions in (1, 2, 3)
    for axis_index in range(dimensions)
    for ends, midpoint in (((1, 5), 3), ((1, 1), 1), ((3, 3), 3))
    if axis_index == 0 or ends[0] != ends[1]
]


@pytest.mark.parametrize("dimensions, axis_index, ends, midpoint", TINY_MIDPOINT_CASES)
def test_a_tiny_result_is_rounded_once_where_its_shares_are_subnormal(
    dimensions, axis_index, ends, midpoint
):
    # In units of the smallest positive float64, the midpoint of values of 1
    # and 5 along one axis is 3, which float64 holds. Rounded to a multiple
    # of the unit each on its own, the shares 0.5 and 2.5 would be 0 and 2,
    # and the result 2; those of 1 and 1 would give 0, and of 3 and 3, 4.
    # Along the other dimensions the values do not change, and the weights are 0.5.
    unit = SMALLEST_POSITIVE_FLOAT64
    coords = (np.array([0.0, 1.0]),) * dimensions
    shape = [1] * dimensions
    shape[axis_index] = 2
    along_axis = unit * np.array(ends, dtype=np.float64).reshape(shape)
    values = np.broadcast_to(along_axis, (2,) * dimensions).copy()
    point = np.full((1, dimensions), 0.5)

    result = _interp_linear(coords, values, point)

    np.testing.assert_array_equal(result, [midpoint * unit])


def _exact_linear_interpolation(coords, values, point):
    """Linear interpolation at a point inside the grid, in exact arithmetic.

    The coords, the values, and the point's coordinates must be float64 or
    integers, which `fractions.Fraction` holds exactly.
    """
    lower_indices, upper_weights = [], []
    for coord, coordinate in zip(coords, point):
        index = min(
            int(np.searchsorted(coord, coordinate, side="right")) - 1, coord.size - 2
        )
        lower, upper = (fractions.Fraction(float(coord[k])) for k in (index, index + 1))
        lower_indices.append(index)
        upper_weights.append(
            (fractions.Fraction(float(coordinate)) - lower) / (upper - lower)
        )

    result = fractions.Fraction(0)
    for corner in itertools.product([0, 1], repeat=len(coords)):
        weight = fractions.Fraction(1)
        for at_upper, upper_weight in zip(corner, upper_weights):
            weight *= upper_weight if at_upper else 1 - upper_weight
        index = tuple(k + at_upper for k, at_upper in zip(lower_indices, corner))
        result += weight * fractions.Fraction(values[index].item())
    return result


@pytest.mark.parametrize("dimensions", [1, 2, 3])
def test_tiny_values_are_interpolated_to_the_nearest_float64(dimensions):
    # In units of the smallest positive float64, the values are integers from
    # -40 to 40 and the points' weights multiples of 1/16, so the exact result
    # is a multiple of 16**-dimensions. Float64 holds only whole units here,
    # so the result must be the exact one rounded once to the nearest unit,
    # with ties to even, as Python's round gives for a Fraction.
    unit = SMALLEST_POSITIVE_FLOAT64
    rng = np.random.default_rng(dimensions)
    coord = np.array([0.0, 1.0, 2.0, 3.0])
    coords = (coord,) * dimensions
    counts = rng.integers(-40, 41, (coord.size,) * dimensions)
    points = rng.integers(0, 3 * 16 + 1, (300, dimensions)) / 16

    result = _interp_linear(coords, unit * counts.astype(np.float64), points)

    expected = [
        round(_exact_linear_interpolation(coords, counts, point)) * unit
        for point in points
    ]
    np.testing.assert_array_equal(result, expected)


def test_interp_rounds_a_tiny_result_once():
    unit = SMALLEST_POSITIVE_FLOAT64
    result = interp.interp(
        (np.array([0.0, 1.0]),),
        unit * np.array([1.0, 5.0]),
        points_interp=np.array([[0.5]]),
    )

    np.testing.assert_array_equal(result, [3 * unit])


@pytest.mark.parametrize("dtype", [np.int8, np.int16, np.int32, np.int64])
@pytest.mark.parametrize("dimensions", [2, 3])
def test_a_tiny_result_from_integer_minimum_values_is_rounded_once(dimensions, dtype):
    # Two corners hold the integer type's minimum, whose magnitude the type
    # cannot hold, and the others 0. On cells 2**bits wide, at 5 units of the
    # smallest positive float64 above the lower ends of the last two dimensions,
    # each of the two shares is just above -2.5 units, so the exact result
    # rounds to -5 units. Rounded each on its own, the shares gave -4.
    unit = SMALLEST_POSITIVE_FLOAT64
    integer_type = np.iinfo(dtype)
    coords = (np.array([0.0, 2.0**integer_type.bits]),) * dimensions
    values = np.zeros((2,) * dimensions, dtype=dtype)
    leading = (0,) * (dimensions - 2)
    values[leading + (0, 1)] = values[leading + (1, 0)] = integer_type.min
    point = np.array([[0.0] * (dimensions - 2) + [5 * unit, 5 * unit]])

    result = _interp_linear(coords, values, point)

    exact = _exact_linear_interpolation(coords, values, point[0])
    assert round(exact / fractions.Fraction(unit)) == -5
    np.testing.assert_array_equal(result, [-5 * unit])


@pytest.mark.parametrize(
    "scale, y",
    [(1.0, 2.0**-1000), (2.0**-980, 2.0**-60)],
    ids=["ordinary shares", "tiny shares"],
)
@pytest.mark.parametrize("dimensions", [2, 3])
def test_shares_that_cancel_are_added_in_the_order_of_the_blend(dimensions, scale, y):
    # In units of the scale, the blend along the first axis gives 0 at y = 0,
    # from 1 and -1, and -1 at y = 1, from -3 and 1, so the result is exactly
    # -y. Added in the order of the corners instead, the share of -3, -1.5 * y,
    # is lost beside that of 1, 0.5, and the result comes out as y / 2, of
    # the wrong sign. With ordinary shares, whose sum is tiny, the blend's
    # result stands; with tiny shares, they are formed again and added as the
    # blend adds them. In 3D, the plane at z = 1 holds 2, -5, -2, and 3, whose
    # blend along the first axis gives 0 and -1 too.
    coord = np.array([0.0, 1.0])
    values = scale * np.array([[1.0, -3.0], [-1.0, 1.0]])
    point = [0.5, y]
    if dimensions == 3:
        upper_plane = scale * np.array([[2.0, -5.0], [-2.0, 3.0]])
        values = np.stack([values, upper_plane], axis=-1)
        point.append(0.25)

    result = _interp_linear((coord,) * dimensions, values, np.array([point]))

    np.testing.assert_array_equal(result, [-scale * y])


def test_shares_of_ordinary_size_that_cancel_exactly_give_0():
    # In the cell from (1, 2097152) to (2, 4194304), the corners hold w, -w,
    # -w, and w, so at x = 1.5 the blend along x is exactly 0 at both ends of
    # the cell in y, and so is the exact result. Added in the order of the
    # corners instead, the shares gave 2.1e-15.
    w = 82.77025938204417
    coords = (np.array([0.0, 1.0, 2.0]), np.array([0.0, 2097152.0, 4194304.0]))
    values = np.array([[w, w, -w], [w, w, -w], [w, -w, w]])
    point = np.array([[1.5, 2097152.0000000005]])

    result = interp.interp_linear_2d(coords, values, point)

    assert _exact_linear_interpolation(coords, values, point[0]) == 0
    np.testing.assert_array_equal(result, [0.0])


@pytest.mark.parametrize("query_zero", [0.0, -0.0], ids=["query+0", "query-0"])
@pytest.mark.parametrize("coord_zero", [0.0, -0.0], ids=["coord+0", "coord-0"])
@pytest.mark.parametrize("place", ["lower", "middle", "upper"])
@pytest.mark.parametrize("value", [0.0, -0.0], ids=["value+0", "value-0"])
@pytest.mark.parametrize("neighbour", [-1.0, 1.0], ids=["neighbour-1", "neighbour+1"])
@pytest.mark.parametrize("dimensions", [1, 2, 3])
def test_a_grid_point_keeps_the_sign_of_a_zero_value(
    dimensions, neighbour, value, place, coord_zero, query_zero
):
    # Every other corner of the cell has a weight of 0 at the grid point and
    # takes no part, so the grid point keeps the sign of its own value,
    # whatever the signs of its neighbours. The grid point is at a coordinate
    # of 0 at the lower end, the middle, or the upper end of each dimension's
    # coords, and the coordinate and the point may be zeros of opposite signs,
    # whose difference, a weight of 0, can then be -0.0.
    coord = {
        "lower": [coord_zero, 1.0],
        "middle": [-1.0, coord_zero, 1.0],
        "upper": [-1.0, coord_zero],
    }[place]
    coords = (np.array(coord),) * dimensions
    values = np.full((len(coord),) * dimensions, neighbour)
    values[(coord.index(coord_zero),) * dimensions] = value
    point = np.full((1, dimensions), query_zero)

    result = _interp_linear(coords, values, point)

    np.testing.assert_array_equal(result, [0.0])
    assert np.signbit(result[0]) == np.signbit(value)


@pytest.mark.parametrize(
    "coord, index, query_zero",
    [([0.0, 1.0], 0, -0.0), ([-1.0, -0.0], 1, 0.0)],
    ids=["lower-coord+0-query-0", "upper-coord-0-query+0"],
)
@pytest.mark.parametrize("dimensions", [1, 2, 3])
def test_interp_keeps_the_sign_of_a_zero_value_at_a_grid_point(
    dimensions, coord, index, query_zero
):
    # interp converts the coords and values to float64 and passes them, with
    # these float64 points, to the kernels, so one case at each end of a
    # dimension's coords, where the coordinate and the point are zeros of
    # opposite signs, stands for the kernels' cases above.
    coords = (np.array(coord),) * dimensions
    values = np.ones((2,) * dimensions)
    values[(index,) * dimensions] = -0.0
    # interp's checks read a row of the points for each dimension, so the
    # point is given three times.
    points = np.full((3, dimensions), query_zero)

    result = interp.interp(coords, values, points_interp=points)

    np.testing.assert_array_equal(result, [0.0] * 3)
    assert np.all(np.signbit(result))


# The dimensions along which a point is on a coordinate, in two and three
# dimensions, leaving out a grid point, which is on one along every axis.
LINE_AND_PLANE_CASES = [
    pytest.param(
        dimensions, zero_axes, id=f"{dimensions}d-on{''.join(map(str, zero_axes))}"
    )
    for dimensions in (2, 3)
    for count in range(1, dimensions)
    for zero_axes in itertools.combinations(range(dimensions), count)
]


@pytest.mark.parametrize("held", [False, True], ids=["ordinary", "held"])
@pytest.mark.parametrize("query_zero", [0.0, -0.0], ids=["query+0", "query-0"])
@pytest.mark.parametrize("coord_zero", [0.0, -0.0], ids=["coord+0", "coord-0"])
@pytest.mark.parametrize("place", ["lower", "upper"])
@pytest.mark.parametrize("value", [0.0, -0.0], ids=["value+0", "value-0"])
@pytest.mark.parametrize("dimensions, zero_axes", LINE_AND_PLANE_CASES)
def test_a_point_on_a_line_or_plane_of_zeros_keeps_their_sign(
    dimensions, zero_axes, value, place, coord_zero, query_zero, held
):
    # The point is on a coordinate of 0 at the lower or upper end of each axis
    # given, where the coordinate and the point may be zeros of opposite signs,
    # and inside the cell [1, 2], at 1.5, along the others, or inside the cell
    # [0, 2**500], at 2**-576, where the upper end's weight is held as a
    # fraction and a power of two. Only the values on the line or plane
    # through the point take part, and they are zeros of one sign, which
    # linear interpolation keeps.
    coord_with_zero = [coord_zero, 1.0] if place == "lower" else [-1.0, coord_zero]
    zero_index = 0 if place == "lower" else 1
    other_coord, other_point = (
        ([0.0, 2.0**500], 2.0**-576) if held else ([1.0, 2.0], 1.5)
    )
    on_zero = [d in zero_axes for d in range(dimensions)]
    coords = tuple(np.array(coord_with_zero if on else other_coord) for on in on_zero)
    values = np.ones((2,) * dimensions)
    values[tuple(zero_index if on else slice(None) for on in on_zero)] = value
    point = np.array([[query_zero if on else other_point for on in on_zero]])

    result = _interp_linear(coords, values, point)

    np.testing.assert_array_equal(result, [0.0])
    assert np.signbit(result[0]) == np.signbit(value)


@pytest.mark.parametrize("scale", [1.0, 2.0**-1000], ids=["ordinary", "tiny"])
@pytest.mark.parametrize("bad", [np.nan, np.inf, -np.inf], ids=str)
@pytest.mark.parametrize("index", [2, 3])
@pytest.mark.parametrize("dimensions", [1, 2, 3])
def test_a_value_with_a_weight_of_0_does_not_reach_the_result(
    dimensions, index, bad, scale
):
    # The values follow 10 + x + 2 * y + 3 * z, apart from a NaN or infinite
    # value at the grid point whose indices are all `index`: 2, the centre of
    # the grid, or 3, beside the highest coordinate, whose cell is the one
    # below it. A point on a coordinate, along any axis, is interpolated from
    # the values on that coordinate alone, as linear interpolation is, so the
    # bad value reaches only the points at which its weight is not 0: those
    # inside the cells next to it, and on the edges and faces of those cells
    # that pass through it. Multiplied by a weight of 0, it would give NaN at
    # the other points of those cells. Scaled to 2**-1000, every result that
    # the bad value does not reach takes the path that forms a tiny result
    # again from its shares, which must not reach the bad value either. That
    # path gives the blend's result here; the next test meets a result that
    # it changes.
    coord = np.arange(5.0)
    coords = (coord,) * dimensions
    slopes = np.array([1.0, 2.0, 3.0])[:dimensions]
    values = scale * (10 + sum(np.ix_(*[slope * coord for slope in slopes])))
    values[(index,) * dimensions] = bad
    coordinates = np.array([0.0, 0.5, 1.0, 1.25, 1.5, 2.0, 2.5, 3.0, 3.75, 4.0])
    points = np.array(list(itertools.product(coordinates, repeat=dimensions)))

    result = _interp_linear(coords, values, points)

    # The bad value contributes where each coordinate is `index`, or within 1
    # of it without being on a coordinate.
    reached = np.all(
        (points == index) | ((np.abs(points - index) < 1) & (points % 1 != 0)),
        axis=1,
    )
    expected = np.where(reached, bad, scale * (10 + points @ slopes))
    np.testing.assert_array_equal(result, expected)
    assert np.any(reached) and not np.all(reached)


@pytest.mark.parametrize("bad", [np.nan, np.inf, -np.inf], ids=str)
@pytest.mark.parametrize("dimensions", [2, 3])
def test_a_tiny_result_beside_a_value_with_a_weight_of_0_is_formed_again(
    dimensions, bad
):
    # On the unit cell, the lowest corner holds 1 unit of 2**-1074 and the
    # corner above it along the last axis 5 units, so halfway between them
    # the result is 3 units. Rounded one by one, the shares of 0.5 and 2.5
    # units give 2, so the result must be formed again from its shares.
    # Every other corner holds a NaN or infinite value whose weight is 0,
    # which must take no part in that either. In one dimension a point on a
    # coordinate has one share, so no case there needs forming again.
    unit = 2.0**-1074
    coords = (np.array([0.0, 1.0]),) * dimensions
    values = np.full((2,) * dimensions, bad)
    values[(0,) * dimensions] = unit
    values[(0,) * (dimensions - 1) + (1,)] = 5 * unit
    point = np.array([[0.0] * (dimensions - 1) + [0.5]])

    result = _interp_linear(coords, values, point)

    np.testing.assert_array_equal(result, [3 * unit])


@pytest.mark.parametrize("skip_checks", [False, True])
@pytest.mark.parametrize("dimensions", [1, 2, 3])
def test_coords_whose_spacing_is_subnormal_are_interpolated_linearly(
    dimensions, skip_checks
):
    # The reciprocal of 2**-1030 overflows float64, and v0.41.0 returned NaN
    # and infinity on these coords. Each cell's weights here are 0, 0.5, or 1.
    spacing = 2.0**-1030
    coords = (np.array([0.0, spacing, 2 * spacing]),) * dimensions
    along_axis = np.array([20.0, 100.0, 180.0])
    values = sum(np.ix_(*[along_axis] * dimensions))
    coordinates = spacing * np.array([0.0, 0.5, 1.0, 1.5, 2.0])
    points = np.repeat(coordinates[:, None], dimensions, axis=1)

    result = interp.interp(
        coords, values, points_interp=points, skip_checks=skip_checks
    )

    expected = dimensions * np.array([20.0, 60.0, 100.0, 140.0, 180.0])
    np.testing.assert_array_equal(result, expected)


@pytest.mark.parametrize("skip_checks", [False, True])
def test_interp_keeps_a_large_values_share_near_the_other_end_of_its_cell(
    skip_checks,
):
    # At 0 on [-1e150, 1], the lower end's weight is about 1e-150, so its
    # value of 1e150 contributes about 1 and the result is 21 to float64
    # precision. Formed as 1 - w, that weight would be 0, giving 20.
    result = interp.interp(
        (np.array([-1e150, 1.0]),),
        np.array([1e150, 20.0]),
        points_interp=np.array([[0.0]]),
        skip_checks=skip_checks,
    )

    np.testing.assert_allclose(result, [21.0], rtol=1e-15, atol=0)


# Coords that interp counts as evenly spaced, because each spacing matches the
# first within the default tolerances of np.allclose, relative 1e-5 and
# absolute 1e-8, though the cells differ in width by the fraction of the first
# spacing given. The absolute tolerance dominates on finely spaced coords.
NEARLY_EVEN_COORDS = {
    "9e-6 at a spacing of 1": np.array([0.0, 1.0, 2.000009, 3.000009]),
    "9e-3 at a spacing of 1e-6": np.array([0.0, 1e-6, 2.009e-6, 3.009e-6]),
    "0.9 at a spacing of 1e-8": np.array([0.0, 1e-8, 2.9e-8, 3.9e-8]),
    "-0.8 to 0.9 at a spacing of 1e-8": np.cumsum(
        [0.0, 1e-8, 1.9e-8, 0.2e-8, 1.5e-8, 0.6e-8]
    ),
}


@pytest.mark.parametrize("skip_checks", [False, True])
@pytest.mark.parametrize("dimensions", [1, 2, 3])
@pytest.mark.parametrize("coord", NEARLY_EVEN_COORDS.values(), ids=NEARLY_EVEN_COORDS)
def test_nearly_evenly_spaced_coords_are_interpolated_linearly(
    coord, dimensions, skip_checks
):
    assert np.allclose(np.diff(coord), coord[1] - coord[0])
    rng = np.random.default_rng(dimensions)
    coords = (coord,) * dimensions
    values = rng.uniform(90.0, 110.0, [coord.size] * dimensions)
    points = _grid_points([_probe_coordinates(coord, rng) for coord in coords])

    result = interp.interp(
        coords, values, points_interp=points, skip_checks=skip_checks
    )

    expected = scipy.interpolate.RegularGridInterpolator(coords, values)(points)
    np.testing.assert_allclose(result, expected, rtol=1e-12, atol=0)


@pytest.mark.parametrize("queries", [(), (np.ones((1, 2)),), (np.ones(1), np.ones(2))])
def test_cartesian_queries_need_one_vector_per_dimension(queries):
    with pytest.raises(ValueError, match="1D vector in coords_interp"):
        interp.interp((np.arange(3.0),), np.ones(3), coords_interp=queries)


@pytest.mark.parametrize("dtype", [np.int64, np.uint64])
@pytest.mark.parametrize("paired", [True, False])
@pytest.mark.parametrize("function", [interp.interp, interp.interp_linear_scipy])
def test_mixed_query_checks_exact_integer_before_stacking(dtype, paired, function):
    n = 2**53
    coords = (np.array([0, n], dtype=dtype), np.array([0.0, 1.0]))
    values = np.array([[1.0, 2.0], [3.0, 4.0]])
    if paired:
        query = {"points_interp": np.array([[n, 1], [n + 1, 1]], dtype=dtype)}
    else:
        query = {"coords_interp": (np.array([n, n + 1], dtype=dtype), np.array([1.0]))}
    with pytest.raises(ValueError, match="must be within"):
        function(coords, values, **query)
    np.testing.assert_equal(
        function(coords, values, **query, bounds_error=False), [4.0, np.nan]
    )
    with pytest.raises(ValueError, match="exactly"):
        function((np.array([0.0, float(n + 2)]), coords[1]), values, **query)


@pytest.mark.parametrize("dtype", [np.int32, np.uint32, np.float32, np.dtype(">f8")])
@pytest.mark.parametrize("dimensions", [1, 2, 3])
def test_dimension_specific_coordinates_promote_exactly(dtype, dimensions):
    coord = np.array([0, 1, 2], dtype=dtype)
    values = np.broadcast_to(np.array([1.0, 3.0, 5.0]), (3,) * dimensions)
    points = np.array([[0.25] * dimensions, [1.5] * dimensions])
    np.testing.assert_equal(
        _interp_linear((coord,) * dimensions, values, points), [1.5, 4.0]
    )
    if dimensions == 1:
        alias = {"axis_known": coord}
        np.testing.assert_equal(
            interp.interp_linear_1d(values=values, points_interp=points, **alias),
            [1.5, 4.0],
        )


@pytest.mark.usefixtures("reject_kernel_call")
@pytest.mark.parametrize("dtype", [np.int64, np.uint64])
def test_inexact_integer_does_not_reach_the_kernel(dtype):
    n = 2**53
    values = np.array([0.0, 1.0])
    with pytest.raises(ValueError, match="exactly"):
        interp.interp_linear_1d(
            np.array([0, n + 1], dtype=dtype), values, np.array([[0.0]])
        )
    with pytest.raises(ValueError, match="exactly"):
        interp.interp_linear_1d(
            np.array([0, n + 2], dtype=dtype), values, np.array([[n + 1]], dtype=dtype)
        )


def test_cartesian_vector_refuses_precision_loss_within_a_python_list():
    with pytest.raises((ValueError, TypeError), match="integer"):
        interp.interp(
            (np.array([0.0, 2.0**53]),),
            np.array([1.0, 2.0]),
            coords_interp=([0.0, 2**53 + 1],),
        )
