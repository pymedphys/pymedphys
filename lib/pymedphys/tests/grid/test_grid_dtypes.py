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

"""Values of dtype object, and integers that float64 cannot hold exactly.

float64 holds every integer of at most 2**53 in magnitude exactly, but rounds
some larger ones to other integers, without a warning. So the conversions and
fills that a refusal shows keep such integers in an integer dtype, and a grid
refuses a list or tuple whose integers NumPy rounds as it stacks them. A grid
holds coordinates as float64, and refuses two that become one value.
"""

import collections
import decimal
import fractions
import re

from pymedphys._imports import numpy as np
from pymedphys._imports import pytest

from pymedphys import Grid

# Values of dtype object

_NUMBERS_AS_OBJECTS = [np.array([1.0, 2.0], dtype=object), [2**64, 1]]
# Integers that a conversion to float would merge, each with the integer
# dtype that holds them.
_INTEGERS_AS_OBJECTS = [
    (np.array([2**53, 2**53 + 1], dtype=object), np.int64),
    (np.array([-(2**53) - 1, -(2**53)], dtype=object), np.int64),
    (np.array([2**63 + 1, 2**63], dtype=object), np.uint64),
]
_TEXT_AS_OBJECTS = [np.array(["air", "bone"], dtype=object)]
_COMPLEX_AS_OBJECTS = [
    np.array([np.complex128(3 + 4j), np.complex128(3 - 4j)], dtype=object)
]
# What the advice says of integers that float64 can round.
_RANGES = (
    "numpy.int64 for integers from -2**63 to 2**63 - 1, or numpy.uint64 for "
    "integers from 0 to 2**64 - 1. No NumPy integer dtype holds an integer "
    "outside both ranges, nor a set of integers that spans them, such as -1 "
    "beside 2**63, so replace such integers with codes that one of them holds "
    "first."
)
_MISSING_CODE = (
    "a code that no other entry holds, of the one integer dtype that holds "
    "them all, such as numpy.uint64(code) among numpy.uint64 integers"
)
_MISSING_AMONG = (
    "numpy.nan among floating-point numbers or integers of at most 2**53 in "
    f"magnitude, which float64 holds exactly, or, among larger integers, {_MISSING_CODE}"
)
# The conversion to one integer dtype, as a refusal of other forms shows it.
_INTEGER_DTYPE = (
    "Where values holds only integers, convert integers beyond 2**53 in "
    "magnitude, some of which float64 rounds to other integers, with one "
    f"integer dtype for them all instead: {_RANGES} Where it holds other "
    "numbers too, which a conversion to an integer dtype truncates, keep such "
    "integers apart from numbers that are not integers, such as in a grid of "
    "their own."
)
# How NumPy stacks a list or tuple, as the advice for its entries says.
_STACKING = (
    "NumPy stacks the entries of a list or tuple into one dtype: integers "
    "beside floating-point or complex numbers as a floating-point or complex "
    "dtype, and numpy.uint64 beside a signed integer dtype as float64, reading "
    "a Python int from 2**63 to 2**64 - 1 as numpy.uint64 and one from -2**63 "
    "to 2**63 - 1 as numpy.int64. So where values holds an integer beyond "
    "2**53 in magnitude, keep such integers apart from numbers that are not "
    "integers, such as in a grid of their own, and give every entry of "
    f"integers the one integer dtype that holds them all first: {_RANGES} "
    "numpy.asarray(entry, dtype=...) wraps a NumPy integer that the dtype does "
    "not hold, without a warning."
)


@pytest.mark.parametrize(
    "values",
    [
        *_NUMBERS_AS_OBJECTS,
        *(values for values, _ in _INTEGERS_AS_OBJECTS),
        *_TEXT_AS_OBJECTS,
        *_COMPLEX_AS_OBJECTS,
        np.array([{"plan": "A"}], dtype=object),
    ],
)
def test_values_of_object_dtype_are_refused(values):
    # A deep copy would not keep an element's reference to the grid, and
    # NumPy's write flag does not stop an element from changing.
    with pytest.raises(TypeError) as raised:
        Grid(values, {"x": [0, 1][: len(values)]})

    message = str(raised.value)
    assert message.startswith(
        "values is, or NumPy converts it to, an array of dtype object, "
    )
    assert f"replace each missing number, such as None, with {_MISSING_AMONG}" in (
        message
    )
    assert "numpy.asarray(values, dtype=float) for real numbers" in message
    assert "numpy.asarray(values, dtype=complex) for complex numbers" in message
    assert _INTEGER_DTYPE in message
    assert message.endswith("then convert with numpy.asarray(values, dtype=str).")


@pytest.mark.parametrize(
    "values, dtype",
    [
        *((values, float) for values in _NUMBERS_AS_OBJECTS),
        *_INTEGERS_AS_OBJECTS,
        *((values, str) for values in _TEXT_AS_OBJECTS),
        *((values, complex) for values in _COMPLEX_AS_OBJECTS),
    ],
)
def test_the_conversions_that_the_object_dtype_message_shows_work(values, dtype):
    grid = Grid(np.asarray(values, dtype=dtype), {"x": [0, 1]})

    assert grid.values.dtype.kind == np.dtype(dtype).kind
    # Each value as it was given, compared exactly.
    assert grid.values.tolist() == list(values)


@pytest.mark.parametrize(
    "sample, missing",
    [
        (np.datetime64("2026-12-03T12:00:00", "s"), np.datetime64("NaT", "ps")),
        (np.timedelta64(86_400_000, "s"), np.timedelta64("NaT", "ps")),
    ],
)
@pytest.mark.parametrize("as_arrays", [False, True])
def test_temporal_samples_require_one_representable_unit(sample, missing, as_arrays):
    if as_arrays:
        mixed = ([np.array([sample])], [np.array([missing])])
        coords = {"z": [0, 1], "y": [0], "x": [0]}
    else:
        mixed = [sample, missing]
        coords = {"x": [0, 1]}

    with pytest.raises(ValueError, match="Choose a common unit"):
        Grid(mixed, coords)

    uniform = np.array([sample, missing], dtype=sample.dtype)
    uniform = uniform.reshape(tuple(map(len, coords.values())))
    grid = Grid(uniform, coords)
    assert grid.values.flat[0] == sample
    assert np.isnat(grid.values.flat[1])
    assert grid.values.dtype == sample.dtype


@pytest.mark.parametrize("values, dtype", _INTEGERS_AS_OBJECTS)
def test_the_float_conversion_would_merge_large_integers(values, dtype):
    assert len(set(np.asarray(values, dtype=float).tolist())) == 1
    assert len(set(np.asarray(values, dtype=dtype).tolist())) == 2


@pytest.mark.parametrize(
    "values",
    [[2**64 + 1, 2**64], [-1, 2**63 + 1, 2**63]],
    ids=["beyond", "spanning"],
)
def test_integers_that_no_integer_dtype_holds_are_to_be_given_codes(values):
    with pytest.raises(TypeError) as raised:
        Grid(np.array(values, dtype=object), {"x": list(range(len(values)))})
    assert _RANGES in str(raised.value)

    for dtype in (np.int64, np.uint64):
        with pytest.raises(OverflowError):
            np.asarray(values, dtype=dtype)
    # As codes that numpy.int64 holds, here their ranks, each stays apart.
    codes = [sorted(values).index(value) for value in values]
    grid = Grid(np.asarray(codes, dtype=np.int64), {"x": list(range(len(values)))})
    assert grid.values.tolist() == codes


# Integers beyond 2**53 in magnitude

# float64 rounds 2**53 + 1 to 2**53, so a cast to float would merge the first
# two.
_PAST_FLOAT64 = [2**53, 2**53 + 1, 7]
_ROUNDED_BY_NUMPY = "values holds an integer beyond 2**53 in magnitude"
_ROUNDED_BY_NUMPY_PATTERN = re.escape(_ROUNDED_BY_NUMPY)


def _rounding(dtype):
    """The end of a refusal of integers that NumPy rounds as it stacks them."""
    return (
        "Where rounding them is acceptable, convert values first instead, such "
        f"as with numpy.asarray(values, dtype=numpy.{dtype})."
    )


def _masked_past_float64(dtype):
    """Two integers that float64 cannot tell apart, and a masked third."""
    return np.ma.masked_array(
        np.array(_PAST_FLOAT64, dtype=dtype), mask=[False, False, True]
    )


@pytest.mark.parametrize("dtype", [np.int64, np.uint64])
def test_the_masked_values_message_keeps_large_integers_exact(dtype):
    values = _masked_past_float64(dtype)
    with pytest.raises(TypeError) as raised:
        Grid(values, {"x": [0, 1, 2]})

    message = str(raised.value)
    assert (
        "For bools and integers, where every integer that it holds is of at "
        "most 2**53 in magnitude, which float64 holds exactly, use "
        "values.astype(float).filled(numpy.nan)."
    ) in message
    assert (
        "fill with a code that no unmasked point of values holds, such as "
        "values.filled(code)"
    ) in message
    assert "numpy.ma.getmaskarray(values)" in message
    rounded = values.astype(float).filled(np.nan)
    assert rounded[0] == rounded[1]

    code = np.iinfo(dtype).max
    grid = Grid(values.filled(code), {"x": [0, 1, 2]})
    assert grid.values.dtype == dtype
    assert grid.values.tolist() == [2**53, 2**53 + 1, code]
    assert (grid.values == code).tolist() == np.ma.getmaskarray(values).tolist()


@pytest.mark.parametrize("dtype", [np.int64, np.uint64])
def test_the_message_for_a_held_masked_array_keeps_large_integers_exact(dtype):
    rows = [_masked_past_float64(dtype), np.zeros(3, dtype=dtype)]
    with pytest.raises(TypeError) as raised:
        Grid(rows, {"y": [0, 1], "x": [0, 1, 2]})

    message = str(raised.value)
    assert (
        "For bools and integers, where every integer that values holds is of at "
        "most 2**53 in magnitude, which float64 holds exactly, use "
        "a.astype(float).filled(numpy.nan)."
    ) in message
    # The code must differ from every other entry of values too.
    assert (
        "fill with a code that no unmasked point of values holds, such as "
        "a.filled(code)"
    ) in message
    assert "numpy.ma.getmaskarray(a)" in message
    rounded = rows[0].astype(float).filled(np.nan)
    assert rounded[0] == rounded[1]

    code = np.iinfo(dtype).max
    filled = [row.filled(code) if np.ma.isMaskedArray(row) else row for row in rows]
    grid = Grid(filled, {"y": [0, 1], "x": [0, 1, 2]})
    assert grid.values.dtype == dtype
    assert grid.values[0].tolist() == [2**53, 2**53 + 1, code]
    assert (grid.values == code).sum() == 1


def test_a_small_masked_row_filled_with_nan_beside_large_integers_is_refused():
    # The NaN fill suits the small row alone, but values as a whole holds
    # integers that float64 rounds, as the message says.
    small = np.ma.masked_array([1, 2, 3], mask=[False, False, True])
    large = np.array(_PAST_FLOAT64)
    with pytest.raises(TypeError, match="every integer that values holds is"):
        Grid([small, large], {"y": [0, 1], "x": [0, 1, 2]})

    with pytest.raises(ValueError, match=_ROUNDED_BY_NUMPY_PATTERN):
        Grid([small.astype(float).filled(np.nan), large], {"y": [0, 1], "x": [0, 1, 2]})
    grid = Grid([small.filled(-1), large], {"y": [0, 1], "x": [0, 1, 2]})
    assert grid.values.tolist() == [[1, 2, -1], _PAST_FLOAT64]


def test_the_conversion_for_large_integers_in_another_form_keeps_them_exact():
    values = collections.deque(_PAST_FLOAT64)
    with pytest.raises(TypeError) as raised:
        Grid(values, {"x": [0, 1, 2]})
    assert _INTEGER_DTYPE in str(raised.value)

    assert len(set(np.asarray(values, dtype=float).tolist())) == 2
    grid = Grid(np.asarray(values, dtype=np.int64), {"x": [0, 1, 2]})
    assert grid.values.tolist() == _PAST_FLOAT64


@pytest.mark.parametrize(
    "entry", [decimal.Decimal(2**53 + 1), fractions.Fraction(2**53 + 1)], ids=type
)
def test_the_way_round_for_a_large_integer_of_another_type_keeps_it_exact(entry):
    with pytest.raises(TypeError) as raised:
        Grid([entry, 2**53], {"x": [0, 1]})
    message = str(raised.value)
    assert "int(entry) for an entry that is an integer beyond 2**53 in magnitude" in (
        message
    )
    # The entries of the list must then stack into one integer dtype.
    assert message.endswith(_STACKING)

    assert float(entry) == 2**53
    assert Grid([int(entry), 2**53], {"x": [0, 1]}).values.tolist() == [
        2**53 + 1,
        2**53,
    ]


@pytest.mark.parametrize("missing", [None, np.ma.masked], ids=["None", "masked"])
@pytest.mark.parametrize(
    "large, dtype",
    [(2**53, np.int64), (2**63, np.uint64), (np.uint64(2**63), np.uint64)],
    ids=["int64", "uint64", "numpy uint64"],
)
def test_the_way_round_for_a_missing_large_integer_keeps_the_rest_exact(
    missing, large, dtype
):
    given = [large, large + 1, missing]
    with pytest.raises(TypeError) as raised:
        Grid(given, {"x": [0, 1, 2]})
    assert _MISSING_AMONG in str(raised.value)

    # numpy.nan, or a fill of numpy.ma.masked, which is float64, would round
    # the two integers, so the grid refuses it.
    assert np.ma.masked.filled(0).dtype == np.float64
    with pytest.raises(ValueError, match=_ROUNDED_BY_NUMPY_PATTERN) as nan_refused:
        Grid([large, large + 1, np.nan], {"x": [0, 1, 2]})
    assert (
        "Where numpy.nan marks a missing number among such integers, replace "
        f"it with {_MISSING_CODE}."
    ) in str(nan_refused.value)
    # A code of another integer dtype makes NumPy stack them as float64 too.
    if dtype is np.uint64:
        for other in (np.int64(0), -1):
            with pytest.raises(ValueError, match=_ROUNDED_BY_NUMPY_PATTERN):
                Grid([large, large + 1, other], {"x": [0, 1, 2]})
    # As advised: a code that no other entry holds, of the integers' dtype.
    code = dtype(0) if dtype is np.uint64 else dtype(-1)
    grid = Grid([large, large + 1, code], {"x": [0, 1, 2]})
    assert grid.values.dtype == dtype
    assert grid.values.tolist() == [large, large + 1, int(code)]


@pytest.mark.parametrize(
    "entries, example, coords",
    [
        ([2**63 + 1, 2**63, 0], "uint64", {"x": [0, 1, 2]}),
        (
            [
                np.array([2**53 + 1, 0], dtype=np.uint64),
                np.array([0, 1], dtype=np.int64),
            ],
            "int64",
            {"y": [0, 1], "x": [0, 1]},
        ),
        ([np.int64(-(2**53) - 1), np.uint64(1)], "int64", {"x": [0, 1]}),
    ],
    ids=["python ints", "two dtypes", "negative"],
)
def test_integers_that_numpy_rounds_as_it_stacks_a_list_are_refused(
    entries, example, coords
):
    with pytest.raises(ValueError) as raised:
        Grid(entries, coords)

    message = str(raised.value)
    assert message.startswith(_ROUNDED_BY_NUMPY)
    assert (
        "and NumPy stacks the entries of values as float64, which rounds some "
        "such integers to other integers, without a warning. Give every entry "
        "one integer dtype first, such as with numpy.asarray(entry, "
        f"dtype=numpy.{example}): {_RANGES} {_rounding('float64')}"
    ) in message
    assert message.endswith(_rounding("float64"))

    # Each way round that the message shows: one integer dtype keeps every
    # integer as given,
    exact = [np.asarray(entry).tolist() for entry in entries]
    one_dtype = [np.asarray(entry, dtype=getattr(np, example)) for entry in entries]
    grid = Grid(one_dtype, coords)
    assert grid.values.dtype == getattr(np, example)
    assert grid.values.tolist() == exact
    # and a conversion to float64 rounds them, as asked.
    rounded = Grid(np.asarray(entries, dtype=np.float64), coords)
    assert rounded.values.dtype == np.float64


@pytest.mark.parametrize(
    "entries",
    [[-1, 2**63], [np.int64(-5), np.uint64(2**63)], [np.int64(-(2**63)), 2**63]],
    ids=["python ints", "numpy integers", "both"],
)
def test_integers_that_span_both_integer_dtypes_are_to_be_given_codes(entries):
    with pytest.raises(ValueError) as raised:
        Grid(entries, {"x": [0, 1]})

    # No example dtype, since a cast of a NumPy integer to either would wrap
    # one of them without a warning.
    assert int(np.asarray(np.int64(-5), dtype=np.uint64)) == 2**64 - 5
    assert int(np.asarray(np.uint64(2**63), dtype=np.int64)) == -(2**63)
    message = str(raised.value)
    assert f"Give every entry one integer dtype first: {_RANGES}" in message
    # As codes that numpy.int64 holds, here their ranks, each stays apart.
    codes = [sorted(entries).index(entry) for entry in entries]
    assert Grid(codes, {"x": [0, 1]}).values.tolist() == [0, 1]


@pytest.mark.parametrize(
    "entries, dtype",
    [
        ([np.int64(2**53 + 1), 0.5], "float64"),
        ([2**60 + 1, np.float32(0.5)], "float64"),
        ((2**53 + 1, 1j), "complex128"),
    ],
    ids=["with a float", "with a float32", "complex"],
)
def test_integers_that_numpy_rounds_beside_other_numbers_are_refused(entries, dtype):
    with pytest.raises(ValueError) as raised:
        Grid(entries, {"x": [0, 1]})

    message = str(raised.value)
    assert message.startswith(_ROUNDED_BY_NUMPY)
    assert (
        f"and NumPy stacks the entries of values as {dtype}, which rounds some "
        "such integers to other integers, without a warning. values also holds "
        "floating-point or complex numbers. "
        "Keep such integers apart from numbers that are not integers, such as "
        f"in a grid of their own, with one integer dtype: {_RANGES} Where "
        "numpy.nan marks a missing number among such integers, replace it with "
        f"{_MISSING_CODE}. {_rounding(dtype)}"
    ) in message
    assert message.endswith(_rounding(dtype))
    # One integer dtype for every entry would truncate or refuse the others.
    assert "Give every entry one integer dtype" not in message

    # Each way round that the message shows: kept apart, each stays exact,
    integer, other = entries
    assert Grid(np.asarray([integer], dtype=np.int64), {"x": [0]}).values.tolist() == [
        int(integer)
    ]
    assert Grid(np.asarray([other]), {"x": [0]}).values.tolist() == [other]
    # and a conversion to the dtype that NumPy stacks them as rounds them, as
    # asked, but keeps the other numbers, imaginary parts included.
    rounded = Grid(np.asarray(entries, dtype=getattr(np, dtype)), {"x": [0, 1]})
    assert rounded.values.dtype == dtype
    assert rounded.values[1] == other


# Whether long double is float64, as on some platforms, such as Windows.
# pylint cannot see the attributes of numpy.finfo.
_LONG_DOUBLE_EPS = np.finfo(np.longdouble).eps  # pylint: disable=no-member
_FLOAT64_EPS = np.finfo(np.float64).eps  # pylint: disable=no-member
_LONG_DOUBLE_IS_FLOAT64 = bool(_LONG_DOUBLE_EPS >= _FLOAT64_EPS)


@pytest.mark.skipif(_LONG_DOUBLE_IS_FLOAT64, reason="long double is float64 here")
def test_python_ints_that_numpy_rounds_beside_a_complex_long_double_are_refused():
    # NumPy converts a Python int into a complex dtype through float64, even
    # one that holds the int exactly.
    entries = [2**53 + 1, np.clongdouble(0.5)]
    assert int(np.asarray(entries)[0].real) == 2**53
    with pytest.raises(ValueError) as raised:
        Grid(entries, {"x": [0, 1]})

    message = str(raised.value)
    stacked = np.dtype(np.clongdouble)
    assert message.startswith(
        f"{_ROUNDED_BY_NUMPY}, 9007199254740993, and NumPy stacks the entries "
        f"of values as {stacked}, converting each Python int through float64, "
        "which rounds some such integers to other integers, without a warning."
    )
    assert (
        "and NumPy converts a NumPy integer into it exactly, so give each such "
        "Python int the NumPy integer dtype that holds it first: "
        "numpy.int64(entry) for integers from -2**63 to 2**63 - 1, or "
        "numpy.uint64(entry) for those from 2**63 to 2**64 - 1. "
        f"{_rounding(stacked.name)}"
    ) in message

    # As the message says, a NumPy integer keeps its value.
    grid = Grid([np.int64(2**53 + 1), np.clongdouble(0.5)], {"x": [0, 1]})
    assert int(grid.values[0].real) == 2**53 + 1


@pytest.mark.skipif(_LONG_DOUBLE_IS_FLOAT64, reason="long double is float64 here")
@pytest.mark.parametrize(
    "entries",
    [
        [2**60 + 1, np.longdouble(0.5)],
        [np.uint64(2**64 - 1), np.clongdouble(0.5)],
        [np.int64(-(2**63)), np.clongdouble(0.5)],
    ],
    ids=["python int, long double", "uint64, complex", "int64, complex"],
)
def test_integers_that_a_long_double_holds_exactly_are_accepted(entries):
    grid = Grid(entries, {"x": [0, 1]})

    assert int(grid.values[0].real) == int(entries[0])


def test_one_integer_dtype_keeps_integers_that_numpy_would_round():
    given = [2**63 + 1, 2**63, 0]

    grid = Grid(np.asarray(given, dtype=np.uint64), {"x": [0, 1, 2]})

    assert grid.values.tolist() == given


@pytest.mark.parametrize(
    "entries",
    [[2**53, 2**53 + 1, 7], [2**53, 0.5], [1.5, 2.0], [2**53, 1j]],
    ids=["int64", "exact as float", "floats", "exact as complex"],
)
def test_lists_that_numpy_stacks_exactly_are_accepted(entries):
    grid = Grid(entries, {"x": list(range(len(entries)))})

    assert grid.values.tolist() == entries


def test_held_integers_of_two_types_are_to_be_given_one_dtype():
    rows = [_masked_past_float64(np.uint64), [0, 0, 0]]
    with pytest.raises(TypeError) as raised:
        Grid(rows, {"y": [0, 1], "x": [0, 1, 2]})
    assert _STACKING in str(raised.value)

    code = np.iinfo(np.uint64).max
    filled = [rows[0].filled(code), rows[1]]
    with pytest.raises(ValueError, match=_ROUNDED_BY_NUMPY_PATTERN):
        Grid(filled, {"y": [0, 1], "x": [0, 1, 2]})
    one_dtype = [np.asarray(row, dtype=np.uint64) for row in filled]
    grid = Grid(one_dtype, {"y": [0, 1], "x": [0, 1, 2]})
    assert grid.values.dtype == np.uint64
    assert grid.values[0].tolist() == [2**53, 2**53 + 1, code]


def test_a_held_masked_array_of_large_integers_beside_floats_is_kept_apart():
    labels = _masked_past_float64(np.int64)
    doses = np.array([0.5, 1.5, 2.5])
    with pytest.raises(TypeError) as raised:
        Grid([labels, doses], {"y": [0, 1], "x": [0, 1, 2]})
    assert _STACKING in str(raised.value)

    # One integer dtype for both rows would truncate the doses,
    code = np.iinfo(np.int64).max
    filled = labels.filled(code)
    assert np.asarray(doses, dtype=np.int64).tolist() == [0, 1, 2]
    # and NumPy would stack them as float64, so a grid refuses the list.
    with pytest.raises(ValueError, match="values also holds floating-point"):
        Grid([filled, doses], {"y": [0, 1], "x": [0, 1, 2]})
    # Kept apart, as the message says, each stays exact.
    assert Grid(filled, {"x": [0, 1, 2]}).values.tolist() == [2**53, 2**53 + 1, code]
    assert Grid(doses, {"x": [0, 1, 2]}).values.tolist() == [0.5, 1.5, 2.5]


@pytest.mark.parametrize("form", [np.array, collections.deque], ids=["object", "deque"])
def test_large_integers_beside_other_numbers_in_another_form_are_kept_apart(form):
    values = (
        form([2**63 + 1, 0.5])
        if form is collections.deque
        else form([2**63 + 1, 0.5], dtype=object)
    )
    with pytest.raises(TypeError) as raised:
        Grid(values, {"x": [0, 1]})
    assert _INTEGER_DTYPE in str(raised.value)

    # A conversion to an integer dtype would truncate 0.5,
    assert np.asarray(values, dtype=np.uint64).tolist() == [2**63 + 1, 0]
    # so, as the message says, keep them apart.
    integers, others = [2**63 + 1], [0.5]
    assert Grid(np.asarray(integers, dtype=np.uint64), {"x": [0]}).values.tolist() == (
        integers
    )
    assert Grid(np.asarray(others, dtype=float), {"x": [0]}).values.tolist() == others


@pytest.mark.parametrize("held", ["masked", "None"])
def test_the_advice_for_held_integers_that_span_both_dtypes_names_the_ranges(held):
    # No integer dtype holds -5 and 2**63 + 1, and a cast of a NumPy integer
    # to either wraps one of them without a warning, so the advice must say
    # to use codes.
    small = np.array([-5, 2**53 + 1, 0], dtype=np.int64)
    large = np.array([2**63 + 1, 1, 2], dtype=np.uint64)
    if held == "masked":
        rows = [np.ma.masked_array(small, mask=[False, False, True]), large]
        coords = {"y": [0, 1], "x": [0, 1, 2]}
    else:
        rows = [small[0], large[0], None]
        coords = {"x": [0, 1, 2]}
    with pytest.raises(TypeError) as raised:
        Grid(rows, coords)

    message = str(raised.value)
    assert message.endswith(_STACKING)
    assert int(np.asarray(small, dtype=np.uint64)[0]) == 2**64 - 5
    assert int(np.asarray(large, dtype=np.int64)[0]) == -(2**63) + 1


def test_the_advice_for_another_form_replaces_a_missing_large_integer_with_a_code():
    values = collections.deque([2**53, 2**53 + 1, None])
    with pytest.raises(TypeError) as raised:
        Grid(values, {"x": [0, 1, 2]})
    assert (
        f"Replace each missing number, such as None, with {_MISSING_AMONG}. Then "
        "convert values to a NumPy array"
    ) in str(raised.value)

    # numpy.nan would merge the two integers,
    with_nan = np.asarray([2**53, 2**53 + 1, np.nan], dtype=float)
    assert with_nan[0] == with_nan[1]
    # but a code of their dtype keeps them apart.
    coded = collections.deque([2**53, 2**53 + 1, -1])
    grid = Grid(np.asarray(coded, dtype=np.int64), {"x": [0, 1, 2]})
    assert grid.values.tolist() == [2**53, 2**53 + 1, -1]


def test_a_held_masked_array_of_bools_beside_large_integers_keeps_its_mask():
    flags = np.ma.masked_array([True, False, True], mask=[False, False, True])
    large = np.array([2**53, 2**53 + 1, 2**60])
    with pytest.raises(TypeError) as raised:
        Grid([flags, large], {"y": [0, 1], "x": [0, 1, 2]})
    assert (
        "A bool array holds no code beside True and False, so where values "
        "holds such integers, keep numpy.ma.getmaskarray(a) for a of bools, or "
        "convert it to the integers' dtype first."
    ) in str(raised.value)

    # Any code becomes True in a bool array, like an unmasked point,
    assert flags.filled(2).tolist() == [True, False, True]
    # so convert first, then fill with a code that no unmasked point holds.
    filled = flags.astype(np.int64).filled(-1)
    grid = Grid([filled, large], {"y": [0, 1], "x": [0, 1, 2]})
    assert grid.values.tolist() == [[1, 0, -1], [2**53, 2**53 + 1, 2**60]]


def test_a_refusal_names_the_integer_with_its_sign():
    with pytest.raises(ValueError) as raised:
        Grid([np.int64(-(2**53) - 1), np.uint64(1)], {"x": [0, 1]})

    assert str(raised.value).startswith(
        f"{_ROUNDED_BY_NUMPY}, -9007199254740993, and NumPy stacks"
    )


# Coordinates, which a grid holds as float64


def test_coordinates_equal_once_converted_to_float64_are_refused():
    # 2**53 and 2**53 + 1 are distinct integers but the same float64.
    coordinates = np.array([2**53, 2**53 + 1], dtype=np.int64)

    with pytest.raises(ValueError, match="strictly ascending") as raised:
        Grid(np.zeros(2), {"x": coordinates})
    assert str(raised.value).endswith(
        "As given, they are 9007199254740992 and 9007199254740993, which "
        "differ, but a grid holds coordinates as float64, which rounds both to "
        "one value."
    )


@pytest.mark.parametrize(
    "coordinates, shown",
    [
        (np.array([0, 1, 1], dtype=np.int64), "1.0 and 1.0"),
        (np.array([0, 2, 1], dtype=np.int64), "2.0 and 1.0"),
        ([0, 2, 1], "2.0 and 1.0"),
        ([2.0**60, 2.0**60, 1.0], "1.152921504606847e+18 and 1.152921504606847e+18"),
        # Lists that NumPy stacks as int64, so that the repeats are as given.
        ([5, 5, 2**60], "5.0 and 5.0"),
        ([2**53 + 1, 2**53 + 1, 1], "9007199254740992.0 and 9007199254740992.0"),
        # Lists that NumPy stacks as float64 or long double, whose repeated
        # coordinates are equal as given too.
        ([2**60, float(2**60), 1.0], "1.152921504606847e+18 and 1.152921504606847e+18"),
        ([2**60 + 1, 1e19, 1e19], "1e+19 and 1e+19"),
        (
            [np.longdouble(0), 2**60, 2**60],
            "1.152921504606847e+18 and 1.152921504606847e+18",
        ),
    ],
    ids=[
        "repeated",
        "reversed",
        "reversed list",
        "repeated floats",
        "repeated in a list",
        "repeated large integers in a list",
        "integer and equal float",
        "repeated floats beside a large integer",
        "repeated beside a long double",
    ],
)
def test_coordinates_out_of_order_as_given_are_refused_without_rounding_named(
    coordinates, shown
):
    with pytest.raises(ValueError) as raised:
        Grid(np.zeros(3), {"x": coordinates})

    assert str(raised.value).endswith(f"are {shown}.")


@pytest.mark.parametrize(
    "coordinates",
    [
        np.array([2**53 + 1, 2**53], dtype=np.uint64),
        np.array([-(2**53), -(2**53) - 1], dtype=np.int64),
    ],
    ids=["uint64 descending", "int64 negative"],
)
def test_coordinates_rounded_to_one_float64_are_shown_as_given(coordinates):
    with pytest.raises(ValueError) as raised:
        Grid(np.zeros(2), {"x": coordinates})

    first, second = (int(coordinate) for coordinate in coordinates)
    assert str(raised.value).endswith(
        f"As given, they are {first} and {second}, which differ, but a grid "
        "holds coordinates as float64, which rounds both to one value."
    )


@pytest.mark.skipif(_LONG_DOUBLE_IS_FLOAT64, reason="long double is float64 here")
def test_long_double_coordinates_rounded_to_one_float64_are_shown_as_given():
    coordinates = np.array([1, np.nextafter(np.longdouble(1), 2)])

    with pytest.raises(ValueError) as raised:
        Grid(np.zeros(2), {"x": coordinates})

    assert "which differ, but a grid holds coordinates as float64" in str(raised.value)


@pytest.mark.parametrize(
    "coordinates, shown",
    [
        ([-1, 2**63, 2**63 + 1], "9223372036854775808 and 9223372036854775809"),
        ([1, 2**63 + 1, float(2**63)], "9223372036854775809 and 9.223372036854776e+18"),
        ((-1, 2**63, 2**63 + 1), "9223372036854775808 and 9223372036854775809"),
    ],
    ids=["integers", "integer and float", "tuple"],
)
def test_coordinates_that_numpy_rounds_as_it_stacks_a_list_are_shown_as_given(
    coordinates, shown
):
    # NumPy stacks these as float64, which rounds the two to one value before
    # the grid converts them.
    assert np.asarray(coordinates).dtype == np.float64
    with pytest.raises(ValueError) as raised:
        Grid(np.zeros(3), {"x": coordinates})

    assert str(raised.value).endswith(
        f"As given, they are {shown}, which differ, but a grid holds "
        "coordinates as float64, which rounds both to one value."
    )


@pytest.mark.skipif(_LONG_DOUBLE_IS_FLOAT64, reason="long double is float64 here")
@pytest.mark.parametrize("form", [np.array, list], ids=["array", "list"])
def test_long_double_coordinates_beyond_float64_are_refused_by_name(form):
    beyond = np.longdouble("1e400")
    coordinates = form([np.longdouble(1), beyond])

    with pytest.raises(ValueError) as raised:
        Grid(np.zeros(2), {"x": coordinates})

    assert str(raised.value) == (
        "coords['x'] holds a coordinate beyond the range of float64, 1e+400, "
        "at index 1, and a grid holds coordinates as float64. Convert the "
        "coordinates to units in which they fit first."
    )


def test_integer_coordinates_are_held_as_the_nearest_float64():
    # As documented: 2**53 + 1 and 2**53 + 3 lie halfway between float64s,
    # and round to the even neighbours, 2**53 and 2**53 + 4.
    coordinates = np.array([2**53 + 1, 2**53 + 3], dtype=np.int64)

    held = Grid(np.zeros(2), {"x": coordinates}).coords["x"]

    assert held.dtype == np.float64
    assert [int(coordinate) for coordinate in held] == [2**53, 2**53 + 4]
