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
from collections.abc import Buffer, Sequence
from typing import TYPE_CHECKING, Any, NamedTuple, cast

from pymedphys._imports import numpy as np

if TYPE_CHECKING:
    from numpy.typing import NDArray


class _Advice(NamedTuple):
    """What a refusal of a masked array says to do instead."""

    held: str
    """For a masked array that a sequence holds."""
    viewed: str
    """For a memoryview of a masked array."""


_FILL_COORDINATES = "Coordinates need a value at every point."
_VALUES_ADVICE = _Advice(
    held=(
        "Fill the masked points first with a value of each array's dtype, "
        "such as with .filled(numpy.nan) on each floating-point masked array "
        "it holds, or with .astype(float).filled(numpy.nan) on each one of "
        "integers or bools."
    ),
    viewed=(
        "Make the view from the array with its masked points filled, such as "
        "from array.filled(numpy.nan) for floating-point values, or from "
        "numpy.ma.getdata(array) if nothing in it is masked."
    ),
)
_COORDINATES_ADVICE = _Advice(
    held=_FILL_COORDINATES,
    viewed=(
        f"{_FILL_COORDINATES} Make the view from numpy.ma.getdata(array) if "
        "nothing in the array is masked."
    ),
)

# NumPy reads these types itself, as it reads an ndarray, and stacks no entry
# of theirs whose mask it could drop: text, bytes, a range, and buffers. Only
# a memoryview can view a masked array, and such a view is refused first. A
# subclass of bytearray or array.array can give NumPy other entries, so it is
# searched as any other sequence is. NumPy reads a subclass of str or bytes as
# text, and an ndarray stays a view; these are tested for where they are met,
# since NumPy loads only when used.
_LEAVES = frozenset({str, bytes, bytearray, memoryview, range, array.array})
_SCALARS = frozenset({bool, int, float, complex})
_CONTAINERS = frozenset({list, tuple})

# NumPy 2 refuses an array of more dimensions than this, so a sequence nested
# more deeply, such as a list that holds itself, is refused without NumPy,
# which can exhaust memory on a list that holds itself twice.
_MOST_DIMENSIONS = 64


def read_only_values(values: object) -> NDArray[Any]:
    """The values a grid holds: a read-only view of ``values``, once checked."""
    # Tested by type, so that values stays an object for the checks.
    if issubclass(type(values), np.ma.MaskedArray):
        _refuse_plain_masked_array(values, "values")
        raise TypeError(
            "values is a masked array, and a grid would drop its mask. Fill "
            "the masked points first with a value of its dtype, such as "
            "values.filled(numpy.nan) for floating-point values, or "
            "values.astype(float).filled(numpy.nan) for integers or bools."
        )
    converted = np.asanyarray(_searched(values, "values", _VALUES_ADVICE, depth=0))
    if isinstance(converted, np.ma.MaskedArray):
        raise TypeError(
            "values gives a masked array when NumPy converts it, and a grid "
            "would drop its mask. Fill the masked points first."
        )
    # The dtype checked is the dtype held, whatever a subclass reports.
    plain = np.asarray(converted)
    fields = plain.dtype.names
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
    if plain.dtype.kind == "O":
        # A deep copy of an element that refers to the grid would refer to
        # the grid copied from, and NumPy's write flag does not stop an
        # element from changing.
        raise TypeError(
            "values is, or NumPy converts it to, an array of dtype object, and "
            "a grid holds no Python objects as values. Convert them first, "
            "such as with numpy.asarray(values, dtype=float) for numbers, or "
            "numpy.asarray(values, dtype=str) for text."
        )

    return _frozen(plain, "values")


def checked_coordinates(
    name: str, coordinates: object, axis: int, shape: tuple[int, ...]
) -> NDArray[np.float64]:
    """A read-only float64 copy of the coordinates along a dimension, once checked."""
    what = f"coords[{name!r}]"
    if issubclass(type(coordinates), np.ma.MaskedArray):
        _refuse_plain_masked_array(coordinates, what)
        raise TypeError(
            f"{what} is a masked array, and a grid would drop its mask. "
            f"{_FILL_COORDINATES}"
        )
    raw = np.asanyarray(_searched(coordinates, what, _COORDINATES_ADVICE, depth=0))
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


def _refuse_plain_masked_array(masked: object, what: str) -> None:
    """Refuse a masked array that masks nothing, naming its plain array."""
    if not np.ma.is_masked(masked):
        raise TypeError(
            f"{what} is a masked array with nothing masked, and a grid holds "
            f"no mask. Pass numpy.ma.getdata({what}), its plain array, instead."
        )


def _searched(value: object, what: str, advice: _Advice, depth: int) -> object:
    """``value`` as NumPy is to read it, once each sequence in it is searched.

    NumPy stacks a sequence's entries without a warning that it dropped the
    mask of a masked array among them, so a sequence that holds one at any
    depth is refused. So is an entry that has ``__array__``, which NumPy
    would convert itself while it stacks the sequence, after any check of
    what it gives. Each sequence is read once, here, and replaced by a list
    of the entries searched, so NumPy stacks exactly those. A sequence that
    also offers NumPy another way to read it is refused, since that way
    could give other values than the entries searched. A memoryview of a
    masked array, which NumPy reads without the mask, is refused wherever it
    is met.
    """
    if _views_a_masked_array(value):
        raise TypeError(
            f"{_where(what, depth)} a memoryview of a masked array, and a grid "
            f"would drop the array's mask. {advice.viewed}"
        )
    if not _searchable(value):
        return value
    if depth == _MOST_DIMENSIONS:
        raise ValueError(
            f"{what} is a sequence nested more than {_MOST_DIMENSIONS} deep, "
            "which NumPy refuses, or a sequence that holds itself."
        )

    entries = list(cast("Sequence[object]", value))
    for index, entry in enumerate(entries):
        kind = type(entry)
        if kind in _SCALARS:
            continue
        if kind not in _CONTAINERS:
            if _stacked_as_it_is(entry):
                continue
            # NumPy looks for __array__ on the object, as hasattr does.
            if hasattr(entry, "__array__"):
                raise TypeError(_converted_entry_refused(entry, what, advice.held))
        entries[index] = _searched(entry, what, advice, depth + 1)

    whole = _whole_reads(value)
    if whole:
        raise TypeError(_whole_read_refused(value, whole, what, depth))

    return entries


def _views_a_masked_array(value: object) -> bool:
    """Whether a value is a memoryview of a masked array.

    Python keeps the array that a view was made from, as ``obj``, through
    views of views, casts, and slices. It does not where the array's class
    defines ``__buffer__`` in Python: ``obj`` is then a wrapper of Python's
    own, and the view is taken as any other object is.
    """
    # memoryview cannot be subclassed.
    if not isinstance(value, memoryview):
        return False
    try:
        exporter = value.obj
    except ValueError:
        # A released view, which NumPy converts as it does any object.
        return False

    return issubclass(type(exporter), np.ma.MaskedArray)


def _where(what: str, depth: int) -> str:
    """The start of a refusal: what is refused, or what holds it."""
    return f"{what} is" if depth == 0 else f"{what} holds"


def _searchable(value: object) -> bool:
    """Whether a value is a sequence whose entries could hold a masked array."""
    kind = type(value)
    if kind in _LEAVES or issubclass(kind, (str, bytes, np.ndarray)):
        return False

    return isinstance(value, Sequence)


def _stacked_as_it_is(entry: object) -> bool:
    """Whether NumPy stacks an entry as it is: a number, or an unmasked ndarray.

    NumPy takes a subclass of a Python number as a number, without looking
    for its ``__array__``.
    """
    if isinstance(entry, (bool, int, float, complex, np.generic)):
        return True

    return isinstance(entry, np.ndarray) and not isinstance(entry, np.ma.MaskedArray)


def _whole_reads(value: object) -> list[str]:
    """The ways, other than entry by entry, that NumPy could read a sequence."""
    if type(value) in _CONTAINERS:
        return []
    ways = {
        "the buffer protocol": isinstance(value, Buffer),
        "__array__": hasattr(value, "__array__"),
        "the array interface": hasattr(value, "__array_interface__")
        or hasattr(value, "__array_struct__"),
    }

    return [way for way, offered in ways.items() if offered]


def _whole_read_refused(value: object, ways: list[str], what: str, depth: int) -> str:
    return (
        f"{_where(what, depth)} a sequence of type {type(value).__name__!r} "
        f"that also offers NumPy {_listed(ways)}, which could give other "
        "values than the entries that a grid checks for masks. Pass an "
        "ndarray in its place, with any masked points filled, or a list of "
        "its entries."
    )


def _listed(items: list[str]) -> str:
    """Items in an English list, with a comma before the last of three or more."""
    if len(items) < 3:
        return " and ".join(items)

    return f"{', '.join(items[:-1])}, and {items[-1]}"


def _converted_entry_refused(entry: object, what: str, fill: str) -> str:
    if isinstance(entry, np.ma.MaskedArray):
        return (
            f"{what} holds a masked array, or numpy.ma.masked, and a grid "
            f"would drop its mask. {fill}"
        )
    return (
        f"{what} holds an object of type {type(entry).__name__!r}, which has "
        "__array__, so NumPy would convert it as it stacks the sequence, "
        "after any check of its mask. Pass an ndarray in its place, such as "
        "numpy.asanyarray(entry) with any masked points filled, or "
        "grid.values for a pymedphys.Grid."
    )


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
            "of it that NumPy keeps read-only. Convert it first, such as to "
            f"strings of fixed width with numpy.array({what}.tolist()) once "
            "no string is missing."
        ) from error
