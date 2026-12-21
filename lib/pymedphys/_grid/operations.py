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

import sys
from collections.abc import Mapping
from fractions import Fraction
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
    _check_rounding(raw, position=name)
    with np.errstate(over="ignore"):
        points = np.asarray(raw, dtype=np.float64)
    if not np.all(np.isfinite(points)):
        raise ValueError(f"Positions along {name!r} must be finite.")
    if raw.dtype.kind == "f" and raw.dtype.itemsize > 8 and np.any(raw != points):
        raise ValueError(
            f"Positions along {name!r} contain a coordinate float64 cannot "
            "represent exactly. Rescale or translate the coordinates and queries "
            "before conversion."
        )
    return points


def _has_flag(value):
    if isinstance(value, (tuple, list)):
        return any(_has_flag(item) for item in value)
    if isinstance(value, np.ndarray):
        return value.dtype.kind == "b"
    return isinstance(value, (bool, np.bool_))


def _brackets(vector, query):
    """Return indices in ascending physical order, coincident at exact hits."""
    descending = vector[0] > vector[-1]
    ordered = vector[::-1] if descending else vector
    # Callers have checked the bounds. One binary search suffices, even
    # at a node where the two contributing indices are identical.
    upper = np.searchsorted(ordered, query, side="left")
    lower = upper - (ordered[upper] != query)
    if descending:
        return len(vector) - 1 - lower, len(vector) - 1 - upper
    return lower, upper


def _blend(a, b, left, right, query):
    """Blend the two endpoint values, never forming a zero-weight neighbour."""
    if np.iscomplexobj(a):
        result = np.array(a, dtype=np.result_type(a, np.complex128), copy=True)
        result.real[...] = _blend(a.real, b.real, left, right, query)
        result.imag[...] = _blend(a.imag, b.imag, left, right, query)
        return result

    coordinates = left, right, query
    # The interval can exceed the range of float64. Halve only those
    # intervals, preserving subnormal spacings elsewhere in the batch.
    # Include ties since the limit itself can round to the right endpoint.
    wide = (
        (left < 0) & (right > 0) & (right >= sys.float_info.max + np.minimum(left, 0.0))
    )
    if np.any(wide):
        scale = np.where(wide, 0.5, 1.0)
        left, right, query = left * scale, right * scale, query * scale
    exact = left == right
    width = np.where(exact, 1.0, right - left)
    # Form both distances independently. Subtracting a rounded weight
    # from one can erase the entire contribution of the far endpoint.
    wa = (right - query) / width
    wb = (query - left) / width
    same = exact | (a == b)
    # Return the endpoint directly for coincident brackets and flat cells,
    # including infinity. np.where alone evaluates both branches.
    result = np.array(a, dtype=np.result_type(a, b, np.float64), copy=True)
    different = ~same
    if np.any(different):
        # A finite contribution can survive even when its weight underflows.
        def share(value, weight, distance):
            product = np.zeros_like(result)
            np.multiply(value, weight, where=different & (weight != 0), out=product)
            tiny = different & (weight < np.finfo(float).tiny)
            if np.any(tiny):
                numerator, exponent = np.frexp(distance)
                denominator, power = np.frexp(width)
                factor = np.broadcast_to(numerator / denominator, result.shape)[tiny]
                shift = np.broadcast_to(exponent - power, result.shape)[tiny]
                # A mantissa ratio can approach two. Keep the product
                # in range even when the endpoint is near float64 max.
                term = value[tiny] * (0.5 * factor)
                shift += 1
                product[tiny] = np.ldexp(term, shift)
            return product

        first = share(a, wa, right - query)
        second = share(b, wb, query - left)
        _add_shares(result, different, first, second, a, b, coordinates, wide)
    return result


def _add_shares(result, different, first, second, a, b, coordinates, wide):
    """Recompute vulnerable float64 sums from the original binary numbers."""
    if result.dtype != np.float64:
        np.add(first, second, out=result, where=different)
        return

    # A convex combination of finite endpoints cannot overflow. Rounded
    # weights can still make the sum exceed float64 if a term exceeds half
    # its range. Avoid forming that sum at all.
    finite = different & np.isfinite(a) & np.isfinite(b)
    huge = finite & (np.maximum(np.abs(first), np.abs(second)) > sys.float_info.max / 2)
    np.add(first, second, out=result, where=different & ~huge)
    # If the residual is smaller than both terms, cancellation can expose
    # errors in either weight. Even the two distances can round to the same
    # number. Recompute just these elements, using the unscaled positions.
    cancellation = np.abs(result) < np.minimum(np.abs(first), np.abs(second))
    refine = huge | (finite & (cancellation | wide))
    if np.any(refine):
        positions = [np.broadcast_to(v, result.shape) for v in coordinates]
        for i in np.flatnonzero(refine):
            left, right, query = (Fraction(float(v.flat[i])) for v in positions)
            low, high = Fraction(a.flat[i].item()), Fraction(b.flat[i].item())
            result.flat[i] = float(
                (low * (right - query) + high * (query - left)) / (right - left)
            )


def _integer_rounding(values):
    if values.dtype.kind not in "iu" or values.dtype.itemsize < 8:
        return False
    large = values > 2**53
    if values.dtype.kind == "i":
        large |= values < -(2**53)
    # Python compares a float with the exact unbounded integer. A cast
    # back into int64 or uint64 is undefined if rounding crossed the limit.
    return any(int(v) != float(v) for v in values[large])


def _check_rounding(values, *, position=None):
    if _integer_rounding(values):
        if position is not None:
            raise ValueError(
                f"Positions along {position!r} contain an integer float64 cannot "
                "represent exactly. Subtract a common integer origin from the "
                "coordinates and queries before conversion."
            )
        raise ValueError(
            "Interpolation would round an exact integer sample. "
            "Select exact samples separately with sel."
        )


def _exact_blend(a, b, left, right, query):
    """Keep intermediate dimensions exact for integers wider than float64."""

    # Rounding an intermediate plane can change even the sign of a later
    # interpolation. Use Python integers and fractions only for fields where
    # promotion would actually lose bits, and round once at the result.
    def interpolate(low, high, start, end, point):
        if start == end or low == high:
            return low
        origin = Fraction(start)
        weight = (Fraction(point) - origin) / (Fraction(end) - origin)
        return low + (high - low) * weight

    return np.frompyfunc(interpolate, 5, 1)(a, b, left, right, query)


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
    points = broadcast[: len(coords)]
    vectors = tuple(coords.values())
    brackets = [_brackets(v, q) for v, q in zip(vectors, points, strict=True)]
    # Exact requests need no arithmetic. Mixed requests have floating-point
    # output, so check the coincident integer samples before promotion.
    exact = np.logical_and.reduce([i == j for i, j in brackets])
    first = tuple(i for i, _ in brackets)
    if np.all(exact):
        return np.asarray(values[first])
    precise = _integer_rounding(values)
    if precise:
        _check_rounding(values[first][exact])
        values = values.astype(object)
    blend = _exact_blend if precise else _blend

    def evaluate(indices):
        axis = len(indices)
        if axis == len(vectors):
            return np.asarray(values[indices], dtype=values.dtype)
        lower, upper = brackets[axis]
        a = evaluate((*indices, lower))
        if np.array_equal(lower, upper):
            return a
        b = evaluate((*indices, upper))
        return blend(a, b, vectors[axis][lower], vectors[axis][upper], points[axis])

    result = evaluate(())
    return np.asarray(result, dtype=np.float64) if precise else result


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
    if _integer_rounding(planes):
        planes = planes.astype(object)
    blend = _exact_blend if planes.dtype.kind == "O" else _blend
    output = np.empty(
        (len(target), *planes.shape[1:]), dtype=np.result_type(planes.dtype, np.float64)
    )
    for i, j in enumerate(indices):
        if source[j] == target[i]:
            # Avoid 0 * NaN contaminating an exact sample.
            output[i] = planes[j]
            continue
        output[i] = blend(planes[j - 1], planes[j], source[j - 1], source[j], target[i])
    return np.moveaxis(output, 0, axis)


def _check_exact_integers(values, source, targets):
    """Check only points that are exact along every source dimension."""
    indices = []
    for name, vector in source.items():
        common = np.flatnonzero(np.isin(vector, targets[name], assume_unique=True))
        if not common.size:
            return
        indices.append(common)

    _check_rounding(values[np.ix_(*indices)])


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

    if values.dtype.kind == "O":
        _check_exact_integers(grid.values, source, targets)
        values = values.astype(np.float64)

    # Restore singleton dimensions requested for previously fixed coordinates,
    # then move all the target's fixed dimensions to the end and remove them.
    names = (*grid.dims, *grid.fixed_coords)
    expanded = values.reshape((*values.shape, *(1 for _ in grid.fixed_coords)))
    order = tuple(names.index(name) for name in targets)
    return expanded.transpose(order).reshape(tuple(len(v) for v in coords.values()))
