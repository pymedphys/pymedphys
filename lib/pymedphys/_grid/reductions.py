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

"""Statistics over named dimensions, with one missing-data policy."""

from __future__ import annotations

import warnings
from collections.abc import Collection
from typing import TYPE_CHECKING, Any

from pymedphys._imports import numpy as np

if TYPE_CHECKING:
    from numpy.typing import NDArray

    from .grid import Grid


def _axes(grid: Grid, dim: str | tuple[str, ...] | None) -> tuple[int, ...]:
    if dim is None:
        return tuple(range(grid.ndim))
    names = (dim,) if isinstance(dim, str) else dim
    if not isinstance(names, tuple) or not all(isinstance(name, str) for name in names):
        raise TypeError("Give a dimension name or tuple of names.")
    names = tuple(str.__str__(name) for name in names)
    if not names or len(set(names)) != len(names) or not set(names).issubset(grid.dims):
        raise ValueError(f"Name one or more distinct dimensions from {grid.dims}.")
    return tuple(i for i, name in enumerate(grid.dims) if name in names)


def _integer_sum(values: NDArray[Any], axes: tuple[int, ...]) -> NDArray[Any]:
    # Ordinary detector arrays can use a fast native sum. For larger values
    # the intermediate total can overflow even when the final sum fits.
    dtype = np.uint64 if values.dtype.kind == "u" else np.int64
    info = np.iinfo(dtype)
    count = 1
    for i in axes:
        count *= values.shape[i]
    if int(values.min()) * count >= info.min and int(values.max()) * count <= info.max:
        return np.asarray(np.sum(values, axis=axes, dtype=dtype))
    exact = np.asarray(np.sum(values, axis=axes, dtype=object))
    if int(exact.min()) < info.min or int(exact.max()) > info.max:
        raise OverflowError("Grid sum exceeds the range of its integer dtype.")
    return exact.astype(dtype)


def _numeric_reduction(
    values: NDArray[Any],
    axes: tuple[int, ...],
    operation: str,
    missing: NDArray[np.bool_] | None,
) -> NDArray[Any]:
    if operation == "sum" and values.dtype.kind in "biu":
        return _integer_sum(values, axes)
    if operation not in ("min", "max"):
        # nanstd can square deviations in the input dtype even when given
        # a wider accumulator. Promote before computing those deviations.
        values = values.astype(np.result_type(values.dtype, np.float64), copy=False)
    if missing is None:
        return np.asarray(getattr(np, operation)(values, axis=axes))

    # Give empty groups a finite placeholder to avoid NumPy's empty-slice
    # warnings without ever changing process-wide warning filters.
    empty = np.all(missing, axis=axes, keepdims=True)
    if np.any(empty):
        values = np.where(empty, 0, values)
    result = getattr(np, "nan" + operation)(values, axis=axes)
    return np.where(np.squeeze(empty, axis=axes), np.nan, result)


def reduce_values(
    grid: Grid,
    operation: str,
    dim: str | tuple[str, ...] | None,
    skipna: bool | None,
    caution: str,
) -> tuple[NDArray[Any], tuple[str, ...]]:
    """Return a scalar array or a reduction in the surviving dimension order."""
    axes = _axes(grid, dim)
    if skipna is not None and not isinstance(skipna, (bool, np.bool_)):
        raise TypeError("skipna must be a Boolean or None.")
    values = grid.values
    kind = values.dtype.kind
    if kind not in "biufc":
        raise TypeError("Grid statistics require numeric or Boolean values.")
    if kind == "c" and operation in ("min", "max"):
        raise TypeError("Grid extrema require real or Boolean values.")

    missing = np.isnan(values) if kind in "fc" and (skipna is None or skipna) else None
    count = int(np.count_nonzero(missing)) if missing is not None else 0
    if count and skipna is None:
        caution = (
            f"Excluded {count} of {grid.size} samples ({100 * count / grid.size:.3g}%) "
            "that were NaN. Pass skipna=True to skip silently or skipna=False to propagate NaN. "
            + caution
        )
    if caution:
        warnings.warn(caution.rstrip(), UserWarning, stacklevel=4)
    result = _numeric_reduction(values, axes, operation, missing if count else None)
    kept = tuple(name for i, name in enumerate(grid.dims) if i not in axes)
    return result, kept


def extremum_indices(grid: Grid, value: Any) -> dict[str, int]:
    """Resolve ties by physical coordinates, independent of storage layout."""
    if np.isnan(value):
        raise ValueError("A NaN extremum has no location.")
    order = canonical_order(grid.dims)
    coords = grid.coords
    matches = grid.values == value
    # The first match in canonical order is the lexicographically lowest point.
    flips = {name: coords[name][0] > coords[name][-1] for name in order}
    indices = tuple(
        slice(None, None, -1) if flips[name] else slice(None) for name in order
    )
    matches = matches.transpose(tuple(grid.dims.index(name) for name in order))
    if not np.any(matches):
        raise RuntimeError("Grid values changed while locating the extremum.")
    if not order:
        return {}
    first = np.unravel_index(np.argmax(matches[indices]), matches.shape)
    return {
        name: len(coords[name]) - 1 - int(i) if flips[name] else int(i)
        for name, i in zip(order, first, strict=True)
    }


def canonical_order(names: Collection[str]) -> tuple[str, ...]:
    """The physical order shared by gamma and tied point selection."""
    patient = ("z", "y", "x")
    return tuple(name for name in patient if name in names) + tuple(
        sorted(set(names).difference(patient))
    )
