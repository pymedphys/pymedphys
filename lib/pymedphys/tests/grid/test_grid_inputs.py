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

"""What `pymedphys.Grid` accepts as values and coordinates, and what it refuses.

NumPy drops the mask of a masked array that it converts or stacks, so a grid
takes values and coordinates only as NumPy arrays, or as lists and tuples of
numbers, text, and NumPy arrays, whose every entry it checks for a mask.
"""

import array
import collections
import collections.abc
import decimal
import enum
import fractions
import gc

from pymedphys._imports import numpy as np
from pymedphys._imports import pytest

from pymedphys import Grid

from ._grid_fixtures import make_grid

# Masked arrays


def test_masked_values_are_refused():
    values = np.ma.masked_array([1.0, 2.0], mask=[False, True])

    with pytest.raises(TypeError, match="^values is a masked array") as raised:
        Grid(values, {"x": [0, 1]})
    # Its data is a plain array, so nothing more is needed.
    assert str(raised.value).endswith("for integers or bools.")


@pytest.mark.parametrize("record", [False, True], ids=["structured", "record"])
@pytest.mark.parametrize("mask", [False, True], ids=["none", "one"])
def test_a_masked_structured_array_is_refused_as_a_masked_array(record, mask):
    # NumPy's is_masked raises on a structured mask, which is checked another way.
    table = np.array([(1.0, 0.1), (2.0, 0.2)], dtype=[("dose", "f8"), ("sd", "f8")])
    if record:
        table = table.view(np.recarray)
    masked = np.ma.masked_array(table, mask=[(False, mask), (False, False)])

    with pytest.raises(TypeError) as raised:
        Grid(masked, {"x": [0, 1]})
    message = str(raised.value)
    assert message.startswith("values is a masked array")
    if mask:
        assert "values.filled(numpy.nan)" in message
    elif record:
        # Only the masked array's own mask is known to mask nothing.
        assert "whose own mask masks nothing" in message
    else:
        assert "with nothing masked" in message
    assert ("'recarray', a subclass of numpy.ndarray" in message) is record


class _MaskedUnread(np.ma.MaskedArray):  # pylint: disable=abstract-method
    """A masked array that fails a test if anything reads its attributes, once armed.

    MaskedArray.tofile raises NotImplementedError, which Pylint takes for an
    abstract method.
    """

    armed = False

    def __getattribute__(self, name):
        if _MaskedUnread.armed:
            raise AssertionError(f"A grid read {name!r} of the caller's masked array.")
        return super().__getattribute__(name)


@pytest.mark.parametrize("masked", ["values", "coordinates"])
@pytest.mark.parametrize("mask", [[False, True], [False, False]], ids=["some", "none"])
def test_a_masked_array_of_a_class_of_its_own_is_refused_unread(masked, mask):
    given = np.ma.masked_array([1.0, 2.0], mask=mask).view(_MaskedUnread)
    values, coordinates = (
        (given, [0, 1]) if masked == "values" else (np.zeros(2), given)
    )

    _MaskedUnread.armed = True
    try:
        with pytest.raises(TypeError) as raised:
            Grid(values, {"x": coordinates})
    finally:
        _MaskedUnread.armed = False

    what = "values" if masked == "values" else "coords['x']"
    assert str(raised.value).startswith(
        f"{what} is a masked array of type '_MaskedUnread', a subclass of "
        "numpy.ma.MaskedArray, which can keep exclusions or units of its own"
    )


@pytest.mark.parametrize("dtype", [np.int16, np.bool_, np.float32])
def test_the_masked_values_message_shows_a_fill_for_every_dtype(dtype):
    values = np.ma.masked_array(np.ones(2, dtype=dtype), mask=[False, True])
    with pytest.raises(TypeError) as raised:
        Grid(values, {"x": [0, 1]})

    assert "values.astype(float).filled(numpy.nan)" in str(raised.value)
    filled = values.astype(float).filled(np.nan)
    assert np.isnan(filled[1])
    assert Grid(filled, {"x": [0, 1]}).values[0] == 1.0


@pytest.mark.parametrize("dtype", [np.int16, np.bool_, np.float32])
def test_the_message_for_a_held_masked_array_shows_a_fill_for_every_dtype(dtype):
    rows = [
        np.ma.masked_array(np.ones(2, dtype=dtype), mask=[False, True]),
        np.zeros(2, dtype=dtype),
    ]
    with pytest.raises(TypeError) as raised:
        Grid(rows, {"y": [0, 1], "x": [0, 1]})

    assert ".astype(float).filled(numpy.nan)" in str(raised.value)
    filled = [
        row.astype(float).filled(np.nan) if np.ma.isMaskedArray(row) else row
        for row in rows
    ]
    grid = Grid(filled, {"y": [0, 1], "x": [0, 1]})
    assert grid.values[0, 0] == 1.0
    assert np.isnan(grid.values[0, 1])


@pytest.mark.parametrize(
    "values, coordinates, what",
    [
        (np.ma.masked_array([1, 2]), [0.0, 1.0], r"values"),
        (np.ma.masked_array([1, 2], mask=[False, False]), [0.0, 1.0], r"values"),
        (np.zeros(2), np.ma.masked_array([0.0, 1.0]), r"coords\['x'\]"),
        (
            np.zeros(2),
            np.ma.masked_array([0.0, 1.0], mask=[False, False]),
            r"coords\['x'\]",
        ),
    ],
)
def test_a_masked_array_with_nothing_masked_is_refused_with_a_way_round(
    values, coordinates, what
):
    with pytest.raises(
        TypeError, match=rf"nothing masked.*numpy\.ma\.getdata\({what}\)"
    ) as raised:
        Grid(values, {"x": coordinates})
    assert str(raised.value).endswith("its plain array, instead.")

    grid = Grid(np.ma.getdata(values), {"x": np.ma.getdata(coordinates)})
    assert grid.coords["x"].tolist() == [0.0, 1.0]


def _masked_row():
    return np.ma.array([1.0, 999.0], mask=[False, True])


class _MaskedOfItsOwn(np.ma.MaskedArray):  # pylint: disable=abstract-method
    """A masked array of a class of its own.

    MaskedArray.tofile raises NotImplementedError, which Pylint takes for an
    abstract method.
    """


@pytest.mark.parametrize(
    "values, coords",
    [
        ([_masked_row(), np.array([3.0, 4.0])], {"y": [0, 1], "x": [0, 1]}),
        ((_masked_row().view(_MaskedOfItsOwn), [3.0, 4.0]), {"y": [0, 1], "x": [0, 1]}),
        (([1.0, np.ma.masked], (3.0, 4.0)), {"y": [0, 1], "x": [0, 1]}),
        ([[[1.0, 2.0], [3.0, np.ma.masked]]], {"z": [0], "y": [0, 1], "x": [0, 1]}),
        ([[_masked_row()]], {"z": [0], "y": [0], "x": [0, 1]}),
        # A list before an array beside it, so that no later type can clear
        # the need to search.
        (
            [[_masked_row()], np.array([[3.0, 4.0]])],
            {"z": [0, 1], "y": [0], "x": [0, 1]},
        ),
        ([[1.0, np.ma.masked], np.array([3.0, 4.0])], {"y": [0, 1], "x": [0, 1]}),
        # A plain array, which needs no reading, before a list that does.
        ([np.array([3.0, 4.0]), [1.0, np.ma.masked]], {"y": [0, 1], "x": [0, 1]}),
        # Masked entries in tuples nested in a list and in a tuple.
        ([(1.0, np.ma.masked), (3.0, 4.0)], {"y": [0, 1], "x": [0, 1]}),
        (((_masked_row(),),), {"z": [0], "y": [0], "x": [0, 1]}),
    ],
)
def test_masked_entries_in_lists_and_tuples_are_refused(values, coords):
    with pytest.raises(TypeError, match="^values holds a masked array"):
        Grid(values, coords)


@pytest.mark.parametrize(
    "coordinates", [[1.0, np.ma.masked, 3.0], (1.0, np.ma.array(9.0, mask=True), 3.0)]
)
def test_masked_entries_in_coordinates_are_refused(coordinates):
    with pytest.raises(
        TypeError,
        match=r"^coords\['x'\] holds a masked array.*known, finite coordinate",
    ):
        Grid(np.zeros(3), {"x": coordinates})


# What a grid accepts


class _Dose(float):
    """A float with __array__, which NumPy stacks as a number without calling."""

    def __array__(self, *_args, **_kwargs):
        raise AssertionError("NumPy stacks a float as a number.")


class _Tissue(str):
    """Text with __array__, which NumPy stacks as text without calling."""

    def __array__(self, *_args, **_kwargs):
        raise AssertionError("NumPy stacks a str as text.")


@pytest.mark.parametrize(
    "values, expected",
    [
        ([np.float32(1.0), np.int64(2), 3], [1.0, 2.0, 3.0]),
        ([_Dose(5.0), 6.0], [5.0, 6.0]),
        ([np.array(7.0), np.array([8.0])[0]], [7.0, 8.0]),
        (["air", _Tissue("bone")], ["air", "bone"]),
        ([b"air", b"bone"], [b"air", b"bone"]),
        ([True, False], [True, False]),
        ((1 + 2j, 3), [1 + 2j, 3 + 0j]),
        ([np.float64(0.5), 1.0], [0.5, 1.0]),
        ([np.complex64(1j), np.float64(2.0)], [1j, 2 + 0j]),
        ([np.str_("air"), "bone"], ["air", "bone"]),
        ([np.bytes_(b"air"), b"bone"], [b"air", b"bone"]),
        ([np.bool_(True), False], [True, False]),
    ],
)
def test_numbers_and_text_in_a_list_or_tuple_are_accepted(values, expected):
    grid = Grid(values, {"x": [0, 1, 2][: len(values)]})

    assert grid.values.tolist() == expected
    assert grid.values.dtype == np.asarray(expected).dtype


class _Organ(str, enum.Enum):
    """Labels whose display text, such as "_Organ.LUNG", is not their value."""

    LUNG = "lung"
    BONE = "bone"


class _Level(enum.IntEnum):
    LOW = 1
    HIGH = 2


class _Wave(complex, enum.Enum):
    """Numbers whose display text, such as "_Wave.UP", is not their value."""

    UP = 2j


class _Offset(float):
    """A float whose methods, which NumPy can call, give other values."""

    def __float__(self):
        return -1.0

    def __str__(self):
        return "zz"

    def __repr__(self):
        return "zz"


class _Count(int):
    """An int whose methods, which NumPy can call, give other values."""

    def __int__(self):
        return -1

    def __index__(self):
        return -2

    def __str__(self):
        return "zz"

    def __repr__(self):
        return "zz"


class _Phase(complex):
    """A complex number whose methods, which NumPy can call, give other values."""

    def __complex__(self):
        return -1j

    def __str__(self):
        return "zz"

    def __repr__(self):
        return "zz"


@pytest.mark.parametrize(
    "values, plain",
    [
        ([_Organ.LUNG, _Organ.BONE], ["lung", "bone"]),
        ((_Organ.BONE, "air"), ["bone", "air"]),
        (["air", _Organ.BONE], ["air", "bone"]),
        ([_Level.LOW, _Level.HIGH], [1, 2]),
        ([_Wave.UP, "x"], [2j, "x"]),
        ([_Offset(5.0), 6.0], [5.0, 6.0]),
        ([6.0, _Offset(5.0)], [6.0, 5.0]),
        ([_Offset(5.0), "x"], [5.0, "x"]),
        ([_Offset(5.0), 1j], [5.0, 1j]),
        ([_Count(5), 6], [5, 6]),
        ([_Count(5), 6.5], [5, 6.5]),
        ([_Count(5), "x"], [5, "x"]),
        ([_Phase(2j), 1], [2j, 1]),
        ([_Phase(2j), "x"], [2j, "x"]),
        ([[_Organ.LUNG], [_Organ.BONE]], [["lung"], ["bone"]]),
    ],
)
def test_numbers_and_text_of_a_class_of_their_own_are_taken_as_they_are_held(
    values, plain
):
    # NumPy reads such an entry through its own __str__, __repr__, __int__,
    # or __float__, which for a str-mixin Enum gives its display text, cut
    # short to the width of its value: "_Org".
    shape = np.shape(plain)
    coords = {name: list(range(size)) for name, size in zip("yx"[-len(shape) :], shape)}
    grid = Grid(values, coords)
    expected = np.asarray(plain)

    assert grid.values.tolist() == expected.tolist()
    assert grid.values.dtype == expected.dtype


class _Unreadable(str):
    """Text whose __str__ fails a test if anything calls it."""

    def __str__(self):
        raise AssertionError("The text was read through its own __str__.")


def test_text_of_a_class_of_its_own_alone_is_refused_unread():
    # Neither values nor coordinates can be a single element, but the
    # refusal comes from the grid, not from the caller's own code.
    with pytest.raises(ValueError, match="at least one dimension"):
        Grid(_Unreadable("ab"), {"x": [0]})
    with pytest.raises(TypeError, match="must hold real numbers"):
        Grid(np.zeros(1), {"x": _Unreadable("a")})


@pytest.mark.parametrize(
    "coordinates, expected",
    [
        ([_Offset(0.5), 1.0], [0.5, 1.0]),
        ([_Count(1), 2], [1.0, 2.0]),
        ([_Level.LOW, _Level.HIGH], [1.0, 2.0]),
    ],
)
def test_coordinates_of_a_class_of_their_own_are_taken_as_they_are_held(
    coordinates, expected
):
    grid = Grid(np.zeros(2), {"x": coordinates})

    assert grid.coords["x"].tolist() == expected


class _Unhashable(type):
    """A metaclass whose classes fail a test if anything hashes them."""

    def __hash__(cls):
        raise AssertionError("A class of the caller's was hashed.")


class _NumPyCount(np.int64):
    """A NumPy integer, which NumPy reads through its __int__."""

    def __int__(self):
        raise AssertionError("The entry was read through its own __int__.")

    def __repr__(self):
        # NumPy 2.0.2 crashes on the inherited repr of a subclass of
        # numpy.int64, which pytest would call to report a failure.
        return "_NumPyCount(5)"


class _NumPyDose(np.float64):
    """A NumPy float, refused as any subclass of a NumPy scalar type is.

    NumPy reads it by value, but a grid does not tell such types apart.
    """

    def __float__(self):
        raise AssertionError("The entry was read through its own __float__.")


class _NumPyDoseOfAnUnhashableClass(np.float64, metaclass=_Unhashable):
    """A NumPy float whose class fails a test if anything hashes it."""


# NumPy's stubs mark their base class, numpy.flexible, final, but these types
# can be subclassed, and a grid must refuse a subclass.
class _NumPyText(np.str_):  # type: ignore[misc]
    """NumPy text, which NumPy reads through its __str__."""

    def __str__(self):
        raise AssertionError("The entry was read through its own __str__.")


class _NumPyLabel(np.bytes_):  # type: ignore[misc]
    """NumPy bytes, which NumPy reads through its __bytes__."""

    def __bytes__(self):
        raise AssertionError("The entry was read through its own __bytes__.")


@pytest.mark.parametrize(
    "entry",
    [
        _NumPyCount(5),
        _NumPyDose(0.5),
        _NumPyDoseOfAnUnhashableClass(0.5),
        _NumPyText("ab"),
        _NumPyLabel(b"ab"),
    ],
    ids=lambda entry: type(entry).__name__,
)
@pytest.mark.parametrize("what", ["values", "coords['x']"])
def test_numpy_scalars_of_a_class_of_their_own_are_refused_unread(entry, what):
    values, coordinates = ([entry, entry], [0, 1])
    if what != "values":
        values, coordinates = (np.zeros(2), [entry, entry])

    with pytest.raises(TypeError) as raised:
        Grid(values, {"x": coordinates})

    assert str(raised.value).startswith(
        f"{what} holds an object of type {type(entry).__name__!r}, and a grid "
        "takes only "
    )
    assert "a scalar of one of NumPy's own types" in str(raised.value)


@pytest.mark.parametrize("container", [list, tuple])
def test_rows_of_a_record_array_are_refused_as_named_fields(container):
    rows = np.rec.array([(1, 2.0), (3, 4.0)], dtype=[("a", int), ("b", float)])
    values = container([rows[0], rows[1]])

    with pytest.raises(TypeError) as raised:
        Grid(values, {"x": [0, 1]})
    message = str(raised.value)
    assert message.startswith("values has named fields once NumPy stacks it, 'a', 'b'")
    assert "[record['a'] for record in values]" in message
    assert "of values['a']" not in message
    grid = Grid([record["a"] for record in values], {"x": [0, 1]})

    assert grid.values.tolist() == [1, 3]


def test_records_nested_more_deeply_are_refused_with_a_way_round():
    table = np.array([(1.25, 0.05), (8.0, 0.1)], dtype=[("dose", "f8"), ("sd", "f8")])
    values = [[table[0], table[1]], [table[1], table[0]]]

    with pytest.raises(TypeError, match=r"numpy\.asarray\(values\)\['dose'\]"):
        Grid(values, {"y": [0, 1], "x": [0, 1]})
    grid = Grid(np.asarray(values)["dose"], {"y": [0, 1], "x": [0, 1]})

    assert grid.values.tolist() == [[1.25, 8.0], [8.0, 1.25]]


def test_structured_rows_in_a_list_are_refused_with_a_way_round():
    row = np.array([(1.25, 0.05), (8.0, 0.1)], dtype=[("dose", "f8"), ("sd", "f8")])
    values = [row, row]

    with pytest.raises(TypeError, match=r"\[record\['dose'\] for record in values\]"):
        Grid(values, {"y": [0, 1], "x": [0, 1]})
    grid = Grid([record["dose"] for record in values], {"y": [0, 1], "x": [0, 1]})

    assert grid.values.tolist() == [[1.25, 8.0], [1.25, 8.0]]


def test_arrays_in_lists_and_tuples_are_stacked():
    rows = ([np.array([1.0, 2.0]), np.array([3.0, 4.0])],)
    grid = Grid(rows, {"z": [0], "y": [0, 1], "x": [0, 1]})

    assert grid.values.tolist() == [[[1.0, 2.0], [3.0, 4.0]]]


def test_coordinates_as_a_tuple_of_numbers_are_accepted():
    grid = Grid(np.zeros(3), {"x": (0, np.float32(0.5), _Dose(2.0))})

    assert grid.coords["x"].tolist() == [0.0, 0.5, 2.0]


def test_a_list_as_deep_as_numpy_allows_is_accepted():
    values = 1.0
    for _ in range(64):
        values = [values]
    grid = Grid(values, {f"d{number}": [0] for number in range(64)})

    assert grid.values.shape == (1,) * 64


def test_a_list_deeper_than_numpy_allows_is_refused():
    values = 1.0
    for _ in range(65):
        values = [values]

    with pytest.raises(ValueError, match="more than 64"):
        Grid(values, {f"d{number}": [0] for number in range(65)})


@pytest.mark.parametrize("copies", [1, 2])
def test_a_list_that_holds_itself_is_refused(copies):
    # NumPy can exhaust memory on a list that holds itself twice.
    values = []
    values.extend([values] * copies)
    with pytest.raises(ValueError, match="holds itself"):
        Grid(values, {"x": [0] * copies})


# Other forms, which a grid refuses


class _Indexed:
    """Rows reached by index alone, which NumPy reads as a sequence."""

    def __init__(self, rows):
        self.rows = rows

    def __len__(self):
        return len(self.rows)

    def __getitem__(self, index):
        return self.rows[index]


class _Rows(collections.abc.Sequence):
    """Rows in a sequence of a class of its own."""

    def __init__(self, rows):
        self.rows = rows

    def __len__(self):
        return len(self.rows)

    def __getitem__(self, index):
        return self.rows[index]


class _Converts:
    """An object that NumPy converts through __array__, counting the calls."""

    def __init__(self, converted):
        self.converted = converted
        self.calls = 0

    def __array__(self, *_args, **_kwargs):
        self.calls += 1
        return self.converted


class _Interface:
    """An object that shows NumPy an array through the array interface."""

    def __init__(self, shown):
        self.shown = shown

    @property
    def __array_interface__(self):
        return self.shown.__array_interface__


class _Exports:
    """An object that shows NumPy an array through the buffer protocol."""

    def __init__(self, shown):
        self.shown = shown

    def __buffer__(self, _flags):
        return memoryview(self.shown)


class _RowList(list):
    """A list of a class of its own."""


_Point = collections.namedtuple("_Point", "first second")


def _refused_forms(rows):
    """Objects that hold rows in forms other than a list, a tuple, or an ndarray."""
    return [
        _Indexed(rows),
        _Rows(rows),
        collections.deque(rows),
        collections.UserList(rows),
        _RowList(rows),
        _Point(*rows),
        _Converts(np.ma.array(rows)),
        _Interface(np.ma.getdata(np.ma.array(rows))),
        _Exports(np.ma.getdata(np.ma.array(rows))),
        iter(rows),
    ]


def _with_a_masked_row():
    return [_masked_row(), np.array([3.0, 4.0])]


@pytest.mark.parametrize(
    "values",
    [
        # NumPy would read each of these itself, and drop the masked row's mask.
        *_refused_forms(_with_a_masked_row()),
        memoryview(_masked_row()),
        # A grid refuses the form whatever it holds.
        bytearray(4),
        array.array("d", [1.0, 2.0]),
        range(2),
        {"y": [1.0, 2.0]},
        None,
    ],
    ids=lambda value: type(value).__name__,
)
def test_values_in_any_other_form_are_refused_with_a_way_round(values):
    with pytest.raises(TypeError) as raised:
        Grid(values, {"y": [0, 1], "x": [0, 1]})

    message = str(raised.value)
    assert message.startswith(
        f"values is an object of type {type(values).__name__!r}, and a grid "
        "takes only a NumPy array, or a list or tuple"
    )
    assert "Fill every masked or excluded point in values first" in message
    assert "with the library of each class that keeps them" in message
    assert "numpy.asarray(values, dtype=float)" in message


def test_an_object_with_array_is_refused_before_conversion():
    values = _Converts(np.array([1.0, 2.0]))
    with pytest.raises(TypeError, match="^values is an object of type '_Converts'"):
        Grid(values, {"x": [0, 1]})

    assert values.calls == 0


@pytest.mark.parametrize(
    "make_entry",
    [
        lambda: _Converts(_masked_row()),
        lambda: _Converts(np.array([1.0, 2.0])),
        lambda: _Indexed([1.0, 2.0]),
        lambda: collections.deque([1.0, 2.0]),
        lambda: _RowList([1.0, 2.0]),
        lambda: memoryview(_masked_row()),
        lambda: array.array("d", [1.0, 2.0]),
        lambda: range(2),
        lambda: decimal.Decimal("1.5"),
        lambda: fractions.Fraction(3, 2),
        lambda: None,
    ],
)
@pytest.mark.parametrize("depth", [1, 2])
def test_an_entry_in_any_other_form_is_refused_before_conversion(make_entry, depth):
    entry = make_entry()
    values = [entry, [3.0, 4.0]]
    coords = {"y": [0, 1], "x": [0, 1]}
    if depth == 2:
        values = (values,)
        coords = {"z": [0], **coords}

    with pytest.raises(TypeError) as raised:
        Grid(values, coords)

    assert str(raised.value).startswith(
        f"values holds an object of type {type(entry).__name__!r}, and a grid "
        "takes only "
    )
    assert (
        "a NumPy array with every masked or excluded point filled, and any units "
        "converted, with the library of each class that keeps them"
    ) in str(raised.value)
    assert getattr(entry, "calls", 0) == 0


@pytest.mark.parametrize(
    "entry", [decimal.Decimal("1.5"), fractions.Fraction(3, 2)], ids=type
)
def test_the_way_round_for_a_number_of_another_type_works(entry):
    with pytest.raises(TypeError) as raised:
        Grid([entry, 2.0], {"x": [0, 1]})
    assert "float(entry) for a number of another type" in str(raised.value)
    assert Grid([float(entry), 2.0], {"x": [0, 1]}).values.tolist() == [1.5, 2.0]

    with pytest.raises(TypeError) as raised:
        Grid(np.zeros(2), {"x": [entry, 2.0]})
    assert "float(entry) for a number of another type" in str(raised.value)
    assert "numpy.nan" not in str(raised.value)
    assert Grid(np.zeros(2), {"x": [float(entry), 2.0]}).coords["x"][0] == 1.5


def test_the_way_round_for_a_missing_value_works():
    with pytest.raises(
        TypeError, match=r"numpy\.nan for a missing number such as None"
    ):
        Grid([None, 2.0], {"x": [0, 1]})

    assert np.isnan(Grid([np.nan, 2.0], {"x": [0, 1]}).values[0])

    # The message says what numpy.nan becomes among text.
    with pytest.raises(TypeError, match='numpy.nan becomes the text "nan"'):
        Grid(["air", None], {"x": [0, 1]})
    assert Grid(["air", np.nan], {"x": [0, 1]}).values.tolist() == ["air", "nan"]


def _known_position(axis):
    """What a refusal of a missing coordinate along "x" says to do instead."""
    return (
        "Every point needs a known, finite coordinate: where one cannot be "
        "recovered, remove that coordinate from coords['x'], and its slice from "
        f"values, such as with numpy.delete(values, index, axis={axis})."
    )


@pytest.mark.parametrize(
    "coordinates",
    [
        [0.0, None, 2.0],
        [0.0, np.nan, 2.0],
        np.array([0.0, np.nan, 2.0]),
        [0.0, np.ma.masked, 2.0],
    ],
    ids=["None", "nan in a list", "nan", "masked in a list"],
)
def test_the_way_round_for_a_missing_coordinate_works(coordinates):
    # NaN marks a missing value, but a coordinate must say where a point is.
    values = np.arange(6.0).reshape(2, 3)
    with pytest.raises((TypeError, ValueError)) as raised:
        Grid(values, {"y": [0, 1], "x": coordinates})

    assert _known_position(axis=1) in str(raised.value)
    assert "numpy.nan" not in str(raised.value)
    # The coordinate at index 1 cannot be recovered, so its point goes.
    grid = Grid(np.delete(values, 1, axis=1), {"y": [0, 1], "x": [0.0, 2.0]})
    assert grid.values.tolist() == [[0.0, 2.0], [3.0, 5.0]]
    assert grid.coords["x"].tolist() == [0.0, 2.0]


def test_the_way_round_for_masked_coordinates_works():
    values = np.arange(6.0).reshape(2, 3)
    coordinates = np.ma.array([0.0, 1.0, 2.0], mask=[False, True, False])
    with pytest.raises(
        TypeError,
        match=r"coords\['x'\]\.compressed\(\) gives the coordinates that are not masked",
    ) as raised:
        Grid(values, {"y": [0, 1], "x": coordinates})
    message = str(raised.value)
    assert _known_position(axis=1) in message
    assert "numpy.nan" not in message
    assert message.endswith("that are not masked, as a plain array.")

    masked = np.flatnonzero(np.ma.getmaskarray(coordinates))
    grid = Grid(
        np.delete(values, masked, axis=1), {"y": [0, 1], "x": coordinates.compressed()}
    )
    assert grid.coords["x"].tolist() == [0.0, 2.0]
    assert grid.values.tolist() == [[0.0, 2.0], [3.0, 5.0]]


def test_a_grid_in_place_of_its_values_is_refused_with_its_values_named():
    grid = make_grid()

    with pytest.raises(
        TypeError, match=r"^values is a pymedphys\.Grid.*Pass grid\.values in its place"
    ):
        Grid(grid, grid.coords)
    with pytest.raises(TypeError, match="^values holds an object of type 'Grid'"):
        Grid([grid], {"w": [0], **grid.coords})


def test_a_grid_in_place_of_coordinates_is_refused_with_its_coordinates_named():
    grid = make_grid()

    with pytest.raises(
        TypeError,
        match=r"^coords\['x'\] is a pymedphys\.Grid.*Pass grid\.coords\[name\]",
    ):
        Grid(np.zeros(2), {"x": grid})


@pytest.mark.parametrize(
    "coordinates",
    [
        range(3),
        array.array("d", [0.0, 1.0, 2.0]),
        collections.deque([0.0, 1.0, 2.0]),
        _Indexed([0.0, np.ma.array(9.0, mask=True), 2.0]),
        memoryview(np.ma.array([0.0, 9.0, 2.0], mask=[False, True, False])),
        _Converts(np.array([0.0, 1.0, 2.0])),
        [0.0, _Converts(np.array(1.0)), 2.0],
    ],
    ids=lambda value: type(value).__name__,
)
def test_coordinates_in_any_other_form_are_refused(coordinates):
    with pytest.raises(
        TypeError, match=r"^coords\['x'\] (is|holds) an object of type .* takes only"
    ) as raised:
        Grid(np.zeros(3), {"x": coordinates})

    message = str(raised.value)
    # The actionable parts: no filling, the axis, and every masked or
    # excluded coordinate found before any is removed.
    assert "masked points" not in message
    assert _known_position(axis=0) in message
    assert (
        "Find every coordinate in coords['x'] that a mask or an exclusion covers, "
        "none of which can be recovered, before removing any, with the library "
        "of each class that keeps them"
    ) in message
    if "holds an object" in message:
        assert "such as float(entry) for a number of another type" in message
    else:
        assert message.endswith(
            "to a NumPy array, such as with numpy.asarray(coords['x'], "
            "dtype=float), since numpy.asarray drops a mask without a warning."
        )


def test_the_conversion_that_the_message_shows_works():
    rows = collections.deque(_with_a_masked_row())
    with pytest.raises(
        TypeError, match="Fill every masked or excluded point in values first"
    ):
        Grid(rows, {"y": [0, 1], "x": [0, 1]})

    filled = np.asarray([np.ma.filled(row, np.nan) for row in rows])
    grid = Grid(filled, {"y": [0, 1], "x": [0, 1]})

    assert grid.values[0, 0] == 1.0
    assert np.isnan(grid.values[0, 1])
    assert grid.values[1].tolist() == [3.0, 4.0]


class _Label(bytes):
    """Bytes of a class of their own, which NumPy reads as numbers or cuts short."""


@pytest.mark.parametrize(
    "values, coords",
    [
        (_Label(b"air"), {"x": [0]}),
        ([_Label(b"abcdef"), b"xy"], {"x": [0, 1]}),
        (np.zeros(2), {"x": [_Label(b"1"), _Label(b"2")]}),
    ],
    ids=["values", "an entry", "coordinates"],
)
def test_bytes_of_a_class_of_their_own_are_refused(values, coords):
    # In a list, NumPy cuts [_Label(b"abcdef"), b"xy"] to b"abcd", and reads
    # [_Label(b"1"), _Label(b"2")] as the integers 1 and 2.
    with pytest.raises(TypeError, match=r"(is|holds) an object of type '_Label'"):
        Grid(values, coords)


def _built_while_swapping(rows, swap_at, swap_in):
    """Make a grid of rows while the garbage collector swaps in a last row.

    The garbage collector runs its callbacks wherever an allocation sets it
    off, so a caller's code can run in the middle of the checks.
    """
    collections_seen = 0

    def swap(phase, _info):
        nonlocal collections_seen
        if phase == "start":
            collections_seen += 1
            if collections_seen == swap_at:
                rows[-1] = swap_in

    enabled = gc.isenabled()
    threshold = gc.get_threshold()
    gc.callbacks.append(swap)
    gc.set_threshold(1)
    gc.enable()
    try:
        grid = Grid(rows, {"y": list(range(len(rows))), "x": [0, 1]})
    except TypeError:
        grid = None
    finally:
        if not enabled:
            gc.disable()
        gc.set_threshold(*threshold)
        gc.callbacks.remove(swap)

    return grid, collections_seen >= swap_at


@pytest.mark.parametrize("nested", [False, True], ids=["arrays", "lists"])
def test_numpy_stacks_the_entries_checked_whatever_then_happens_to_the_list(nested):
    outcomes = set()
    for swap_at in range(1, 200):
        rows = [[3.0, 4.0] if nested else np.array([3.0, 4.0]) for _ in range(5)]
        rows.append(np.array([1.0, 2.0]))
        grid, swapped = _built_while_swapping(rows, swap_at, _masked_row())
        if not swapped:
            break
        # Refused if the row was swapped in before the list was read, or
        # else made from the rows as they were read.
        if grid is None:
            outcomes.add("refused")
        else:
            outcomes.add("made")
            assert grid.values[-1].tolist() == [1.0, 2.0]

    # The swap came both before and after the list was read.
    assert outcomes == {"refused", "made"}


@pytest.mark.parametrize("nested", [False, True], ids=["arrays", "lists"])
def test_numpy_stacks_no_masked_row_that_is_swapped_out_of_the_list(nested):
    outcomes = set()
    for swap_at in range(1, 200):
        rows = [[3.0, 4.0] if nested else np.array([3.0, 4.0]) for _ in range(5)]
        rows.append(_masked_row())
        grid, swapped = _built_while_swapping(rows, swap_at, np.array([1.0, 2.0]))
        if not swapped:
            break
        # Made if the row was swapped out before the list was read, or else
        # refused for the masked row as read.
        if grid is None:
            outcomes.add("refused")
        else:
            outcomes.add("made")
            assert grid.values[-1].tolist() == [1.0, 2.0]

    assert outcomes == {"refused", "made"}


# Dtypes

_NUMBERS_AS_OBJECTS = [np.array([1.0, 2.0], dtype=object), [2**64, 1]]
_TEXT_AS_OBJECTS = [np.array(["air", "bone"], dtype=object)]


@pytest.mark.parametrize(
    "values",
    [*_NUMBERS_AS_OBJECTS, *_TEXT_AS_OBJECTS, np.array([{"plan": "A"}], dtype=object)],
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
    assert "numpy.asarray(values, dtype=float) for numbers" in message
    assert message.endswith("then convert with numpy.asarray(values, dtype=str).")


@pytest.mark.parametrize(
    "values, dtype",
    [*((values, float) for values in _NUMBERS_AS_OBJECTS)]
    + [*((values, str) for values in _TEXT_AS_OBJECTS)],
)
def test_the_conversions_that_the_object_dtype_message_shows_work(values, dtype):
    grid = Grid(np.asarray(values, dtype=dtype), {"x": [0, 1]})

    assert grid.values.dtype.kind == ("f" if dtype is float else "U")
