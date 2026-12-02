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

"""What ``convert_points`` accepts as points, and what it refuses.

Points are a NumPy array, or a sequence (a list, a tuple, or another
sequence, as Python's glossary defines one) of real numbers, of NumPy arrays,
or of such sequences. np.asarray would turn some other inputs into plausible but wrong
numbers: the data beneath a mask, a bool among numbers as 0 or 1, a bytearray as
character codes, and a duration as its count of units. An array-like other
than a NumPy array, such as a pandas DataFrame or an object with
``__array__``, can expose its values to NumPy in ways that drop a mask, so
it is refused, and the caller converts it. The expected coordinates follow
the note to DICOM PS3.3 C.8.8, (X, Y, Z) of DICOM patient equals
(X, -Z, Y) of IEC patient.
"""

import array
import collections
import collections.abc
import datetime
import decimal
import enum
import fractions
import io
import math
import pickle
import sys
import warnings

from pymedphys._imports import numpy as np
from pymedphys._imports import pytest

from pymedphys.coordinate_systems import DICOM_PATIENT, IEC_PATIENT, convert_points

# Two points and their IEC patient coordinates.
TWO_POINTS = [[1.0, 2.0, 3.0], [4.0, 5.0, 6.0]]
TWO_POINTS_IN_IEC_PATIENT = [[1.0, 3.0, -2.0], [4.0, 6.0, -5.0]]


class _ArrayLike:
    """An array-like, not an ndarray, that gives NumPy the array it holds."""

    def __init__(self, values):
        self.values = values

    def __array__(self, dtype=None, copy=None):
        del dtype, copy  # As an adapter may: the array is given as it is.
        return self.values


class _ArrayInterface:
    """An object that exposes an array through __array_interface__ only."""

    def __init__(self, values):
        self.values = values  # Kept alive while NumPy reads its memory.
        self.__array_interface__ = values.__array_interface__


class _Proxy:
    """A proxy that forwards every attribute to the object it wraps."""

    def __init__(self, target):
        self._target = target

    def __getattr__(self, name):
        return getattr(self._target, name)


class _SlotProxy:
    """A proxy with __slots__, so no instance __dict__, that forwards too."""

    __slots__ = ("_target",)

    def __init__(self, target):
        self._target = target

    def __getattr__(self, name):
        return getattr(self._target, name)


class _LazyRows(collections.abc.Sequence):
    """A sequence that builds a new view of each nested list when indexed."""

    def __init__(self, data):
        self._data = data

    def __len__(self):
        return len(self._data)

    def __getitem__(self, index):
        value = self._data[index]
        return _LazyRows(value) if isinstance(value, list) else value


class _ChangesOnItsSecondRead(collections.abc.Sequence):
    """A sequence whose items change from its second read on.

    So might a view of data that is refreshed between two reads. A read
    starts at the first item.
    """

    def __init__(self, first, later):
        self._first = first
        self._later = later
        self.reads = 0

    def __len__(self):
        return len(self._first)

    def __getitem__(self, index):
        if index == 0:
            self.reads += 1
        return (self._first if self.reads <= 1 else self._later)[index]


class _ActsOnItsFirstRead(collections.abc.Sequence):
    """A sequence that calls ``action`` when its first item is first read."""

    def __init__(self, items, action):
        self._items = items
        self._action = action

    def __len__(self):
        return len(self._items)

    def __getitem__(self, index):
        if index == 0 and self._action is not None:
            action, self._action = self._action, None
            action()
        return self._items[index]


class _IntegerName(enum.IntEnum):
    ONE = 1
    FOUR = 4


class _ListWithABuffer(list):
    """A list that also exposes a buffer, which NumPy reads in its place."""

    def __buffer__(self, flags):
        del flags  # The buffer is given as it is.
        return memoryview(np.array([7.0, 8.0, 9.0]))


class _ListWithAnArray(list):
    """A list that also gives NumPy an array, which NumPy reads in its place."""

    def __array__(self, dtype=None, copy=None):
        del dtype, copy  # As an adapter may: the array is given as it is.
        return _masked_point(180.0)


class _Vec3:
    """A sequence by its protocol alone, not registered as one."""

    def __init__(self, *values):
        self._values = values

    def __len__(self):
        return len(self._values)

    def __getitem__(self, index):
        return self._values[index]


class _Float64Subclass(np.float64):
    """A NumPy float subclass, which NumPy reads as the number."""


class _Int64Subclass(np.int64):
    """A NumPy integer subclass, which NumPy reads as the number."""


class _FloatWithAnArray(float):
    """A float that also has __array__, which NumPy ignores for a number."""

    def __array__(self, dtype=None, copy=None):
        del dtype, copy  # As an adapter may: the array is given as it is.
        return np.array(99.0)


class _ArrayModuleSubclass(array.array):
    """A subclass of array.array, whose buffer NumPy reads as its items."""


class _TenthsOfMm(array.array):
    """An array.array of integer tenths of a mm that gives its items in mm.

    NumPy reads its buffer, the tenths, not the items that iterating it gives.
    """

    def __new__(cls, mm):
        return super().__new__(cls, "i", [round(value * 10) for value in mm])

    def __getitem__(self, index):
        return super().__getitem__(index) / 10

    def __iter__(self):
        return (value / 10 for value in super().__iter__())


class _ListWithAHiddenBuffer(list):
    """A list whose buffer is hidden from attribute lookup, but not from NumPy."""

    def __buffer__(self, flags):
        del flags  # The buffer is given as it is.
        return memoryview(np.array([True, False, True]))

    def __getattribute__(self, name):
        if name == "__buffer__":
            raise AttributeError(name)
        return super().__getattribute__(name)


def _masked_point(hidden):
    # [1, --, 3], with ``hidden`` beneath the mask.
    return np.ma.array([1.0, hidden, 3.0], mask=[False, True, False])


def _longdouble_is_wider_than_float64():
    with np.errstate(over="ignore"):
        return bool(np.isfinite(np.longdouble(sys.float_info.max) * 4))


class TestPointInputs:
    @pytest.mark.parametrize("value", [math.nan, math.inf, -math.inf])
    def test_non_finite_points_are_refused(self, value):
        points = np.zeros((2, 3))
        points[1, 2] = value
        with pytest.raises(ValueError, match="finite"):
            convert_points(points, DICOM_PATIENT, IEC_PATIENT)

    @pytest.mark.parametrize(
        "points",
        [
            np.zeros(3, dtype=bool),
            np.zeros(3, dtype=complex),
            np.array(["1", "2", "3"]),
            np.array([1.0, 2.0, None], dtype=object),
            # NumPy counts timedelta64 among its integer types.
            np.array([1, 2, 3], dtype="m8[ns]"),
            np.array([1, "NaT", 3], dtype="m8[ns]"),
            np.array([1, 2, 3], dtype="M8[ns]"),
            [np.timedelta64(1, "ns")] * 3,
            [1.0, 2.0, 3j],
            [1.0, 2.0, "3"],
            [1.0, 2.0, None],
        ],
        ids=[
            "bool",
            "complex",
            "str",
            "object",
            "duration",
            "NaT",
            "date",
            "durations-in-a-list",
            "complex-in-a-list",
            "text-in-a-list",
            "none-in-a-list",
        ],
    )
    def test_points_must_be_real_numbers(self, points):
        with pytest.raises(TypeError, match="real numbers"):
            convert_points(points, DICOM_PATIENT, IEC_PATIENT)

    @pytest.mark.parametrize(
        "points",
        [
            [True, 2.0, 3.0],
            [[1.0, 2.0, 3.0], [0.0, False, 0.0]],
            (np.True_, 2, 3),
            [np.array([1.0, 2.0, 3.0]), np.array([True, False, True])],
            # A 0-d bool array, such as np.squeeze(np.array([True])) gives.
            [np.array(True), 2.0, 3.0],
            [[1.0, 2.0, 3.0], [np.array(False), 5.0, 6.0]],
        ],
        ids=[
            "in-a-list",
            "in-a-nested-list",
            "numpy-bool-in-a-tuple",
            "bool-array",
            "0d-bool-array",
            "0d-bool-array-nested",
        ],
    )
    def test_a_bool_among_numbers_is_refused(self, points):
        # NumPy reads a bool among numbers as 0 or 1, which would give a
        # plausible but wrong point.
        with pytest.raises(TypeError, match="bool"):
            convert_points(points, DICOM_PATIENT, IEC_PATIENT)

    @pytest.mark.parametrize("dtype", [np.uint8, np.uint16, np.uint64, np.int8])
    def test_integers_of_any_width_are_accepted(self, dtype):
        converted = convert_points(
            np.array([[1, 2, 3]], dtype=dtype), DICOM_PATIENT, IEC_PATIENT
        )
        np.testing.assert_array_equal(converted, [[1.0, 3.0, -2.0]])

    @pytest.mark.parametrize(
        "points",
        [bytearray(b"123"), [bytearray(b"123")], (b"123",), [1.0, 2.0, b"3"]],
        ids=["bytearray", "bytearray-in-a-list", "bytes-in-a-tuple", "bytes-item"],
    )
    def test_bytes_are_refused(self, points):
        # NumPy reads a bytearray as its character codes: b"123" would be the
        # point (49, 50, 51).
        with pytest.raises(TypeError, match="bytes"):
            convert_points(points, DICOM_PATIENT, IEC_PATIENT)

    @pytest.mark.parametrize(
        "points",
        [
            # Array-likes and buffers, whatever their values.
            _ArrayLike(np.array(TWO_POINTS)),
            [_ArrayLike(np.array([1.0, 2.0, 3.0])), [4.0, 5.0, 6.0]],
            [_ArrayInterface(np.array([1, 2, 3])), (4, 5, 6)],
            memoryview(np.array(TWO_POINTS)),
            [memoryview(np.array([1.0, 2.0, 3.0])), [4.0, 5.0, 6.0]],
            # Each of these would give a plausible but wrong point.
            _ArrayLike(_masked_point(180.0)),
            _ArrayLike(_masked_point(-42.0)),
            [_ArrayLike(_masked_point(180.0)), [4.0, 5.0, 6.0]],
            _Proxy(_masked_point(180.0)),
            [_Proxy(_masked_point(180.0))],
            _SlotProxy(_ArrayLike(_masked_point(180.0))),
            memoryview(_masked_point(180.0)),
            [_ArrayLike(np.array([True, False, True])), [2.0, 4.0, 6.0]],
            [memoryview(np.array([True, False, True])), [2.0, 4.0, 6.0]],
            [_ArrayInterface(np.array([True, False, True])), [2.0, 4.0, 6.0]],
            memoryview(b"123"),
            [memoryview(bytearray(b"123")), [1.0, 2.0, 3.0]],
            io.BytesIO(b"123").getbuffer(),
            pickle.PickleBuffer(b"123"),
            # NumPy reads a mapping as an object, or its keys as numbers.
            {0: 12.5, 1: -3.0, 2: 40.0},
            collections.UserDict({0: 12.5, 1: -3.0, 2: 40.0}),
            collections.ChainMap({0: 10.0, 1: 20.0, 2: 30.0}),
            [[1.0, 2.0, 3.0], collections.UserDict({True: 9.0, False: 9.0, 2: 9.0})],
            {1.0, 2.0, 3.0},
            # NumPy reads (7, 8, 9) from the buffer, not the list's items.
            _ListWithABuffer([1.0, 2.0, 3.0]),
            [_ListWithABuffer([1.0, 2.0, 3.0])],
            # NumPy reads (1, 180, 3) from __array__, and drops the mask.
            _ListWithAnArray([1.0, 2.0, 3.0]),
            [[4.0, 5.0, 6.0], _ListWithAnArray([1.0, 2.0, 3.0])],
            # NumPy reads (1, 0, 1) from the buffer.
            [[1.0, 2.0, 3.0], _ListWithAHiddenBuffer([4.0, 5.0, 6.0])],
            # NumPy reads (100, -200, 300), the tenths, from the buffer.
            _TenthsOfMm([10.0, -20.0, 30.0]),
            [[1.0, 2.0, 3.0], _TenthsOfMm([10.0, -20.0, 30.0])],
        ],
        ids=[
            "array-like",
            "array-like-beside-a-row",
            "array-interface-beside-a-row",
            "memoryview",
            "memoryview-beside-a-row",
            "array-like-hiding-180",
            "array-like-hiding-minus-42",
            "masked-array-like-in-a-list",
            "proxy-of-a-masked-array",
            "proxy-in-a-list",
            "slotted-proxy",
            "memoryview-of-a-masked-array",
            "bool-array-like-beside-a-row",
            "bool-buffer-beside-a-row",
            "bool-array-interface-beside-a-row",
            "memoryview-of-bytes",
            "memoryview-of-a-bytearray-beside-a-row",
            "bytes-io-buffer",
            "pickle-buffer",
            "dict",
            "user-dict",
            "chain-map",
            "mapping-with-bool-keys-beside-a-row",
            "set",
            "list-with-a-buffer",
            "list-with-a-buffer-in-a-list",
            "list-with-an-array",
            "list-with-an-array-in-a-list",
            "list-with-a-hidden-buffer",
            "array-module-subclass-read-differently",
            "array-module-subclass-read-differently-in-a-list",
        ],
    )
    def test_other_containers_and_array_likes_are_refused(self, points):
        with pytest.raises(TypeError, match="NumPy array"):
            convert_points(points, DICOM_PATIENT, IEC_PATIENT)

    def test_a_list_that_holds_itself_is_refused(self):
        points: list[object] = [1.0, 2.0]
        points.append(points)
        points.append(points)
        with pytest.raises(ValueError, match="within itself"):
            convert_points(points, DICOM_PATIENT, IEC_PATIENT)

    def test_a_row_used_twice_is_accepted(self):
        row = [1.0, 2.0, 3.0]
        converted = convert_points([row, row], DICOM_PATIENT, IEC_PATIENT)
        np.testing.assert_array_equal(converted, [[1.0, 3.0, -2.0]] * 2)

    @pytest.mark.parametrize(
        "hidden",
        [_masked_point(180.0), np.array([True, False, True])],
        ids=["masked", "bool"],
    )
    def test_rows_built_afresh_on_each_access_are_all_searched(self, hidden):
        # Each view is made when indexed and freed after, so its memory, and
        # so its id, can be reused by the next one.
        points = _LazyRows([[[[[1.0, 2.0, 3.0]], [hidden]]]])
        with pytest.raises((TypeError, ValueError), match="masked|bool"):
            convert_points(points, DICOM_PATIENT, IEC_PATIENT)

    @pytest.mark.parametrize(
        "changed",
        [_masked_point(180.0), [1.0, True, 3.0]],
        ids=["masked", "bool"],
    )
    @pytest.mark.parametrize("where", ["points", "row"])
    def test_the_values_searched_are_the_values_converted(self, changed, where):
        # Read again, the sequence would give a row that is refused: a masked
        # row with 180 beneath its mask, a masked element, or a bool that
        # NumPy reads as 1.
        if where == "points":
            sequence = _ChangesOnItsSecondRead([[1.0, 2.0, 3.0]], [changed])
            points = sequence
        else:
            sequence = _ChangesOnItsSecondRead([1.0, 2.0, 3.0], changed)
            points = [sequence]
        converted = convert_points(points, DICOM_PATIENT, IEC_PATIENT)
        np.testing.assert_array_equal(converted, [[1.0, 3.0, -2.0]])
        assert sequence.reads == 1

    def test_an_array_masked_after_it_was_searched_is_refused(self):
        # The second row, read after the first was searched, masks it.
        row = np.ma.array([1.0, 180.0, 3.0], mask=[False, False, False])

        def mask_the_first_row():
            row[1] = np.ma.masked

        points = [row, _ActsOnItsFirstRead([4.0, 5.0, 6.0], mask_the_first_row)]
        with pytest.raises(ValueError, match="masked"):
            convert_points(points, DICOM_PATIENT, IEC_PATIENT)

    @pytest.mark.skipif(
        not _longdouble_is_wider_than_float64(),
        reason="longdouble is no wider than float64 here",
    )
    def test_a_finite_value_beyond_float64_is_named_as_such(self):
        points = np.array([1.0, 2.0, 3.0], dtype=np.longdouble)
        points[1] = np.longdouble(sys.float_info.max) * 4
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            with pytest.raises(ValueError, match="range of a float64"):
                convert_points(points, DICOM_PATIENT, IEC_PATIENT)

    def test_a_structured_array_is_refused_by_its_dtype(self):
        dtype = [("x", float), ("y", float), ("z", float)]
        masked = np.ma.array(np.zeros(2, dtype=dtype))
        with pytest.raises(TypeError, match="structured_to_unstructured"):
            convert_points(masked, DICOM_PATIENT, IEC_PATIENT)

    @pytest.mark.parametrize(
        "points",
        [
            [[1, 2.0, np.float32(3.0)], (np.int64(4), 5, 6.0)],
            collections.deque([(1.0, 2.0, 3.0), collections.UserList([4, 5, 6])]),
            [np.array([1.0, 2.0, 3.0]), [4.0, 5.0, 6.0]],
            [[np.array(1.0), 2.0, 3.0], [4.0, np.float16(5.0), np.uint64(6)]],
            [array.array("d", [1.0, 2.0, 3.0]), array.array("b", [4, 5, 6])],
            [_ArrayModuleSubclass("f", [1.0, 2.0, 3.0]), array.array("Q", [4, 5, 6])],
            [
                [_FloatWithAnArray(1.0), _Int64Subclass(2), 3],
                [4, _Float64Subclass(5), 6],
            ],
            [_Vec3(1, 2, 3), _Vec3(4.0, 5.0, 6.0)],
            [range(1, 4), range(4, 7)],
            [[_IntegerName.ONE, 2, 3], [_IntegerName.FOUR, 5, 6]],
            _LazyRows(TWO_POINTS),
        ],
        ids=[
            "lists-and-tuples",
            "deque-and-user-list",
            "array-rows",
            "numpy-scalars-and-0d-arrays",
            "arrays-of-the-array-module",
            "a-subclass-of-the-array-module-array",
            "subclasses-of-numbers",
            "a-sequence-by-its-protocol",
            "ranges",
            "int-enum-members",
            "a-sequence-type",
        ],
    )
    def test_sequences_of_numbers_are_accepted(self, points):
        converted = convert_points(points, DICOM_PATIENT, IEC_PATIENT)
        np.testing.assert_array_equal(converted, TWO_POINTS_IN_IEC_PATIENT)

    @pytest.mark.parametrize(
        "points",
        [
            np.ma.array([1.0, 2.0, 3.0], mask=[False, True, False]),
            np.ma.array([[1, 2, 3], [4, 5, 6]], mask=[[0, 0, 0], [0, 0, 1]]),
            [np.ma.array([1.0, 2.0, 3.0], mask=[False, True, False])],
            [[np.ma.array([1.0, 2.0, 3.0], mask=[True, False, False])]],
            [1.0, np.ma.masked, 3.0],
            (np.ma.array([1.0, 2.0, 3.0], mask=[False, True, False]),),
            (1.0, np.ma.masked, 3.0),
            collections.deque([np.ma.array([1.0, 2.0, 3.0], mask=[0, 1, 0])]),
            collections.UserList([np.ma.array([1.0, 2.0, 3.0], mask=[0, 1, 0])]),
            [collections.deque([np.ma.array([1.0, 2.0, 3.0], mask=[1, 0, 0])])],
        ],
        ids=[
            "array",
            "2d-array",
            "in-a-list",
            "in-a-nested-list",
            "masked-constant",
            "in-a-tuple",
            "masked-constant-in-a-tuple",
            "in-a-deque",
            "in-a-user-list",
            "in-a-deque-in-a-list",
        ],
    )
    def test_masked_values_are_refused(self, points):
        # NumPy gives the data beneath a masked array's mask, a plausible but
        # wrong coordinate, and turns the masked constant into NaN with a
        # warning. Either way the error should name the mask.
        with pytest.raises(ValueError, match="masked"):
            convert_points(points, DICOM_PATIENT, IEC_PATIENT)

    @pytest.mark.parametrize(
        "points",
        [
            np.ma.array(TWO_POINTS),
            # An explicit mask that masks nothing, as masked_invalid gives.
            np.ma.masked_invalid(np.array(TWO_POINTS)),
            [np.ma.array([1.0, 2.0, 3.0], mask=[0, 0, 0]), (4.0, 5.0, 6.0)],
        ],
        ids=["no-mask", "all-false-mask", "in-a-list"],
    )
    def test_masked_values_with_nothing_masked_are_accepted(self, points):
        converted = convert_points(points, DICOM_PATIENT, IEC_PATIENT)
        # Exactly an ndarray: a MaskedArray is a subclass, so isinstance
        # would not show that the mask was dropped.
        # pylint: disable-next = unidiomatic-typecheck
        assert type(converted) is np.ndarray
        np.testing.assert_array_equal(converted, TWO_POINTS_IN_IEC_PATIENT)


class TestRefusalMessages:
    """Each refusal names what was refused and, where it can, how to convert it."""

    @pytest.mark.parametrize("nullable", [False, True], ids=["numpy", "nullable"])
    def test_a_dataframe_is_refused_with_how_to_convert_it(self, nullable):
        pd = pytest.importorskip("pandas")
        frame = pd.DataFrame(TWO_POINTS, columns=["x", "y", "z"])
        if nullable:
            frame = frame.convert_dtypes()  # Gives an object array to NumPy.
        with pytest.raises(TypeError, match=r"DataFrame.*\.to_numpy\(dtype=float\)"):
            convert_points(frame, DICOM_PATIENT, IEC_PATIENT)
        converted = convert_points(
            frame.to_numpy(dtype=float), DICOM_PATIENT, IEC_PATIENT
        )
        np.testing.assert_array_equal(converted, TWO_POINTS_IN_IEC_PATIENT)

    @pytest.mark.parametrize(
        "points",
        [
            [decimal.Decimal("1.5"), 2.0, 3.0],
            [[1.0, 2.0, 3.0], [fractions.Fraction(9, 2), 5.0, 6.0]],
        ],
        ids=["decimal", "fraction"],
    )
    def test_other_numbers_are_refused_with_how_to_convert_them(self, points):
        # NumPy would hold them as objects.
        with pytest.raises(TypeError, match=r"real numbers.*float\(\)"):
            convert_points(points, DICOM_PATIENT, IEC_PATIENT)

    @pytest.mark.parametrize(
        "points",
        [
            np.array([decimal.Decimal("1.5"), 2.0, 3.0], dtype=object),
            [np.array([1.0, 2.0, 3.0], dtype=object)],
            [2**64, 0, 0],
        ],
        ids=["object-array", "object-array-in-a-list", "integer-beyond-64-bits"],
    )
    def test_an_object_array_is_refused_with_how_to_convert_it(self, points):
        # Python integers beyond the range of NumPy's integer types also make
        # an object array, and no coordinate in millimetres needs them.
        with pytest.raises(
            TypeError, match=r"dtype object.*asarray\(points, dtype=float\)"
        ):
            convert_points(points, DICOM_PATIENT, IEC_PATIENT)
        # As the message advises.
        converted = convert_points(
            np.asarray(points, dtype=float), DICOM_PATIENT, IEC_PATIENT
        )
        assert converted.dtype == np.float64

    @pytest.mark.parametrize(
        "points",
        [[1.0, 2.0, object()], [[1.0, 2.0, datetime.timedelta(days=1)]]],
        ids=["object", "timedelta"],
    )
    def test_a_value_that_is_not_a_number_is_named(self, points):
        with pytest.raises(TypeError, match=r"real numbers.*, not (object|timedelta) "):
            convert_points(points, DICOM_PATIENT, IEC_PATIENT)

    def test_a_mapping_by_its_keys_is_refused(self):
        # As dict() reads it, such as a pandas DataFrame or a pydicom Dataset.
        class Keyed(_Vec3):
            def keys(self):
                return range(len(self))

        with pytest.raises(TypeError, match="NumPy array.*not Keyed"):
            convert_points(Keyed(1.0, 2.0, 3.0), DICOM_PATIENT, IEC_PATIENT)

    @pytest.mark.parametrize(
        "points",
        [
            collections.UserString("123"),
            [[1.0, 2.0, 3.0], collections.UserString("456")],
        ],
        ids=["user-string", "user-string-in-a-list"],
    )
    def test_text_is_refused_as_text(self, points):
        with pytest.raises(
            TypeError,
            match="real numbers, as integers or floating-point numbers, not UserString",
        ):
            convert_points(points, DICOM_PATIENT, IEC_PATIENT)
