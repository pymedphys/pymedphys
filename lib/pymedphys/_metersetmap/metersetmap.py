# Copyright (C) 2026 Matthew Jennings
# Copyright (C) 2019 Simon Biggs

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

# pylint: disable=C0103,C1801

import functools
import math
import numbers
import sys

from pymedphys._imports import numpy as np
from pymedphys._imports import plt

from pymedphys._grid.grid import Grid
from pymedphys._utilities.constants import AGILITY
from pymedphys._utilities.controlpoints import remove_irrelevant_control_points

from .plt import pcolormesh_grid

__DEFAULT_LEAF_PAIR_WIDTHS = AGILITY
__DEFAULT_GRID_RESOLUTION = 1
__DEFAULT_MAX_LEAF_GAP = 400
__DEFAULT_MIN_STEP_PER_PIXEL = 10


def calc_metersetmap(
    mu,
    mlc,
    jaw,
    grid_resolution=None,
    max_leaf_gap=None,
    leaf_pair_widths=None,
    min_step_per_pixel=None,
):
    """Return MetersetMap values in MU as an array indexed ``[jaw, mlc]``.

    The inputs are those of :func:`pymedphys.metersetmap.calculate_grid`,
    with ``grid_resolution`` in mm in place of ``spacing``. To keep the
    coordinates with the values, call that function directly.
    """

    values, _ = _calculate_metersetmap(
        mu,
        mlc,
        jaw,
        grid_resolution,
        max_leaf_gap,
        leaf_pair_widths,
        min_step_per_pixel,
    )
    return values


def calculate_grid(
    mu,
    mlc,
    jaw,
    *,
    spacing=None,
    max_leaf_gap=None,
    leaf_pair_widths=None,
    min_step_per_pixel=None,
) -> Grid:
    """Calculate a MetersetMap on named jaw and MLC coordinates.

    Give all positions and lengths in mm projected to isocentre. Each
    opposing pair uses the bipolar convention, where a negative distance
    means travel across the central axis. For example, positions ``[4, 3]``
    give edges at -4 and +3 mm, and ``[-2, 3]`` gives +2 and +3 mm.
    Overlapping tips or jaws close the affected cells. Check the original
    positions for unexpected crossings, including possible sign errors. A
    closed interval contributes zero on the full output grid.

    Parameters
    ----------
    mu : array_like
        Cumulative monitor units (MU), one per control point.
    mlc : array_like
        Leaf positions indexed ``[control point, leaf pair, bank]``.
        Supply two banks per pair in the order shown above.
    jaw : array_like
        Jaw positions indexed ``[control point, diaphragm]``, two per point.
    spacing : float, optional
        Cell width along both directions, in mm. Defaults to 1. It must
        divide every leaf pair width and half the maximum leaf gap.
    max_leaf_gap : float, optional
        Maximum gap between opposing leaves in mm. Each leaf can travel
        up to half this distance from the central axis. Defaults to 400.
    leaf_pair_widths : sequence of float, optional
        One width per pair in mm, in the order of the pairs in ``mlc``,
        from low to high jaw coordinate. Defaults to 80 pairs of 5 mm.
    min_step_per_pixel : int, optional
        Number of time steps per cell of maximum device travel, rounded
        up to whole cells. Each interval uses at least ten steps.
        Supply a positive integer. The default is ten steps per cell.
        Each interval includes both endpoints with equal weights.
        For example, if perpendicular open fractions change linearly
        from 0 to 1 and 1 to 0 over 60 MU, the continuous integral
        is 10 MU. Ten samples give 8.889 MU. Increase the step count
        and check convergence for moving apertures.

    Returns
    -------
    pymedphys.Grid
        MU values with dimensions ``("jaw", "mlc")`` and ascending cell
        centres in mm at isocentre. Each interval contributes its MU
        multiplied by the mean fraction of each cell open to the beam.

    Raises
    ------
    TypeError
        If spacing, gap, or widths are not real numbers.
    ValueError
        If geometry is non-positive or non-finite, or spacing does not
        divide half the maximum leaf gap and every leaf pair width, or
        the number of widths differs from the number of MLC pairs.

    Examples
    --------
    >>> import numpy as np
    >>> import pymedphys
    >>>
    >>> leaf_pair_widths = (5, 5, 5)
    >>> max_leaf_gap = 10
    >>> mu = np.array([0, 2, 5, 10])
    >>> mlc = np.array([
    ...     [
    ...         [1, 1],
    ...         [2, 2],
    ...         [3, 3]
    ...     ],
    ...     [
    ...         [2, 2],
    ...         [3, 3],
    ...         [4, 4]
    ...     ],
    ...     [
    ...         [-2, 3],
    ...         [-2, 4],
    ...         [-2, 5]
    ...     ],
    ...     [
    ...         [0, 0],
    ...         [0, 0],
    ...         [0, 0]
    ...     ]
    ... ])
    >>> jaw = np.array([
    ...     [7.5, 7.5],
    ...     [7.5, 7.5],
    ...     [-2, 7.5],
    ...     [0, 0]
    ... ])
    >>>
    >>> field = pymedphys.metersetmap.calculate_grid(
    ...     mu, mlc, jaw, max_leaf_gap=max_leaf_gap,
    ...     leaf_pair_widths=leaf_pair_widths)
    >>> field.dims
    ('jaw', 'mlc')
    >>> field.coords['mlc']
    array([-5., -4., -3., -2., -1.,  0.,  1.,  2.,  3.,  4.,  5.])
    >>>
    >>> field.coords['jaw']
    array([-8., -7., -6., -5., -4., -3., -2., -1.,  0.,  1.,  2.,  3.,  4.,
            5.,  6.,  7.,  8.])
    >>>
    >>> pymedphys.metersetmap.display(field)
    >>> np.round(field.values, 1)
    array([[0. , 0. , 0. , 0. , 0. , 0. , 0. , 0. , 0. , 0. , 0. ],
           [0. , 0. , 0. , 0.3, 1.9, 2.2, 1.9, 0.4, 0. , 0. , 0. ],
           [0. , 0. , 0. , 0.4, 2.2, 2.5, 2.2, 0.6, 0. , 0. , 0. ],
           [0. , 0. , 0. , 0.4, 2.4, 2.8, 2.5, 0.8, 0. , 0. , 0. ],
           [0. , 0. , 0. , 0.4, 2.5, 3.1, 2.8, 1. , 0. , 0. , 0. ],
           [0. , 0. , 0. , 0.4, 2.5, 3.4, 3.1, 1.3, 0. , 0. , 0. ],
           [0. , 0. , 0.4, 2.3, 3.2, 3.7, 3.7, 3.5, 1.6, 0. , 0. ],
           [0. , 0. , 0.4, 2.3, 3.2, 3.8, 4. , 3.8, 1.9, 0.1, 0. ],
           [0. , 0. , 0.4, 2.3, 3.2, 3.8, 4.3, 4.1, 2.3, 0.1, 0. ],
           [0. , 0. , 0.4, 2.3, 3.2, 3.9, 5.2, 4.7, 2.6, 0.2, 0. ],
           [0. , 0. , 0.4, 2.3, 3.2, 3.8, 5.4, 6.6, 3.8, 0.5, 0. ],
           [0. , 0.3, 2.2, 3. , 3.5, 4. , 5.1, 7.5, 6.7, 3.9, 0.5],
           [0. , 0.3, 2.2, 3. , 3.5, 4. , 4.7, 6.9, 6.7, 3.9, 0.5],
           [0. , 0.3, 2.2, 3. , 3.5, 4. , 4.5, 6.3, 6.4, 3.9, 0.5],
           [0. , 0.3, 2.2, 3. , 3.5, 4. , 4.5, 5.6, 5.7, 3.8, 0.5],
           [0. , 0.3, 2.2, 3. , 3.5, 4. , 4.5, 5.1, 5.1, 3.3, 0.5],
           [0. , 0. , 0. , 0. , 0. , 0. , 0. , 0. , 0. , 0. , 0. ]])

    For an Elekta Agility TRF file or a Mosaiq record, use the delivery
    instance and supply the geometry for that machine.

    >>> def metersetmap_from_logfile(filepath, **geometry):
    ...     delivery = pymedphys.Delivery.from_trf(filepath)
    ...     return delivery.metersetmap_grid(**geometry)

    >>> def metersetmap_from_mosaiq(msq_server_name, field_id, **geometry):
    ...     with pymedphys.mosaiq.connect(msq_server_name) as connection:
    ...         delivery = pymedphys.Delivery.from_mosaiq(connection, field_id)
    ...     return delivery.metersetmap_grid(**geometry)
    """
    values, coords = _calculate_metersetmap(
        mu, mlc, jaw, spacing, max_leaf_gap, leaf_pair_widths, min_step_per_pixel
    )
    return Grid(values, {"jaw": coords["jaw"], "mlc": coords["mlc"]})


def _positive_length(value, name):
    if isinstance(value, (bool, np.timedelta64)) or not isinstance(value, numbers.Real):
        raise TypeError(f"{name} must be a real number.")
    try:
        value = float(value)
    except OverflowError as exc:
        raise ValueError(f"{name} must be finite and positive.") from exc
    if not np.isfinite(value) or value <= 0:
        raise ValueError(f"{name} must be finite and positive.")
    return value


def _whole_cells(divisions):
    """Allow only the rounding error of a quotient of two lengths."""
    nearest = np.rint(divisions)
    return np.all(
        np.isfinite(divisions)
        & (nearest >= 1)
        & np.isclose(divisions, nearest, rtol=4 * sys.float_info.epsilon, atol=0)
    )


def _check_pairs(mlc, widths):
    if np.ndim(mlc) != 3 or np.shape(mlc)[1:] != (len(widths), 2):
        raise ValueError(
            "Provide one width per MLC leaf pair and two positions per pair."
        )


def _check_leaf_widths(widths, spacing):
    if np.ma.isMaskedArray(widths) or np.ndim(widths) != 1 or len(widths) == 0:
        raise ValueError("Provide a non-empty vector of leaf pair widths.")
    widths = np.array([_positive_length(width, "Leaf pair width") for width in widths])
    divisions = widths / spacing
    if not _whole_cells(divisions):
        raise ValueError("Spacing must exactly divide every leaf pair width.")
    return widths


def _geometry(max_leaf_gap, spacing, widths):
    spacing = _positive_length(spacing, "Spacing")
    gap = _positive_length(max_leaf_gap, "Maximum leaf gap")
    divisions = gap / 2 / spacing
    if not _whole_cells(divisions):
        raise ValueError("Spacing must exactly divide half the maximum leaf gap.")
    return gap, spacing, _check_leaf_widths(widths, spacing)


def _contains_mask(values):
    if isinstance(values, (list, tuple)):
        return any(_contains_mask(item) for item in values)
    return np.ma.isMaskedArray(values)


def _step_count(value):
    if isinstance(value, (bool, np.timedelta64)) or not isinstance(
        value, numbers.Integral
    ):
        raise TypeError("min_step_per_pixel must be a positive integer.")
    if value < 1:
        raise ValueError("min_step_per_pixel must be a positive integer.")
    return int(value)


def _as_finite_float(values, name):
    # Promote before abs, negation and subtraction. In particular a 200 mm
    # change in two valid int8 positions would otherwise wrap to -56 mm.
    if _contains_mask(values) or np.asarray(values).dtype.kind in "cMm":
        raise TypeError(f"{name} must be unmasked real numbers.")
    result = np.asarray(values, dtype=float)
    if not np.all(np.isfinite(result)):
        raise ValueError(f"{name} must be finite.")
    return result


def _calculate_metersetmap(
    mu, mlc, jaw, spacing, max_leaf_gap, leaf_pair_widths, min_step_per_pixel
):
    if spacing is None:
        spacing = __DEFAULT_GRID_RESOLUTION

    if max_leaf_gap is None:
        max_leaf_gap = __DEFAULT_MAX_LEAF_GAP

    if leaf_pair_widths is None:
        leaf_pair_widths = __DEFAULT_LEAF_PAIR_WIDTHS

    if min_step_per_pixel is None:
        min_step_per_pixel = __DEFAULT_MIN_STEP_PER_PIXEL
    min_step_per_pixel = _step_count(min_step_per_pixel)

    max_leaf_gap, spacing, leaf_pair_widths = _geometry(
        max_leaf_gap, spacing, leaf_pair_widths
    )

    mu = _as_finite_float(mu, "Monitor units")
    mlc = _as_finite_float(mlc, "MLC positions")
    jaw = _as_finite_float(jaw, "Jaw positions")
    _check_pairs(mlc, leaf_pair_widths)
    if mu.shape != (len(mlc),) or jaw.shape != (len(mlc), 2):
        raise ValueError(
            "Provide one MU value and two jaw positions per control point."
        )
    if np.any(mu[1:] < mu[:-1]):
        raise ValueError("Cumulative MU must be non-decreasing.")
    if np.any(np.abs(mlc) > max_leaf_gap / 2):
        raise ValueError(
            "The mlc should not travel further out than half the maximum leaf gap."
        )

    mu, mlc, jaw = remove_irrelevant_control_points(mu, mlc, jaw)

    full_grid = _grid_coordinates(max_leaf_gap, spacing, leaf_pair_widths)

    metersetmap = np.zeros((len(full_grid["jaw"]), len(full_grid["mlc"])))

    for i in range(len(mu) - 1):
        control_point_slice = slice(i, i + 2, 1)
        current_mlc = mlc[control_point_slice, :, :]
        current_jaw = jaw[control_point_slice, :]
        delivered_mu = np.diff(mu[control_point_slice])

        grid, metersetmap_of_slice = _control_point_map(
            current_mlc,
            current_jaw,
            delivered_mu,
            leaf_pair_widths=leaf_pair_widths,
            spacing=spacing,
            min_step_per_pixel=min_step_per_pixel,
        )
        if not metersetmap_of_slice.size:
            continue
        full_grid_metersetmap_of_slice = _convert_to_full_grid(
            grid, full_grid, metersetmap_of_slice
        )

        metersetmap += full_grid_metersetmap_of_slice

    return metersetmap, full_grid


def calc_single_control_point(
    mlc,
    jaw,
    delivered_mu=1,
    leaf_pair_widths=__DEFAULT_LEAF_PAIR_WIDTHS,
    grid_resolution=__DEFAULT_GRID_RESOLUTION,
    min_step_per_pixel=__DEFAULT_MIN_STEP_PER_PIXEL,
):
    """Calculate the MetersetMap for a single control point.

    Examples
    --------
    >>> from pymedphys._imports import numpy as np
    >>> from pymedphys._metersetmap.metersetmap import (
    ...     calc_single_control_point, display_metersetmap)
    >>>
    >>> leaf_pair_widths = (2, 2)
    >>> mlc = np.array([
    ...     [
    ...         [1, 1],
    ...         [2, 2],
    ...     ],
    ...     [
    ...         [2, 2],
    ...         [3, 3],
    ...     ]
    ... ])
    >>> jaw = np.array([
    ...     [1.5, 1.2],
    ...     [1.5, 1.2]
    ... ])
    >>> grid, metersetmap = calc_single_control_point(
    ...     mlc, jaw, leaf_pair_widths=leaf_pair_widths)
    >>> display_metersetmap(grid, metersetmap)
    >>>
    >>> grid['mlc']
    array([-3., -2., -1.,  0.,  1.,  2.,  3.])
    >>>
    >>> grid['jaw']
    array([-1.5, -0.5,  0.5,  1.5])
    >>>
    >>> np.round(metersetmap, 2)
    array([[0.  , 0.07, 0.43, 0.5 , 0.43, 0.07, 0.  ],
           [0.  , 0.14, 0.86, 1.  , 0.86, 0.14, 0.  ],
           [0.14, 0.86, 1.  , 1.  , 1.  , 0.86, 0.14],
           [0.03, 0.17, 0.2 , 0.2 , 0.2 , 0.17, 0.03]])
    """
    spacing = _positive_length(grid_resolution, "Spacing")
    widths = _check_leaf_widths(leaf_pair_widths, spacing)
    _check_pairs(mlc, widths)
    return _control_point_map(
        _as_finite_float(mlc, "MLC positions"),
        _as_finite_float(jaw, "Jaw positions"),
        _as_finite_float(delivered_mu, "Delivered MU"),
        widths,
        spacing,
        _step_count(min_step_per_pixel),
    )


def _control_point_map(
    mlc, jaw, delivered_mu, leaf_pair_widths, spacing, min_step_per_pixel
):
    limit = np.sum(leaf_pair_widths) / 2
    travel = np.max(np.abs(jaw))
    if not (
        travel <= limit
        or math.isclose(travel, limit, rel_tol=4 * sys.float_info.epsilon)
    ):
        raise ValueError(
            "The jaw should not travel further out than the maximum leaf limits."
        )
    if travel > limit:
        # Decimal widths can sum to just below the specified jaw position.
        # Use the same outer edge for the grid and the jaw opening.
        jaw = np.clip(jaw, -limit, limit)

    (grid, grid_leaf_map, mlc) = _determine_calc_grid_and_adjustments(
        mlc, jaw, leaf_pair_widths, spacing
    )

    if not grid["jaw"].size or not grid["mlc"].size:
        return grid, np.zeros((grid["jaw"].size, grid["mlc"].size))

    positions = {
        "mlc": {
            1: (-mlc[0, :, 0], -mlc[1, :, 0]),  # left
            -1: (mlc[0, :, 1], mlc[1, :, 1]),  # right
        },
        "jaw": {
            1: (-jaw[0::-1, 0], -jaw[1::, 0]),  # bot
            -1: (jaw[0::-1, 1], jaw[1::, 1]),  # top
        },
    }

    time_steps = _calc_time_steps(positions, spacing, min_step_per_pixel)
    blocked_by_device = _calc_blocked_by_device(grid, positions, spacing, time_steps)
    device_open = _calc_device_open(blocked_by_device)
    mlc_open, jaw_open = _remap_mlc_and_jaw(device_open, grid_leaf_map)
    open_fraction = _calc_open_fraction(mlc_open, jaw_open)

    metersetmap = open_fraction * delivered_mu

    return grid, metersetmap


def single_mlc_pair(
    left_mlc,
    right_mlc,
    grid_resolution=__DEFAULT_GRID_RESOLUTION,
    min_step_per_pixel=__DEFAULT_MIN_STEP_PER_PIXEL,
):
    """Calculate the MetersetMap of a single leaf pair.

    Examples
    --------
    >>> from pymedphys._imports import numpy as np
    >>> import matplotlib.pyplot as plt
    >>>
    >>> from pymedphys._metersetmap.metersetmap import single_mlc_pair
    >>>
    >>> mlc_left = (-2.3, 3.1)  # (start position, end position)
    >>> mlc_right = (0, 7.7)
    >>>
    >>> x, metersetmap = single_mlc_pair(mlc_left, mlc_right)
    >>> fig = plt.plot(x, metersetmap, '-o')
    >>>
    >>> x
    array([-2., -1.,  0.,  1.,  2.,  3.,  4.,  5.,  6.,  7.,  8.])
    >>>
    >>> np.round(metersetmap, 3)
    array([0.064, 0.244, 0.408, 0.475, 0.53 , 0.572, 0.481, 0.352, 0.224,
           0.096, 0.004])
    """
    leaf_pair_widths = [grid_resolution]
    jaw = np.array(
        [
            [grid_resolution / 2, grid_resolution / 2],
            [grid_resolution / 2, grid_resolution / 2],
        ]
    )
    left_mlc = _as_finite_float(left_mlc, "Left MLC positions")
    right_mlc = _as_finite_float(right_mlc, "Right MLC positions")
    mlc = np.array([[[-left_mlc[0], right_mlc[0]]], [[-left_mlc[1], right_mlc[1]]]])

    grid, metersetmap = calc_single_control_point(
        mlc,
        jaw,
        leaf_pair_widths=leaf_pair_widths,
        grid_resolution=grid_resolution,
        min_step_per_pixel=min_step_per_pixel,
    )

    return grid["mlc"], metersetmap[0, :]


def calc_metersetmap_return_grid(
    mu,
    mlc,
    jaw,
    grid_resolution=__DEFAULT_GRID_RESOLUTION,
    max_leaf_gap=__DEFAULT_MAX_LEAF_GAP,
    leaf_pair_widths=__DEFAULT_LEAF_PAIR_WIDTHS,
    min_step_per_pixel=__DEFAULT_MIN_STEP_PER_PIXEL,
):
    """DEPRECATED. This is a temporary helper function to provide the old
    api.
    """

    leaf_pair_widths = np.array(leaf_pair_widths)
    metersetmap = calc_metersetmap(
        mu,
        mlc,
        jaw,
        grid_resolution=grid_resolution,
        max_leaf_gap=max_leaf_gap,
        leaf_pair_widths=leaf_pair_widths,
        min_step_per_pixel=min_step_per_pixel,
    )

    full_grid = get_grid(max_leaf_gap, grid_resolution, leaf_pair_widths)

    grid_yy, grid_xx = np.meshgrid(full_grid["jaw"], full_grid["mlc"], indexing="ij")

    return grid_xx, grid_yy, metersetmap


def get_grid(
    max_leaf_gap=__DEFAULT_MAX_LEAF_GAP,
    grid_resolution=__DEFAULT_GRID_RESOLUTION,
    leaf_pair_widths=__DEFAULT_LEAF_PAIR_WIDTHS,
):
    """Return ``mlc`` and ``jaw`` coordinate vectors in mm as a dictionary.

    Use the same geometry as :func:`pymedphys.metersetmap.calculate`.
    That array is indexed ``[jaw, mlc]``. Look up the coordinates by key.
    """

    return _grid_coordinates(
        *_geometry(max_leaf_gap, grid_resolution, leaf_pair_widths)
    )


def _grid_coordinates(max_leaf_gap, spacing, leaf_pair_widths):
    # Count whole cells first. A floating stop can add a spurious endpoint.
    half_gap = round(max_leaf_gap / 2 / spacing)
    rows = int(np.rint(leaf_pair_widths / spacing).sum())
    return {
        "mlc": np.arange(-half_gap, half_gap + 1) * spacing,
        "jaw": (np.arange(-1, rows + 1) - (rows - 1) / 2) * spacing,
    }


def display_metersetmap_diff(
    grid, metersetmap_eval, metersetmap_ref, grid_resolution=None, colour_range=None
):
    cmap = "bwr"
    diff = metersetmap_eval - metersetmap_ref
    if colour_range is None:
        colour_range = np.max(np.abs(diff))

    # pylint: disable=invalid-unary-operand-type
    display_metersetmap(
        grid,
        diff,
        grid_resolution=grid_resolution,
        cmap=cmap,
        vmin=-colour_range,
        vmax=colour_range,
    )


def _check_display_spacing(function):
    """Detect either spelling even when the caller explicitly passed None."""

    @functools.wraps(function)
    def wrapped(*args, **kwargs):
        if "spacing" in kwargs and (len(args) > 2 or "grid_resolution" in kwargs):
            raise TypeError("Pass only one of spacing and grid_resolution.")
        return function(*args, **kwargs)

    return wrapped


@_check_display_spacing
def display_metersetmap(
    grid,
    metersetmap=None,
    grid_resolution=None,
    cmap=None,
    vmin=None,
    vmax=None,
    *,
    spacing=None,
):
    """Plot a MetersetMap with MLC horizontal and jaw increasing downwards.

    Parameters
    ----------
    grid : pymedphys.Grid or dict
        A grid with dimensions ``"jaw"`` and ``"mlc"`` in either order,
        or the coordinate dictionary from :func:`pymedphys.metersetmap.grid`.
    metersetmap : numpy.ndarray, optional
        Array indexed ``[jaw, mlc]`` for a coordinate dictionary. Omit for
        a grid, which already holds the values.
    grid_resolution : float, optional
        Cell width in mm for an array. Also accepted for a grid in place
        of ``spacing``.
    cmap : str or matplotlib.colors.Colormap, optional
        Matplotlib colour map.
    vmin, vmax : float, optional
        Lower and upper limits of the colour scale.
    spacing : float, optional
        Common cell width in mm for a grid. Inferred from the coordinates
        if omitted. Supply this for a single cell, which has no neighbours.

    Examples
    --------
    See :func:`pymedphys.metersetmap.calculate_grid`.
    """
    if spacing is not None:
        if not isinstance(grid, Grid):
            raise TypeError("Use spacing with a Grid or grid_resolution with an array.")
        grid_resolution = spacing
    if isinstance(grid, Grid):
        if metersetmap is not None:
            raise TypeError("Pass the Grid alone, or pass coordinates and an array.")
        grid, metersetmap, grid_resolution = _metersetmap_plot_data(
            grid, grid_resolution
        )
    elif metersetmap is None:
        raise TypeError("Pass a Grid, or pass coordinates and a MetersetMap array.")
    elif grid_resolution is None:
        grid_resolution = grid["mlc"][1] - grid["mlc"][0]

    x, y = pcolormesh_grid(grid["mlc"], grid["jaw"], grid_resolution)
    plt.pcolormesh(x, y, metersetmap, cmap=cmap, vmin=vmin, vmax=vmax)
    plt.colorbar()
    plt.title("MetersetMap")
    plt.xlabel("MLC direction (mm)")
    plt.ylabel("Jaw direction (mm)")
    plt.axis("equal")
    plt.gca().invert_yaxis()


def _metersetmap_plot_data(grid, spacing):
    ordered = grid.transpose("jaw", "mlc").ascending()
    coords = dict(ordered.coords)
    if spacing is not None:
        spacing = _positive_length(spacing, "Spacing")
    spacings = np.concatenate([np.diff(points) for points in coords.values()])
    if spacing is None:
        if not spacings.size:
            raise ValueError("Pass spacing in mm to display a single cell.")
        spacing = spacings[0]
    if (
        not np.isfinite(spacing)
        or spacing <= 0
        or not np.allclose(
            spacings,
            spacing,
            rtol=0,
            atol=8
            * sys.float_info.epsilon
            * max(spacing, *(np.max(np.abs(v)) for v in coords.values())),
        )
    ):
        raise ValueError(
            "Display requires a common positive spacing along jaw and mlc."
        )
    return coords, ordered.values, spacing


def _calc_blocked_t(travel_diff, grid_resolution):
    blocked_t = np.ones_like(travel_diff) * np.nan

    fully_blocked = travel_diff <= -grid_resolution / 2
    fully_open = travel_diff >= grid_resolution / 2
    blocked_t[fully_blocked] = 1
    blocked_t[fully_open] = 0

    transient = ~fully_blocked & ~fully_open

    blocked_t[transient] = (
        -travel_diff[transient] + grid_resolution / 2
    ) / grid_resolution

    assert np.all(~np.isnan(blocked_t))

    return blocked_t


def _calc_time_steps(positions, grid_resolution, min_step_per_pixel):
    maximum_travel = []
    for _, value in positions.items():
        for _, (start, end) in value.items():
            maximum_travel.append(np.max(np.abs(end - start)))

    maximum_travel = np.max(maximum_travel)
    number_of_pixels = np.ceil(maximum_travel / grid_resolution)
    time_steps = number_of_pixels * min_step_per_pixel

    if time_steps < 10:
        time_steps = 10

    return time_steps


def _calc_blocked_by_device(grid, positions, grid_resolution, time_steps):
    blocked_by_device = {}

    for device, value in positions.items():
        blocked_by_device[device] = dict()

        for multiplier, (start, end) in value.items():
            dt = (end - start) / (time_steps - 1)
            travel = start[None, :] + np.arange(0, time_steps)[:, None] * dt[None, :]
            travel_diff = multiplier * (
                grid[device][None, None, :] - travel[:, :, None]
            )

            blocked_by_device[device][multiplier] = _calc_blocked_t(
                travel_diff, grid_resolution
            )

    return blocked_by_device


def _calc_device_open(blocked_by_device):
    device_open = {}

    for device, value in blocked_by_device.items():
        device_sum = np.sum(
            np.concatenate(
                [np.expand_dims(blocked, axis=0) for _, blocked in value.items()],
                axis=0,
            ),
            axis=0,
        )

        # Opposing leaves or jaws may overlap. Clip each device before
        # multiplying so two closed devices cannot give a positive opening.
        device_open[device] = np.clip(1 - device_sum, 0, 1)

    return device_open


def _remap_mlc_and_jaw(device_open, grid_leaf_map):
    mlc_open = device_open["mlc"][:, grid_leaf_map, :]
    jaw_open = device_open["jaw"][:, 0, :]

    return mlc_open, jaw_open


def _calc_open_fraction(mlc_open, jaw_open):
    open_t = mlc_open * jaw_open[:, :, None]
    open_fraction = np.mean(open_t, axis=0)

    return open_fraction


def _determine_leaf_centres(leaf_pair_widths):
    total_leaf_widths = np.sum(leaf_pair_widths)
    leaf_centres = (
        np.cumsum(leaf_pair_widths) - leaf_pair_widths / 2 - total_leaf_widths / 2
    )

    reference_leaf_index = len(leaf_centres) // 2

    top_of_reference_leaf = (
        leaf_centres[reference_leaf_index] + leaf_pair_widths[reference_leaf_index] / 2
    )

    return leaf_centres, top_of_reference_leaf


def _determine_reference_grid_position(top_of_reference_leaf, grid_resolution):
    grid_reference_position = top_of_reference_leaf - grid_resolution / 2

    return grid_reference_position


def _determine_calc_grid_and_adjustments(mlc, jaw, leaf_pair_widths, grid_resolution):
    mlc = np.asarray(mlc)
    jaw = np.asarray(jaw)

    min_y = np.min(-jaw[:, 0])
    max_y = np.max(jaw[:, 1])

    _, top_of_reference_leaf = _determine_leaf_centres(leaf_pair_widths)
    grid_reference_position = _determine_reference_grid_position(
        top_of_reference_leaf, grid_resolution
    )

    top_grid_pos = (
        np.round((max_y - grid_reference_position) / grid_resolution)
    ) * grid_resolution + grid_reference_position

    bot_grid_pos = (
        grid_reference_position
        - (np.round((-min_y + grid_reference_position) / grid_resolution))
        * grid_resolution
    )

    grid = dict()
    rows = round((top_grid_pos - bot_grid_pos) / grid_resolution) + 1
    grid["jaw"] = bot_grid_pos + np.arange(rows) * grid_resolution

    # Nearest centres put a transition between unequal leaves in the
    # wrong place. Each internal boundary is the top edge of a leaf.
    edges = np.cumsum(leaf_pair_widths)[:-1] - np.sum(leaf_pair_widths) / 2
    grid_leaf_map = np.searchsorted(edges, grid["jaw"], side="right")

    if not grid_leaf_map.size:
        grid["mlc"] = np.empty(0)
        return grid, grid_leaf_map, mlc[:, grid_leaf_map, :]

    adjusted_grid_leaf_map = grid_leaf_map - np.min(grid_leaf_map)

    leaves_to_be_calced = np.unique(grid_leaf_map)
    adjusted_mlc = mlc[:, leaves_to_be_calced, :]

    min_x = np.round(np.min(-adjusted_mlc[:, :, 0]) / grid_resolution) * grid_resolution
    max_x = np.round(np.max(adjusted_mlc[:, :, 1]) / grid_resolution) * grid_resolution

    columns = round((max_x - min_x) / grid_resolution) + 1
    grid["mlc"] = min_x + np.arange(columns) * grid_resolution

    return grid, adjusted_grid_leaf_map, adjusted_mlc


def _convert_to_full_grid(grid, full_grid, metersetmap):
    grid_yy, grid_xx = np.meshgrid(grid["jaw"], grid["mlc"], indexing="ij")
    full_grid_yy, full_grid_xx = np.meshgrid(
        full_grid["jaw"], full_grid["mlc"], indexing="ij"
    )

    xx_from, xx_to = np.where(
        np.abs(full_grid_xx[None, 0, :] - grid_xx[0, :, None]) < 0.0001
    )
    yy_from, yy_to = np.where(
        np.abs(full_grid_yy[None, :, 0] - grid_yy[:, 0, None]) < 0.0001
    )

    full_grid_metersetmap = np.zeros_like(full_grid_xx)
    full_grid_metersetmap[  # pylint: disable=unsupported-assignment-operation
        np.ix_(yy_to, xx_to)
    ] = metersetmap[np.ix_(yy_from, xx_from)]

    return full_grid_metersetmap
