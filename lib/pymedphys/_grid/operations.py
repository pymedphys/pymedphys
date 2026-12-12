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

"""Coordinate matching, sparse coordinates and pointwise sampling."""

from __future__ import annotations

from collections.abc import Mapping
from itertools import product
from typing import TYPE_CHECKING, Any

from pymedphys._imports import numpy as np

from .arrays import read_only_values
from .rearrangement import Rearrangement

if TYPE_CHECKING:
    from numpy.typing import NDArray

    from .grid import Grid


def matching_order(grid: Grid, other: Grid, atol: float) -> Rearrangement:
    """Require pointwise agreement after a permutation and possible flips."""
    if atol < 0:
        raise ValueError("atol must be non-negative.")
    if grid.coordinate_system != other.coordinate_system:
        raise ValueError("Grids must have the same coordinate system.")
    if set(grid.dims) != set(other.dims):
        raise ValueError(f"Grid dimensions differ: {grid.dims} and {other.dims}.")
    if grid.fixed_coords.keys() != other.fixed_coords.keys():
        raise ValueError("Grids must have the same fixed coordinate names.")
    for name, point in grid.fixed_coords.items():
        if abs(point - other.fixed_coords[name]) > atol:
            raise ValueError(f"Fixed coordinate {name!r} differs by more than {atol}.")

    target = other.coords
    selection = []
    for name, points in grid.coords.items():
        expected = target[name]
        if len(points) != len(expected):
            raise ValueError(f"Different numbers of points along {name!r}.")
        flip = (points[0] > points[-1]) != (expected[0] > expected[-1])
        index = slice(None, None, -1) if flip else slice(None)
        with np.errstate(over="ignore"):
            if not np.all(np.abs(points[index] - expected) <= atol):
                raise ValueError(
                    f"Coordinates along {name!r} differ by more than {atol}."
                )
        selection.append(index)

    order = tuple(grid.dims.index(name) for name in other.dims)
    return Rearrangement(tuple(selection), order)


def sparse_coordinates(grid: Grid) -> dict[str, NDArray[np.float64]]:
    result: dict[str, NDArray[np.float64]] = {}
    for axis, (name, points) in enumerate(grid.coords.items()):
        shape = [1] * len(grid.dims)
        shape[axis] = len(points)
        result[name] = points.reshape(shape)
    for name, point in grid.fixed_coords.items():
        result[name] = np.asarray(point)
    return result


def _position(name, value):
    # A mixed list such as [True, 2] becomes [1, 2] on conversion.
    raw = read_only_values(value)
    if raw.dtype.kind not in "iuf" or (
        isinstance(value, (tuple, list)) and _has_flag(value)
    ):
        raise TypeError(f"Positions along {name!r} must be real numbers.")
    with np.errstate(over="ignore"):
        points = np.asarray(raw, dtype=np.float64)
    if not np.all(np.isfinite(points)):
        raise ValueError(f"Positions along {name!r} must be finite.")
    return points


def _has_flag(value):
    if isinstance(value, (tuple, list)):
        return any(_has_flag(item) for item in value)
    if isinstance(value, np.ndarray):
        return value.dtype.kind == "b"
    return isinstance(value, (bool, np.bool_))


def _needs_missing_corner(missing, vectors, points):
    """Check the bracketing samples without rounding tiny weights to zero."""
    neighbours = []
    for vector, query in zip(vectors, points, strict=True):
        descending = vector[0] > vector[-1]
        ordered = vector[::-1] if descending else vector
        # At an exact sample both indices coincide, excluding adjacent NaNs.
        lower = np.searchsorted(ordered, query, side="right") - 1
        upper = np.searchsorted(ordered, query, side="left")
        if descending:
            lower, upper = len(vector) - 1 - lower, len(vector) - 1 - upper
        neighbours.append((lower,) if np.array_equal(lower, upper) else (lower, upper))

    needed = np.zeros(points[0].shape, dtype=bool)
    for corner in product(*neighbours):
        needed |= missing[corner]
    return needed


def sample_values(grid: Grid, positions: Mapping[str, object]) -> NDArray[Any]:
    coords = grid.coords
    fixed = grid.fixed_coords
    missing = coords.keys() - positions.keys()
    unknown = positions.keys() - coords.keys() - fixed.keys()
    if missing or unknown:
        raise ValueError(
            f"Missing dimensions {sorted(missing)}, unknown {sorted(unknown)}."
        )
    values = grid.values
    if values.dtype.kind not in "biufc":
        raise TypeError("Linear sampling needs numeric grid values.")

    queries = []
    for name, points in coords.items():
        query = _position(name, positions[name])
        low, high = sorted((points[0], points[-1]))
        if np.any((query < low) | (query > high)):
            raise ValueError(
                f"Requested {name} coordinate outside the grid [{low}, {high}]."
            )
        queries.append(query)
    for name, point in fixed.items():
        if name in positions:
            query = _position(name, positions[name])
            if np.any(query != point):
                raise ValueError(
                    f"Requested {name} differs from its fixed coordinate {point}."
                )
            queries.append(query)

    if not coords:
        shape = np.broadcast_shapes(*(q.shape for q in queries))
        return np.broadcast_to(values, shape).copy()

    broadcast = np.broadcast_arrays(*queries)
    # A fully singleton grid is a point. SciPy's 2D linear fast path can
    # return NaN for the single point on a 1 x 1 grid.
    if values.size == 1:
        dtype = np.result_type(values, float)
        return np.full(broadcast[0].shape, values.item(), dtype=dtype)
    from pymedphys._imports import scipy

    points = tuple(broadcast[: len(coords)])
    vectors = tuple(coords.values())
    linear = scipy.interpolate.RegularGridInterpolator
    missing = np.isnan(values) if values.dtype.kind in "fc" else None
    if missing is not None and missing.any():
        # A zero-weight NaN contaminates SciPy's sum even at an exact node.
        needed = _needs_missing_corner(missing, vectors, points)
        sampled = linear(vectors, np.where(missing, 0, values))(points)
        result = np.where(needed, np.nan, sampled)
    else:
        result = linear(vectors, values)(points)
    return np.asarray(result).reshape(broadcast[0].shape)
