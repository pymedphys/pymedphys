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
codes, and a duration as its count of units. Anything else is refused, and
the caller converts it: another sequence can give other values each time it
is read, a subclass of a number can run code while NumPy converts it, and an
array-like such as a pandas DataFrame can expose its values to NumPy in ways
that drop a mask. The expected coordinates follow the note to DICOM PS3.3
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
import importlib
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


class _ClaimsToBeAFloat(type):
    """A metaclass whose classes list NumPy's abstract float as a base."""

    def mro(cls):  # pyright: ignore[reportIncompatibleMethodOverride]
        return (cls, np.floating, object)


class _NotAFloat(metaclass=_ClaimsToBeAFloat):
    """A class that issubclass finds to be a NumPy float, of no concrete type."""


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


class _ComparesHostilely(str):
    """A name in a type's namespace that raises when it is compared."""

    def __eq__(self, other):
        raise RuntimeError("compared")

    __hash__ = str.__hash__


_KeyedHostilely = type(
    "_KeyedHostilely",
    (),
    {_ComparesHostilely("__iter__"): None, _ComparesHostilely("keys"): None},
)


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
        with pytest.raises(TypeError, match="mask is not a NumPy array of bools"):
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
        with pytest.raises(TypeError, match="mask is not a NumPy array of bools"):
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
        with pytest.raises(TypeError, match="mask is not a NumPy array of bools"):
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
        with pytest.raises(TypeError, match="structured_to_unstructured"):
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
        with pytest.raises(TypeError, match="namespace has a key that is not a str"):
            convert_points(make(row), DICOM_PATIENT, IEC_PATIENT)
        assert not _NameOfTheMask.compared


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

    def test_a_type_with_no_concrete_number_base_is_refused(self):
        with pytest.raises(TypeError, match="not _NotAFloat"):
            convert_points([_NotAFloat(), 2.0, 3.0], DICOM_PATIENT, IEC_PATIENT)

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
        # the documented TypeError, with the advice for a type that no other
        # refusal describes, and none of them is read.
        _RaisesWhenRead.reads.clear()
        with pytest.raises(
            TypeError,
            match=r"NumPy array.*not _RaisesWhenRead(?: among them)?\. Give each "
            r"point's x, y, and z as numbers in mm, in one of these\.$",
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
            TypeError, match=r"not _ArrayRaisesWhenRead.*subclass of ndarray"
        ):
            convert_points(make(item), DICOM_PATIENT, IEC_PATIENT)
        assert not _ArrayRaisesWhenRead.reads

    @pytest.mark.parametrize(
        "make",
        [lambda item: item, lambda item: [[1.0, 2.0, 3.0], item]],
        ids=["alone", "as-a-row"],
    )
    def test_a_name_in_a_refused_type_is_not_compared(self, make):
        # A namespace's keys need not be exactly str; a subclass's __eq__ is
        # not run.
        with pytest.raises(TypeError, match=r"NumPy array.*not _KeyedHostilely"):
            convert_points(make(_KeyedHostilely()), DICOM_PATIENT, IEC_PATIENT)

    def test_a_buffer_is_told_to_convert(self):
        # Found by __buffer__ alone, as a PickleBuffer has no __getitem__.
        with pytest.raises(TypeError, match=r"not PickleBuffer\. Convert"):
            convert_points(
                pickle.PickleBuffer(b"\x00" * 24), DICOM_PATIENT, IEC_PATIENT
            )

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
            collections.deque([(1.0, 2.0, 3.0), (4, 5, 6)]),
            [(1.0, 2.0, 3.0), collections.UserList([4, 5, 6])],
            [array.array("d", [1.0, 2.0, 3.0]), array.array("b", [4, 5, 6])],
            [range(1, 4), range(4, 7)],
            [_Vec3(1, 2, 3), _Vec3(4.0, 5.0, 6.0)],
            [_Point(1, 2, 3), (4, 5, 6)],
            type("Rows", (list,), {})(TWO_POINTS),
        ],
        ids=[
            "deque",
            "user-list",
            "array-module-arrays",
            "ranges",
            "a-sequence-by-its-protocol",
            "named-tuple",
            "list-subclass",
        ],
    )
    def test_other_sequences_are_refused_with_how_to_convert_them(self, points):
        with pytest.raises(
            TypeError, match=r"list or a tuple.*asarray\(points, dtype=float\)"
        ):
            convert_points(points, DICOM_PATIENT, IEC_PATIENT)
        converted = convert_points(
            np.asarray(points, dtype=float), DICOM_PATIENT, IEC_PATIENT
        )
        np.testing.assert_array_equal(converted, TWO_POINTS_IN_IEC_PATIENT)

    def test_a_pydicom_multi_value_is_refused_with_how_to_convert_it(self):
        pydicom = pytest.importorskip("pydicom")
        dataset = pydicom.Dataset()
        dataset.ImagePositionPatient = ["1.0", "2", "3.0"]
        point = dataset.ImagePositionPatient
        with pytest.raises(
            TypeError,
            match=r"list or a tuple.*not MultiValue.*asarray\(points, dtype=float\)",
        ):
            convert_points(point, DICOM_PATIENT, IEC_PATIENT)
        converted = convert_points(
            np.asarray(point, dtype=float), DICOM_PATIENT, IEC_PATIENT
        )
        np.testing.assert_array_equal(converted, [1.0, 3.0, -2.0])

    @pytest.mark.parametrize(
        "points",
        [
            [[_IntegerName.ONE, 2, 3], [_IntegerName.FOUR, 5, 6]],
            [[_FloatWithAnArray(1.0), 2, 3], [4, 5, 6]],
            [[1, _Int64Subclass(2), 3], [4, _Float64Subclass(5), 6]],
        ],
        ids=["int-enum-members", "float-subclass", "numpy-scalar-subclasses"],
    )
    def test_subclasses_of_numbers_are_refused_with_how_to_convert_them(self, points):
        # NumPy can run a subclass's code, such as __float__, while it
        # converts the points.
        with pytest.raises(TypeError, match=r"real numbers.*subclass.*float\(\)"):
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

    @pytest.mark.parametrize(
        "points",
        [
            np.array(TWO_POINTS).view(_Millimetres),
            [np.array([1.0, 2.0, 3.0]).view(_Millimetres), [4.0, 5.0, 6.0]],
            _MaskedMillimetres(TWO_POINTS),
            [_MaskedMillimetres([1.0, 2.0, 3.0]), [4.0, 5.0, 6.0]],
        ],
        ids=["subclass", "subclass-in-a-list", "masked-subclass", "masked-in-a-list"],
    )
    def test_other_subclasses_of_ndarray_are_refused(self, points):
        # Such as a quantity whose values are in other units than mm.
        with pytest.raises(
            TypeError, match=r"NumPy array.*subclass.*plain NumPy array.*mm"
        ):
            convert_points(points, DICOM_PATIENT, IEC_PATIENT)

    def test_a_record_array_is_refused_with_how_to_convert_it(self):
        points = np.rec.fromarrays(np.array(TWO_POINTS).T, names=["x", "y", "z"])
        with pytest.raises(
            TypeError,
            match=r"not recarray.*structured_to_unstructured\(numpy\.asarray\(points\)\)",
        ):
            convert_points(points, DICOM_PATIENT, IEC_PATIENT)
        # As the message advises.
        recfunctions = importlib.import_module("numpy.lib.recfunctions")
        unstructured = recfunctions.structured_to_unstructured(np.asarray(points))
        converted = convert_points(unstructured, DICOM_PATIENT, IEC_PATIENT)
        np.testing.assert_array_equal(converted, TWO_POINTS_IN_IEC_PATIENT)

    @pytest.mark.parametrize(
        "make",
        [lambda: (value for value in (1.0, 2.0, 3.0)), lambda: map(float, (1, 2, 3))],
        ids=["generator", "map"],
    )
    def test_an_iterator_is_refused_with_how_to_convert_it(self, make):
        with pytest.raises(TypeError, match=r"list or a tuple.*list\(\)"):
            convert_points(make(), DICOM_PATIENT, IEC_PATIENT)
        converted = convert_points(list(make()), DICOM_PATIENT, IEC_PATIENT)
        np.testing.assert_array_equal(converted, [1.0, 3.0, -2.0])

    @pytest.mark.parametrize(
        "points",
        [{"x": 1.0, "y": 2.0, "z": 3.0}, {1.0, 2.0, 3.0}],
        ids=["mapping", "set"],
    )
    def test_a_mapping_or_a_set_is_refused_as_unordered(self, points):
        with pytest.raises(TypeError, match=r"mapping or a set.*in order\.$"):
            convert_points(points, DICOM_PATIENT, IEC_PATIENT)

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

    def test_a_numpy_duration_is_named_as_such(self):
        # NumPy counts timedelta64 among its integer types, so a duration
        # among integers would otherwise make an array of durations.
        with pytest.raises(
            TypeError, match=r"real numbers.*not timedelta64 among them\.$"
        ):
            convert_points([np.timedelta64(1, "ns"), 2, 3], DICOM_PATIENT, IEC_PATIENT)

    @pytest.mark.parametrize(
        "points",
        [[1.0, 2.0, object()], [[1.0, 2.0, datetime.timedelta(days=1)]]],
        ids=["object", "timedelta"],
    )
    def test_a_value_that_is_not_a_number_is_named(self, points):
        with pytest.raises(
            TypeError,
            match=r"real numbers.*, not (object|timedelta) among them\. Give each "
            r"point's x, y, and z as numbers in mm, in one of these\.$",
        ):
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
