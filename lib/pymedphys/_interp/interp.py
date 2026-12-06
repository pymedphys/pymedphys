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
from functools import cache
from typing import Sequence

from pymedphys._imports import numba as nb, numpy as np, plt, scipy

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


def __check_inputs(
    axes_known: Sequence["np.ndarray"],
    values: "np.ndarray",
    points_interp: "np.ndarray",
    bounds_error=False,
) -> tuple[tuple["np.ndarray", ...], "np.ndarray"]:
    # One row per point, so a query may hold fewer points than dimensions.
    if points_interp.ndim != 2:
        raise ValueError(
            f"points_interp (shape {points_interp.shape}) must be a 2D array of shape (n, d)"
        )

    if not 1 <= len(axes_known) == points_interp.shape[-1] <= 3:
        raise ValueError(
            f"axes_known (len {len(axes_known)}) and points_interp (len {points_interp.shape[-1]}) must have the same length; either 1, 2, or 3"
        )

    for i, axis_known in enumerate(axes_known):
        if axis_known.ndim != 1:
            raise ValueError(
                f"axes_known[{i}] (shape {axis_known.shape}) must be a 1D array"
            )
        if not axis_known.size == values.shape[i]:
            raise ValueError(
                f"axes_known[{i}] (size {axis_known.size}) must match the size of the corresponding dimension of values ({values.shape[i]})"
            )
        if not bounds_error or not points_interp.size:
            continue

        coordinates = points_interp[:, i]
        lower, upper = axis_known.min(), axis_known.max()
        # Check each coordinate so a NaN cannot hide a violation in another row.
        if np.any(coordinates < lower) or np.any(coordinates > upper):
            raise ValueError(
                f"""points_interp[:, {i}] must be within the range of axes_known[{i}]\n
                ({np.nanmin(coordinates)}, {np.nanmax(coordinates)}) vs. ({lower}, {upper})"""
            )

    axes_known = tuple(np.array(axis, dtype=np.float64) for axis in axes_known)
    values = np.array(values, dtype=np.float64)

    return axes_known, values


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
    def _interp_linear_1d(axis_known, values, points_interp, extrap_fill_value=np.nan):
        values_interp = np.zeros(points_interp.shape[0], dtype=np.float64)

        # pylint: disable=not-an-iterable
        for i in nb.prange(points_interp.shape[0]):
            xpi = points_interp[i, 0]

            if not axis_known[0] <= xpi <= axis_known[-1]:
                values_interp[i] = extrap_fill_value
                continue

            # The point's cell starts at the last coordinate at or below it,
            # so a point on a coordinate lies in the cell above, with a
            # weight of 0. The last coordinate has no cell above it and
            # takes the cell below, with a weight of 1. The bounds test
            # above already keeps the index at 0 or more; the lower clamp
            # only guards it.
            x0_idx = min(
                max(np.searchsorted(axis_known, xpi, side="right") - 1, 0),
                axis_known.size - 2,
            )
            x1_idx = x0_idx + 1
            x0, x1 = axis_known[x0_idx], axis_known[x1_idx]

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
                result = v0 * wx0 + v1 * wx1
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


def interp_linear_1d(axis_known, values, points_interp, extrap_fill_value=None):
    """
    Interpolate linearly at points on a 1D grid, without validating the inputs.

    This is the compiled function that :func:`interp` calls for 1D data.
    Prefer :func:`interp`, which validates its inputs, unless they are known
    to meet the requirements below.

    Parameters
    ----------
    axis_known : np.ndarray
        The coordinate axis of the grid as a 1D float64 array. It must be
        finite and strictly ascending, with at least two values, and no two
        neighbouring values may differ by more than the largest float64,
        about 1.8e308. Its spacing may otherwise vary.
    values : np.ndarray
        The known values on the grid, with shape ``(axis_known.size,)``.
    points_interp : np.ndarray
        The points at which to interpolate, with shape ``(n, 1)``. Each row
        holds the coordinate of one point.
        The kernel takes each coordinate as float64, which can round
        integers beyond ``2**53`` in magnitude. The accuracy in the notes
        applies at the rounded position. Follow the recentering guidance
        in :func:`pymedphys.interpolate.interp` to preserve integer offsets
        and avoid unsigned wraparound before converting to float64.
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
    numba.core.errors.TypingError
        If Numba cannot compile the function for the types or the numbers of
        dimensions of the arguments.
    NotImplementedError
        If an argument has a dtype that Numba does not support, such as
        float16.

    Notes
    -----
    Each point is weighted within its cell by the cell's own width, so the
    values are those of linear interpolation between the coordinates given,
    however the spacing of the axis varies. The weight of the cell's end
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

    No requirement is checked, and breaking one need not raise an error. A
    descending axis gives the fill value at every point. An axis of another
    dtype or byte order is either refused by Numba or can give wrong values.
    If the axis is empty, `values` is smaller than the axis describes, or
    `points_interp` has no columns, memory outside the arrays is read. An
    axis of one value gives a result that is not defined at its coordinate,
    and a cell whose width overflows float64, which needs a coordinate
    beyond about 9e307 in magnitude, gives wrong values; :func:`interp`
    rejects such an axis.
    """
    _interp_linear_1d = _get_interp_linear_1d()
    if extrap_fill_value is None:
        extrap_fill_value = np.nan
    return _interp_linear_1d(
        axis_known=axis_known,
        values=values,
        points_interp=points_interp,
        extrap_fill_value=extrap_fill_value,
    )


@cache
def _get_interp_linear_2d():
    # No fast-math; see _get_interp_linear_1d.
    @nb.njit(parallel=True, cache=True)
    def _interp_linear_2d(axes_known, values, points_interp, extrap_fill_value=np.nan):
        # Unpack or index the tuple; do not loop over it. A for loop or
        # enumerate over a tuple needs every item to have one Numba type, and
        # axes that differ in being read-only or in memory layout have
        # different types. Unpacking also rejects a tuple that does not hold
        # exactly two axes.
        x, y = axes_known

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
                c0 = c00 * wx0 + c10 * wx1
                c1 = c01 * wx0 + c11 * wx1

                result = c0 * wy0 + c1 * wy1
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


def interp_linear_2d(axes_known, values, points_interp, extrap_fill_value=None):
    """
    Interpolate linearly at points on a 2D grid, without validating the inputs.

    This is the compiled function that :func:`interp` calls for 2D data.
    Prefer :func:`interp`, which validates its inputs, unless they are known
    to meet the requirements below.

    Parameters
    ----------
    axes_known : tuple of np.ndarray
        The two coordinate axes of the grid as a tuple of 1D float64 arrays,
        ``(x, y)``: ``x`` for dimension 0 of `values` and ``y`` for
        dimension 1. Each axis must be finite and strictly ascending, with
        at least two values, and no two neighbouring values may differ by
        more than the largest float64, about 1.8e308. Its spacing may
        otherwise vary. Pass a tuple, not a list. The arrays of a tuple may
        differ in being read-only and in memory layout.
    values : np.ndarray
        The known values on the grid, with shape ``(x.size, y.size)``.
    points_interp : np.ndarray
        The points at which to interpolate, with shape ``(n, 2)``. Each row
        holds the ``x`` and ``y`` coordinates of one point.
        The kernel takes each coordinate as float64, which can round
        integers beyond ``2**53`` in magnitude. The accuracy in the notes
        applies at the rounded position. Follow the recentering guidance
        in :func:`pymedphys.interpolate.interp` to preserve integer offsets
        and avoid unsigned wraparound before converting to float64.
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
    numba.core.errors.TypingError
        If `axes_known` is a tuple that does not hold exactly two arrays, or
        if Numba cannot compile the function for the types or the numbers of
        dimensions of the arguments.
    TypeError
        If `axes_known` is a list whose arrays do not share one Numba type,
        such as a read-only array beside a writable one.
    NotImplementedError
        If an argument has a dtype that Numba does not support, such as
        float16.

    Notes
    -----
    Each point is weighted within its cell by the cell's own widths, so the
    values are those of linear interpolation between the coordinates given,
    however the spacing of an axis varies. Along each axis, the weights are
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

    No requirement is checked, and breaking one need not raise an error. A
    descending axis gives the fill value at every point. An axis of another
    dtype or byte order is either refused by Numba or can give wrong values.
    If an axis is empty, `values` is smaller than the axes describe, or
    `points_interp` has fewer than two columns, memory outside the arrays is
    read. An axis of one value gives a result that is not defined at points
    within the grid, and a cell whose width overflows float64, which needs
    a coordinate beyond about 9e307 in magnitude, gives wrong values;
    :func:`interp` rejects such an axis.
    """
    _interp_linear_2d = _get_interp_linear_2d()
    if extrap_fill_value is None:
        extrap_fill_value = np.nan
    return _interp_linear_2d(
        axes_known=axes_known,
        values=values,
        points_interp=points_interp,
        extrap_fill_value=extrap_fill_value,
    )


@cache
def _get_interp_linear_3d():
    # No fast-math; see _get_interp_linear_1d.
    @nb.njit(parallel=True, cache=True)
    # pylint: disable=invalid-name
    def _interp_linear_3d(axes_known, values, points_interp, extrap_fill_value=np.nan):
        # Do not loop over the tuple (see _interp_linear_2d).
        x, y, z = axes_known[0], axes_known[1], axes_known[2]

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
                c00 = c000 * wx0 + c100 * wx1
                c01 = c001 * wx0 + c101 * wx1
                c10 = c010 * wx0 + c110 * wx1
                c11 = c011 * wx0 + c111 * wx1

                c0 = c00 * wy0 + c10 * wy1
                c1 = c01 * wy0 + c11 * wy1

                result = c0 * wz0 + c1 * wz1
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


def interp_linear_3d(axes_known, values, points_interp, extrap_fill_value=None):
    """
    Interpolate linearly at points on a 3D grid, without validating the inputs.

    This is the compiled function that :func:`interp` calls for 3D data.
    Prefer :func:`interp`, which validates its inputs, unless they are known
    to meet the requirements below.

    Parameters
    ----------
    axes_known : tuple of np.ndarray
        The three coordinate axes of the grid as a tuple of 1D float64
        arrays, ``(x, y, z)``: ``x`` for dimension 0 of `values`, ``y`` for
        dimension 1 and ``z`` for dimension 2. Each axis must be finite and
        strictly ascending, with at least two values, and no two neighbouring
        values may differ by more than the largest float64, about 1.8e308.
        Its spacing may otherwise vary. Pass a tuple, not a list. The arrays
        of a tuple may differ in being read-only and in memory layout.
    values : np.ndarray
        The known values on the grid, with shape
        ``(x.size, y.size, z.size)``.
    points_interp : np.ndarray
        The points at which to interpolate, with shape ``(n, 3)``. Each row
        holds the ``x``, ``y`` and ``z`` coordinates of one point.
        The kernel takes each coordinate as float64, which can round
        integers beyond ``2**53`` in magnitude. The accuracy in the notes
        applies at the rounded position. Follow the recentering guidance
        in :func:`pymedphys.interpolate.interp` to preserve integer offsets
        and avoid unsigned wraparound before converting to float64.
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
    numba.core.errors.TypingError
        If `axes_known` is a tuple of fewer than three arrays, or if Numba
        cannot compile the function for the types or the numbers of
        dimensions of the arguments.
    TypeError
        If `axes_known` is a list whose arrays do not share one Numba type,
        such as a read-only array beside a writable one.
    NotImplementedError
        If an argument has a dtype that Numba does not support, such as
        float16.

    Notes
    -----
    Each point is weighted within its cell by the cell's own widths, so the
    values are those of linear interpolation between the coordinates given,
    however the spacing of an axis varies. Along each axis, the weights are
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

    No requirement is checked, and breaking one need not raise an error. A
    descending axis gives the fill value at every point. An axis of another
    dtype or byte order is either refused by Numba or can give wrong values.
    If an axis is empty, `values` is smaller than the axes describe, or
    `points_interp` has fewer than three columns, memory outside the arrays
    is read. An axis of one value gives a result that is not defined at
    points within the grid, and a cell whose width overflows float64, which
    needs a coordinate beyond about 9e307 in magnitude, gives wrong values;
    :func:`interp` rejects such an axis.
    Axes after the third are ignored.
    """
    _interp_linear_3d = _get_interp_linear_3d()
    if extrap_fill_value is None:
        extrap_fill_value = np.nan
    return _interp_linear_3d(
        axes_known=axes_known,
        values=values,
        points_interp=points_interp,
        extrap_fill_value=extrap_fill_value,
    )


def interp_linear_scipy(
    axes_known,
    values,
    axes_interp: Sequence["np.ndarray"] | None = None,
    points_interp: "np.ndarray | None" = None,
    keep_dims=False,
    bounds_error=True,
    extrap_fill_value=None,
):
    if axes_interp is not None and points_interp is None:
        mgrids = np.meshgrid(*axes_interp, indexing="ij")
        points_interp = np.column_stack([mgrid.ravel() for mgrid in mgrids])
    elif axes_interp is None and points_interp is not None:
        pass
    else:
        raise ValueError(
            "Exactly one of either `axes_interp` or `points_interp` must be specified"
        )

    if extrap_fill_value is None:
        extrap_fill_value = np.nan

    f = scipy.interpolate.RegularGridInterpolator(
        axes_known, values, bounds_error=bounds_error, fill_value=extrap_fill_value
    )

    if keep_dims:
        if axes_interp is not None:
            return f(points_interp).reshape(axis.size for axis in axes_interp)
        else:
            raise ValueError(
                "If `keep_dims` is True, `axes_interp` must be specified to determine the shape of the output"
            )
    else:
        return f(points_interp)


# pylint: disable=invalid-name
def _check_axes_structure(axes_known):
    for i, axis in enumerate(axes_known):
        axis = np.asarray(axis)
        if axis.ndim != 1 or not np.all(np.isfinite(axis)):
            raise ValueError(f"axes_known[{i}] must be a finite 1D array")
        if axis.size < 2:
            raise ValueError(
                f"axes_known[{i}] must have at least two points to interpolate"
            )
        # Two finite coordinates, one beyond about 9e307 in magnitude, can be
        # further apart than float64 holds. The spacing is then infinite, which
        # passes the tests below and gives wrong values in the cell: a weight
        # of 0 at the end farther from the point, so the point takes the nearer
        # end's value. With skip_checks=True the axis is not cast, so for a
        # floating-point axis the kernel forms its widths in the axis's own
        # dtype, as np.diff does.
        with np.errstate(over="ignore"):
            diff = np.diff(axis)
        if not np.all(np.isfinite(diff)):
            raise ValueError(
                f"axes_known[{i}] has a spacing too large for {diff.dtype}"
            )
        if not np.all(diff > 0):
            raise ValueError(f"axes_known[{i}] must be strictly ascending")
        if not np.allclose(diff, diff[0]):
            raise ValueError(f"axes_known[{i}] must be evenly spaced")


def interp(
    axes_known: Sequence["np.ndarray"],
    values: "np.ndarray",
    axes_interp: Sequence["np.ndarray"] | None = None,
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
    axes_known : Sequence[np.ndarray]
        The coordinate vectors or axis coordinates of the known data points.
        With `skip_checks` set to True, pass them as a tuple (see
        `skip_checks`).
    values : np.ndarray
        The known values at the points defined by `axes_known`. Its shape should match
        a tuple of the lengths of the axes in `axes_known` in the same order.
    axes_interp : Sequence[np.ndarray], optional
        The coordinate vectors or axis coordinates for which to interpolate values.
        These axes will be expanded to flattened meshgrids and interpolation will occur
        for each point in these grids. Either `axes_interp` or `points_interp` must be
        provided, but not both.
    points_interp : np.ndarray, optional
        The coordinates of the points where interpolation is desired.
        Shape should be (n, d) where n is the number of points and d is the number of
        dimensions. Either `axes_interp` or `points_interp` must be provided, but not
        both. The kernels take each coordinate as float64 (see Notes).
    keep_dims : bool, optional
        If True, return the interpolated values with the same shape as defined by
        `axes_interp`. Only applicable when `axes_interp` is provided. Default is False.
    bounds_error : bool, optional
        If True, raise an error when interpolation is attempted outside the bounds of
        the input data, including for a batch that also contains NaN coordinates.
        Default is True.
    extrap_fill_value : float, optional
        The value to use for points outside the bounds of the input data when
        `bounds_error` is False. Default is None, which results in using np.nan.
    skip_checks : bool, optional
        If True, skip shape, dtype and bounds checks. Axis length, order,
        finiteness and spacing are still validated. The skipped checks also
        copy the axes into new float64 arrays. Without that copy the axes
        reach the compiled kernels as they are, so pass float64 arrays, and
        pass them as a tuple: the arrays of a tuple may differ in being
        read-only and in memory layout, whereas a list of such arrays raises
        ``TypeError``. Default is False.

    Returns
    -------
    np.ndarray
        The interpolated values. If `keep_dims` is True and `axes_interp` is provided,
        the output will have the same shape as defined by `axes_interp`.
        Otherwise, it will be a 1D array. A query with shape ``(0, d)``
        returns an empty one-dimensional array. An empty query axis gives
        a zero-length dimension in the result when ``keep_dims=True``.

    Raises
    ------
    ValueError
        If neither or both of `axes_interp` and `points_interp` are provided.
        If `keep_dims` is True but `axes_interp` is not provided.
        If the input axes are not monotonically increasing or evenly spaced,
        or have a spacing too large for float64, or for their own dtype with
        ``skip_checks=True``.
        With ``skip_checks=False``, if ``points_interp`` is not a two-dimensional
        array of shape ``(n, d)``, with one column per known axis.
    TypeError
        If `skip_checks` is True and `axes_known` is a list of two or three
        arrays that do not share one Numba type, such as a read-only array
        beside a writable one. Pass a tuple instead.

    Notes
    -----
    This function performs linear interpolation for 1D, 2D, or 3D data.
    It supports both grid-based interpolation (using `axes_interp`) and
    point-based interpolation (using `points_interp`).

    The input axes must be monotonically increasing and evenly spaced.
    Neighbouring coordinates must also differ by no more than the largest
    float64, about 1.8e308, which only an axis with a coordinate beyond
    about 9e307 in magnitude can break. These requirements are checked even
    with ``skip_checks=True``.

    With checks enabled, the known axes and values are cast to float64.
    Numba receives the query array in its existing dtype, whether supplied
    as ``points_interp`` or built from ``axes_interp``. Convert query coordinates
    in unsupported dtypes, such as float16 or a wider ``numpy.longdouble``,
    to float64 before calling ``interp``.

    The kernels use each accepted query coordinate as float64. This can
    round integers beyond ``2**53`` in magnitude. To preserve neighbouring
    positions, subtract a common origin from the known and query coordinates
    before conversion. Use integer arithmetic that can represent every
    difference exactly. For unsigned subtraction, choose a representable
    origin at or below the minimum known and query coordinate in each
    dimension.
    """
    if axes_interp is not None and points_interp is None:
        mgrids = np.meshgrid(*axes_interp, indexing="ij")
        points_interp = np.column_stack([mgrid.ravel() for mgrid in mgrids])
    elif axes_interp is None and points_interp is not None:
        if keep_dims:
            raise ValueError(
                "If `keep_dims` is True, `axes_interp` must be specified to determine the shape of the output"
            )
    else:
        raise ValueError(
            "Exactly one of either `axes_interp` or `points_interp` must be specified"
        )
    if not skip_checks:
        axes_known, values = __check_inputs(
            axes_known, values, points_interp, bounds_error
        )

    # Always checked, even with skip_checks: it is O(n) per axis, and the
    # kernels assume finite, ascending axes of at least two values, silently
    # returning fill values (or reading out of bounds) for other axes.
    _check_axes_structure(axes_known)

    if extrap_fill_value is None:
        extrap_fill_value = np.nan

    values_interp = _interp_validated(
        axes_known, values, points_interp, extrap_fill_value
    )

    if keep_dims:
        if axes_interp is None:
            raise ValueError(
                "If `keep_dims` is True, `axes_interp` must be specified to determine the shape of the output"
            )
        values_interp = values_interp.reshape([axis.size for axis in axes_interp])

    final_result: np.ndarray = values_interp
    return final_result


def _interp_validated(axes_known, values, points_interp, extrap_fill_value):
    """Interpolate a grid already validated and converted by the caller.

    Private reuse path for repeated interpolation of a fixed grid, such as
    gamma's search shells. Axes must be finite, ascending, evenly spaced
    float64 arrays with at least two values and finite spacings. Grid shape
    and point dimensions must agree, and values must be float64. Public
    calls use ``interp``.
    """
    if len(axes_known) == 1:
        return interp_linear_1d(axes_known[0], values, points_interp, extrap_fill_value)
    if len(axes_known) == 2:
        return interp_linear_2d(axes_known, values, points_interp, extrap_fill_value)
    return interp_linear_3d(axes_known, values, points_interp, extrap_fill_value)
