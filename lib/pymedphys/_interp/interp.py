# Copyright (C) 2026 Marchant Van der Walt
# Copyright (C) 2024-2026 Matthew Jennings

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

# pylint: disable = too-many-lines
# The compiled kernels for one, two, and three dimensions share this module.

import math
from collections.abc import Callable, Sequence
from functools import cache, wraps
from typing import ParamSpec, TypeVar

from pymedphys._imports import numba as nb, numpy as np, plt, scipy

from pymedphys._grid.arrays import read_only_values

# The smallest normal float64, np.finfo(np.float64).tiny. A weight below it
# has fewer significant bits, and one below about half of 4.9e-324 is 0.
_SMALLEST_NORMAL_FLOAT64 = 2.2250738585072014e-308

# 2**53 times the smallest normal float64, about 2e-292. A share, a value
# times its weights, below the smallest normal float64 is rounded on its own
# to a multiple of 2**-1074. Where the result and every share are below
# 2**_SMALL_EXPONENT, those roundings can exceed one relative to the shares'
# magnitudes, and the kernels form the result again from the shares scaled
# by a common power of two. Where a share is at least 2**-973, each, at most
# 2**-1075, is far below a rounding relative to it, 2**-1026.
_SMALL_EXPONENT = -969
_SMALL_RESULT = 2.0**_SMALL_EXPONENT

# An exponent below that of any share, for a cell whose shares are all 0.
_NO_SHARE = -(2**20)


def plot_interp_comparison_heatmap(
    values, values_interp, slice_axis: int, slice_number: int, slice_number_interp: int
):
    """
    Plot a comparison heatmap of original and interpolated 3D data slices.

    This function creates a side-by-side heatmap comparison of a slice from the
    original data and a corresponding slice from the interpolated data.

    Parameters
    ----------
    values : array-like
        The original 3D data array.
    values_interp : array-like
        The interpolated 3D data array.
    slice_axis : int
        The axis along which to take the slice (0, 1, or 2).
    slice_number : int
        The index of the slice to display from the original data.
    slice_number_interp : int
        The index of the slice to display from the interpolated data. Note that auto
        matching between the original and interpolated slices is not implemented. The
        user must ensure the slices correspond.

    Returns
    -------
    None
        This function displays the plot directly and does not return any value.

    Notes
    -----
    - The function creates a figure with two subplots side by side.
    - The left subplot shows the slice from the original data.
    - The right subplot shows the slice from the interpolated data.
    - Both heatmaps use the same color scale, determined by the minimum and
      maximum values across both datasets.
    - A shared colorbar is displayed on the right side of the figure.
    - The plot is automatically displayed using plt.show().
    """
    _, (ax1, ax2) = plt.subplots(1, 2)

    plot_min = min(values.min(), values_interp.min())
    plot_max = max(values.max(), values_interp.max())

    ax1.imshow(
        values.take(axis=slice_axis, indices=slice_number), vmin=plot_min, vmax=plot_max
    )

    im2 = ax2.imshow(
        values_interp.take(axis=slice_axis, indices=slice_number_interp),
        vmin=plot_min,
        vmax=plot_max,
    )
    plt.colorbar(im2, ax=(ax1, ax2), orientation="vertical")
    plt.show()


_Parameters = ParamSpec("_Parameters")
_Result = TypeVar("_Result")


def _coordinate_aliases(
    **aliases: str,
) -> Callable[[Callable[_Parameters, _Result]], Callable[_Parameters, _Result]]:
    """Accept earlier keyword spellings while publishing the current signature."""

    def decorate(
        function: Callable[_Parameters, _Result],
    ) -> Callable[_Parameters, _Result]:
        @wraps(function)
        def wrapped(*args: _Parameters.args, **kwargs: _Parameters.kwargs) -> _Result:
            # Presence matters even for an explicit None. Python's own argument
            # binding rejects a keyword that repeats a positional argument.
            for previous, current in aliases.items():
                if previous in kwargs:
                    if current in kwargs:
                        raise TypeError(
                            f"Pass only one of {current!r} and {previous!r}."
                        )
                    kwargs[current] = kwargs.pop(previous)
            return function(*args, **kwargs)

        return wrapped

    return decorate


def _check_shapes(coords_known, values, points_interp, *, cartesian=False):
    # These checks protect every array access in the compiled kernels, which
    # run without bounds checks. An empty batch still needs one column per dimension.
    dimensions = len(coords_known)
    if dimensions not in (1, 2, 3):
        raise ValueError(
            "coords_known must contain one, two, or three coordinate vectors"
        )
    if not isinstance(values, np.ndarray) or (
        not cartesian and not isinstance(points_interp, np.ndarray)
    ):
        raise TypeError("values and points_interp must be NumPy arrays")
    if not cartesian and (
        points_interp.ndim != 2 or points_interp.shape[1] != dimensions
    ):
        raise ValueError(f"points_interp must have shape (n, d) with d={dimensions}")
    if values.ndim != dimensions:
        raise ValueError(f"values must have {dimensions} dimensions")
    for i, coord in enumerate(coords_known):
        if not isinstance(coord, np.ndarray):
            raise TypeError(f"coords_known[{i}] must be a NumPy array")
        if coord.ndim != 1:
            raise ValueError(f"coords_known[{i}] must be a 1D array")
        if coord.size != values.shape[i]:
            raise ValueError(
                f"coords_known[{i}] (size {coord.size}) must match "
                f"values.shape[{i}] ({values.shape[i]})"
            )


def _coordinate_vector(array, name, *, bounds=None, bounds_error=False):
    """Promote one vector before NumPy combines differently typed inputs."""
    if np.ma.isMaskedArray(array) or array.dtype.kind not in "biuf":
        raise TypeError(f"{name} must hold unmasked real coordinates")
    converted = np.asarray(array, dtype=np.float64)
    if array.dtype.kind in "iu" and array.dtype.itemsize >= 8:
        large = array > 2**53
        if array.dtype.kind == "i":
            large |= array < -(2**53)
        if large.any():
            converted = converted.copy()
            # Python compares an integer to the exact value of a float,
            # unlike array comparisons that promote both to float64.
            for index in np.flatnonzero(large):
                value = int(array[index])
                if value == float(converted[index]):
                    continue
                if bounds is not None and not float(bounds[0]) <= value <= float(
                    bounds[-1]
                ):
                    # Mark out-of-range even if it rounded onto an endpoint.
                    converted[index] = np.inf
                else:
                    raise ValueError(
                        f"{name} contains an integer float64 cannot represent exactly. "
                        "Subtract a common integer origin before converting."
                    )
    elif array.dtype.kind == "f" and array.dtype.itemsize > 8:
        if np.any((array != converted) & ~np.isnan(array)):
            raise ValueError(
                f"{name} contains a coordinate float64 cannot represent exactly."
            )
    if bounds_error and (
        np.any(converted < bounds[0]) or np.any(converted > bounds[-1])
    ):
        raise ValueError(f"{name} must be within the range of the known coordinates")
    return converted


def _cartesian_vectors(coords_known, coords_interp, bounds_error):
    # Validate lists too. An integer and a float in a single vector can
    # already lose precision when converted to an array together.
    coords_interp = tuple(read_only_values(vector) for vector in coords_interp)
    if len(coords_interp) != len(coords_known) or any(
        vector.ndim != 1 for vector in coords_interp
    ):
        raise ValueError("Give one 1D vector in coords_interp per dimension.")
    return tuple(
        _coordinate_vector(
            v, f"coords_interp[{i}]", bounds=coords_known[i], bounds_error=bounds_error
        )
        for i, v in enumerate(coords_interp)
    )


def _cartesian_points(vectors):
    meshgrid = np.meshgrid(*vectors, indexing="ij")
    return np.column_stack([component.ravel() for component in meshgrid])


def _query_points(coords_known, points, bounds_error):
    columns = [
        _coordinate_vector(
            points[:, i],
            f"points_interp[:, {i}]",
            bounds=coord,
            bounds_error=bounds_error,
        )
        for i, coord in enumerate(coords_known)
    ]
    return points if points.dtype == np.float64 else np.column_stack(columns)


def _checked_linear(dimensions, coords_known, values, points_interp, extrap_fill_value):
    coords_known = tuple(coords_known)
    if len(coords_known) != dimensions:
        raise ValueError(f"Expected {dimensions} coordinate vectors")
    _check_shapes(coords_known, values, points_interp)
    coords_known = tuple(
        _coordinate_vector(c, f"coords_known[{i}]") for i, c in enumerate(coords_known)
    )
    for name, array in (("values", values), ("points_interp", points_interp)):
        dtype = array.dtype
        if (
            np.ma.isMaskedArray(array)
            or not dtype.isnative
            or (dtype.kind not in "biu" and dtype not in (np.float32, np.float64))
        ):
            raise TypeError(
                f"{name} must have a native boolean, integer, float32, or float64 dtype"
            )
    _check_coords(coords_known, require_uniform=False)
    points_interp = _query_points(coords_known, points_interp, False)
    return _interp_validated(
        coords_known,
        values,
        points_interp,
        np.nan if extrap_fill_value is None else extrap_fill_value,
    )


@cache
def _get_interp_linear_1d():
    # No fast-math in these kernels. It lets LLVM fold the division by the
    # cell's width into the blend, as (v1 - v0) * (x - x0) / width + v0. That
    # overflows where v1 - v0, or that times x - x0, exceeds the largest
    # float64, loses the product where it underflows, gives NaN at a grid
    # point whose value differs from the next value up by more than the
    # largest float64, such as 1e308 beside -1e308, and is not exact at the
    # highest coordinate. Without it, the weights are formed first and are
    # exactly 0 or 1 at a grid point.
    @nb.njit(parallel=True, cache=True)
    def _interp_linear_1d(coord_known, values, points_interp, extrap_fill_value=np.nan):
        values_interp = np.zeros(points_interp.shape[0], dtype=np.float64)

        # pylint: disable=not-an-iterable
        for i in nb.prange(points_interp.shape[0]):
            xpi = points_interp[i, 0]

            if not coord_known[0] <= xpi <= coord_known[-1]:
                values_interp[i] = extrap_fill_value
                continue

            # The point's cell starts at the last coordinate at or below it,
            # so a point on a coordinate lies in the cell above, with a
            # weight of 0. The last coordinate has no cell above it and
            # takes the cell below, with a weight of 1. The bounds test
            # above already keeps the index at 0 or more; the lower clamp
            # only guards it.
            x0_idx = min(
                max(np.searchsorted(coord_known, xpi, side="right") - 1, 0),
                coord_known.size - 2,
            )
            x1_idx = x0_idx + 1
            x0, x1 = coord_known[x0_idx], coord_known[x1_idx]

            # Weight by the width of this cell, not of any other. Form the
            # smaller weight from the point's distance to the nearer end and
            # the larger as its complement. Formed as 1 - w, where w rounds
            # to 1, the smaller weight would be lost, and with it the share
            # of a large value at the far end.
            if xpi - x0 <= x1 - xpi:
                wx1 = (xpi - x0) / (x1 - x0)
                wx0 = 1.0 - wx1
            else:
                wx0 = (x1 - xpi) / (x1 - x0)
                wx1 = 1.0 - wx0

            # A smaller weight below the smallest normal float64 loses
            # precision, or is 0, though the far end's share, its value times
            # the weight, can be far larger. Where the point is not on the
            # nearer end, hold that weight instead as a fraction in
            # (0.25, 1) times 2**e, and apply 2**e only after multiplying by
            # the value. The larger weight is then exactly 1.
            ex0 = ex1 = 0
            if wx1 < _SMALLEST_NORMAL_FLOAT64 and xpi > x0:
                (md, ed), (mw, ew) = math.frexp(xpi - x0), math.frexp(x1 - x0)
                wx1, ex1 = 0.5 * md / mw, ed - ew + 1
            elif wx0 < _SMALLEST_NORMAL_FLOAT64 and x1 > xpi:
                (md, ed), (mw, ew) = math.frexp(x1 - xpi), math.frexp(x1 - x0)
                wx0, ex0 = 0.5 * md / mw, ed - ew + 1

            # A value whose weight is 0 takes no part, even a NaN or infinite
            # one: -0.0 stands in for it, and x + -0.0 is x for every float64.
            # The weight can be -0.0 only where the point and the coordinate are
            # zeros of opposite signs, so it is made +0.0, keeping the share -0.0.
            v0, v1 = np.float64(values[x0_idx]), np.float64(values[x1_idx])
            if wx0 == 0:
                v0, wx0 = -0.0, 0.0
            elif wx1 == 0:
                v1, wx1 = -0.0, 0.0

            if (ex0 | ex1) == 0:
                result = v0 if v0 == v1 and v0 != 0 else v0 * wx0 + v1 * wx1
            else:
                result = math.ldexp(v0 * wx0, ex0) + math.ldexp(v1 * wx1, ex1)

            # Each share below the smallest normal float64 was rounded on its
            # own to a multiple of 2**-1074, so where every share is small,
            # the result can be off by more than a rounding relative to them:
            # the midpoint of 2**-1074 and 5 * 2**-1074 came out as
            # 2 * 2**-1074, not 3. Form such a result again from each share
            # split into a product of mantissas, which cannot underflow, and
            # a power of two. Scale every share by the one power of two that
            # brings the largest just below 2**1020, add them as the blend
            # does, and scale the sum back.
            if abs(result) < _SMALL_RESULT and (v0 != 0 or v1 != 0):
                (mx0, px0), (mx1, px1) = math.frexp(wx0), math.frexp(wx1)
                mxs, pxs = (mx0, mx1), (px0 + ex0, px1 + ex1)
                vs = (v0, v1)
                top = _NO_SHARE
                for jx in range(2):
                    mv, qv = math.frexp(vs[jx])
                    if mv * mxs[jx] != 0.0 and qv + pxs[jx] > top:
                        top = qv + pxs[jx]
                if _NO_SHARE < top <= _SMALL_EXPONENT:
                    shift = 1020 - top
                    total = 0.0
                    for jx in range(2):
                        mv, qv = math.frexp(vs[jx])
                        total += math.ldexp(mv * mxs[jx], qv + pxs[jx] + shift)
                    result = math.ldexp(total, -shift)

            values_interp[i] = result

        return values_interp

    return _interp_linear_1d


@_coordinate_aliases(axis_known="coord_known")
def interp_linear_1d(coord_known, values, points_interp, extrap_fill_value=None):
    """
    Interpolate linearly at points on a 1D grid, including uneven spacing.

    This function checks the arrays before calling the compiled kernel.
    Use :func:`interp` for evenly spaced data when you need product
    queries or an error for out-of-bounds points.

    Parameters
    ----------
    coord_known : np.ndarray
        A finite, strictly ascending 1D real array with at least two
        coordinates. Spacing may vary but must be finite in float64.
    values : np.ndarray
        The known values, with shape ``(coord_known.size,)``.
    points_interp : np.ndarray
        One row per point, with shape ``(n, 1)``. Column ``i`` gives
        the coordinate along dimension ``i`` of `values`.
        The kernel takes each coordinate as float64. For large integer
        coordinates that cannot be represented exactly, follow the guidance
        in :func:`pymedphys.interpolate.interp` to preserve integer offsets
        and avoid unsigned wraparound before converting to float64.
        Both `values` and `points_interp` must have a native boolean,
        integer, float32, or float64 dtype.
    extrap_fill_value : float, optional
        The value given to each point that lies outside the grid. A point on
        the edge of the grid is inside it. Default is None, which gives
        ``np.nan``.

    Returns
    -------
    np.ndarray
        The interpolated values as a 1D float64 array, one for each row of
        `points_interp`.

    Raises
    ------
    ValueError
        If shapes disagree, or a known coordinate vector is too short,
        contains non-finite coordinates, or lacks finite positive spacings.
    TypeError
        If the inputs are not arrays of the required dtypes. Known
        coordinate vectors are promoted losslessly to float64.

    Notes
    -----
    Each point is weighted within its cell by the cell's own width, so the
    values are those of linear interpolation between the coordinates given,
    even when the spacing varies. The weight of the cell's end
    farther from the point is formed from the point's distance to the nearer
    end, and the nearer end's weight as its complement, so a large value at
    the far end keeps its share. Where that weight would be below about
    2.2e-308, the smallest normal float64, and the point is not on the
    nearer end, it is held as a fraction times a power of two, which is
    applied only after the far end's value is multiplied by the fraction, so
    the weight cannot round to 0. Where the result and both shares, each
    end's value times its weight, would be below about 2e-292, the shares
    are formed again scaled by the one power of two that brings the larger
    just below 2**1020, and their sum is scaled back. The result at the
    point's coordinate as float64 is therefore correct to within a few
    roundings relative to the sum of the shares' magnitudes, plus up to
    about 2.5e-324, half the smallest positive float64, where it is below
    about 2.2e-308. A value whose weight is 0 takes no part, so a point on a
    coordinate gets the value there exactly, as float64, even beside a NaN
    or infinite value. The kernel is compiled without fast-math, so a query
    coordinate that is NaN or infinite lies outside the grid and gets the
    fill value.
    """
    return _checked_linear(1, (coord_known,), values, points_interp, extrap_fill_value)


@cache
def _get_interp_linear_2d():
    # No fast-math; see _get_interp_linear_1d.
    @nb.njit(parallel=True, cache=True)
    def _interp_linear_2d(
        coords_known, values, points_interp, extrap_fill_value=np.nan
    ):
        # Unpack or index the tuple; do not loop over it. A for loop or
        # enumerate over a tuple needs every item to have one Numba type, and
        # coordinate vectors that differ in being read-only or in memory
        # layout have different types.
        x, y = coords_known

        values_interp = np.zeros((points_interp.shape[0]), dtype=np.float64)

        # pylint: disable=not-an-iterable
        for i in nb.prange(points_interp.shape[0]):
            xpi, ypi = points_interp[i, 0], points_interp[i, 1]

            if not x[0] <= xpi <= x[-1] or not y[0] <= ypi <= y[-1]:
                values_interp[i] = extrap_fill_value
                continue

            # Find the cell that holds the point along each axis, as in
            # _interp_linear_1d.
            x0_idx = min(max(np.searchsorted(x, xpi, side="right") - 1, 0), x.size - 2)
            x1_idx = x0_idx + 1
            y0_idx = min(max(np.searchsorted(y, ypi, side="right") - 1, 0), y.size - 2)
            y1_idx = y0_idx + 1

            # Weight by the widths of this cell, as in _interp_linear_1d.
            x0, x1 = x[x0_idx], x[x1_idx]
            if xpi - x0 <= x1 - xpi:
                wx1 = (xpi - x0) / (x1 - x0)
                wx0 = 1.0 - wx1
            else:
                wx0 = (x1 - xpi) / (x1 - x0)
                wx1 = 1.0 - wx0
            y0, y1 = y[y0_idx], y[y1_idx]
            if ypi - y0 <= y1 - ypi:
                wy1 = (ypi - y0) / (y1 - y0)
                wy0 = 1.0 - wy1
            else:
                wy0 = (y1 - ypi) / (y1 - y0)
                wy1 = 1.0 - wy0

            # Hold a smaller weight below the smallest normal float64 as a
            # fraction times 2**e, as in _interp_linear_1d.
            ex0 = ex1 = 0
            if wx1 < _SMALLEST_NORMAL_FLOAT64 and xpi > x0:
                (md, ed), (mw, ew) = math.frexp(xpi - x0), math.frexp(x1 - x0)
                wx1, ex1 = 0.5 * md / mw, ed - ew + 1
            elif wx0 < _SMALLEST_NORMAL_FLOAT64 and x1 > xpi:
                (md, ed), (mw, ew) = math.frexp(x1 - xpi), math.frexp(x1 - x0)
                wx0, ex0 = 0.5 * md / mw, ed - ew + 1
            ey0 = ey1 = 0
            if wy1 < _SMALLEST_NORMAL_FLOAT64 and ypi > y0:
                (md, ed), (mw, ew) = math.frexp(ypi - y0), math.frexp(y1 - y0)
                wy1, ey1 = 0.5 * md / mw, ed - ew + 1
            elif wy0 < _SMALLEST_NORMAL_FLOAT64 and y1 > ypi:
                (md, ed), (mw, ew) = math.frexp(y1 - ypi), math.frexp(y1 - y0)
                wy0, ey0 = 0.5 * md / mw, ed - ew + 1

            # A value whose weight along either axis is 0 takes no part, as in
            # _interp_linear_1d, even a NaN or infinite one, and that weight is
            # made +0.0. Of the two weights along an axis, at most one is 0.
            c00 = np.float64(values[x0_idx, y0_idx])
            c01 = np.float64(values[x0_idx, y1_idx])
            c10 = np.float64(values[x1_idx, y0_idx])
            c11 = np.float64(values[x1_idx, y1_idx])
            if wx0 == 0:
                c00, c01, wx0 = -0.0, -0.0, 0.0
            elif wx1 == 0:
                c10, c11, wx1 = -0.0, -0.0, 0.0
            if wy0 == 0:
                c00, c10, wy0 = -0.0, -0.0, 0.0
            elif wy1 == 0:
                c01, c11, wy1 = -0.0, -0.0, 0.0

            if (ex0 | ex1 | ey0 | ey1) == 0:
                c0 = c00 if c00 == c10 and c00 != 0 else c00 * wx0 + c10 * wx1
                c1 = c01 if c01 == c11 and c01 != 0 else c01 * wx0 + c11 * wx1

                result = c0 if c0 == c1 and c0 != 0 else c0 * wy0 + c1 * wy1
            else:
                c0 = math.ldexp(c00 * wx0, ex0) + math.ldexp(c10 * wx1, ex1)
                c1 = math.ldexp(c01 * wx0, ex0) + math.ldexp(c11 * wx1, ex1)

                result = math.ldexp(c0 * wy0, ey0) + math.ldexp(c1 * wy1, ey1)

            # Where every share is small, form the result again from the
            # shares scaled by a common power of two, as in _interp_linear_1d,
            # adding them as the blend does, along x and then along y.
            if abs(result) < _SMALL_RESULT and (
                c00 != 0 or c01 != 0 or c10 != 0 or c11 != 0
            ):
                (mx0, px0), (mx1, px1) = math.frexp(wx0), math.frexp(wx1)
                (my0, py0), (my1, py1) = math.frexp(wy0), math.frexp(wy1)
                mxs, pxs = (mx0, mx1), (px0 + ex0, px1 + ex1)
                mys, pys = (my0, my1), (py0 + ey0, py1 + ey1)
                corners = (c00, c01, c10, c11)
                top = _NO_SHARE
                for corner in range(4):
                    jx, jy = corner >> 1, corner & 1
                    mv, qv = math.frexp(corners[corner])
                    exponent = qv + pxs[jx] + pys[jy]
                    if mv * mxs[jx] * mys[jy] != 0.0 and exponent > top:
                        top = exponent
                if _NO_SHARE < top <= _SMALL_EXPONENT:
                    shift = 1020 - top
                    total = 0.0
                    for jy in range(2):
                        along_x = 0.0
                        for jx in range(2):
                            mv, qv = math.frexp(corners[jx * 2 + jy])
                            along_x += math.ldexp(
                                mv * mxs[jx] * mys[jy], qv + pxs[jx] + pys[jy] + shift
                            )
                        total += along_x
                    result = math.ldexp(total, -shift)

            values_interp[i] = result

        return values_interp

    return _interp_linear_2d


@_coordinate_aliases(axes_known="coords_known")
def interp_linear_2d(coords_known, values, points_interp, extrap_fill_value=None):
    """
    Interpolate linearly at points on a 2D grid, including uneven spacing.

    This function checks the arrays before calling the compiled kernel.
    Use :func:`interp` for evenly spaced data when you need product
    queries or an error for out-of-bounds points.

    Parameters
    ----------
    coords_known : sequence of np.ndarray
        One 1D real coordinate vector per dimension of `values`, in
        dimension order. Each must be finite and strictly ascending, with
        at least two coordinates. Spacing may vary but must be finite in
        float64. A list or tuple can include both read-only and writable
        arrays, including strided views.
    values : np.ndarray
        A 2D array with ``values.shape[i] == coords_known[i].size``.
    points_interp : np.ndarray
        One row per point, with shape ``(n, 2)``. Column ``i`` gives
        the coordinate along dimension ``i`` of `values`.
        The kernel takes each coordinate as float64. For large integer
        coordinates that cannot be represented exactly, follow the guidance
        in :func:`pymedphys.interpolate.interp` to preserve integer offsets
        and avoid unsigned wraparound before converting to float64.
        Both `values` and `points_interp` must have a native boolean,
        integer, float32, or float64 dtype.
    extrap_fill_value : float, optional
        The value given to each point that lies outside the grid along
        either axis. A point on the edge of the grid is inside it. Default is
        None, which gives ``np.nan``.

    Returns
    -------
    np.ndarray
        The interpolated values as a 1D float64 array, one for each row of
        `points_interp`.

    Raises
    ------
    ValueError
        If shapes disagree, or a known coordinate vector is too short,
        contains non-finite coordinates, or lacks finite positive spacings.
    TypeError
        If the inputs are not arrays of the required dtypes. Known
        coordinate vectors are promoted losslessly to float64.

    Notes
    -----
    Each point is weighted within its cell by the cell's own widths, so the
    values are those of linear interpolation between the coordinates given,
    even when the spacing varies. Along each axis, the weights are
    formed, and the values blended, as in :func:`interp_linear_1d`, and
    where the result and every share, each corner's value times its weights,
    would be below about 2e-292, the shares are formed again scaled by one
    power of two, as there, and added in the same order as the blend. The
    result at the point's coordinates as float64 is therefore correct to
    within a few roundings relative to the sum of the shares' magnitudes,
    plus up to about 2.5e-324 where it is below about 2.2e-308. A value
    whose weight along an axis is 0 takes no part, so a grid point gets its
    value exactly, as float64, and a point on a grid line only the values on
    it, even beside NaN or infinity. The kernel is compiled without
    fast-math, so a point with a coordinate that is NaN or infinite lies
    outside the grid and gets the fill value.
    """
    return _checked_linear(2, coords_known, values, points_interp, extrap_fill_value)


@cache
def _get_interp_linear_3d():
    # No fast-math; see _get_interp_linear_1d.
    @nb.njit(parallel=True, cache=True)
    # pylint: disable=invalid-name
    def _interp_linear_3d(
        coords_known, values, points_interp, extrap_fill_value=np.nan
    ):
        # Do not loop over the tuple (see _interp_linear_2d).
        x, y, z = coords_known[0], coords_known[1], coords_known[2]

        values_interp = np.zeros(points_interp.shape[0], dtype=np.float64)

        # pylint: disable=not-an-iterable
        for i in nb.prange(points_interp.shape[0]):
            xpi, ypi, zpi = (
                points_interp[i, 0],
                points_interp[i, 1],
                points_interp[i, 2],
            )

            if (
                not x[0] <= xpi <= x[-1]
                or not y[0] <= ypi <= y[-1]
                or not z[0] <= zpi <= z[-1]
            ):
                values_interp[i] = extrap_fill_value
                continue

            # Find the cell that holds the point along each axis, as in
            # _interp_linear_1d.
            x0_idx = min(max(np.searchsorted(x, xpi, side="right") - 1, 0), x.size - 2)
            x1_idx = x0_idx + 1
            y0_idx = min(max(np.searchsorted(y, ypi, side="right") - 1, 0), y.size - 2)
            y1_idx = y0_idx + 1
            z0_idx = min(max(np.searchsorted(z, zpi, side="right") - 1, 0), z.size - 2)
            z1_idx = z0_idx + 1

            # Weight by the widths of this cell, as in _interp_linear_1d.
            x0, x1 = x[x0_idx], x[x1_idx]
            if xpi - x0 <= x1 - xpi:
                wx1 = (xpi - x0) / (x1 - x0)
                wx0 = 1.0 - wx1
            else:
                wx0 = (x1 - xpi) / (x1 - x0)
                wx1 = 1.0 - wx0
            y0, y1 = y[y0_idx], y[y1_idx]
            if ypi - y0 <= y1 - ypi:
                wy1 = (ypi - y0) / (y1 - y0)
                wy0 = 1.0 - wy1
            else:
                wy0 = (y1 - ypi) / (y1 - y0)
                wy1 = 1.0 - wy0
            z0, z1 = z[z0_idx], z[z1_idx]
            if zpi - z0 <= z1 - zpi:
                wz1 = (zpi - z0) / (z1 - z0)
                wz0 = 1.0 - wz1
            else:
                wz0 = (z1 - zpi) / (z1 - z0)
                wz1 = 1.0 - wz0

            # Hold a smaller weight below the smallest normal float64 as a
            # fraction times 2**e, as in _interp_linear_1d.
            ex0 = ex1 = 0
            if wx1 < _SMALLEST_NORMAL_FLOAT64 and xpi > x0:
                (md, ed), (mw, ew) = math.frexp(xpi - x0), math.frexp(x1 - x0)
                wx1, ex1 = 0.5 * md / mw, ed - ew + 1
            elif wx0 < _SMALLEST_NORMAL_FLOAT64 and x1 > xpi:
                (md, ed), (mw, ew) = math.frexp(x1 - xpi), math.frexp(x1 - x0)
                wx0, ex0 = 0.5 * md / mw, ed - ew + 1
            ey0 = ey1 = 0
            if wy1 < _SMALLEST_NORMAL_FLOAT64 and ypi > y0:
                (md, ed), (mw, ew) = math.frexp(ypi - y0), math.frexp(y1 - y0)
                wy1, ey1 = 0.5 * md / mw, ed - ew + 1
            elif wy0 < _SMALLEST_NORMAL_FLOAT64 and y1 > ypi:
                (md, ed), (mw, ew) = math.frexp(y1 - ypi), math.frexp(y1 - y0)
                wy0, ey0 = 0.5 * md / mw, ed - ew + 1
            ez0 = ez1 = 0
            if wz1 < _SMALLEST_NORMAL_FLOAT64 and zpi > z0:
                (md, ed), (mw, ew) = math.frexp(zpi - z0), math.frexp(z1 - z0)
                wz1, ez1 = 0.5 * md / mw, ed - ew + 1
            elif wz0 < _SMALLEST_NORMAL_FLOAT64 and z1 > zpi:
                (md, ed), (mw, ew) = math.frexp(z1 - zpi), math.frexp(z1 - z0)
                wz0, ez0 = 0.5 * md / mw, ed - ew + 1

            # A value whose weight along any axis is 0 takes no part, and that
            # weight is made +0.0, as in _interp_linear_2d.
            c000 = np.float64(values[x0_idx, y0_idx, z0_idx])
            c001 = np.float64(values[x0_idx, y0_idx, z1_idx])
            c010 = np.float64(values[x0_idx, y1_idx, z0_idx])
            c011 = np.float64(values[x0_idx, y1_idx, z1_idx])
            c100 = np.float64(values[x1_idx, y0_idx, z0_idx])
            c101 = np.float64(values[x1_idx, y0_idx, z1_idx])
            c110 = np.float64(values[x1_idx, y1_idx, z0_idx])
            c111 = np.float64(values[x1_idx, y1_idx, z1_idx])
            if wx0 == 0:
                c000, c001, c010, c011, wx0 = -0.0, -0.0, -0.0, -0.0, 0.0
            elif wx1 == 0:
                c100, c101, c110, c111, wx1 = -0.0, -0.0, -0.0, -0.0, 0.0
            if wy0 == 0:
                c000, c001, c100, c101, wy0 = -0.0, -0.0, -0.0, -0.0, 0.0
            elif wy1 == 0:
                c010, c011, c110, c111, wy1 = -0.0, -0.0, -0.0, -0.0, 0.0
            if wz0 == 0:
                c000, c010, c100, c110, wz0 = -0.0, -0.0, -0.0, -0.0, 0.0
            elif wz1 == 0:
                c001, c011, c101, c111, wz1 = -0.0, -0.0, -0.0, -0.0, 0.0

            if (ex0 | ex1 | ey0 | ey1 | ez0 | ez1) == 0:
                c00 = c000 if c000 == c100 and c000 != 0 else c000 * wx0 + c100 * wx1
                c01 = c001 if c001 == c101 and c001 != 0 else c001 * wx0 + c101 * wx1
                c10 = c010 if c010 == c110 and c010 != 0 else c010 * wx0 + c110 * wx1
                c11 = c011 if c011 == c111 and c011 != 0 else c011 * wx0 + c111 * wx1

                c0 = c00 if c00 == c10 and c00 != 0 else c00 * wy0 + c10 * wy1
                c1 = c01 if c01 == c11 and c01 != 0 else c01 * wy0 + c11 * wy1

                result = c0 if c0 == c1 and c0 != 0 else c0 * wz0 + c1 * wz1
            else:
                c00 = math.ldexp(c000 * wx0, ex0) + math.ldexp(c100 * wx1, ex1)
                c01 = math.ldexp(c001 * wx0, ex0) + math.ldexp(c101 * wx1, ex1)
                c10 = math.ldexp(c010 * wx0, ex0) + math.ldexp(c110 * wx1, ex1)
                c11 = math.ldexp(c011 * wx0, ex0) + math.ldexp(c111 * wx1, ex1)

                c0 = math.ldexp(c00 * wy0, ey0) + math.ldexp(c10 * wy1, ey1)
                c1 = math.ldexp(c01 * wy0, ey0) + math.ldexp(c11 * wy1, ey1)

                result = math.ldexp(c0 * wz0, ez0) + math.ldexp(c1 * wz1, ez1)

            # Where every share is small, form the result again from the
            # shares scaled by a common power of two, as in _interp_linear_1d,
            # adding them as the blend does, along x, then y, and then z.
            if abs(result) < _SMALL_RESULT and (
                (c000 != 0)
                | (c001 != 0)
                | (c010 != 0)
                | (c011 != 0)
                | (c100 != 0)
                | (c101 != 0)
                | (c110 != 0)
                | (c111 != 0)
            ):
                (mx0, px0), (mx1, px1) = math.frexp(wx0), math.frexp(wx1)
                (my0, py0), (my1, py1) = math.frexp(wy0), math.frexp(wy1)
                (mz0, pz0), (mz1, pz1) = math.frexp(wz0), math.frexp(wz1)
                mxs, pxs = (mx0, mx1), (px0 + ex0, px1 + ex1)
                mys, pys = (my0, my1), (py0 + ey0, py1 + ey1)
                mzs, pzs = (mz0, mz1), (pz0 + ez0, pz1 + ez1)
                corners = (c000, c001, c010, c011, c100, c101, c110, c111)
                top = _NO_SHARE
                for corner in range(8):
                    jx, jy, jz = corner >> 2, (corner >> 1) & 1, corner & 1
                    mv, qv = math.frexp(corners[corner])
                    mantissa = mv * mxs[jx] * mys[jy] * mzs[jz]
                    exponent = qv + pxs[jx] + pys[jy] + pzs[jz]
                    if mantissa != 0.0 and exponent > top:
                        top = exponent
                if _NO_SHARE < top <= _SMALL_EXPONENT:
                    shift = 1020 - top
                    # Loop over the four edges along x; nested loops slowed the kernel.
                    along_y = along_z = 0.0
                    for edge in range(4):
                        jy, jz = edge & 1, edge >> 1
                        along_x = 0.0
                        for jx in range(2):
                            mv, qv = math.frexp(corners[jx * 4 + jy * 2 + jz])
                            along_x += math.ldexp(
                                mv * mxs[jx] * mys[jy] * mzs[jz],
                                qv + pxs[jx] + pys[jy] + pzs[jz] + shift,
                            )
                        if jy == 0:
                            along_y = along_x
                        else:
                            along_z += along_y + along_x
                    result = math.ldexp(along_z, -shift)

            values_interp[i] = result

        return values_interp

    return _interp_linear_3d


@_coordinate_aliases(axes_known="coords_known")
def interp_linear_3d(coords_known, values, points_interp, extrap_fill_value=None):
    """
    Interpolate linearly at points on a 3D grid, including uneven spacing.

    This function checks the arrays before calling the compiled kernel.
    Use :func:`interp` for evenly spaced data when you need product
    queries or an error for out-of-bounds points.

    Parameters
    ----------
    coords_known : sequence of np.ndarray
        One 1D real coordinate vector per dimension of `values`, in
        dimension order. Each must be finite and strictly ascending, with
        at least two coordinates. Spacing may vary but must be finite in
        float64. A list or tuple can include both read-only and writable
        arrays, including strided views.
    values : np.ndarray
        A 3D array with ``values.shape[i] == coords_known[i].size``.
    points_interp : np.ndarray
        One row per point, with shape ``(n, 3)``. Column ``i`` gives
        the coordinate along dimension ``i`` of `values`.
        The kernel takes each coordinate as float64. For large integer
        coordinates that cannot be represented exactly, follow the guidance
        in :func:`pymedphys.interpolate.interp` to preserve integer offsets
        and avoid unsigned wraparound before converting to float64.
        Both `values` and `points_interp` must have a native boolean,
        integer, float32, or float64 dtype.
    extrap_fill_value : float, optional
        The value given to each point that lies outside the grid along any
        axis. A point on the edge of the grid is inside it. Default is None,
        which gives ``np.nan``.

    Returns
    -------
    np.ndarray
        The interpolated values as a 1D float64 array, one for each row of
        `points_interp`.

    Raises
    ------
    ValueError
        If shapes disagree, or a known coordinate vector is too short,
        contains non-finite coordinates, or lacks finite positive spacings.
    TypeError
        If the inputs are not arrays of the required dtypes. Known
        coordinate vectors are promoted losslessly to float64.

    Notes
    -----
    Each point is weighted within its cell by the cell's own widths, so the
    values are those of linear interpolation between the coordinates given,
    even when the spacing varies. Along each axis, the weights are
    formed, and the values blended, as in :func:`interp_linear_1d`, and
    where the result and every share, each corner's value times its weights,
    would be below about 2e-292, the shares are formed again scaled by one
    power of two, as there, and added in the same order as the blend. The
    result at the point's coordinates as float64 is therefore correct to
    within a few roundings relative to the sum of the shares' magnitudes,
    plus up to about 2.5e-324 where it is below about 2.2e-308. A value
    whose weight along an axis is 0 takes no part, so a grid point gets its
    value exactly, as float64, and a point on a grid line or plane only the
    values on it, even beside NaN or infinity. The kernel is compiled
    without fast-math, so a point with a coordinate that is NaN or infinite
    lies outside the grid and gets the fill value.
    """
    return _checked_linear(3, coords_known, values, points_interp, extrap_fill_value)


def interp_linear_scipy(
    coords_known,
    values,
    coords_interp: Sequence["np.ndarray"] | None = None,
    points_interp: "np.ndarray | None" = None,
    keep_dims=False,
    bounds_error=True,
    extrap_fill_value=None,
):
    coords_known = tuple(
        _coordinate_vector(c, f"coords_known[{i}]") for i, c in enumerate(coords_known)
    )
    if coords_interp is not None and points_interp is None:
        coords_interp = _cartesian_vectors(coords_known, coords_interp, bounds_error)
        points_interp = _cartesian_points(coords_interp)
    elif coords_interp is None and points_interp is not None:
        _check_shapes(coords_known, values, points_interp)
        points_interp = _query_points(coords_known, points_interp, bounds_error)
    else:
        raise ValueError(
            "Exactly one of either `coords_interp` or `points_interp` must be specified"
        )

    if extrap_fill_value is None:
        extrap_fill_value = np.nan

    f = scipy.interpolate.RegularGridInterpolator(
        coords_known, values, bounds_error=bounds_error, fill_value=extrap_fill_value
    )

    if keep_dims:
        if coords_interp is not None:
            return f(points_interp).reshape([coord.size for coord in coords_interp])
        else:
            raise ValueError(
                "If `keep_dims` is True, `coords_interp` must be specified to determine the shape of the output"
            )
    else:
        return f(points_interp)


def _check_coords(coords_known, *, require_uniform):
    for i, coord in enumerate(coords_known):
        if not np.all(np.isfinite(coord)):
            raise ValueError(f"coords_known[{i}] must be a finite 1D array")
        if coord.size < 2:
            raise ValueError(
                f"coords_known[{i}] must have at least two points to interpolate"
            )
        # Two finite coordinates, one beyond about 9e307 in magnitude, can be
        # further apart than float64 holds. The spacing is then infinite, which
        # passes the tests below and gives wrong values in the cell: a weight
        # of 0 at the end farther from the point, so the point takes the nearer
        # end's value. With skip_checks=True the coord is not cast, so for a
        # floating-point coord the kernel forms its widths in the coord's own
        # dtype, as np.diff does.
        with np.errstate(over="ignore"):
            diff = np.diff(coord)
        if not np.all(np.isfinite(diff)):
            raise ValueError(
                f"coords_known[{i}] has a spacing too large for {diff.dtype}"
            )
        if not np.all(diff > 0):
            raise ValueError(f"coords_known[{i}] must be strictly ascending")
        if require_uniform and not np.allclose(diff, diff[0]):
            raise ValueError(f"coords_known[{i}] must be evenly spaced")


@_coordinate_aliases(axes_known="coords_known", axes_interp="coords_interp")
def interp(
    coords_known: Sequence["np.ndarray"],
    values: "np.ndarray",
    coords_interp: Sequence["np.ndarray"] | None = None,
    points_interp: "np.ndarray | None" = None,
    keep_dims=False,
    bounds_error=True,
    extrap_fill_value=None,
    skip_checks=False,
) -> "np.ndarray":
    """
    Perform fast linear interpolation on 1D, 2D, or 3D data.

    Parameters
    ----------
    coords_known : Sequence[np.ndarray]
        One finite, strictly ascending, evenly spaced coordinate vector per
        dimension of `values`. Each must contain at least two coordinates.
        With ``skip_checks=True``, pass float64 arrays.
    values : np.ndarray
        Known values with ``values.shape[i] == coords_known[i].size``.
        For example, pass ``(y, x)`` for an array indexed ``[y, x]``.
    coords_interp : Sequence[np.ndarray], optional
        Query vectors in the same dimension order. Interpolate at every
        combination of their coordinates, in ``indexing="ij"`` order.
        Supply exactly one of `coords_interp` and `points_interp`.
    points_interp : np.ndarray, optional
        One row per query point, with shape ``(n, d)``. Column ``i`` gives
        the coordinate along dimension ``i`` of `values`. The kernels use
        each coordinate as float64 (see Notes).
    keep_dims : bool, optional
        If True, return the interpolated values with the same shape as defined by
        `coords_interp`. Only applicable when `coords_interp` is provided. Default is False.
    bounds_error : bool, optional
        If True, raise an error when interpolation is attempted outside the bounds of
        the input data, including for a batch that also contains NaN coordinates.
        Default is True.
    extrap_fill_value : float, optional
        The value to use for points outside the bounds of the input data when
        `bounds_error` is False. Default is None, which results in using np.nan.
    skip_checks : bool, optional
        If True, skip the bounds check. Float64 arrays can be reused
        without copying. Out-of-bounds points then get the
        fill value even when ``bounds_error=True``. Shape and coordinate
        checks still apply. Pass float64 arrays. The vectors in a list or
        tuple may differ in memory layout and whether they are read-only.
        Default is False.

    Returns
    -------
    np.ndarray
        The interpolated values. If `keep_dims` is True and `coords_interp` is provided,
        the output will have the same shape as defined by `coords_interp`.
        Otherwise, it will be a 1D array. A query with shape ``(0, d)``
        returns an empty one-dimensional array. An empty query vector gives
        a zero-length dimension in the result when ``keep_dims=True``.

    Raises
    ------
    ValueError
        If neither or both of `coords_interp` and `points_interp` are provided.
        If `keep_dims` is True but `coords_interp` is not provided.
        If the known coordinates are not strictly ascending or evenly spaced,
        or have a spacing too large for float64, or for their own dtype with
        ``skip_checks=True``.
        If the shape of `values` disagrees with `coords_known` or the
        query points do not have shape ``(n, d)``.
    TypeError
        If the known vectors, values, or query points are not NumPy arrays.

    Notes
    -----
    This function performs linear interpolation for 1D, 2D, or 3D data.
    It supports both grid-based interpolation (using `coords_interp`) and
    point-based interpolation (using `points_interp`).

    The known coordinate vectors must be strictly ascending and evenly spaced.
    Neighbouring coordinates must also differ by no more than the largest
    float64, about 1.8e308, which only a vector with a coordinate beyond
    about 9e307 in magnitude can break. These requirements are checked even
    with ``skip_checks=True``.

    Known coordinates and in-range query positions must be exactly
    representable in float64. For integers beyond ``2**53`` in magnitude,
    subtract a common origin from the known and query coordinates before
    conversion. Use integer arithmetic that can represent every difference
    exactly. For unsigned subtraction, choose an origin at or below the
    minimum known and query coordinate in each dimension.
    """
    coords_known = tuple(coords_known)
    if (coords_interp is None) == (points_interp is None):
        raise ValueError(
            "Exactly one of either `coords_interp` or `points_interp` must be specified"
        )
    if keep_dims and coords_interp is None:
        raise ValueError(
            "If `keep_dims` is True, `coords_interp` must be specified to determine the shape of the output"
        )

    # Check the source before creating a potentially large Cartesian mesh.
    _check_shapes(
        coords_known, values, points_interp, cartesian=coords_interp is not None
    )
    if np.ma.isMaskedArray(values) or values.dtype.kind not in "biuf":
        raise TypeError("values must hold unmasked real numbers")
    if skip_checks:
        # Preserve the documented check for overflow in the original dtype.
        for i, coord in enumerate(coords_known):
            if coord.dtype.kind == "f" and coord.dtype.itemsize < 8:
                _check_coords((coord,), require_uniform=True)
    coords_known = tuple(
        _coordinate_vector(c, f"coords_known[{i}]") for i, c in enumerate(coords_known)
    )
    _check_coords(coords_known, require_uniform=True)
    values = np.asarray(values, dtype=np.float64)
    check = bounds_error and not skip_checks
    if coords_interp is not None:
        coords_interp = _cartesian_vectors(coords_known, coords_interp, check)
        points_interp = _cartesian_points(coords_interp)
    else:
        points_interp = _query_points(coords_known, points_interp, check)

    if extrap_fill_value is None:
        extrap_fill_value = np.nan

    values_interp = _interp_validated(
        coords_known, values, points_interp, extrap_fill_value
    )

    if keep_dims:
        if coords_interp is None:
            raise ValueError(
                "If `keep_dims` is True, `coords_interp` must be specified to determine the shape of the output"
            )
        values_interp = values_interp.reshape([coord.size for coord in coords_interp])

    final_result: np.ndarray = values_interp
    return final_result


def _interp_validated(coords_known, values, points_interp, extrap_fill_value):
    """Dispatch directly to a compiled kernel after the caller's checks.

    Gamma reuses its validated grid across search shells. Callers supply
    one to three finite, strictly ascending float64 vectors with at least
    two entries and finite spacings. Spacings may vary between cells.
    The shape of values and the columns of points_interp must agree with
    the vectors in dimension order.
    """
    if len(coords_known) == 1:
        return _get_interp_linear_1d()(
            coords_known[0], values, points_interp, extrap_fill_value
        )
    if len(coords_known) == 2:
        return _get_interp_linear_2d()(
            coords_known, values, points_interp, extrap_fill_value
        )
    return _get_interp_linear_3d()(
        coords_known, values, points_interp, extrap_fill_value
    )
