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

# The repository's pyright settings accept code that strict mode refuses, so
# this module asks for strict mode itself. Pyright reaches pymedphys through
# the editable install and so asks for a stub for the lazy pymedphys._imports
# module, which strict mode would otherwise report.
# pyright: strict, reportMissingTypeStubs=false

"""How arrays enter and leave a `pymedphys.Grid`.

Values come in as a read-only view of the caller's array, coordinates as
float64 copies, and both go out as new arrays on each access, so that no
caller holds an array whose layout the grid relies on.
"""

from __future__ import annotations

import array
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any, cast

from pymedphys._imports import numpy as np

if TYPE_CHECKING:
    from numpy.typing import NDArray

_FILL_VALUES = (
    "Fill the masked points first with a value of each array's dtype, such "
    "as with .filled(numpy.nan) on each floating-point masked array it "
    "holds, or with .astype(float).filled(numpy.nan) on each one of "
    "integers or bools."
)
_FILL_COORDINATES = "Coordinates need a value at every point."

# Neither can hold a masked array, nor needs searching for one: text, bytes,
# a range, an array of C numbers, and an ndarray, which stays a view.
_LEAVES = (str, bytes, bytearray, memoryview, range, array.array, np.ndarray)
_SCALARS = frozenset({bool, int, float, complex})

# NumPy 2 refuses an array of more dimensions than this, so a sequence nested
# more deeply, such as a list that holds itself, is refused without NumPy,
# which can exhaust memory on a list that holds itself twice.
_MOST_DIMENSIONS = 64
_TOO_DEEP = object()


def read_only_values(values: object) -> NDArray[Any]:
    """The values a grid holds: a read-only view of ``values``, once checked."""
    if isinstance(values, np.ma.MaskedArray):
        raise TypeError(
            "values is a masked array, and a grid would drop its mask. Fill "
            "the masked points first with a value of its dtype, such as "
            "values.filled(numpy.nan) for floating-point values, or "
            "values.astype(float).filled(numpy.nan) for integers or bools."
        )
    _refuse_unsafe_entries(values, "values", _FILL_VALUES)
    converted = np.asanyarray(values)
    if isinstance(converted, np.ma.MaskedArray):
        raise TypeError(
            "values gives a masked array when NumPy converts it, and a grid "
            "would drop its mask. Fill the masked points first."
        )
    fields = converted.dtype.names
    if fields is not None:
        # Renaming the fields of any array that shares the dtype, even a
        # copy, renames them in place, which would change the grid.
        if not fields:
            raise TypeError(
                "values has a structured dtype with no fields, so it holds "
                "no value at any point."
            )
        raise TypeError(
            f"values has named fields, {', '.join(map(repr, fields))}, and a "
            "grid holds one value at each point. Make a grid of each field "
            f"instead, such as of values[{fields[0]!r}]."
        )

    return _frozen(np.asarray(converted), "values")


def checked_coordinates(
    name: str, coordinates: object, axis: int, shape: tuple[int, ...]
) -> NDArray[np.float64]:
    """A read-only float64 copy of the coordinates along a dimension, once checked."""
    what = f"coords[{name!r}]"
    if isinstance(coordinates, np.ma.MaskedArray):
        raise TypeError(
            f"{what} is a masked array, and a grid would drop its mask. "
            f"{_FILL_COORDINATES}"
        )
    _refuse_unsafe_entries(coordinates, what, _FILL_COORDINATES)
    raw = np.asanyarray(coordinates)
    if isinstance(raw, np.ma.MaskedArray):
        raise TypeError(
            f"{what} gives a masked array when NumPy converts it, and a grid "
            "would drop its mask."
        )
    raw = np.asarray(raw)
    if raw.dtype.kind not in "iuf":
        raise TypeError(f"{what} must hold real numbers, but has dtype {raw.dtype}.")
    if raw.ndim != 1:
        raise ValueError(f"{what} must be one-dimensional, but has shape {raw.shape}.")
    if raw.size != shape[axis]:
        raise ValueError(
            f"values has {shape[axis]} points along dimension {axis}, which "
            f"coords names {name!r}, but {what} has {raw.size}. coords "
            "must list the dimensions in the order of the dimensions of values, "
            f"whose shape is {shape}."
        )
    if raw.size == 0:
        raise ValueError(
            f"{what} is empty. Every dimension needs at least one coordinate."
        )

    converted = np.array(raw, dtype=np.float64)
    if not np.isfinite(converted).all():
        raise ValueError(f"{what} must be finite, but holds NaN or infinity.")

    # Comparing neighbours, rather than subtracting them, cannot overflow.
    ascending = converted[1:] > converted[:-1]
    descending = converted[1:] < converted[:-1]
    if not (ascending.all() or descending.all()):
        direction = ascending if ascending[0] else descending
        first = int(np.argmin(direction))
        raise ValueError(
            f"{what} must be strictly ascending or strictly descending, but "
            f"coordinates {first} and {first + 1} are "
            f"{float(converted[first])!r} and {float(converted[first + 1])!r}."
        )

    return read_only_copy(converted)


def public_view(stored: NDArray[Any]) -> NDArray[Any]:
    """A new read-only view of stored values, with nothing behind it to change."""
    view: NDArray[Any] = np.asarray(_Memory(stored))

    # The interface does not carry every detail of a dtype, such as its
    # metadata, which dtype equality ignores.
    return view if view.dtype is stored.dtype else view.view(stored.dtype)


def read_only_copy(coordinates: NDArray[np.float64]) -> NDArray[np.float64]:
    """A new read-only copy of coordinates."""
    # An array built on bytes cannot be made writeable again.
    return np.frombuffer(coordinates.tobytes(), dtype=np.float64)


def _refuse_unsafe_entries(value: object, what: str, fill: str) -> None:
    entry = _unsafe_entry(value, depth=0)
    if entry is _TOO_DEEP:
        raise ValueError(
            f"{what} is a sequence nested more than {_MOST_DIMENSIONS} deep, "
            "which NumPy refuses, or a sequence that holds itself."
        )
    if isinstance(entry, np.ma.MaskedArray):
        raise TypeError(
            f"{what} holds a masked array, or numpy.ma.masked, and a grid "
            f"would drop its mask. {fill}"
        )
    if entry is not None:
        raise TypeError(
            f"{what} holds a {type(entry).__name__}, which NumPy converts "
            "through __array__ as it stacks a sequence, and so after any "
            "check of its mask. Convert each such entry with "
            "numpy.asanyarray first, and fill any masked points."
        )


def _unsafe_entry(value: object, depth: int) -> object | None:
    """The first entry of a sequence, at any depth, whose mask could be lost.

    NumPy stacks a sequence's entries without a warning that it dropped the
    mask of a masked array among them. It converts an entry with
    ``__array__`` as it stacks them, so a check of that entry would not see
    what NumPy uses, and such an entry is returned unconverted. A sequence
    is searched even where NumPy reads it through the buffer protocol or
    ``__array__``, since that reading can drop the masks of its entries.
    """
    if isinstance(value, _LEAVES) or not isinstance(value, Sequence):
        return None
    if depth == _MOST_DIMENSIONS:
        return _TOO_DEEP
    for item in cast("Sequence[object]", value):
        if type(item) in _SCALARS or isinstance(item, np.generic):
            continue
        if _plain_array(item):
            continue
        # A masked array, or an object that NumPy would convert itself.
        if hasattr(type(item), "__array__"):
            return item
        unsafe = _unsafe_entry(item, depth + 1)
        if unsafe is not None:
            return unsafe

    return None


def _plain_array(item: object) -> bool:
    """Whether an entry is an ndarray without a mask, which NumPy stacks as it is."""
    return isinstance(item, np.ndarray) and not isinstance(item, np.ma.MaskedArray)


class _Memory:
    """The memory of a stored array, for NumPy to view through its interface.

    An array that NumPy makes from it has this object as its ``base``, and
    not an array whose shape, strides, or dtype a caller could change.
    """

    __slots__ = ("_array",)

    def __init__(self, stored: NDArray[Any]) -> None:
        self._array = stored

    @property
    def __array_interface__(self) -> dict[str, Any]:
        interface = dict(self._array.__array_interface__)
        interface["data"] = (interface["data"][0], True)

        return interface


def _frozen(values: NDArray[Any], what: str) -> NDArray[Any]:
    """A read-only view of an array, which NumPy refuses to make writeable.

    Clearing the writeable flag of a plain view is not enough: NumPy lets
    any holder of the view set it again where the base is writeable.
    """
    try:
        return np.lib.stride_tricks.as_strided(values.view(np.ndarray), writeable=False)
    except TypeError as error:
        # The view goes through the array interface, which NumPy's
        # variable-width StringDType, for one, does not support.
        raise TypeError(
            f"{what} has dtype {values.dtype}, and a grid cannot hold a view "
            "of it that NumPy keeps read-only. Convert it first, such as "
            f"with {what}.astype(object), or with numpy.array({what}.tolist()) "
            "for strings of fixed width."
        ) from error
