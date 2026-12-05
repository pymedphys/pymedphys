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

import functools
from typing import TYPE_CHECKING, Any, NamedTuple, cast

from pymedphys._imports import numpy as np

if TYPE_CHECKING:
    from collections.abc import Callable

    from numpy.typing import NDArray


class _Advice(NamedTuple):
    """What a refusal says to do instead, for values or for coordinates."""

    masked: str
    """For any masked array, or numpy.ma.masked, that a list or tuple holds.

    A refusal names only the first such entry that it meets, so the advice
    covers every masked array, of whatever class, that the list or tuple
    holds.
    """
    other: str
    """For an object of a type that a grid does not take."""
    entry: str
    """For an entry of a type that a grid does not take."""
    subclass: str
    """For an ndarray of any subclass but a masked array, wherever it is met."""


# Where to deal with what a subclass of NumPy's masked array excludes: its
# data can be of a class that keeps a mask of its own too.
_EACH_LIBRARY = (
    "with the library of each class that keeps them: the masked array's own, "
    "and that of the class that holds its data, since what its filled, "
    "compressed, or numpy.ma.getdata gives can keep that class, with a mask or "
    "units of its own, which numpy.asarray drops"
)
# Where to deal with every mask and exclusion that a grid does not read,
# such as those of the masked arrays that a list or tuple, or any other
# container, holds, whichever of them a refusal meets first: any of them can
# keep exclusions of its own, which NumPy's recipes do not read.
_EACH_HELD = (
    "with the library of each class that keeps them, since a subclass of "
    "numpy.ma.MaskedArray, or the class of a masked array's data, can keep "
    "exclusions or units of its own beside NumPy's mask, and NumPy's own "
    "functions, such as filled or numpy.ma.getmaskarray, read only NumPy's mask"
)
# float64 holds every integer of at most 2**53 in magnitude exactly, but
# rounds some larger ones to their neighbours, so that a cast to float can
# merge two distinct integers without a warning.
_ROUNDED = (
    "integers beyond 2**53 in magnitude, some of which float64 rounds to other integers"
)
# NumPy's integer dtypes stop at 64 bits, and neither holds both a negative
# integer and one of 2**63 or more.
_RANGES = (
    "numpy.int64 for integers from -2**63 to 2**63 - 1, or numpy.uint64 for "
    "integers from 0 to 2**64 - 1. No NumPy integer dtype holds an integer "
    "outside both ranges, nor a set of integers that spans them, such as -1 "
    "beside 2**63, so replace such integers with codes that one of them holds "
    "first."
)
# A conversion to an integer dtype truncates any other number.
_KEEP_APART = (
    "keep such integers apart from numbers that are not integers, such as in "
    "a grid of their own"
)
_INTEGER_DTYPE = (
    f"Where values holds only integers, convert {_ROUNDED}, with one integer "
    f"dtype for them all instead: {_RANGES} Where it holds other numbers too, "
    f"which a conversion to an integer dtype truncates, {_KEEP_APART}."
)
_NUMERIC_DTYPE = (
    "Choose a dtype that holds the measurements, such as "
    "numpy.asarray(values, dtype=float) for real numbers that float64 holds, "
    "or numpy.asarray(values, dtype=complex) for complex numbers that "
    "complex128 holds."
)
# NumPy chooses the dtype of a stack from the dtypes of its entries, not from
# their values, so integers that one integer dtype could hold can still be
# stacked as float64.
_STACKING = (
    "NumPy stacks the entries of a list or tuple into one dtype: integers "
    "beside floating-point or complex numbers as a floating-point or complex "
    "dtype, and numpy.uint64 beside a signed integer dtype as float64, reading "
    "a Python int from 2**63 to 2**64 - 1 as numpy.uint64 and one from -2**63 "
    "to 2**63 - 1 as numpy.int64. So where values holds an integer beyond "
    f"2**53 in magnitude, {_KEEP_APART}, and give every entry of integers the "
    f"one integer dtype that holds them all first: {_RANGES} "
    "numpy.asarray(entry, dtype=...) wraps a NumPy integer that the dtype does "
    "not hold, without a warning."
)
# What marks a missing number among integers that float64 can round.
_MISSING_CODE = (
    "a code that no other entry holds, of the one integer dtype that holds "
    "them all, such as numpy.uint64(code) among numpy.uint64 integers"
)
# What replaces a missing number among the others.
_MISSING_AMONG = (
    "numpy.nan among floating-point numbers or integers of at most 2**53 in "
    "magnitude, which float64 holds exactly, or, among larger integers, "
    f"{_MISSING_CODE}"
)


def _integer_fill(array: str, where: str) -> str:
    """How to fill the masked points of the integers or bools in ``array``.

    ``where`` names what must hold no integer that float64 rounds for NaN to
    serve: the array itself, or all of values when values holds it.
    """
    return (
        f"For bools and integers, where {where} of at most 2**53 in "
        "magnitude, which float64 holds exactly, use "
        f"{array}.astype(float).filled(numpy.nan). Where values holds "
        f"{_ROUNDED}, keep the integer dtype of {array}, and either fill with a "
        "code that no unmasked point of values holds, such as "
        f"{array}.filled(code), or fill with any value of the dtype and keep "
        f"numpy.ma.getmaskarray({array}) to mark the masked points."
    )


_VALUES_ADVICE = _Advice(
    masked=(
        "Fill every masked or excluded point first in each masked array that "
        f"values holds, and convert any units, {_EACH_HELD}. For each masked "
        "array, a, of NumPy's own class, numpy.ma.MaskedArray, "
        "a.filled(numpy.nan) fills the points that NumPy's mask masks, for "
        "floating-point values. "
        f"{_integer_fill('a', 'every integer that values holds is')} A bool "
        "array holds no code beside True and False, so where values holds such "
        "integers, keep numpy.ma.getmaskarray(a) for a of bools, or convert it "
        "to the integers' dtype first. Where the data of a is of a subclass of "
        "numpy.ndarray, such as numpy.memmap, so is the filled array, which "
        "can keep a mask or units of its own beside the array, to be dealt "
        "with in that class's own library. Then pass each result through "
        "numpy.asarray. Replace each numpy.ma.masked, a float64 constant, "
        f"with {_MISSING_AMONG}. {_STACKING}"
    ),
    other=(
        "Fill every masked or excluded point in values first, since "
        "numpy.asarray drops a mask without a warning, and convert any units, "
        f"{_EACH_HELD}. Replace each missing number, such as None, with "
        f"{_MISSING_AMONG}. Then convert values to a NumPy array. "
        f"{_NUMERIC_DTYPE} {_INTEGER_DTYPE}"
    ),
    entry=(
        "Replace the entry first with one of those, such as float(entry) for a "
        "number of another type, or int(entry) for an entry that is an "
        "integer beyond 2**53 in magnitude, which float64 can round; for a "
        f"missing number, such as None, {_MISSING_AMONG} (in a list of text, "
        'numpy.nan becomes the text "nan"); or a NumPy array with every masked '
        f"or excluded point filled, and any units converted, {_EACH_HELD}. "
        f"{_STACKING}"
    ),
    subclass=(
        "numpy.asarray keeps neither a mask nor units, so fill any masked "
        "points and convert any units with that array's own library first, "
        "then pass the result through numpy.asarray, which gives the plain "
        "array, without copying, of a subclass that carries neither, such as "
        "numpy.memmap or numpy.recarray."
    ),
)
_TAKES = (
    "a grid takes only a NumPy array, or a list or tuple (not a subclass of "
    "any of them) whose every entry it can check for a mask: a list or tuple, "
    "a bool, int, float, or complex number, text (a str, or bytes itself), a "
    "scalar of one of NumPy's own types, or a NumPy array"
)
# What to do with the data of a masked array, once its mask is dealt with,
# where NumPy holds it as a subclass of ndarray. numpy.ma reads only its own
# mask, and its data keeps any mask that the subclass keeps.
_DATA_KEEPS = (
    "a subclass of numpy.ndarray, which can keep a mask or units of its own "
    "beside the array, apart from the masked array's mask: "
)
_DATA_THEN = (
    "with that class's own library, then pass the result through "
    "numpy.asarray, which gives the plain array of a subclass that carries "
    "neither, such as numpy.memmap."
)
_VALUES_DATA_ADVICE = (
    f"{_DATA_KEEPS}fill any points that it masks and convert any units {_DATA_THEN}"
)
# What to do with a masked array held among coordinates that is not excluded.
_HELD_COORDINATE = (
    "Replace each other such entry with the number it holds, such as "
    "float(entry), once any units are converted."
)
# A subclass of NumPy's masked array can keep exclusions of its own beside
# NumPy's mask, over plain data, which NumPy's own functions, such as filled
# and compressed, do not read; a grid does not read the subclass either.
_MASKED_SUBCLASS = (
    "a subclass of numpy.ma.MaskedArray, which can keep exclusions or units of "
    "its own beside NumPy's mask, or hold its data in a class that does, and a "
    "grid would drop them all."
)
# What a subclass of ndarray keeps beside the array, such as a mask or units,
# is not in the array, and NumPy drops it as it converts or stacks one.
_SUBCLASS = (
    "a subclass of numpy.ndarray, and a grid takes an array only if it is of no "
    "subclass, since it cannot tell what a subclass keeps beside the array, such "
    "as a mask or units."
)

# NumPy takes an object of these types, or of a subclass, as one number or
# one piece of text, and never reads one through __array__, the buffer
# protocol, __len__, or __getitem__. It can read a subclass through its
# __str__, __repr__, __int__, or __float__, and so would take a str-mixin
# Enum member's display text, cut to the width of its value, so an entry of
# a subclass is replaced by the plain number or text it holds. NumPy reads a
# subclass of some of its own scalar types, such as numpy.int64,
# numpy.str_, or numpy.bytes_, through its __int__, __str__, or __bytes__
# too, so a grid takes no subclass of a NumPy scalar type. NumPy does not
# take a subclass of bytes as bytes either: it parses one as a number,
# failing where the bytes are not one, unless text sits beside it, so bytes
# is taken only as itself, or as NumPy's own bytes scalar. NumPy's scalars
# are tested for where they are met, since NumPy loads only when used.
_SCALARS = (bool, int, float, complex, str)

# NumPy 2 refuses an array of more dimensions than this, so lists and tuples
# nested more deeply, such as a list that holds itself, are refused without
# NumPy, which can exhaust memory on a list that holds itself twice.
_MOST_DIMENSIONS = 64


def read_only_values(values: object) -> NDArray[Any]:
    """The values a grid holds: a read-only view of ``values``, once checked."""
    # Tested by type, so that values stays an object for the checks.
    kind = type(values)
    if issubclass(kind, np.ma.MaskedArray):
        # Narrowed to a masked array of unknown dtype, which strict pyright
        # reports.
        masked_kind = cast("type[object]", kind)
        if not _is_numpy_masked(masked_kind):
            raise TypeError(
                f"values is a masked array of type {_type_name(masked_kind)}, "
                f"{_MASKED_SUBCLASS} Fill every masked or excluded point, such "
                "as with NaN for floating-point values, and convert any units, "
                f"{_EACH_LIBRARY}. Then pass the result through numpy.asarray, "
                "which gives a plain array."
            )
        data = _masked_data(values)
        _refuse_plain_masked_array(values, "values", data, _VALUES_DATA_ADVICE)
        kept = (
            ""
            if data is None
            else (
                " The filled array keeps the type of its data, "
                f"{data}, {_VALUES_DATA_ADVICE}"
            )
        )
        raise TypeError(
            "values is a masked array, and a grid would drop its mask. Fill "
            "the masked points first, such as with values.filled(numpy.nan) "
            "for floating-point values, or with another value of its dtype for "
            "other values that are not integers or bools. "
            f"{_integer_fill('values', 'every integer that it holds is')}{kept}"
        )
    # Stacked by NumPy from entries, which the advice must reach one by one.
    stacked = kind is list or kind is tuple
    checked = _checked_form(values, "values", _VALUES_ADVICE)
    if stacked:
        _check_temporal_units(checked)
    plain = np.asarray(checked)
    fields = plain.dtype.names
    if fields is not None:
        # Renaming the fields of any array that shares the dtype, even a
        # copy, renames them in place, which would change the grid.
        if not fields:
            raise TypeError(
                "values has a structured dtype with no fields, so it holds "
                "no value at any point."
            )
        named = ", ".join(map(repr, fields))
        if stacked:
            raise TypeError(
                f"values has named fields once NumPy stacks it, {named}, and a "
                "grid holds one value at each point. Make a grid of each field "
                "instead, taking the field from each record or structured "
                f"array that values holds, such as [record[{fields[0]!r}] for "
                "record in values] for a list or tuple of records, or "
                f"numpy.asarray(values)[{fields[0]!r}] for records nested more "
                "deeply."
            )
        raise TypeError(
            f"values has named fields, {named}, and a grid holds one value at "
            "each point. Make a grid of each field instead, such as of "
            f"values[{fields[0]!r}]."
        )
    if plain.dtype.kind == "O":
        # A deep copy of an element that refers to the grid would refer to
        # the grid copied from, and NumPy's write flag does not stop an
        # element from changing.
        raise TypeError(
            "values is, or NumPy converts it to, an array of dtype object, and "
            "a grid holds no Python objects as values. Where it holds masked "
            "arrays, which numpy.asarray can read without their masks or "
            "exclusions, fill every "
            "masked or excluded point in each first, and convert any units, "
            f"{_EACH_HELD}. Then replace each missing number, such as None, "
            f"with {_MISSING_AMONG}, and convert values to a NumPy array. "
            f"{_NUMERIC_DTYPE} {_INTEGER_DTYPE} For text, first "
            "replace each NumPy array of variable-width text, "
            "StringDType, in values with the list its .tolist() gives, and each "
            "missing entry, such as None or NaN, with a label of your choosing, "
            "since numpy.asarray(values, dtype=str) would write it as the text "
            '"None" or "nan"; then convert with numpy.asarray(values, '
            "dtype=str)."
        )
    if stacked:
        _refuse_rounded_integers(plain, checked)

    return _frozen(plain, stacked)


def _check_temporal_units(entries: object) -> None:
    """Refuse mixed temporal units before NumPy can overflow on conversion."""
    unit: tuple[str, int] | None = None
    pending = [entries]
    while pending:
        entry = pending.pop()
        kind = type(entry)
        if kind is list:
            pending.extend(cast("list[object]", entry))
            continue
        if (
            kind is not np.ndarray
            and kind is not np.datetime64
            and kind is not np.timedelta64
        ):
            continue
        source = cast("NDArray[Any] | np.datetime64 | np.timedelta64", entry).dtype
        if source.kind not in "Mm":
            continue
        source_unit = np.datetime_data(source)
        if unit is not None and unit != source_unit:
            raise ValueError(
                "values holds timestamps or durations in different units. "
                "Choose a common unit that represents every value and pass a "
                "plain NumPy array in that unit."
            )
        unit = source_unit


def _refuse_rounded_integers(stacked: NDArray[Any], entries: object) -> None:
    """Refuse integers that NumPy can round as it stacks the checked entries.

    NumPy chooses the dtype of a stack from the dtypes of its entries: it
    stacks numpy.uint64 beside a signed integer dtype as float64, reading a
    Python int from 2**63 to 2**64 - 1 as numpy.uint64 and one from -2**63 to
    2**63 - 1 as numpy.int64, and integers beside floating-point or complex
    numbers as a floating-point or complex dtype. float64 rounds some
    integers beyond 2**53 in magnitude to other integers, without a warning.
    """
    if stacked.dtype.kind not in "fc":
        return
    # Every integer of at most this magnitude, 2 / eps, is held exactly.
    # pylint cannot see the attributes of numpy.finfo.
    exact = int(2 / np.finfo(stacked.dtype).eps)  # pylint: disable=no-member
    # NumPy converts a Python int into a complex dtype through float64, which
    # rounds some integers beyond 2**53 in magnitude even where the complex
    # dtype, such as a long double one, holds them exactly.
    exact_int = min(exact, 2**53) if stacked.dtype.kind == "c" else exact
    # An integer beyond a limit becomes a finite value of at least the limit,
    # and a complex value is at least as large as either part, so data that
    # never reaches it needs no search of the entries.
    reached = np.isfinite(stacked) & (np.abs(stacked) >= exact_int)
    if not bool(reached.any()):
        return
    found = _integers_among(entries)
    if abs(found.widest_int) > exact_int:
        named, limit = found.widest_int, exact_int
    elif abs(found.widest_numpy) > exact:
        named, limit = found.widest_numpy, exact
    else:
        return
    through = ", converting each Python int through float64" if limit < exact else ""
    stated = (
        f"values holds an integer beyond 2**{limit.bit_length() - 1} in "
        f"magnitude, {named}, and NumPy stacks the entries of values as "
        f"{stacked.dtype}{through}, which rounds some such integers to other "
        "integers, without a warning."
    )
    rounding = (
        "Where rounding them is acceptable, convert values first instead, such "
        f"as with numpy.asarray(values, dtype=numpy.{stacked.dtype.name})."
    )
    if through:
        # Every Python int that NumPy stacks as a number fits numpy.int64 or
        # numpy.uint64, and so is at most 2**64 in magnitude, and the complex
        # dtype holds both side by side.
        raise ValueError(
            f"{stated} {stacked.dtype} holds every integer of at most "
            f"2**{exact.bit_length() - 1} in magnitude, and NumPy converts a "
            "NumPy integer into it exactly, so give each such Python int the "
            "NumPy integer dtype that holds it first: numpy.int64(entry) for "
            "integers from -2**63 to 2**63 - 1, or numpy.uint64(entry) for "
            f"those from 2**63 to 2**64 - 1. {rounding}"
        )
    if found.inexact:
        raise ValueError(
            f"{stated} values also holds floating-point or complex numbers. "
            "Keep such integers apart from numbers that are not integers, such "
            f"as in a grid of their own, with one integer dtype: {_RANGES} Where "
            "numpy.nan marks a missing number among such integers, replace it "
            f"with {_MISSING_CODE}. {rounding}"
        )
    # No example where no one NumPy integer dtype holds them all, since a
    # cast to either would wrap some of them, as the ranges say.
    example = found.example
    such_as = (
        f", such as with numpy.asarray(entry, dtype=numpy.{example})" if example else ""
    )
    raise ValueError(
        f"{stated} Give every entry one integer dtype first{such_as}: "
        f"{_RANGES} {rounding}"
    )


class _Integers(NamedTuple):
    """What the checked entries of values hold that NumPy can round."""

    widest_int: int
    """The Python int of the greatest magnitude, or 0."""
    widest_numpy: int
    """The NumPy integer of the greatest magnitude, or 0."""
    low: int
    """The smallest integer, or 0 if none is negative."""
    high: int
    """The largest integer, or 0 if none is positive."""
    inexact: bool
    """Whether any entry is a floating-point or complex number, or an array of them."""

    @property
    def example(self) -> str | None:
        """The NumPy integer dtype that holds every integer, if one does."""
        if self.high < 2**63:
            return "int64"
        if self.low >= 0:
            return "uint64"
        return None


def _integers_among(entries: object) -> _Integers:
    """The integers, and any other numbers, among checked entries.

    The entries are those that _checked_form returned: lists, NumPy arrays,
    and plain numbers, text, or scalars of NumPy's own types. A
    numpy.timedelta64 is a subclass of numpy.integer, but a list that holds
    one never stacks as floating-point or complex numbers, and int() refuses
    some of them, so the walk skips it.
    """
    widest_int = 0
    widest_numpy = 0
    low = 0
    high = 0
    inexact = False
    pending: list[object] = [entries]
    while pending:
        entry = pending.pop()
        kind = type(entry)
        ends: tuple[int, ...] = ()
        if kind is list:
            pending.extend(cast("list[object]", entry))
        elif kind is int:
            value = cast(int, entry)
            ends = (value,)
            if abs(value) > abs(widest_int):
                widest_int = value
        elif kind is float or kind is complex:
            inexact = True
        elif issubclass(kind, np.timedelta64):
            continue
        elif issubclass(kind, np.integer):
            ends = (int(cast("np.integer[Any]", entry)),)
        elif issubclass(kind, np.inexact):
            inexact = True
        elif kind is np.ndarray:
            array = cast("NDArray[Any]", entry)
            if array.dtype.kind in "fc":
                inexact = True
            elif array.dtype.kind in "iu" and array.size:
                ends = (int(array.min()), int(array.max()))
        for end in ends:
            low = min(low, end)
            high = max(high, end)
            if kind is not int and abs(end) > abs(widest_numpy):
                widest_numpy = end
    return _Integers(widest_int, widest_numpy, low, high, inexact)


def _given_number(entry: object) -> int | float | None:
    """A checked entry of coordinates as the Python number it holds exactly.

    None for any entry that a Python int or float does not hold exactly, such
    as a long double, whose digits beyond float64 a grid rounds anyway.
    """
    kind = type(entry)
    if kind is np.ndarray:
        array = cast("NDArray[Any]", entry)
        entry = array[()] if array.ndim == 0 else None
        kind = type(entry)
    number: int | float | None = None
    if kind is int or kind is float:
        number = cast("int | float", entry)
    elif issubclass(kind, np.integer) and not issubclass(kind, np.timedelta64):
        number = int(cast("np.integer[Any]", entry))
    elif issubclass(kind, np.floating):
        scalar = cast("np.floating[Any]", entry)
        if scalar.itemsize <= 8:
            number = float(scalar)
    return number


def checked_coordinates(
    name: str, coordinates: object, axis: int, shape: tuple[int, ...]
) -> NDArray[np.float64]:
    """A read-only float64 copy of the coordinates along a dimension, once checked."""
    what = f"coords[{name!r}]"
    # A missing value can be NaN, but a coordinate says where a point is.
    known_position = (
        "Every point needs a known, finite coordinate: where one cannot be "
        f"recovered, remove that coordinate from {what}, and its slice from "
        f"values, such as with numpy.delete(values, index, axis={axis})."
    )
    data_advice = (
        f"{_DATA_KEEPS}remove each coordinate that it masks, with its slice of "
        f"values, such as with numpy.delete(values, index, axis={axis}), and "
        f"convert any units {_DATA_THEN}"
    )
    kind = type(coordinates)
    if issubclass(kind, np.ma.MaskedArray):
        # Narrowed to a masked array of unknown dtype, which strict pyright
        # reports.
        masked_kind = cast("type[object]", kind)
        if not _is_numpy_masked(masked_kind):
            raise TypeError(
                f"{what} is a masked array of type {_type_name(masked_kind)}, "
                f"{_MASKED_SUBCLASS} {known_position} Find every coordinate that "
                f"is masked or excluded, {_EACH_LIBRARY}, before removing any, "
                "since a step "
                f"such as {what}.compressed() need not move the other exclusions "
                "with the coordinates, so that removing them afterwards can "
                "remove the wrong ones. Then remove each one, with its slice of "
                "values, convert any units, and pass the result through "
                "numpy.asarray."
            )
        data = _masked_data(coordinates)
        _refuse_plain_masked_array(coordinates, what, data, data_advice)
        if data is None:
            way_round = (
                f"{what}.compressed() gives the coordinates that are not "
                "masked, as a plain array."
            )
        else:
            # compressed() moves only numpy.ma's mask with the coordinates,
            # so the data's own mask is to be read at full length first.
            way_round = (
                f"numpy.ma.getdata({what}) gives all of its coordinates, of the "
                f"type of its data, {data}, {_DATA_KEEPS}find each coordinate "
                f"that either mask masks, numpy.ma.getmaskarray({what}) or that "
                "class's own, before removing any, since a step such as "
                f"{what}.compressed() need not move that class's mask with the "
                "coordinates. Then remove each one, with its slice of values, "
                "and convert any units, with that class's own library, and pass "
                "the result through numpy.asarray, which gives the plain array "
                "of a subclass that carries neither, such as numpy.memmap."
            )
        raise TypeError(
            f"{what} is a masked array, and a grid would drop its mask. "
            f"{known_position} {way_round}"
        )
    # A masked array that the coordinates hold, in whatever form, can keep
    # exclusions that NumPy does not read, and none can be recovered.
    find_each = (
        f"Find every coordinate in {what} that a mask or an exclusion covers, "
        f"none of which can be recovered, before removing any, {_EACH_HELD}."
    )
    advice = _Advice(
        masked=(
            f"{known_position} A coordinate that a mask or an exclusion covers "
            "is one that cannot be recovered. Find whether each masked array "
            f"that {what} holds is masked or excluded before removing any, "
            f"{_EACH_HELD}. {_HELD_COORDINATE}"
        ),
        other=(
            f"{known_position} {find_each} Then convert the coordinates that "
            "are left to a NumPy array once each is a real number in the "
            f"intended units, such as with numpy.asarray({what}, dtype=float). "
            "numpy.asarray drops a mask without a warning."
        ),
        entry=(
            f"{known_position} {find_each} Then replace each other such entry "
            "with one of those, such as float(entry) for a number of another "
            "type, once any units are converted."
        ),
        subclass=(
            f"{known_position} A masked coordinate is one that cannot be "
            "recovered. numpy.asarray keeps neither a mask nor units, so remove "
            "each masked coordinate and convert any units with that array's own "
            "library first, then pass the result through numpy.asarray, which "
            "gives the plain array of a subclass that carries neither, such as "
            "numpy.memmap."
        ),
    )
    checked = _checked_form(coordinates, what, advice)
    if (kind is list or kind is tuple) and any(
        type(entry) is bool
        or type(entry) is np.bool_
        or (type(entry) is np.ndarray and cast("NDArray[Any]", entry).dtype.kind == "b")
        for entry in cast("list[object]", checked)
    ):
        raise TypeError(f"{what} must hold real numbers, but contains a Boolean.")
    raw = np.asarray(checked)
    if raw.dtype.kind == "O":
        raise TypeError(
            f"{what} must hold real numbers, but has dtype object. "
            f"{known_position} It can hold masked arrays, which numpy.asarray "
            f"can read without their masks or exclusions. {find_each} Then "
            "convert the coordinates that are left once each is a real number "
            f"in the intended units, such as with numpy.asarray({what}, dtype=float)."
        )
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

    # A long double beyond the range of float64 becomes infinite, and one
    # below it becomes 0 or a subnormal, whatever NumPy's error settings.
    with np.errstate(over="ignore", under="ignore"):
        converted = np.array(raw, dtype=np.float64)
    finite = np.isfinite(converted)
    if not finite.all():
        beyond = np.isfinite(raw) & ~finite
        if beyond.any():
            index = int(np.argmax(beyond))
            raise ValueError(
                # str, since format() reads a long double as a Python float.
                f"{what} holds a coordinate beyond the range of float64, "
                f"{raw[index]!s}, at index {index}, and a grid holds coordinates "
                "as float64. Convert the coordinates to units in which they fit "
                "first."
            )
        raise ValueError(
            f"{what} must be finite, but holds NaN or infinity. {known_position}"
        )

    # Comparing neighbours, rather than subtracting them, cannot overflow.
    ascending = converted[1:] > converted[:-1]
    descending = converted[1:] < converted[:-1]
    if not (ascending.all() or descending.all()):
        direction = ascending if ascending[0] else descending
        first = int(np.argmin(direction))
        pair = raw[first : first + 2]
        rounded = ""
        if converted[first] == converted[first + 1]:
            # Distinct as given, such as integers beyond 2**53 in magnitude or
            # long doubles, but rounded to one float64, by the grid or, for a
            # list or tuple, by NumPy as it stacked the entries.
            given: tuple[object, object] | None = None
            if pair[0] != pair[1]:
                given = (pair[0].item(), pair[1].item())
            elif kind is list or kind is tuple:
                entries = cast("list[object]", checked)[first : first + 2]
                numbers = [_given_number(entry) for entry in entries]
                if None not in numbers and numbers[0] != numbers[1]:
                    given = (numbers[0], numbers[1])
            if given is not None:
                rounded = (
                    f" As given, they are {given[0]!r} and {given[1]!r}, which "
                    "differ, but a grid holds coordinates as float64, which "
                    "rounds both to one value."
                )
        raise ValueError(
            f"{what} must be strictly ascending or strictly descending, but "
            f"coordinates {first} and {first + 1} are "
            f"{float(converted[first])!r} and {float(converted[first + 1])!r}."
            f"{rounded}"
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


def _is_numpy_masked(kind: type[object]) -> bool:
    """Whether a subclass of NumPy's masked array is one of NumPy's own.

    Those are the masked array itself and the class of ``numpy.ma.masked``.
    Any other can keep exclusions of its own, and its attributes run its own
    code, so a grid reads nothing of it.
    """
    # The class of numpy.ma.masked, compared by identity: isinstance would
    # also take a subclass of it.
    constant: type[object] = np.ma.masked.__class__

    return kind is np.ma.MaskedArray or kind is constant


def _masked_data(masked: object) -> str | None:
    """The quoted name of the subclass of ndarray a masked array's data is.

    For NumPy's own masked array only. None where the data is a plain
    ndarray. NumPy's masked array keeps the class of its data through
    ``numpy.ma.getdata``, ``filled``, and ``compressed``.
    """
    attributes: dict[str, object] = vars(masked)
    # Unbound, and tested by type, so that nothing set there runs code.
    held = dict[str, object].get(attributes, "_baseclass")
    if not issubclass(type(held), type) or held is np.ndarray:
        return None
    data = cast("type[object]", held)
    name = _type_name(data)

    return name if issubclass(data, np.ndarray) else None


def _refuse_plain_masked_array(
    masked: object, what: str, data: str | None, advice: str
) -> None:
    """Refuse a masked array that masks nothing, naming its plain array.

    Only for NumPy's own class: the mask of a subclass is read through
    attributes that the subclass can override. ``data`` is the quoted name of
    the subclass of ndarray that its data is, if any, which can keep a mask
    of its own; ``advice`` says what to do with such data.
    """
    # numpy.ma.is_masked raises on the mask of a structured array.
    mask = np.ma.getmask(cast("np.ma.MaskedArray[Any, Any]", masked))
    if np.ma.flatten_mask(mask).any():
        return
    if data is None:
        raise TypeError(
            f"{what} is a masked array with nothing masked, and a grid holds "
            f"no mask. Pass numpy.ma.getdata({what}), its plain array, instead."
        )
    raise TypeError(
        f"{what} is a masked array whose own mask masks nothing, and a grid "
        f"holds no mask. numpy.ma.getdata({what}) gives its data, of type "
        f"{data}, {advice}"
    )


def _checked_form(value: object, what: str, advice: _Advice) -> object:
    """``value`` for NumPy to convert, once its form and its entries are checked.

    NumPy drops the mask of a masked array that it stacks, without a warning,
    and it reads an object of any other form, such as one with
    ``__array__``, the buffer protocol, or ``__len__`` and ``__getitem__``,
    in ways that a grid cannot check for a mask. It drops whatever any other
    subclass of ndarray keeps beside the array too, such as a mask or units.
    So a grid takes only an ndarray of no subclass; a number, text, or a
    scalar of one of NumPy's own types; or a list or tuple, each of whose
    entries is checked here, at every depth. The caller refuses a masked
    array first. Each list and tuple is read once, into a new list of the
    entries checked, so that NumPy stacks exactly those, whatever happens to
    the caller's lists meanwhile. The checks test only types, and a number or
    text of a subclass is replaced by the plain number or text it holds, so
    nothing of the caller's is called.
    """
    kind = type(value)
    if kind is list or kind is tuple:
        return _checked_entries(
            cast("list[object] | tuple[object, ...]", value), what, advice, depth=1
        )
    if kind is np.ndarray:
        return value
    if issubclass(kind, np.ndarray):
        # Narrowed to an ndarray of unknown dtype, which strict pyright reports.
        name = _type_name(cast("type[object]", kind))
        raise TypeError(
            f"{what} is an array of type {name}, {_SUBCLASS} {advice.subclass}"
        )
    if _is_scalar(kind):
        reader = _held(kind)
        return value if reader is None else reader(value)

    raise TypeError(
        f"{what} is an object of type {_type_name(kind)}, and {_TAKES}. {advice.other}"
    )


def _checked_entries(
    entries: list[object] | tuple[object, ...], what: str, advice: _Advice, depth: int
) -> list[object]:
    """A new list of the entries of a list or tuple, once each is checked."""
    if depth > _MOST_DIMENSIONS:
        raise ValueError(
            f"{what} is a list or tuple nested more than {_MOST_DIMENSIONS} "
            "deep, which NumPy refuses, or one that holds itself."
        )

    # Read once, so that the entries returned are the entries checked, even
    # if a garbage-collector callback or another thread changes the list.
    read = list(entries)
    # Each type is checked once, which keeps a long list quick. Types are
    # told apart by id, since hashing a class runs its metaclass.
    kinds: list[type[object]] = list(map(type, read))
    readers = {
        identity: _reader(kind, what, advice, depth)
        for identity, kind in dict(zip(map(id, kinds), kinds)).items()
    }
    if all(reader is None for reader in readers.values()):
        return read

    return [
        entry if reader is None else reader(entry)
        for entry, reader in zip(read, map(readers.__getitem__, map(id, kinds)))
    ]


def _reader(
    kind: type[object], what: str, advice: _Advice, depth: int
) -> Callable[[Any], object] | None:
    """How NumPy is to be given an entry of a type, once the type is checked.

    None means as it is.
    """
    if kind is list or kind is tuple:

        def nested(entry: Any) -> object:
            return _checked_entries(entry, what, advice, depth + 1)

        return nested
    if issubclass(kind, np.ma.MaskedArray):
        # Narrowed to a masked array of unknown dtype, which strict pyright
        # reports.
        masked_kind = cast("type[object]", kind)
        if _is_numpy_masked(masked_kind):
            raise TypeError(
                f"{what} holds a masked array, or numpy.ma.masked, and a grid "
                f"would drop its mask. {advice.masked}"
            )
        raise TypeError(
            f"{what} holds a masked array of type {_type_name(masked_kind)}, "
            f"{_MASKED_SUBCLASS} {advice.masked}"
        )
    if kind is np.ndarray:
        return None
    if issubclass(kind, np.ndarray):
        # Narrowed to an ndarray of unknown dtype, which strict pyright reports.
        name = _type_name(cast("type[object]", kind))
        raise TypeError(
            f"{what} holds an array of type {name}, {_SUBCLASS} {advice.subclass}"
        )
    if not _is_scalar(kind):
        raise TypeError(
            f"{what} holds an object of type {_type_name(kind)}, and {_TAKES}. "
            f"{advice.entry}"
        )

    return _held(kind)


def _held(kind: type[object]) -> Callable[[Any], object] | None:
    """How to read the plain text or number that a scalar of a type holds.

    None means as it is: for str, bytes, bool, int, float, and complex
    themselves, and for NumPy's own scalars, even those that subclass one of
    them, such as numpy.float64. A subclass of str, int, float, or complex is
    read through the plain type's own method, unbound, which runs no code of
    the subclass's.
    """
    plain = kind is str or kind is int or kind is float or kind is complex
    if plain or kind is bool or kind is bytes or issubclass(kind, np.generic):
        return None
    if issubclass(kind, str):
        return str.__str__
    if issubclass(kind, int):
        return int.__int__
    if issubclass(kind, float):
        return float.__float__

    return complex.__complex__


def _type_name(kind: type[object]) -> str:
    """The name of a type, quoted, read without its metaclass.

    A metaclass can give its classes a ``__name__`` of its own, which runs
    its code.
    """
    name: str = type.__dict__["__name__"].__get__(kind)

    return str.__repr__(name)


def _is_scalar(kind: type) -> bool:
    """Whether a grid takes an object of this type as a single element.

    That is a number, text, or a scalar of one of NumPy's own types.
    """
    identity = id(kind)
    if issubclass(kind, np.generic):
        return identity in _numpy_scalar_types()

    return issubclass(kind, _SCALARS) or kind is bytes


@functools.cache
def _numpy_scalar_types() -> frozenset[int]:
    """The ids of NumPy's own scalar types.

    A type is looked up by id, since hashing it can run its metaclass's
    code. That is the type of each dtype code, and ``numpy.record``.
    """
    codes: str = np.typecodes["All"]
    types: set[type[object]] = {np.dtype(code).type for code in codes}

    return frozenset(map(id, types | {np.record}))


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


def _frozen(values: NDArray[Any], stacked: bool) -> NDArray[Any]:
    """A read-only view of values, which NumPy refuses to make writeable.

    Clearing the writeable flag of a plain view is not enough: NumPy lets
    any holder of the view set it again where the base is writeable.
    ``stacked`` says whether NumPy stacked the values from a list or tuple.
    """
    try:
        return np.lib.stride_tricks.as_strided(values.view(np.ndarray), writeable=False)
    except TypeError as error:
        # The view goes through the array interface, which NumPy's
        # variable-width StringDType, for one, does not support. Such an
        # array has no .tolist() where it is a list, and casting it to str
        # needs a width.
        if stacked:
            raise TypeError(
                f"values has dtype {values.dtype} once NumPy stacks it, and a "
                "grid cannot hold a view of that dtype that NumPy keeps "
                "read-only. Replace each NumPy array of that dtype in values "
                "first with the list its .tolist() gives, once no string in it "
                "is missing, such as [row.tolist() for row in values] for a "
                "list or tuple of such rows; the grid then stacks the text at a "
                "fixed width."
            ) from error
        raise TypeError(
            f"values has dtype {values.dtype}, and a grid cannot hold a view of "
            "it that NumPy keeps read-only. Convert it first, such as to "
            "strings of fixed width with numpy.array(values.tolist()) once no "
            "string is missing."
        ) from error
