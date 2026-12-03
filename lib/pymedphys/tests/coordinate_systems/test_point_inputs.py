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

Points are a NumPy array (a numpy.ndarray, a numpy.memmap, or a
numpy.ma.MaskedArray), or a list or a tuple of real numbers of Python's or
NumPy's own types, of such arrays, or of such lists or tuples. np.asarray
would turn some other inputs into plausible but wrong numbers: the data
beneath a mask, a bool among numbers as 0 or 1, a bytearray as character
codes, and a duration as its count of units. Anything else is refused:
another sequence can give other values each time it is read, a subclass of a
number can run code while NumPy converts it, and an array-like such as a
pandas DataFrame can expose its values to NumPy in ways that drop a mask. The
refusal asks the caller to find which of their data gives each point's x, y,
and z, as a structured array's fields or a DataFrame's columns may be stored
in another order. The expected coordinates follow the note to DICOM PS3.3
C.8.8, (X, Y, Z) of DICOM patient equals (X, -Z, Y) of IEC patient.
"""

# The inputs below share the helper classes defined before their tests, so
# they stay in one module.
# pylint: disable = too-many-lines

import array
import collections
import collections.abc
import datetime
import decimal
import enum
import fractions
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
# The advice that ends each refusal of a container or an array-like: which of
# the caller's data gives each coordinate is the caller's to know.
_ASSEMBLE = (
    r"Find which of your data gives each point's x, y, and z in mm, by name "
    r"where it names them, deal with any masked or missing values, and give "
    r"them in that order, as floats or as a NumPy array of floats\.$"
)
# Why a masked array whose mask is not as numpy.ma keeps it is refused.
_NOT_A_BOOL_MASK = (
    r"mask is not a NumPy array of bools of its shape, as which of its values "
    r"are masked is then not known\. " + _ASSEMBLE
)
# Why a masked array whose namespace or mask is not as numpy.ma keeps it is
# refused.
_UNKNOWN_MASK = (
    r"as which of its entries numpy\.ma reads as the mask, or as the class "
    r"that it holds, is then not known\. "
)
# Ways of making an array that keep the order in which a container holds them.
_RECIPES = ("asarray", "structured_to_unstructured", "to_numpy", "list(")
# The DICOM patient point (10, -20, 30) mm, and the same point in IEC patient.
_POINT = (10.0, -20.0, 30.0)
_POINT_IN_IEC_PATIENT = [[10.0, 30.0, 20.0]]
_FIELDS_IN_REVERSE = [("z", float), ("y", float), ("x", float)]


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


class _IntegerName(enum.IntEnum):
    ONE = 1
    FOUR = 4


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


_Point = collections.namedtuple("_Point", "x y z")


class _Float64Subclass(np.float64):
    """A NumPy float subclass, which NumPy reads as the number."""


class _Int64Subclass(np.int64):
    """A NumPy integer subclass, which NumPy reads as the number."""


class _FloatWithAnArray(float):
    """A float that also has __array__, which NumPy ignores for a number."""

    def __array__(self, dtype=None, copy=None):
        del dtype, copy  # As an adapter may: the array is given as it is.
        return np.array(99.0)


class _ReusedRows(collections.abc.Sequence):
    """A sequence that fills one buffer for each row it gives, and gives that."""

    def __init__(self, rows):
        self._rows = rows
        self._buffer = np.empty(3)

    def __len__(self):
        return len(self._rows)

    # Gives its one buffer, an array, for each row.
    def __getitem__(self, index):  # pyright: ignore[reportIncompatibleMethodOverride]
        self._buffer[...] = self._rows[index]
        return self._buffer


class _Millimetres(np.ndarray):
    """A subclass of ndarray, such as a units library may give."""


class _MaskedMillimetres(np.ma.MaskedArray):  # pylint: disable=abstract-method
    """A subclass of MaskedArray."""


def _masked_point(hidden):
    # [1, --, 3], with ``hidden`` beneath the mask.
    return np.ma.array([1.0, hidden, 3.0], mask=[False, True, False])


class _RaisesWhenRead:
    """An object whose attributes each raise when read, as a property may.

    Such as a geometry whose __array_interface__ raises NotImplementedError.
    """

    reads: list[str] = []

    def __getattribute__(self, name):
        _RaisesWhenRead.reads.append(name)
        raise NotImplementedError(f"{name} is not available")


class _RecordsItsLookups(type):
    """A metaclass that raises on any use of its classes, once armed.

    Looking up an attribute of the class, hashing it, or comparing it, as an
    abstract base class's issubclass does, each raise.
    """

    armed = False
    lookups: list[str] = []

    def __getattribute__(cls, name):
        if _RecordsItsLookups.armed:
            _RecordsItsLookups.lookups.append(name)
            raise RuntimeError(f"{name} looked up")
        return super().__getattribute__(name)

    def __hash__(cls):
        if _RecordsItsLookups.armed:
            _RecordsItsLookups.lookups.append("__hash__")
            raise RuntimeError("hashed")
        return type.__hash__(cls)

    def __eq__(cls, other):
        if _RecordsItsLookups.armed:
            _RecordsItsLookups.lookups.append("__eq__")
            raise RuntimeError("compared")
        return type.__eq__(cls, other)


class _Unfamiliar(metaclass=_RecordsItsLookups):
    """A class whose metaclass raises on any lookup of its attributes."""

    @property
    def __array_interface__(self):
        raise NotImplementedError("not an array")


class _HostileName(str):
    """A type's name that raises when it is formatted."""

    formatted: list[str] = []

    def __format__(self, spec):  # pylint: disable = invalid-format-returned
        _HostileName.formatted.append(spec)
        raise RuntimeError("formatted")


_NamedHostilely = type(_HostileName("_NamedHostilely"), (), {})


class _LiesAboutItsMask(dict):
    """An instance namespace whose own methods say that nothing is masked."""

    calls: list[str] = []

    def get(self, key, default=None):
        _LiesAboutItsMask.calls.append("get")
        return np.ma.nomask if key == "_mask" else dict.get(self, key, default)

    def __getitem__(self, key):
        _LiesAboutItsMask.calls.append("__getitem__")
        return np.ma.nomask if key == "_mask" else dict.__getitem__(self, key)

    def __contains__(self, key):
        _LiesAboutItsMask.calls.append("__contains__")
        return key != "_mask" and dict.__contains__(self, key)

    def __iter__(self):
        _LiesAboutItsMask.calls.append("__iter__")
        return (key for key in dict.__iter__(self) if key != "_mask")

    def keys(self):  # pyright: ignore[reportIncompatibleMethodOverride]
        _LiesAboutItsMask.calls.append("keys")
        return [key for key in dict.keys(self) if key != "_mask"]

    def items(self):  # pyright: ignore[reportIncompatibleMethodOverride]
        _LiesAboutItsMask.calls.append("items")
        return [(key, value) for key, value in dict.items(self) if key != "_mask"]

    def values(self):  # pyright: ignore[reportIncompatibleMethodOverride]
        _LiesAboutItsMask.calls.append("values")
        return [value for key, value in dict.items(self) if key != "_mask"]


class _MaskKey(str):
    """A key with the text of a masked array's _mask, which attribute lookup finds."""


class _MaskKeyHashedApart(str):
    """A key with the text of _mask that a dict keeps apart from the name."""

    def __hash__(self):
        return 0


class _MatchesAnyName(str):
    """A namespace key that says that it equals any name."""

    def __eq__(self, other):
        return True

    __hash__ = str.__hash__


class _NameOfTheMask:
    """A key that is not a str, which a dict finds as the name _mask."""

    compared: list[object] = []

    def __hash__(self):
        return hash("_mask")

    def __eq__(self, other):
        _NameOfTheMask.compared.append(other)
        return other == "_mask"


class _ArrayRaisesWhenRead(np.ndarray):
    """A subclass of ndarray whose attributes each raise when read."""

    reads: list[str] = []

    def __getattribute__(self, name):
        _ArrayRaisesWhenRead.reads.append(name)
        raise NotImplementedError(f"{name} is not available")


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
            np.array([[True, False, True]]),
        ],
        ids=[
            "in-a-list",
            "in-a-nested-list",
            "numpy-bool-in-a-tuple",
            "bool-array",
            "0d-bool-array",
            "0d-bool-array-nested",
            "bool-array-alone",
        ],
    )
    def test_a_bool_among_numbers_is_refused(self, points):
        # NumPy reads a bool among numbers as 0 or 1, which would give a
        # plausible but wrong point.
        with pytest.raises(
            TypeError, match=r"not bools, which would be read as 0 or 1\. " + _ASSEMBLE
        ):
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
        with pytest.raises(TypeError, match=r"not byte(s|array)\b"):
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
            [_ArrayLike(_masked_point(180.0)), [4.0, 5.0, 6.0]],
            _Proxy(_masked_point(180.0)),
            [_Proxy(_masked_point(180.0))],
            memoryview(_masked_point(180.0)),
            [_ArrayLike(np.array([True, False, True])), [2.0, 4.0, 6.0]],
            # NumPy reads a mapping as an object, or its keys as numbers.
            {0: 12.5, 1: -3.0, 2: 40.0},
            collections.UserDict({0: 12.5, 1: -3.0, 2: 40.0}),
            {1.0, 2.0, 3.0},
            # NumPy reads (1, 180, 3) from __array__, and drops the mask.
            _ListWithAnArray([1.0, 2.0, 3.0]),
            [[4.0, 5.0, 6.0], _ListWithAnArray([1.0, 2.0, 3.0])],
        ],
        ids=[
            "array-like",
            "array-like-beside-a-row",
            "array-interface-beside-a-row",
            "memoryview",
            "memoryview-beside-a-row",
            "array-like-hiding-180",
            "masked-array-like-in-a-list",
            "proxy-of-a-masked-array",
            "proxy-in-a-list",
            "memoryview-of-a-masked-array",
            "bool-array-like-beside-a-row",
            "dict",
            "user-dict",
            "set",
            "list-with-an-array",
            "list-with-an-array-in-a-list",
        ],
    )
    def test_other_containers_and_array_likes_are_refused(self, points):
        with pytest.raises(TypeError, match="NumPy array"):
            convert_points(points, DICOM_PATIENT, IEC_PATIENT)

    @pytest.mark.parametrize(
        "points",
        [
            _ReusedRows(TWO_POINTS),
            [_ReusedRows(TWO_POINTS)],
            _ChangesOnItsSecondRead(TWO_POINTS, [_masked_point(180.0)] * 2),
            [_ChangesOnItsSecondRead([1.0, 2.0, 3.0], [1.0, True, 3.0])],
        ],
        ids=[
            "reused-buffer",
            "reused-buffer-in-a-list",
            "masked-when-read-again",
            "bool-when-read-again",
        ],
    )
    def test_a_sequence_that_gives_other_values_when_read_is_refused(self, points):
        # A sequence that fills one buffer for each row would give the last
        # row in place of each; one read again could give a masked value or
        # a bool. Only lists and tuples, whose items do not change as they
        # are read, are accepted.
        with pytest.raises(TypeError, match="list or a tuple"):
            convert_points(points, DICOM_PATIENT, IEC_PATIENT)

    def test_no_code_of_the_points_runs_while_they_are_converted(self):
        # NumPy would call this float's __float__ while it converts the
        # points, after any check, and so mask the middle value of the
        # second row, leaving 180 beneath the mask to be converted. A subclass of a number is
        # refused, and its code does not run.
        row = np.ma.array([1.0, 180.0, 3.0], mask=[False, False, False])

        class MasksTheRow(float):
            def __float__(self):
                row[1] = np.ma.masked
                return float.__float__(self)

        with pytest.raises(TypeError, match=r"MasksTheRow.*float\(\)"):
            convert_points(
                [[MasksTheRow(1.0), 2.0, 3.0], row], DICOM_PATIENT, IEC_PATIENT
            )
        assert not np.ma.is_masked(row)

    def test_a_mask_that_is_not_a_plain_bool_array_is_refused_unread(self):
        # The mask is set as the caller could set it.
        # pylint: disable = protected-access
        # numpy.ma's own functions would call the mask's any(), which here
        # masks the first row, after it was checked, and says that nothing
        # is masked.
        row = np.ma.array([1.0, 180.0, 3.0], mask=[False, False, False])
        calls = []

        class MasksTheRow(np.ndarray):
            # Deliberately unlike ndarray's own any().
            def any(self, *args, **kwargs):  # pyright: ignore[reportIncompatibleMethodOverride]  # pylint: disable=unused-argument
                calls.append(1)
                row[1] = np.ma.masked
                return False

        other = np.ma.array([4.0, 5.0, 6.0])
        other._mask = np.zeros(3, dtype=bool).view(MasksTheRow)
        with pytest.raises(TypeError, match=_NOT_A_BOOL_MASK):
            convert_points([row, other], DICOM_PATIENT, IEC_PATIENT)
        assert not calls
        assert not np.ma.is_masked(row)

    def test_a_mask_that_says_nothing_is_masked_is_refused(self):
        # The mask is set as the caller could set it.
        # pylint: disable = protected-access
        # Through numpy.ma's own constructor: it takes the mask from an
        # array that has one.
        class SaysNothingIsMasked(np.ndarray):
            # Deliberately unlike ndarray's own any().
            def any(self, *args, **kwargs):  # pyright: ignore[reportIncompatibleMethodOverride]  # pylint: disable=unused-argument
                return False

        class WithAMask(np.ndarray):
            pass

        values = np.array(TWO_POINTS).view(WithAMask)
        values._mask = np.array(  # pylint: disable=attribute-defined-outside-init
            [[True] * 3, [False] * 3]
        ).view(SaysNothingIsMasked)
        points = np.ma.array(values)
        assert type(points) is np.ma.MaskedArray  # pylint: disable=unidiomatic-typecheck
        # Holding a plain ndarray, which it would otherwise be refused for.
        points._baseclass = np.ndarray
        with pytest.raises(TypeError, match=_NOT_A_BOOL_MASK):
            convert_points(points, DICOM_PATIENT, IEC_PATIENT)

    def test_a_mask_of_objects_is_refused_unread(self):
        # The mask is set as the caller could set it.
        # pylint: disable = protected-access
        calls = []

        class Flag:
            def __bool__(self):
                calls.append(1)
                return False

        points = np.ma.array([1.0, 2.0, 3.0], mask=[True, False, False])
        points._mask = np.array([Flag(), Flag(), Flag()], dtype=object)
        with pytest.raises(TypeError, match=_NOT_A_BOOL_MASK):
            convert_points(points, DICOM_PATIENT, IEC_PATIENT)
        assert not calls

    @pytest.mark.parametrize("masked", [False, True], ids=["unmasked", "masked"])
    def test_a_0d_masked_array_among_numbers_is_refused(self, masked):
        # NumPy would convert it through numpy.ma's __float__, which reads
        # attributes that the caller can set on the array, such as item.
        value = np.ma.array(6.0, mask=masked)
        value.item = lambda *args: 42.0
        error = ValueError if masked else TypeError
        with pytest.raises(error, match="masked"):
            convert_points([4.0, 5.0, value], DICOM_PATIENT, IEC_PATIENT)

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
        with pytest.raises(TypeError, match=r"not a structured array, .*" + _ASSEMBLE):
            convert_points(masked, DICOM_PATIENT, IEC_PATIENT)

    @pytest.mark.parametrize(
        "points",
        [
            [[1, 2.0, np.float32(3.0)], (np.int64(4), 5, 6.0)],
            ((1.0, 2.0, 3.0), [4, 5, 6]),
            [np.array([1.0, 2.0, 3.0]), [4.0, 5.0, 6.0]],
            [[np.array(1.0), 2.0, 3.0], [4.0, np.float16(5.0), np.uint64(6)]],
            [np.ma.array([1.0, 2.0, 3.0]), np.array([4, 5, 6], dtype=np.int8)],
        ],
        ids=[
            "lists-and-tuples",
            "a-tuple-of-rows",
            "array-rows",
            "numpy-scalars-and-0d-arrays",
            "unmasked-and-integer-array-rows",
        ],
    )
    def test_lists_and_tuples_of_numbers_and_arrays_are_accepted(self, points):
        converted = convert_points(points, DICOM_PATIENT, IEC_PATIENT)
        np.testing.assert_array_equal(converted, TWO_POINTS_IN_IEC_PATIENT)

    def test_a_memmap_is_accepted(self, tmp_path):
        path = tmp_path / "points.npy"
        np.save(path, np.array(TWO_POINTS))
        points = np.load(path, mmap_mode="r")
        assert isinstance(points, np.memmap)
        converted = convert_points(points, DICOM_PATIENT, IEC_PATIENT)
        np.testing.assert_array_equal(converted, TWO_POINTS_IN_IEC_PATIENT)
        rows = convert_points([points[0], points[1]], DICOM_PATIENT, IEC_PATIENT)
        np.testing.assert_array_equal(rows, TWO_POINTS_IN_IEC_PATIENT)
        # And a masked array of one, with nothing masked.
        masked = convert_points(np.ma.array(points), DICOM_PATIENT, IEC_PATIENT)
        np.testing.assert_array_equal(masked, TWO_POINTS_IN_IEC_PATIENT)

    @pytest.mark.parametrize(
        "points",
        [
            np.ma.array([1.0, 2.0, 3.0], mask=[False, True, False]),
            np.ma.array(
                [[1, 2, 3], [4, 5, 6]],
                mask=[[False, False, False], [False, False, True]],
            ),
            [np.ma.array([1.0, 2.0, 3.0], mask=[False, True, False])],
            [[np.ma.array([1.0, 2.0, 3.0], mask=[True, False, False])]],
            [1.0, np.ma.masked, 3.0],
            (np.ma.array([1.0, 2.0, 3.0], mask=[False, True, False]),),
            (1.0, np.ma.masked, 3.0),
            [[1.0, 2.0, 3.0], [4.0, np.ma.array(5.0, mask=True), 6.0]],
        ],
        ids=[
            "array",
            "2d-array",
            "in-a-list",
            "in-a-nested-list",
            "masked-constant",
            "in-a-tuple",
            "masked-constant-in-a-tuple",
            "masked-0d-array",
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
            [np.ma.array([1.0, 2.0, 3.0], mask=[False] * 3), (4.0, 5.0, 6.0)],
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


class TestMasksAreReadFromTheArray:
    """A mask is read from the masked array itself, not through its namespace."""

    @pytest.mark.parametrize(
        "make", [lambda row: row, lambda row: [row]], ids=["alone", "as-a-row"]
    )
    def test_a_mask_is_read_from_the_namespace_itself(self, make):
        # Not through the methods of a namespace that the caller replaced,
        # each of which here answers as if nothing were masked.
        row = _masked_point(180.0)
        row.__dict__ = _LiesAboutItsMask(row.__dict__)
        _LiesAboutItsMask.calls.clear()
        with pytest.raises(ValueError, match="masked"):
            convert_points(make(row), DICOM_PATIENT, IEC_PATIENT)
        assert not _LiesAboutItsMask.calls

    @pytest.mark.parametrize(
        "key",
        [
            lambda: _MaskKey("_mask"),
            lambda: _MaskKeyHashedApart("_mask"),
            lambda: _MatchesAnyName("other"),
            _NameOfTheMask,
        ],
        ids=["str-subclass", "hashed-apart", "says-it-is-any-name", "not-a-str"],
    )
    @pytest.mark.parametrize(
        "make", [lambda row: row, lambda row: [row]], ids=["alone", "as-a-row"]
    )
    def test_a_namespace_with_a_key_that_is_not_a_str_is_refused(self, key, make):
        # Attribute lookup, and so numpy.ma, compares such a key by its own
        # code, so which entry is read as the mask is not known.
        row = _masked_point(180.0)
        namespace = vars(row)
        namespace[key()] = namespace.pop("_mask")
        _NameOfTheMask.compared.clear()
        with pytest.raises(
            TypeError,
            match=r"namespace has a key that is not a str, "
            + _UNKNOWN_MASK
            + _ASSEMBLE,
        ):
            convert_points(make(row), DICOM_PATIENT, IEC_PATIENT)
        assert not _NameOfTheMask.compared

    def test_a_mask_of_another_shape_is_refused(self):
        # The mask is set as the caller could set it. Nothing in it is
        # masked, but which of the values it would mask is not known.
        # pylint: disable = protected-access
        points = np.ma.array(TWO_POINTS)
        points._mask = np.zeros(3, dtype=bool)
        with pytest.raises(TypeError, match=_NOT_A_BOOL_MASK):
            convert_points(points, DICOM_PATIENT, IEC_PATIENT)


class TestRefusedObjectsAreNotRead:
    """A refused object gives the documented TypeError, and is not read."""

    @pytest.mark.parametrize(
        "make",
        [lambda item: item, lambda item: [[1.0, 2.0, 3.0], item]],
        ids=["alone", "as-a-row"],
    )
    def test_a_refused_type_is_named_as_plain_text(self, make):
        # A type's name may be a subclass of str, whose own formatting is
        # not used.
        _HostileName.formatted.clear()
        with pytest.raises(TypeError, match="not _NamedHostilely"):
            convert_points(make(_NamedHostilely()), DICOM_PATIENT, IEC_PATIENT)
        assert not _HostileName.formatted

    @pytest.mark.parametrize(
        "make",
        [
            lambda item: item,
            lambda item: [item, 2.0, 3.0],
            lambda item: [[1.0, 2.0, 3.0], item],
            lambda item: (np.array([1.0, 2.0, 3.0]), item),
        ],
        ids=["alone", "among-numbers", "as-a-row", "beside-an-array"],
    )
    def test_a_refused_object_is_named_without_reading_it(self, make):
        # Whatever its attributes would do if read, a refused object gives
        # the documented TypeError, and none of them is read.
        _RaisesWhenRead.reads.clear()
        with pytest.raises(
            TypeError,
            match=r"NumPy array.*not _RaisesWhenRead(?: among them)?\. " + _ASSEMBLE,
        ):
            convert_points(make(_RaisesWhenRead()), DICOM_PATIENT, IEC_PATIENT)
        assert not _RaisesWhenRead.reads

    @pytest.mark.parametrize(
        "make",
        [lambda item: item, lambda item: [item, [4.0, 5.0, 6.0]]],
        ids=["alone", "as-a-row"],
    )
    def test_a_refused_subclass_of_ndarray_is_named_without_reading_it(self, make):
        item = np.array([1.0, 2.0, 3.0]).view(_ArrayRaisesWhenRead)
        _ArrayRaisesWhenRead.reads.clear()
        with pytest.raises(
            TypeError, match=r"not _ArrayRaisesWhenRead.*subclass of numpy\.ndarray"
        ):
            convert_points(make(item), DICOM_PATIENT, IEC_PATIENT)
        assert not _ArrayRaisesWhenRead.reads

    @pytest.mark.parametrize(
        "make",
        [lambda item: item, lambda item: [[1.0, 2.0, 3.0], item]],
        ids=["alone", "as-a-row"],
    )
    def test_a_refused_type_is_named_without_looking_up_its_attributes(self, make):
        # Not even through the metaclass: the type's name and bases are read
        # from the type object itself.
        points = make(_Unfamiliar())
        _RecordsItsLookups.lookups.clear()
        _RecordsItsLookups.armed = True
        try:
            with pytest.raises(TypeError, match=r"NumPy array.*not _Unfamiliar"):
                convert_points(points, DICOM_PATIENT, IEC_PATIENT)
        finally:
            _RecordsItsLookups.armed = False
        assert not _RecordsItsLookups.lookups


class TestRefusalMessages:
    """Each refusal names what was refused, and says what to give instead.

    A container may hold x, y, and z in another order, such as fields or
    columns stored as z, y, and x, so no refusal suggests a way of making an
    array that keeps the order in which they are held.
    """

    @pytest.mark.parametrize(
        "points",
        [
            collections.deque([(1.0, 2.0, 3.0), (4, 5, 6)]),
            [(1.0, 2.0, 3.0), collections.UserList([4, 5, 6])],
            [array.array("d", [1.0, 2.0, 3.0]), array.array("b", [4, 5, 6])],
            [range(1, 4), range(4, 7)],
            [_Vec3(1, 2, 3), _Vec3(4.0, 5.0, 6.0)],
            [_Point(1, 2, 3), (4, 5, 6)],
            type("Rows", (list,), {})(TWO_POINTS),
            (value for value in (1.0, 2.0, 3.0)),
            map(float, (1, 2, 3)),
            {"x": 1.0, "y": 2.0, "z": 3.0},
            {1.0, 2.0, 3.0},
            collections.UserString("123"),
            [[1.0, 2.0, 3.0], collections.UserString("456")],
            # NumPy reads these as character codes: b"123" as (49, 50, 51).
            memoryview(b"123"),
            pickle.PickleBuffer(b"123"),
            _ArrayLike(np.array(TWO_POINTS)),
            [1.0, 2.0, object()],
            [[1.0, 2.0, datetime.timedelta(days=1)]],
            # NumPy counts timedelta64 among its integer types.
            [np.timedelta64(1, "ns"), 2, 3],
            [[1.0, 2.0, 3.0], [fractions.Fraction(9, 2), 5.0, 6.0]],
            # Such as a quantity whose values are in other units than mm.
            np.array(TWO_POINTS).view(_Millimetres),
            [np.array([1.0, 2.0, 3.0]).view(_Millimetres), [4.0, 5.0, 6.0]],
            _MaskedMillimetres(TWO_POINTS),
            [_MaskedMillimetres([1.0, 2.0, 3.0]), [4.0, 5.0, 6.0]],
            # numpy.ma keeps the class that it holds.
            np.ma.array(np.array(TWO_POINTS).view(_Millimetres)),
            [
                np.ma.array(np.array([1.0, 2.0, 3.0]).view(_Millimetres)),
                [4.0, 5.0, 6.0],
            ],
            np.zeros(2, dtype=_FIELDS_IN_REVERSE).view(np.recarray),
            np.zeros(2, dtype=_FIELDS_IN_REVERSE),
            np.ma.array(np.zeros(2, dtype=_FIELDS_IN_REVERSE)),
            [np.zeros(3, dtype=_FIELDS_IN_REVERSE)],
            np.array([decimal.Decimal("1.5"), 2.0, 3.0], dtype=object),
            [np.array([1.0, 2.0, 3.0], dtype=object)],
            # Python integers beyond the range of NumPy's integer types make
            # an object array, and no coordinate in mm needs them.
            [2**64, 0, 0],
            np.zeros(3, dtype=complex),
        ],
        ids=[
            "deque",
            "user-list",
            "array-module-arrays",
            "ranges",
            "a-sequence-by-its-protocol",
            "named-tuple",
            "list-subclass",
            "generator",
            "map",
            "mapping",
            "set",
            "user-string",
            "user-string-in-a-list",
            "memoryview-of-text",
            "pickle-buffer",
            "array-like",
            "object",
            "timedelta",
            "numpy-duration",
            "fraction",
            "ndarray-subclass",
            "ndarray-subclass-in-a-list",
            "masked-array-subclass",
            "masked-array-subclass-in-a-list",
            "masked-array-of-an-ndarray-subclass",
            "masked-array-of-an-ndarray-subclass-in-a-list",
            "record-array",
            "structured-array",
            "masked-structured-array",
            "structured-array-in-a-list",
            "object-array",
            "object-array-in-a-list",
            "integer-beyond-64-bits",
            "complex-array",
        ],
    )
    def test_other_points_are_refused_with_one_advice(self, points):
        with pytest.raises(TypeError, match=_ASSEMBLE) as refused:
            convert_points(points, DICOM_PATIENT, IEC_PATIENT)
        message = str(refused.value)
        assert not [recipe for recipe in _RECIPES if recipe in message]

    @pytest.mark.parametrize(
        ("points", "where"),
        [
            ([np.timedelta64(1, "ns"), 2, 3], " among them"),
            (np.array([[1, 2, 3]], dtype="m8[s]"), ""),
            ([np.array([1, 2, 3], dtype="m8[ms]"), [4, 5, 6]], " among them"),
        ],
        ids=["among-numbers", "array", "array-among-rows"],
    )
    def test_durations_are_named_as_such(self, points, where):
        # NumPy counts timedelta64 among its integer types, and float() reads
        # a duration as its count of units. Among numbers, a duration is
        # refused as itself, before NumPy makes an array of durations.
        with pytest.raises(
            TypeError,
            match=r"real numbers, as integers or floating-point numbers, not "
            rf"durations \(timedelta64\){where}, which would be read as counts "
            r"of their unit\. " + _ASSEMBLE,
        ):
            convert_points(points, DICOM_PATIENT, IEC_PATIENT)

    @pytest.mark.parametrize(
        ("points", "message"),
        [
            (
                [_Point(1, 2, 3), (4, 5, 6)],
                r"not _Point among them, a subclass of tuple",
            ),
            (type("Rows", (list,), {})(TWO_POINTS), r"not Rows, a subclass of list"),
        ],
        ids=["named-tuple", "list-subclass"],
    )
    def test_a_subclass_of_a_list_or_a_tuple_is_named_as_such(self, points, message):
        with pytest.raises(TypeError, match=message + r"\. " + _ASSEMBLE):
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
    def test_an_object_array_is_refused_with_where_it_comes_from(self, points):
        # Python integers beyond the range of NumPy's integer types also make
        # an object array, which the caller did not ask for.
        with pytest.raises(
            TypeError,
            match=r"dtype object(?: among them)?, as NumPy makes from numbers that "
            r"it cannot hold as numbers, such as a Decimal or an integer beyond 64 "
            r"bits, .*" + _ASSEMBLE,
        ):
            convert_points(points, DICOM_PATIENT, IEC_PATIENT)

    @pytest.mark.parametrize(
        "points",
        [
            np.ma.array(np.array(TWO_POINTS).view(_Millimetres)),
            [
                np.ma.array(np.array([1.0, 2.0, 3.0]).view(_Millimetres)),
                [4.0, 5.0, 6.0],
            ],
        ],
        ids=["alone", "in-a-list"],
    )
    def test_a_masked_array_of_a_subclass_is_named_as_such(self, points):
        with pytest.raises(
            TypeError,
            match=r"^points must not be a numpy\.ma\.MaskedArray of another class than "
            r"numpy\.ndarray or numpy\.memmap, such as _Millimetres, whose values may "
            r"be in other units\. " + _ASSEMBLE,
        ):
            convert_points(points, DICOM_PATIENT, IEC_PATIENT)

    def test_the_0d_masked_array_refusal_names_no_way_to_its_data(self):
        # A masked value later in the points is not reached by then, and the
        # data beneath its mask, here -9999, is not a coordinate.
        points = [
            [np.ma.array(1.0), 2.0, 3.0],
            [4.0, np.ma.masked_values(-9999.0, -9999.0), 6.0],
        ]
        with pytest.raises(
            TypeError,
            match=r"0-d masked array among other values\. Give its value as a "
            r"number instead, after dealing with any masked values\.$",
        ):
            convert_points(points, DICOM_PATIENT, IEC_PATIENT)

    @pytest.mark.parametrize("record", [False, True], ids=["structured", "record"])
    def test_fields_stored_out_of_order_are_taken_by_name(self, record):
        # Stored as z, y, and x: the fields in the order stored would give
        # the point (30, -20, 10).
        points = np.array([_POINT[::-1]], dtype=_FIELDS_IN_REVERSE)
        if record:
            points = points.view(np.recarray)
        with pytest.raises(TypeError, match=_ASSEMBLE):
            convert_points(points, DICOM_PATIENT, IEC_PATIENT)
        by_name = np.stack([points[name] for name in ("x", "y", "z")], axis=-1)
        converted = convert_points(by_name, DICOM_PATIENT, IEC_PATIENT)
        np.testing.assert_array_equal(converted, _POINT_IN_IEC_PATIENT)

    @pytest.mark.parametrize("nullable", [False, True], ids=["numpy", "nullable"])
    def test_columns_stored_out_of_order_are_taken_by_name(self, nullable):
        pd = pytest.importorskip("pandas")
        frame = pd.DataFrame([_POINT[::-1]], columns=["z", "y", "x"])
        if nullable:
            frame = frame.convert_dtypes()  # Gives an object array to NumPy.
        with pytest.raises(TypeError, match=r"not DataFrame\. " + _ASSEMBLE):
            convert_points(frame, DICOM_PATIENT, IEC_PATIENT)
        by_name = frame[["x", "y", "z"]].to_numpy(dtype=float)
        converted = convert_points(by_name, DICOM_PATIENT, IEC_PATIENT)
        np.testing.assert_array_equal(converted, _POINT_IN_IEC_PATIENT)

    def test_a_pydicom_multi_value_is_refused_and_taken_value_by_value(self):
        pydicom = pytest.importorskip("pydicom")
        dataset = pydicom.Dataset()
        dataset.ImagePositionPatient = ["10.0", "-20", "30.0"]
        point = dataset.ImagePositionPatient
        with pytest.raises(TypeError, match=r"not MultiValue\. " + _ASSEMBLE):
            convert_points(point, DICOM_PATIENT, IEC_PATIENT)
        # DICOM gives Image Position (Patient) as x, y, and z.
        converted = convert_points(
            [float(value) for value in point], DICOM_PATIENT, IEC_PATIENT
        )
        np.testing.assert_array_equal(converted, _POINT_IN_IEC_PATIENT[0])

    @pytest.mark.parametrize(
        "points",
        [
            [[_IntegerName.ONE, 2, 3], [_IntegerName.FOUR, 5, 6]],
            [[_FloatWithAnArray(1.0), 2, 3], [4, 5, 6]],
            [[1, _Int64Subclass(2), 3], [4, _Float64Subclass(5), 6]],
            [[decimal.Decimal("1"), 2, 3], [4, 5, 6]],
        ],
        ids=[
            "int-enum-members",
            "float-subclass",
            "numpy-scalar-subclasses",
            "decimal",
        ],
    )
    def test_other_numbers_are_refused_with_how_to_convert_them(self, points):
        # NumPy can run a subclass's code, such as __float__, while it
        # converts the points, and would hold a Decimal as an object.
        with pytest.raises(
            TypeError,
            match=r"real numbers.* of Python's or NumPy's own types, not \w+ among "
            r"them\. Convert each value, in mm, with float\(\) first\.$",
        ):
            convert_points(points, DICOM_PATIENT, IEC_PATIENT)
        as_floats = [[float(value) for value in row] for row in points]
        converted = convert_points(as_floats, DICOM_PATIENT, IEC_PATIENT)
        np.testing.assert_array_equal(converted, TWO_POINTS_IN_IEC_PATIENT)

    def test_pydicom_numbers_are_refused_with_how_to_convert_them(self):
        valuerep = pytest.importorskip("pydicom.valuerep")
        points = [valuerep.DSfloat("1.0"), valuerep.IS("2"), 3.0]
        with pytest.raises(TypeError, match=r"not DSfloat.*float\(\)"):
            convert_points(points, DICOM_PATIENT, IEC_PATIENT)
        converted = convert_points(
            [float(value) for value in points], DICOM_PATIENT, IEC_PATIENT
        )
        np.testing.assert_array_equal(converted, [1.0, 3.0, -2.0])
