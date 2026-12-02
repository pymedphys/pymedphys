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

NumPy drops the mask of a masked array that it stacks from a sequence, so a
grid searches each sequence before NumPy reads it, and gives NumPy only the
entries it searched.
"""

import array
import collections
import collections.abc
import decimal

from pymedphys._imports import numpy as np
from pymedphys._imports import pytest

from pymedphys import Grid

from ._grid_fixtures import make_grid


def test_masked_values_are_refused():
    values = np.ma.masked_array([1.0, 2.0], mask=[False, True])

    with pytest.raises(TypeError, match="mask"):
        Grid(values, {"x": [0, 1]})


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


def test_masked_coordinates_are_refused():
    coordinates = np.ma.masked_array([0.0, 1.0], mask=[False, True])

    with pytest.raises(TypeError, match=r"coords\['x'\] is a masked array"):
        Grid(np.zeros(2), {"x": coordinates})


class _GivesAMaskedArray:
    """An array-like object whose NumPy conversion gives a masked array."""

    def __array__(self, *_args, **_kwargs):
        return np.ma.array([1.0, 999.0], mask=[False, True])


class _ConvertsItsRows(collections.UserList):
    """A sequence of rows whose NumPy conversion drops the rows' masks."""

    def __array__(self, *_args, **_kwargs):
        return np.asarray(self.data)


def _masked_and_plain_rows():
    return [np.ma.array([1.0, 999.0], mask=[False, True]), np.array([3.0, 4.0])]


def _rows_with_a_masked_row():
    return _ConvertsItsRows(_masked_and_plain_rows())


class _BufferBacked(collections.UserList):
    """A sequence that shows NumPy its entries through the buffer protocol."""

    def __buffer__(self, _flags):
        return memoryview(np.asarray(self.data, dtype=float))


class _MasksOnSecondCall:
    """A row whose NumPy conversion is plain at first, and masked after."""

    def __init__(self):
        self.calls = 0

    def __array__(self, *_args, **_kwargs):
        self.calls += 1
        if self.calls == 1:
            return np.array([1.0, 2.0])
        return np.ma.array([1.0, 999.0], mask=[False, True])


class _GivesAPlainArray:
    """An array-like object whose NumPy conversion is an ordinary array."""

    def __init__(self):
        self.calls = 0

    def __array__(self, *_args, **_kwargs):
        self.calls += 1
        return np.array([1.0, 2.0])


@pytest.mark.parametrize(
    "values, coords",
    [
        (
            [np.ma.array([1.0, 999.0], mask=[False, True]), np.array([3.0, 4.0])],
            {"y": [0, 1], "x": [0, 1]},
        ),
        (_rows_with_a_masked_row(), {"y": [0, 1], "x": [0, 1]}),
        (_BufferBacked(_masked_and_plain_rows()), {"y": [0, 1], "x": [0, 1]}),
        (
            [_BufferBacked(_masked_and_plain_rows())],
            {"z": [0], "y": [0, 1], "x": [0, 1]},
        ),
        (([1.0, np.ma.masked], (3.0, 4.0)), {"y": [0, 1], "x": [0, 1]}),
        ([[[1.0, 2.0], [3.0, np.ma.masked]]], {"z": [0], "y": [0, 1], "x": [0, 1]}),
        (
            collections.deque(
                [np.ma.array([1.0, 999.0], mask=[False, True]), np.array([3.0, 4.0])]
            ),
            {"y": [0, 1], "x": [0, 1]},
        ),
        (
            collections.UserList(
                [[1.0, 2.0], collections.UserList([3.0, np.ma.masked])]
            ),
            {"y": [0, 1], "x": [0, 1]},
        ),
    ],
)
def test_masked_entries_inside_a_sequence_are_refused(values, coords):
    with pytest.raises(TypeError, match="values holds a masked array"):
        Grid(values, coords)


def test_an_object_that_converts_to_a_masked_array_is_refused():
    with pytest.raises(TypeError, match="values gives a masked array"):
        Grid(_GivesAMaskedArray(), {"x": [0, 1]})


@pytest.mark.parametrize(
    "coordinates",
    [
        [1.0, np.ma.masked, 3.0],
        _BufferBacked([1.0, np.ma.array(999.0, mask=True), 3.0]),
    ],
)
def test_masked_entries_inside_coordinates_are_refused(coordinates):
    with pytest.raises(TypeError, match=r"coords\['x'\] holds a masked array"):
        Grid(np.zeros(3), {"x": coordinates})


class _ArrayOnTheInstance:
    """An object given __array__ as an attribute of its own, not of its class."""

    def __init__(self):
        self.__array__ = lambda *_args, **_kwargs: np.ma.array(
            [1.0, 999.0], mask=[False, True]
        )


class _RowList(list):
    """A list given __array__ as an attribute of its own, not of its class."""

    def __init__(self, entries, converted):
        super().__init__(entries)
        self.__array__ = lambda *_args, **_kwargs: converted


class _Forwards:
    """A proxy that forwards every attribute, __array__ included, to an object."""

    def __init__(self, wrapped):
        self._wrapped = wrapped

    def __getattr__(self, name):
        return getattr(self._wrapped, name)


@pytest.mark.parametrize(
    "make_values, coords",
    [
        (lambda: [_GivesAMaskedArray(), [3.0, 4.0]], {"y": [0, 1], "x": [0, 1]}),
        (lambda: [_MasksOnSecondCall(), [3.0, 4.0]], {"y": [0, 1], "x": [0, 1]}),
        (lambda: [_GivesAPlainArray(), [3.0, 4.0]], {"y": [0, 1], "x": [0, 1]}),
        (lambda: [_rows_with_a_masked_row()], {"z": [0], "y": [0, 1], "x": [0, 1]}),
        (
            lambda: ([[1.0, 2.0]], [_GivesAMaskedArray()]),
            {"z": [0, 1], "y": [0], "x": [0, 1]},
        ),
        (lambda: [_ArrayOnTheInstance(), [3.0, 4.0]], {"y": [0, 1], "x": [0, 1]}),
        (
            lambda: [
                _RowList([1.0, 2.0], np.ma.array([1.0, 999.0], mask=[False, True])),
                [3.0, 4.0],
            ],
            {"y": [0, 1], "x": [0, 1]},
        ),
        (
            lambda: [
                _Forwards(np.ma.array([1.0, 999.0], mask=[False, True])),
                [3.0, 4.0],
            ],
            {"y": [0, 1], "x": [0, 1]},
        ),
    ],
)
def test_an_entry_that_numpy_converts_is_refused_before_conversion(make_values, coords):
    # NumPy converts such an entry while it stacks the sequence, where a mask
    # is dropped, and a second conversion need not match a first.
    values = make_values()
    with pytest.raises(TypeError, match="has __array__"):
        Grid(values, coords)

    converters = [row for row in values if hasattr(row, "calls")]
    assert [row.calls for row in converters] == [0] * len(converters)


@pytest.mark.parametrize("copies", [1, 2])
def test_a_sequence_that_holds_itself_is_refused(copies):
    # NumPy can exhaust memory on a list that holds itself twice.
    values = []
    values.extend([values] * copies)
    with pytest.raises(ValueError, match="holds itself"):
        Grid(values, {"x": [0] * copies})


def test_a_sequence_as_deep_as_numpy_allows_is_accepted():
    values = 1.0
    for _ in range(64):
        values = [values]
    grid = Grid(values, {f"d{number}": [0] for number in range(64)})

    assert grid.values.shape == (1,) * 64


def test_an_array_like_object_is_converted_once():
    values = _GivesAPlainArray()
    grid = Grid(values, {"x": [0, 1]})

    assert values.calls == 1
    assert np.array_equal(grid.values, [1.0, 2.0])


def test_a_grid_inside_a_sequence_is_refused_with_its_values_named():
    with pytest.raises(
        TypeError, match=r"of type 'Grid'.*grid\.values for a pymedphys\.Grid"
    ):
        Grid([make_grid()], {"x": [0]})


class _Dose(float):
    """A float with __array__, which NumPy stacks as a number without calling."""

    def __array__(self, *_args, **_kwargs):
        raise AssertionError("NumPy stacks a float as a number.")


@pytest.mark.parametrize(
    "values, expected",
    [
        ([np.float32(1.0), np.int64(2), 3], [1.0, 2.0, 3.0]),
        ([_Dose(5.0), 6.0], [5.0, 6.0]),
        ([np.array(7.0), np.array([8.0])[0]], [7.0, 8.0]),
        (["air", "bone"], ["air", "bone"]),
        ([b"air", b"bone"], [b"air", b"bone"]),
        ([True, False], [True, False]),
    ],
)
def test_numbers_and_text_inside_a_sequence_are_accepted(values, expected):
    grid = Grid(values, {"x": [0, 1, 2][: len(values)]})

    assert grid.values.tolist() == expected


class _RowsOnSecondPass(collections.abc.Sequence):
    """Rows that are plain when first read, and hold a masked row after."""

    def __init__(self):
        self.passes = 0

    def __len__(self):
        return 2

    def __getitem__(self, index):
        return [np.array([1.0, 2.0]), np.array([3.0, 4.0])][index]

    def __iter__(self):
        self.passes += 1
        if self.passes == 1:
            return iter([np.array([1.0, 2.0]), np.array([3.0, 4.0])])
        return iter(_masked_and_plain_rows())


@pytest.mark.parametrize("nested", [False, True])
def test_a_sequence_is_read_once_and_numpy_stacks_what_was_searched(nested):
    rows = _RowsOnSecondPass()
    if nested:
        grid = Grid([rows], {"z": [0], "y": [0, 1], "x": [0, 1]})
    else:
        grid = Grid(rows, {"y": [0, 1], "x": [0, 1]})

    assert rows.passes == 1
    assert grid.values.reshape(2, 2).tolist() == [[1.0, 2.0], [3.0, 4.0]]


class _OneShot(collections.abc.Sequence):
    """Entries that can be read only once, as from a generator."""

    def __init__(self, entries):
        self._entries = iter(entries)
        self._length = len(entries)

    def __len__(self):
        return self._length

    def __getitem__(self, index):
        raise IndexError(index)

    def __iter__(self):
        return self._entries


def test_a_sequence_that_can_be_read_only_once_is_accepted():
    grid = Grid(_OneShot([1.0, 2.0, 3.0]), {"x": _OneShot([0.0, 1.0, 2.0])})

    assert grid.values.tolist() == [1.0, 2.0, 3.0]
    assert grid.coords["x"].tolist() == [0.0, 1.0, 2.0]


class _MasksTheRowBeside:
    """A row that NumPy reads through the buffer protocol, which masks the next row."""

    def __init__(self, data, beside):
        self.data = data
        self.beside = beside

    def __buffer__(self, _flags):
        self.beside[1] = np.ma.array(999.0, mask=True)
        return memoryview(np.asarray(self.data, dtype=float))


def test_numpy_stacks_the_rows_searched_even_if_reading_another_changes_them():
    beside = [3.0, 4.0]
    grid = Grid(
        [_MasksTheRowBeside([1.0, 2.0], beside), beside], {"y": [0, 1], "x": [0, 1]}
    )

    assert grid.values.tolist() == [[1.0, 2.0], [3.0, 4.0]]


class _DeclinesItsBuffer(_RowsOnSecondPass):
    """Rows that offer the buffer protocol, then decline NumPy's request.

    Given these rows, NumPy would read them entry by entry, a second time.
    """

    def __buffer__(self, _flags):
        raise BufferError("Only a simple buffer is offered.")


class _ShowsOtherValues(_RowsOnSecondPass):
    """Rows that hold an array of values other than their entries, to show NumPy."""

    def __init__(self):
        super().__init__()
        self.shown = np.array([[1.0, 999.0], [3.0, 4.0]])


class _OffersAnInterface(_ShowsOtherValues):
    """Rows that show NumPy other values through the array interface."""

    @property
    def __array_interface__(self):
        return self.shown.__array_interface__


class _OffersAStruct(_ShowsOtherValues):
    """Rows that show NumPy other values through the array interface's C struct."""

    @property
    def __array_struct__(self):
        return self.shown.__array_struct__


class _OffersAnArray(_ShowsOtherValues):
    """Rows that show NumPy other values through __array__."""

    def __array__(self, *_args, **_kwargs):
        return self.shown


class _OffersTwoWays(_DeclinesItsBuffer, _OffersAnArray):
    """Rows that offer the buffer protocol and __array__."""


class _OffersEveryWay(_OffersAnInterface, _OffersTwoWays):
    """Rows that offer the buffer protocol, __array__, and the array interface."""


@pytest.mark.parametrize(
    "make_rows, ways",
    [
        (_DeclinesItsBuffer, "the buffer protocol"),
        (_OffersAnInterface, "the array interface"),
        (_OffersAStruct, "the array interface"),
        (_OffersAnArray, "__array__"),
        (_OffersTwoWays, "the buffer protocol and __array__"),
        (_OffersEveryWay, "the buffer protocol, __array__, and the array interface"),
    ],
)
def test_a_sequence_that_numpy_could_also_read_whole_is_refused(make_rows, ways):
    rows = make_rows()
    with pytest.raises(TypeError) as raised:
        Grid(rows, {"y": [0, 1], "x": [0, 1]})

    assert str(raised.value).startswith(
        f"values is a sequence of type {make_rows.__name__!r} that also offers "
        f"NumPy {ways}, "
    )
    assert rows.passes == 1


# A sequence entry with __array__ is refused before it is read, by
# test_an_entry_that_numpy_converts_is_refused_before_conversion.
@pytest.mark.parametrize(
    "make_rows", [_DeclinesItsBuffer, _OffersAnInterface, _OffersAStruct]
)
def test_a_held_sequence_that_numpy_could_also_read_whole_is_refused(make_rows):
    rows = make_rows()
    with pytest.raises(TypeError) as raised:
        Grid([rows], {"z": [0], "y": [0, 1], "x": [0, 1]})

    assert str(raised.value).startswith(
        f"values holds a sequence of type {make_rows.__name__!r} that also "
        "offers NumPy "
    )
    assert rows.passes == 1


def test_a_buffer_backed_sequence_of_plain_rows_is_refused():
    with pytest.raises(
        TypeError, match=r"of type '_BufferBacked' that also offers NumPy the buffer"
    ):
        Grid(_BufferBacked([[1.0, 2.0], [3.0, 4.0]]), {"y": [0, 1], "x": [0, 1]})


class _EntriesBehind:
    """Entries kept beside the numbers of a subclass of a built-in sequence.

    The subclass declines NumPy's buffer request, so that NumPy would read
    these entries in its place.
    """

    entries: list

    def __buffer__(self, _flags):
        raise BufferError("Only a simple buffer is offered.")

    def __len__(self):
        return len(self.entries)

    def __getitem__(self, index):
        return self.entries[index]

    def __iter__(self):
        return iter(self.entries)


class _EntriesInAnArray(_EntriesBehind, array.array):
    """A subclass of array.array that gives other entries than its numbers."""

    def __new__(cls, entries):
        self = super().__new__(cls, "d")
        self.entries = entries
        return self


class _EntriesInABytearray(_EntriesBehind, bytearray):
    """A subclass of bytearray that gives other entries than its bytes."""

    def __init__(self, entries):
        super().__init__()
        self.entries = entries


_SUBCLASSES_OF_BUILT_IN_SEQUENCES = [_EntriesInAnArray, _EntriesInABytearray]


@pytest.mark.parametrize("make_rows", _SUBCLASSES_OF_BUILT_IN_SEQUENCES)
@pytest.mark.parametrize("nested", [False, True])
def test_a_subclass_of_a_built_in_sequence_is_searched(make_rows, nested):
    rows = make_rows(_masked_and_plain_rows())
    with pytest.raises(TypeError, match="values holds a masked array"):
        if nested:
            Grid([rows], {"z": [0], "y": [0, 1], "x": [0, 1]})
        else:
            Grid(rows, {"y": [0, 1], "x": [0, 1]})


@pytest.mark.parametrize("make_coordinates", _SUBCLASSES_OF_BUILT_IN_SEQUENCES)
def test_coordinates_in_a_subclass_of_a_built_in_sequence_are_searched(
    make_coordinates,
):
    coordinates = make_coordinates([0.0, np.ma.array(999.0, mask=True), 1000.0])
    with pytest.raises(TypeError, match=r"coords\['x'\] holds a masked array"):
        Grid(np.zeros(3), {"x": coordinates})


class _Doubles(array.array):
    """A subclass of array.array that changes nothing."""


class _Bytes(bytearray):
    """A subclass of bytearray that changes nothing."""


@pytest.mark.parametrize(
    "values",
    [
        _EntriesInAnArray([[1.0, 2.0], [3.0, 4.0]]),
        _EntriesInABytearray([[1, 2], [3, 4]]),
        [_EntriesInAnArray([1.0, 2.0]), [3.0, 4.0]],
        [_Doubles("d", [1.0, 2.0]), [3.0, 4.0]],
        [_Bytes([1, 2]), [3, 4]],
    ],
)
def test_a_subclass_of_a_built_in_sequence_of_plain_entries_is_refused(values):
    with pytest.raises(TypeError, match="that also offers NumPy the buffer protocol"):
        Grid(values, {"y": [0, 1], "x": [0, 1]})


@pytest.mark.parametrize(
    "values, coordinates, expected",
    [
        (array.array("d", [1.0, 2.0]), array.array("i", [0, 1]), [1.0, 2.0]),
        (bytearray([1, 2]), bytearray([0, 1]), [1, 2]),
        (
            memoryview(np.array([1.0, 2.0])),
            memoryview(np.array([0.0, 1.0])),
            [1.0, 2.0],
        ),
        (range(1, 3), range(2), [1, 2]),
        ([array.array("d", [1.0, 2.0])], range(2), [[1.0, 2.0]]),
    ],
)
def test_numpy_reads_built_in_sequences_of_numbers_itself(
    values, coordinates, expected
):
    coords = {"x": coordinates}
    if np.ndim(expected) == 2:
        coords = {"y": [0], **coords}
    grid = Grid(values, coords)

    assert grid.values.tolist() == expected
    assert grid.coords["x"].tolist() == [0.0, 1.0]


_NUMBERS_AS_OBJECTS = [
    np.array([1.0, 2.0], dtype=object),
    [None, 1.0],
    [decimal.Decimal("1.5"), decimal.Decimal("2.5")],
    [2**64, 1],
]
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
    assert "numpy.asarray(values, dtype=str) for text" in message


@pytest.mark.parametrize(
    "values, dtype",
    [*((values, float) for values in _NUMBERS_AS_OBJECTS)]
    + [*((values, str) for values in _TEXT_AS_OBJECTS)],
)
def test_the_conversions_that_the_object_dtype_message_shows_work(values, dtype):
    grid = Grid(np.asarray(values, dtype=dtype), {"x": [0, 1]})

    assert grid.values.dtype.kind == ("f" if dtype is float else "U")


class _ReportsFloat(np.ndarray):
    """An array that reports float64 as its dtype, whatever it holds."""

    @property
    def dtype(self):
        return np.dtype(float)


@pytest.mark.parametrize(
    "values, refusal",
    [
        (np.empty(2, dtype=object), "an array of dtype object"),
        (np.zeros(2, dtype=[("dose", float), ("note", object)]), "named fields"),
    ],
)
def test_the_dtype_checked_is_the_dtype_held(values, refusal):
    with pytest.raises(TypeError, match=refusal):
        Grid(values.view(_ReportsFloat), {"x": [0, 1]})


def _released_view():
    view = memoryview(np.array([1.0, 2.0]))
    view.release()
    return view


def test_a_released_memoryview_is_refused_as_numpy_converts_it():
    # NumPy converts a released view to an object, as it does any object
    # without a buffer.
    with pytest.raises(TypeError, match="array of dtype object"):
        Grid([_released_view(), _released_view()], {"x": [0, 1]})
    with pytest.raises(TypeError, match=r"coords\['x'\] must hold real numbers"):
        Grid(np.zeros(1), {"x": _released_view()})


def _masked_row():
    return np.ma.array([1.0, 999.0], mask=[False, True])


# MaskedArray.tofile raises NotImplementedError, which Pylint takes for an
# abstract method.
class _MaskedOfItsOwn(np.ma.MaskedArray):  # pylint: disable=abstract-method
    """A masked array of a class of its own."""


# Python keeps the array that a view was made from, as view.obj, through
# views of views, casts, slices, and read-only views.
@pytest.mark.parametrize(
    "make_view",
    [
        memoryview,
        lambda masked: memoryview(masked).toreadonly(),
        lambda masked: memoryview(memoryview(masked)),
        lambda masked: memoryview(masked).cast("B").cast("d"),
        lambda masked: memoryview(masked)[:],
        lambda masked: memoryview(masked.view(_MaskedOfItsOwn)),
        lambda masked: memoryview(np.ma.array(masked.data, mask=False)),
    ],
)
def test_a_memoryview_of_a_masked_array_is_refused(make_view):
    with pytest.raises(TypeError) as raised:
        Grid(make_view(_masked_row()), {"x": [0, 1]})

    message = str(raised.value)
    assert message.startswith("values is a memoryview of a masked array, ")
    assert (
        "Make the view from the array with its masked points filled, such as "
        "from array.filled(numpy.nan) for floating-point values, or from "
        "numpy.ma.getdata(array) if nothing in it is masked." in message
    )


@pytest.mark.parametrize(
    "values, coords",
    [
        ([memoryview(_masked_row()), [3.0, 4.0]], {"y": [0, 1], "x": [0, 1]}),
        (([memoryview(_masked_row())],), {"z": [0], "y": [0], "x": [0, 1]}),
    ],
)
def test_a_held_memoryview_of_a_masked_array_is_refused(values, coords):
    with pytest.raises(
        TypeError,
        match=r"^values holds a memoryview of a masked array, .* Make the view from",
    ):
        Grid(values, coords)


def test_coordinates_in_a_memoryview_of_a_masked_array_are_refused():
    masked = np.ma.array([0.0, 10.0, 20.0], mask=[False, True, False])

    with pytest.raises(TypeError) as raised:
        Grid(np.zeros(3), {"x": memoryview(masked)})

    message = str(raised.value)
    assert message.startswith("coords['x'] is a memoryview of a masked array, ")
    assert message.endswith(
        "Coordinates need a value at every point. Make the view from "
        "numpy.ma.getdata(array) if nothing in the array is masked."
    )


def test_a_memoryview_of_a_masked_array_s_plain_values_is_accepted():
    masked = np.ma.array([1.0, 2.0], mask=False)
    grid = Grid(
        memoryview(np.ma.getdata(masked)),
        {"x": memoryview(np.ma.getdata(np.ma.array([0.0, 1.0])))},
    )

    assert grid.values.tolist() == [1.0, 2.0]
    assert grid.coords["x"].tolist() == [0.0, 1.0]


def test_a_sequence_deeper_than_numpy_allows_is_refused():
    values = 1.0
    for _ in range(65):
        values = [values]

    with pytest.raises(ValueError, match="more than 64"):
        Grid(values, {f"d{number}": [0] for number in range(65)})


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
    ):
        Grid(values, {"x": coordinates})

    grid = Grid(np.ma.getdata(values), {"x": np.ma.getdata(coordinates)})
    assert grid.coords["x"].tolist() == [0.0, 1.0]
