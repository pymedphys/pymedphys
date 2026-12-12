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


def uniform_step(points: NDArray[np.float64]) -> float | None:
    """Apply the gamma spacing test in ascending physical order."""
    if points.size < 2:
        return None
    ascending = points if points[0] < points[-1] else points[::-1]
    with np.errstate(over="ignore"):
        steps = np.diff(ascending)
    if not np.all(np.isfinite(steps)):
        # Halve before subtracting to compare even opposite float64 extremes.
        scaled = np.diff(ascending * 0.5)
        if not np.allclose(scaled, scaled[0], rtol=1e-5, atol=5e-9):
            return None
        return float(steps[0])
    return (
        float(steps[0]) if np.allclose(steps, steps[0], rtol=1e-5, atol=1e-8) else None
    )


def coordinate_indices(
    grid: Grid, positions: Mapping[str, object], method: str, tolerance: float | None
) -> dict[str, int]:
    """Resolve scalar positions before selecting a view with isel."""
    if not isinstance(method, str) or method not in ("exact", "nearest"):
        raise ValueError("Select with method='exact' or 'nearest'.")
    if tolerance is not None and (method != "nearest" or tolerance < 0):
        raise ValueError(
            "A non-negative tolerance is only valid with method='nearest'."
        )
    coords = grid.coords
    indices = {}
    for name, value in positions.items():
        query = _position(name, value)
        if query.ndim:
            raise TypeError(f"Select one scalar position along {name!r}.")
        target = float(query)
        if name in grid.fixed_coords:
            if target != grid.fixed_coords[name]:
                raise ValueError(f"Cannot change the fixed coordinate {name!r}.")
            continue
        if name not in coords:
            raise ValueError(f"Unknown dimension {name!r}.")
        v = coords[name]
        descending = v[0] > v[-1]
        points = v[::-1] if descending else v
        if not points[0] <= target <= points[-1]:
            raise ValueError(
                f"Requested coordinate along {name!r} is outside the grid."
            )
        index = int(np.searchsorted(points, target))
        if points[index] != target:
            if method == "exact":
                raise ValueError(
                    f"No exact sample at the requested {name!r} coordinate."
                )
            if target - float(points[index - 1]) <= float(points[index]) - target:
                index -= 1
            if tolerance is not None and abs(float(points[index]) - target) > tolerance:
                raise ValueError(f"No sample within tolerance along {name!r}.")
        indices[name] = len(points) - 1 - index if descending else index
    return indices


def interpolation_coords(
    grid: Grid, positions: Mapping[str, object]
) -> tuple[dict[str, NDArray[np.float64]], dict[str, float]]:
    """Replace named coordinates, keeping unmentioned dimensions in place."""
    coords, fixed = dict(grid.coords), dict(grid.fixed_coords)
    for name, value in positions.items():
        if name not in coords and name not in fixed:
            raise ValueError(f"Unknown dimension {name!r}.")
        points = _position(name, value)
        if points.ndim == 0:
            fixed[name] = float(points)
            coords.pop(name, None)
        elif (
            points.ndim == 1
            and points.size
            and (np.all(points[:-1] < points[1:]) or np.all(points[:-1] > points[1:]))
        ):
            coords[name] = points
            fixed.pop(name, None)
        else:
            raise ValueError(
                f"Give one position or a strictly monotonic vector for {name!r}."
            )
    return coords, fixed


def _linear(values, axis, source, target):
    """Evaluate one dimension at a time without forming a dense query mesh."""
    if np.array_equal(source, target):
        return values
    planes = np.moveaxis(values, axis, 0)
    if source[0] > source[-1]:
        source, planes = source[::-1], planes[::-1]
    indices = np.searchsorted(source, target)
    if np.array_equal(source[indices], target):
        # Subsetting and reversing exact planes requires no floating arithmetic.
        return np.moveaxis(planes[indices], 0, axis)
    output = np.empty(
        (len(target), *planes.shape[1:]), dtype=np.result_type(values.dtype, np.float64)
    )
    for i, j in enumerate(indices):
        if source[j] == target[i]:
            # Avoid 0 * NaN contaminating an exact sample.
            output[i] = planes[j]
            continue
        left, right = float(source[j - 1]), float(source[j])
        span = right - left
        if not np.isfinite(span):
            raise ValueError("Interpolation interval exceeds the range of float64.")
        # Subtracting a rounded weight from 1 can erase a small contribution.
        left_weight = np.float64((right - float(target[i])) / span)
        right_weight = np.float64((float(target[i]) - left) / span)
        output[i] = left_weight * planes[j - 1] + right_weight * planes[j]
    return np.moveaxis(output, 0, axis)


def _check_exact_integers(values, source, targets):
    """Check only points that are exact along every source dimension."""
    indices = []
    for name, vector in source.items():
        common = np.flatnonzero(np.isin(vector, targets[name], assume_unique=True))
        if not common.size:
            return
        indices.append(common)

    exact = values[np.ix_(*indices)]
    # Comparing floats to integers directly can round both operands. Convert
    # back instead, including when an integer rounds just beyond its range.
    with np.errstate(invalid="ignore"):
        restored = exact.astype(np.float64).astype(values.dtype)
    if not np.array_equal(exact, restored):
        raise ValueError(
            "Interpolation would round an exact integer sample. "
            "Select exact samples separately with sel."
        )


def resample_values(
    grid: Grid,
    coords: Mapping[str, NDArray[np.float64]],
    fixed: Mapping[str, float],
) -> NDArray[Any]:
    """Interpolate to the validated vectors and fixed coordinates of the target."""
    values = grid.values
    if values.dtype.kind not in "biufc":
        raise TypeError("Linear interpolation needs numeric grid values.")
    targets = {**coords, **{name: np.asarray([v]) for name, v in fixed.items()}}
    bounds = grid.bounds
    if targets.keys() != bounds.keys():
        raise ValueError(
            "Source and target must have the same physical coordinate names."
        )
    for name, points in targets.items():
        low, high = bounds[name]
        if np.any((points < low) | (points > high)):
            raise ValueError(
                f"Requested {name} coordinate outside the grid [{low}, {high}]."
            )

    source = grid.coords
    # Shrink before expanding so intermediate arrays stay within the larger
    # of the input and output sample counts. Break ties by name.
    for name in sorted(source, key=lambda n: (len(targets[n]) / len(source[n]), n)):
        values = _linear(values, grid.dims.index(name), source[name], targets[name])

    if values.dtype.kind == "f" and grid.dtype.kind in "iu" and grid.dtype.itemsize > 4:
        _check_exact_integers(grid.values, source, targets)

    # Restore singleton dimensions requested for previously fixed coordinates,
    # then move all the target's fixed dimensions to the end and remove them.
    names = (*grid.dims, *grid.fixed_coords)
    expanded = values.reshape((*values.shape, *(1 for _ in grid.fixed_coords)))
    order = tuple(names.index(name) for name in targets)
    return expanded.transpose(order).reshape(tuple(len(v) for v in coords.values()))
