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

"""The patient setup: the position on the table, the isocentre, and the angles."""

# The checks of each field share the helper classes defined before their
# tests, so they stay in one module.
# pylint: disable = too-many-lines

import array
import collections
import dataclasses
import decimal
import enum
import weakref
import fractions
import io
import math
import mmap
import pickle
import sys
import types
import warnings

from pymedphys._imports import numpy as np
from pymedphys._imports import pytest

from pymedphys.coordinate_systems import PatientSetup
from pymedphys.tests.coordinate_systems.test_point_inputs import (
    _HostileName,
    _NameOfTheMask,
    _NamedHostilely,
    _RaisesWhenRead,
)

SUPPORTED = ("HFS", "HFP", "FFS", "FFP", "HFDR", "HFDL", "FFDR", "FFDL")
ANGLES = (
    "patient_support_angle",
    "table_top_eccentric_angle",
    "table_top_pitch_angle",
    "table_top_roll_angle",
)
# The advice that ends each refusal of what the isocentre cannot be: which of
# the caller's data gives each coordinate is the caller's to know.
_GIVE_THE_ISOCENTRE = (
    r"Find which of your data gives the x, y, and z of the isocentre in DICOM "
    r"patient coordinates in mm, by name where it names them, deal with any "
    r"masked or missing values, and give them in that order, as numbers or as "
    r"a NumPy array of numbers\.$"
)
# An isocentre in DICOM patient coordinates, and its values stored as z, y,
# and x, which read in the order stored would give (30, -20, 10).
_ISOCENTRE = (10.0, -20.0, 30.0)
_FIELDS_IN_REVERSE = [("z", float), ("y", float), ("x", float)]


def _give_the_angle(name):
    return (
        rf"Give {name} in degrees as a number, after dealing with any masked value\.$"
    )


def _setup(**changes):
    values = {"patient_position": "HFS", "isocentre": (1.0, 2.0, 3.0)}
    values.update(changes)
    return PatientSetup(**values)


@pytest.mark.parametrize("position", SUPPORTED)
def test_the_eight_recumbent_positions(position):
    assert _setup(patient_position=position).patient_position == position


@pytest.mark.parametrize(
    "position",
    [
        # Other defined terms of PS3.3 C.7.3.1.1.2 and C.8.8.12.1.2.
        "HFV",
        "HFI",
        "FFV",
        "FFI",
        "LFP",
        "RFS",
        "AFDR",
        "PFDL",
        "SITTING",
        # Not defined terms at all.
        "hfs",
        "HFS ",
        "",
        "Head First-Supine",
    ],
)
def test_any_other_position_is_refused_with_the_eight_listed(position):
    with pytest.raises(ValueError, match="patient_position") as raised:
        _setup(patient_position=position)
    message = str(raised.value)
    for supported in SUPPORTED:
        assert repr(supported) in message


class _EqualsAnything(str):
    """Text that says it equals anything."""

    def __eq__(self, other):
        return True

    def __hash__(self):
        return str.__hash__(self)


def test_a_position_is_compared_and_kept_as_plain_text():
    # Not as a subclass of str says it compares.
    with pytest.raises(ValueError, match="patient_position") as raised:
        _setup(patient_position=_EqualsAnything("Jane Citizen"))
    assert "Jane" not in str(raised.value)
    setup = _setup(patient_position=_EqualsAnything("HFP"))
    assert type(setup.patient_position) is str  # pylint: disable = unidiomatic-typecheck
    assert setup.patient_position == "HFP"


def test_a_refused_position_is_not_repeated():
    # A malformed file may hold other text, such as a name, in its place.
    with pytest.raises(ValueError) as raised:
        _setup(patient_position="Jane Citizen 1970-01-01")
    message = str(raised.value)
    assert "Jane" not in message
    assert "1970" not in message


@pytest.mark.parametrize("position", ["hfs", "HFS ", " ffdl"])
def test_a_position_in_other_case_or_with_spaces_is_named_as_such(position):
    with pytest.raises(ValueError, match="in capitals, without spaces") as raised:
        _setup(patient_position=position)
    assert position not in str(raised.value)


@pytest.mark.parametrize(
    "position",
    [
        "LFS",
        "SITTING",
        "HFV",
        "",
        "H F S",
        "Head First-Supine",
        "Jane Citizen 1970-01-01",
    ],
)
def test_a_position_that_is_no_term_in_any_case_is_given_no_capitals_hint(position):
    with pytest.raises(ValueError, match="patient_position") as raised:
        _setup(patient_position=position)
    assert "in capitals" not in str(raised.value)


@pytest.mark.parametrize("position", [None, 1, b"HFS"])
def test_a_position_must_be_a_string(position):
    with pytest.raises(TypeError, match="patient_position"):
        _setup(patient_position=position)


def test_the_defaults_are_a_table_at_zero():
    setup = _setup()
    for name in ANGLES:
        assert getattr(setup, name) == 0.0


def test_values_are_stored_as_floats():
    setup = PatientSetup(
        patient_position="FFP",
        isocentre=np.array([1, 2, 3]),
        patient_support_angle=np.float32(90.0),
        table_top_eccentric_angle=0,
        table_top_pitch_angle=np.int64(2),
        table_top_roll_angle=1.5,
    )
    assert setup.isocentre == (1.0, 2.0, 3.0)
    # Exact types, as NumPy's float64 is a subclass of float, so isinstance
    # would pass a NumPy scalar that was stored as given.
    # pylint: disable-next = unidiomatic-typecheck
    assert all(type(value) is float for value in setup.isocentre)
    for name in ANGLES:
        # pylint: disable-next = unidiomatic-typecheck
        assert type(getattr(setup, name)) is float
    assert setup.patient_support_angle == 90.0
    assert setup.table_top_pitch_angle == 2.0


@pytest.mark.parametrize(
    "isocentre",
    [(1.0, 2.0), (1.0, 2.0, 3.0, 4.0), [[1.0, 2.0, 3.0]], np.array(5.0)],
    ids=["two", "four", "nested", "0d-array"],
)
def test_the_isocentre_has_three_values(isocentre):
    with pytest.raises(ValueError, match="three"):
        _setup(isocentre=isocentre)


def _mmap_of(data):
    mapped = mmap.mmap(-1, len(data))
    mapped.write(data)
    return mapped


@pytest.mark.parametrize(
    "isocentre",
    [
        b"123",
        bytearray(b"123"),
        "123",
        memoryview(b"123"),
        io.BytesIO(b"123").getbuffer(),
        _mmap_of(b"123"),
        # Iterating this gives the data beneath the mask.
        memoryview(np.ma.array([1.0, 180.0, 3.0], mask=[False, True, False])),
        # Its items are numbers, as its memory holds them.
        memoryview(np.array(_ISOCENTRE)),
    ],
    ids=[
        "bytes",
        "bytearray",
        "str",
        "memoryview-of-bytes",
        "bytes-io-buffer",
        "mmap",
        "memoryview-of-a-masked-array",
        "memoryview-of-numbers",
    ],
)
def test_text_and_buffers_are_not_an_isocentre(isocentre):
    # Each gives characters, their codes, or the values in its memory without
    # a mask or units: b"123" would be (49, 50, 51). No list of them is
    # suggested.
    with pytest.raises(
        TypeError,
        match=r"^isocentre must not be text, bytes, or a buffer, such as \w+, whose "
        r"items would be read as characters, as their codes, or as the values in "
        r"its memory, without any mask or units\. " + _GIVE_THE_ISOCENTRE,
    ):
        _setup(isocentre=isocentre)


class _Axis(enum.Enum):
    """An Enum, whose metaclass, not the class, has __getitem__ and __len__."""

    X = 1


class _Vec3:
    """A sequence by its protocol alone, not registered as one."""

    def __len__(self):
        return 3

    def __getitem__(self, index):
        return (1.5, -2.25, 3.0)[index]


class _Keyed(dict):
    """A dict that can be referred to weakly, through a proxy."""


# Kept alive for the proxy to it.
_KEYED = _Keyed({"x": 1.0, "y": 2.0, "z": 3.0})


class _NamedRecord(collections.abc.Sequence):
    """A row that names its values, registered as a Sequence by its library.

    As the rows of pysqlite3, sqlean, and encode/databases are, beside those
    of sqlite3 and SQLAlchemy.
    """

    def __init__(self, names, values):
        self._names = names.split()
        self._values = tuple(values)

    def __len__(self):
        return len(self._values)

    def __getitem__(self, key):
        if isinstance(key, str):
            return self._values[self._names.index(key)]
        return self._values[key]


class _Unread(collections.abc.Sequence):
    """A sequence whose length and items must not be read."""

    def __len__(self):
        raise AssertionError("its length was read")

    def __getitem__(self, index):
        raise AssertionError("an item was read")


class _ReusedScalar(collections.abc.Sequence):
    """A sequence that fills one 0-d array for each value it gives, and gives that."""

    def __init__(self, values):
        self._values = values
        self._buffer = np.array(0.0)

    def __len__(self):
        return len(self._values)

    def __getitem__(self, index):
        self._buffer[...] = self._values[index]
        return self._buffer


_NOT_A_LIST = (
    r"^isocentre must be a list, a tuple, pydicom's MultiValue, or a NumPy array, "
    r"not \w+\. " + _GIVE_THE_ISOCENTRE
)


@pytest.mark.parametrize(
    "isocentre",
    [
        # Iterating these gives keys, an arbitrary order, or fields.
        {0: 12.5, 1: -3.0, 2: 40.0},
        collections.UserDict({0: 12.5, 1: -3.0, 2: 40.0}),
        {-450.5, 12.25, 3.0},
        frozenset({30, 10, 20}),
        np.zeros(1, dtype=[("x", float), ("y", float), ("z", float)])[0],
        (value for value in (1.0, 2.0, 3.0)),
        # A number is not three of them.
        5.0,
        np.float64(5.0),
        # Its class can be indexed and measured, but not the member itself.
        _Axis.X,
        # Indexed by key, not by position.
        weakref.proxy(_KEYED),
        # A sequence by its protocol alone, not a collections.abc.Sequence.
        _Vec3(),
        # Other sequences, which may name their values, give other values
        # each time they are read, or run the caller's code as they are read,
        # are refused before they are read.
        collections.deque([1.5, -2.25, 3.0]),
        array.array("d", [1.5, -2.25, 3.0]),
        range(3),
        collections.UserList([1.5, -2.25, 3.0]),
        collections.UserString("123"),
        _NamedRecord("z y x", _ISOCENTRE[::-1]),
        # Read all at once, it would give its last value three times.
        _ReusedScalar([1.0, 2.0, 3.0]),
        _Unread(),
    ],
    ids=[
        "dict",
        "user-dict",
        "set",
        "frozenset",
        "structured-record",
        "generator",
        "float",
        "numpy-scalar",
        "enum-member",
        "keyed-proxy",
        "unregistered-sequence",
        "deque",
        "array-module-array",
        "range",
        "user-list",
        "user-string",
        "named-record",
        "reused-0d-buffer",
        "unread-sequence",
    ],
)
def test_the_isocentre_is_a_list_a_tuple_or_an_array(isocentre):
    with pytest.raises(TypeError, match=_NOT_A_LIST):
        _setup(isocentre=isocentre)


def test_a_record_registered_as_a_sequence_is_taken_by_name():
    # Read by position, a record stored as z, y, x would give x and z
    # exchanged.
    record = _NamedRecord("z y x", _ISOCENTRE[::-1])
    with pytest.raises(TypeError, match=_NOT_A_LIST):
        _setup(isocentre=record)
    by_name = [record[name] for name in ("x", "y", "z")]
    assert _setup(isocentre=by_name).isocentre == _ISOCENTRE


def test_pyparsing_results_are_taken_by_name():
    # pyparsing registers its ParseResults as a MutableSequence, and gives
    # tokens in the order in which they were written.
    pp = pytest.importorskip("pyparsing")
    value = pp.pyparsing_common.number

    def coordinate(name):
        return pp.Suppress(pp.CaselessLiteral(name) + "=") + value(name)

    line = pp.Each([coordinate("x"), coordinate("y"), coordinate("z")])
    results = line.parse_string("z=30 y=-20 x=10", parse_all=True)
    with pytest.raises(TypeError, match=_NOT_A_LIST):
        _setup(isocentre=results)
    by_name = [results[name] for name in ("x", "y", "z")]
    assert _setup(isocentre=by_name).isocentre == _ISOCENTRE


_Reversed = collections.namedtuple("_Reversed", "z y x")
_A_NAMED_TUPLE = (
    r"^isocentre must not be \w+, a subclass of list or tuple, such as a named "
    r"tuple or psycopg2's DictRow, which may hold its values in another order than "
    r"x, y, and z\. " + _GIVE_THE_ISOCENTRE
)


def test_a_named_tuple_is_not_an_isocentre():
    # It may name its values in another order than x, y, and z, and would be
    # read by position.
    reversed_ = _Reversed(*_ISOCENTRE[::-1])
    with pytest.raises(TypeError, match=_A_NAMED_TUPLE):
        _setup(isocentre=reversed_)
    by_name = [reversed_.x, reversed_.y, reversed_.z]
    assert _setup(isocentre=by_name).isocentre == _ISOCENTRE


class _DictRow(list[float]):
    """A list that also names its values, as psycopg2's DictRow does."""

    def __init__(self, names: str, values: tuple[float, ...]) -> None:
        super().__init__(values)
        self.columns = {name: i for i, name in enumerate(names.split())}

    def by_name(self, name: str) -> float:
        return self[self.columns[name]]


def test_a_subclass_of_list_is_not_an_isocentre():
    # psycopg2's DictRow, a subclass of list, holds a row in the order the
    # query selected its columns, and would be read by position.
    row = _DictRow("z y x", _ISOCENTRE[::-1])
    with pytest.raises(TypeError, match=_A_NAMED_TUPLE):
        _setup(isocentre=row)
    by_name = [row.by_name(name) for name in ("x", "y", "z")]
    assert _setup(isocentre=by_name).isocentre == _ISOCENTRE


def test_a_dataframe_row_is_not_an_isocentre():
    pd = pytest.importorskip("pandas")
    frame = pd.DataFrame([_ISOCENTRE[::-1]], columns=["z", "y", "x"])
    with pytest.raises(TypeError, match=_A_NAMED_TUPLE):
        _setup(isocentre=next(frame.itertuples(index=False)))
    row = frame.iloc[0]
    with pytest.raises(TypeError, match=r"not Series\. " + _GIVE_THE_ISOCENTRE):
        _setup(isocentre=row)
    # Taken by name, in the order x, y, and z.
    by_name = [float(row[name]) for name in ("x", "y", "z")]
    assert _setup(isocentre=by_name).isocentre == _ISOCENTRE


def _sqlite_rows():
    sqlite3 = pytest.importorskip("sqlite3")
    rows = []
    connection = sqlite3.connect(":memory:")
    try:
        connection.execute("create table plan (z real, y real, x real)")
        connection.execute("insert into plan values (?, ?, ?)", _ISOCENTRE[::-1])
        # A subclass of Row too, as a row factory may be.
        for factory in (sqlite3.Row, type("_Row", (sqlite3.Row,), {})):
            connection.row_factory = factory
            rows.append(connection.execute("select * from plan").fetchone())
    finally:
        connection.close()
    return rows


def test_a_sqlite_row_is_not_an_isocentre():
    # sqlite3 registers its Row as a collections.abc.Sequence, which would be
    # read by position, although it names its values.
    for row in _sqlite_rows():
        with pytest.raises(TypeError, match=_NOT_A_LIST):
            _setup(isocentre=row)
        by_name = [row[name] for name in ("x", "y", "z")]
        assert _setup(isocentre=by_name).isocentre == _ISOCENTRE


def test_a_sqlalchemy_row_is_not_an_isocentre():
    sqlalchemy = pytest.importorskip("sqlalchemy")
    engine = sqlalchemy.create_engine("sqlite://")
    try:
        with engine.connect() as connection:
            row = connection.execute(
                sqlalchemy.text("select :z as z, :y as y, :x as x"),
                dict(zip("zyx", _ISOCENTRE[::-1])),
            ).one()
    finally:
        engine.dispose()
    # A collections.abc.Sequence that acts as a named tuple, not a tuple.
    assert not isinstance(row, tuple)
    with pytest.raises(TypeError, match=_NOT_A_LIST):
        _setup(isocentre=row)
    by_name = [row.x, row.y, row.z]
    assert _setup(isocentre=by_name).isocentre == _ISOCENTRE


def _masked_in_tiles(record):
    # Three records in a row, of shape (1, 3), the second masked.
    tiles = np.ma.array(np.tile(record, 3).reshape(1, 3))
    tiles[0, 1] = np.ma.masked
    return tiles


@pytest.mark.parametrize(
    ("make", "message"),
    [
        (lambda record: record, "not be a structured array, whose fields are not"),
        (lambda record: record.reshape(()), "not be a structured array"),
        (np.ma.array, "not be a structured array"),
        # Not advised to reshape it.
        (_masked_in_tiles, "not be a structured array"),
        (
            lambda record: record.view(np.recarray),
            r"not be a subclass of numpy\.ndarray, such as recarray, whose values",
        ),
    ],
    ids=["structured", "0d-structured", "masked", "masked-of-shape-1-3", "record"],
)
def test_a_structured_isocentre_is_refused_and_taken_by_name(make, message):
    record = np.array([_ISOCENTRE[::-1]], dtype=_FIELDS_IN_REVERSE)
    with pytest.raises(
        TypeError, match=rf"^isocentre must {message}.*\. " + _GIVE_THE_ISOCENTRE
    ):
        _setup(isocentre=make(record))
    by_name = [float(record[name][0]) for name in ("x", "y", "z")]
    assert _setup(isocentre=by_name).isocentre == _ISOCENTRE


@pytest.mark.parametrize(
    "isocentre",
    [
        [1.5, -2.25, 3.0],
        (1.5, -2.25, 3.0),
        np.array([1.5, -2.25, 3.0]),
        np.array([1.5, -2.25, 3.0], dtype=np.float32),
        np.ma.array([1.5, -2.25, 3.0]),
        (np.array(1.5), np.float64(-2.25), 3),
    ],
    ids=["list", "tuple", "array", "float32-array", "unmasked", "0d-arrays"],
)
def test_the_isocentre_may_be_a_list_a_tuple_or_an_array_of_three(isocentre):
    assert _setup(isocentre=isocentre).isocentre == (1.5, -2.25, 3.0)


def test_the_isocentre_may_be_a_memmap(tmp_path):
    isocentre = np.lib.format.open_memmap(
        tmp_path / "isocentre.npy", mode="w+", dtype=np.float64, shape=(3,)
    )
    isocentre[:] = [1.5, -2.25, 3.0]
    # pylint: disable-next = unidiomatic-typecheck
    assert type(isocentre) is np.memmap
    assert _setup(isocentre=isocentre).isocentre == (1.5, -2.25, 3.0)
    # And a masked array of one, with nothing masked.
    assert _setup(isocentre=np.ma.array(isocentre)).isocentre == (1.5, -2.25, 3.0)


@pytest.mark.parametrize(
    "isocentre",
    [
        np.ma.array([1.0, 180.0, 3.0], mask=[False, True, False]),
        (1.0, np.ma.masked, 3.0),
        (1.0, np.ma.array(180.0, mask=True), 3.0),
        # Not refused as other than a number first.
        (1.0, np.ma.array([180.0], mask=[True]), 3.0),
    ],
    ids=["masked-array", "masked-constant", "masked-0d-array", "masked-item-array"],
)
def test_a_masked_isocentre_is_refused(isocentre):
    with pytest.raises(ValueError, match=r"^isocentre must not be masked\.$"):
        _setup(isocentre=isocentre)


@pytest.mark.parametrize("shape", [(1, 3), (3, 1)])
@pytest.mark.parametrize("kind", [np.array, np.ma.array], ids=["array", "masked"])
def test_an_isocentre_array_has_shape_3(shape, kind):
    isocentre = kind(np.arange(1.0, 4.0).reshape(shape))
    with pytest.raises(ValueError, match=r"shape \(3,\).*isocentre\.reshape\(3\)"):
        _setup(isocentre=isocentre)
    # As the message advises.
    assert _setup(isocentre=isocentre.reshape(3)).isocentre == (1.0, 2.0, 3.0)
    with pytest.raises(ValueError, match=r"shape \(3,\), .*\(2, 3\)\.$"):
        _setup(isocentre=np.zeros((2, 3)))


def test_an_isocentre_whose_mask_has_another_shape_is_refused():
    # The mask is set as the caller could set it.
    # pylint: disable = protected-access
    isocentre = np.ma.array(_ISOCENTRE)
    isocentre._mask = np.zeros(2, dtype=bool)
    with pytest.raises(
        TypeError,
        match=r"^isocentre must not hold a masked array whose mask is not a NumPy "
        r"array of bools of its shape, as which of its values are masked is then "
        r"not known\. " + _GIVE_THE_ISOCENTRE,
    ):
        _setup(isocentre=isocentre)


@pytest.mark.parametrize("shape", [(1, 3), (3, 1)])
def test_a_masked_isocentre_of_another_shape_is_refused_as_masked(shape):
    # Before its shape is named: no advice is given for an isocentre whose
    # y is unknown, with 0 beneath the mask.
    isocentre = np.ma.array([10.0, 0.0, 30.0], mask=[False, True, False])
    with pytest.raises(ValueError, match=r"^isocentre must not be masked\.$"):
        _setup(isocentre=isocentre.reshape(shape))


def test_an_isocentre_of_another_length_is_refused_with_its_count():
    # A wrong argument, such as a flattened grid, is named by its length.
    with pytest.raises(ValueError, match="three values.*not 1000000"):
        _setup(isocentre=[0.0] * 10**6)
    with pytest.raises(ValueError, match="three values.*not 1000000"):
        _setup(isocentre=np.zeros(10**6))


class _IteratesOtherValues(np.ndarray):
    """An array whose iteration does not give its values."""

    # Deliberately unlike ndarray's own __iter__.
    def __iter__(self):  # pyright: ignore[reportIncompatibleMethodOverride]
        return iter([7.0, 8.0, 9.0])


class _ClaimsThreeValues(np.ndarray):
    """An array whose length says three, whatever it holds."""

    def __len__(self):
        return 3


class _Centimetres(np.ndarray):
    """A subclass of ndarray, such as a units library may give."""


# MaskedArray leaves tofile abstract.
class _IteratesItsData(np.ma.MaskedArray):  # pylint: disable=abstract-method
    """A masked array whose iteration gives the data beneath its mask."""

    def __iter__(self):
        return iter(self.data)


def _advice_for(changes):
    (name,) = changes
    return _GIVE_THE_ISOCENTRE if name == "isocentre" else _give_the_angle(name)


@pytest.mark.parametrize(
    "changes",
    [
        {"isocentre": np.array([1.0, 2.0, 3.0]).view(_Centimetres)},
        {"isocentre": np.array([1.0, 2.0, 3.0]).view(_IteratesOtherValues)},
        {"isocentre": np.arange(1.0, 7.0).view(_ClaimsThreeValues)},
        {"isocentre": [np.array(1.0).view(_Centimetres), 2.0, 3.0]},
        {"patient_support_angle": np.array(90.0).view(_Centimetres)},
    ],
    ids=["isocentre", "iterates-other-values", "claims-three", "item", "angle"],
)
def test_a_subclass_of_ndarray_is_refused(changes):
    # Its values may be in other units than mm or degrees, as for points.
    with pytest.raises(
        TypeError,
        match=r"^\w+ must not be a subclass of numpy\.ndarray, such as \w+, whose "
        r"values may be in other units\. " + _advice_for(changes),
    ):
        _setup(**changes)


@pytest.mark.parametrize(
    "changes",
    [
        {"isocentre": np.ma.array(np.array([1.0, 2.0, 3.0]).view(_Centimetres))},
        {
            "isocentre": np.ma.masked_invalid(
                np.array([1.0, 2.0, 3.0]).view(_Centimetres)
            )
        },
        {"isocentre": [np.ma.array(np.array(1.0).view(_Centimetres)), 2.0, 3.0]},
        {"patient_support_angle": np.ma.array(np.array(90.0).view(_Centimetres))},
    ],
    ids=["isocentre", "masked-invalid", "item", "angle"],
)
def test_a_masked_array_of_a_subclass_of_ndarray_is_refused(changes):
    # numpy.ma keeps the class that it holds, whose values may be in other
    # units, as for points.
    with pytest.raises(
        TypeError,
        match=r"^\w+ must not be a numpy\.ma\.MaskedArray of another class than "
        r"numpy\.ndarray or numpy\.memmap, such as _Centimetres, whose values may be "
        r"in other units\. " + _advice_for(changes),
    ):
        _setup(**changes)


def test_a_masked_array_of_what_is_not_a_class_is_refused():
    isocentre = np.ma.array([1.0, 2.0, 3.0])
    vars(isocentre)["_baseclass"] = "cm"
    with pytest.raises(
        TypeError,
        match=r"^isocentre must not be a numpy\.ma\.MaskedArray of another class than "
        r"numpy\.ndarray or numpy\.memmap, whose values may be in other units\. "
        + _GIVE_THE_ISOCENTRE,
    ):
        _setup(isocentre=isocentre)


@pytest.mark.parametrize(
    ("make", "message"),
    [
        (lambda matrix: matrix, "a subclass of numpy.ndarray, such as matrix"),
        (np.ma.array, "a numpy.ma.MaskedArray of .*, such as matrix"),
    ],
    ids=["matrix", "masked-matrix"],
)
def test_a_matrix_isocentre_is_refused_as_a_subclass(make, message):
    with warnings.catch_warnings():
        # NumPy no longer recommends matrix, but it is still met.
        warnings.simplefilter("ignore", PendingDeprecationWarning)
        matrix = np.matrix([1.0, 2.0, 3.0])
        isocentre = make(matrix)
    # Not advised to reshape it: a matrix keeps two dimensions.
    with pytest.raises(TypeError, match=message):
        _setup(isocentre=isocentre)


@pytest.mark.parametrize(
    "changes",
    [
        {"isocentre": np.ma.array([180.0, 2.0, 3.0], mask=[True, False, False])},
        {"patient_support_angle": np.ma.array(90.0)},
    ],
    ids=["isocentre", "angle"],
)
def test_a_subclass_of_a_masked_array_is_refused(changes):
    # A subclass of MaskedArray could keep its mask elsewhere, or its values
    # in other units.
    ((name, masked),) = changes.items()
    with pytest.raises(
        TypeError,
        match=rf"^{name} must not be a subclass of numpy\.ma\.MaskedArray, such as "
        r"_IteratesItsData, which may keep its mask elsewhere or hold its values in "
        r"other units\. " + _advice_for(changes),
    ):
        _setup(**{name: masked.view(_IteratesItsData)})


@pytest.mark.parametrize(
    "changes",
    [
        {"isocentre": np.ma.array([1.0, 180.0, 3.0], mask=[False, True, False])},
        {"isocentre": [1.0, np.ma.array(180.0, mask=True), 3.0]},
        {"patient_support_angle": np.ma.array(10.0, mask=True)},
    ],
    ids=["isocentre", "isocentre-item", "angle"],
)
def test_a_mask_under_a_key_that_is_not_a_str_is_refused(changes):
    # Each masked array is checked as the points are: attribute lookup, and
    # so numpy.ma, compares such a key by its own code, so which entry is
    # read as the mask is not known.
    for value in changes.values():
        masked = value[1] if isinstance(value, list) else value
        namespace = vars(masked)
        namespace[_NameOfTheMask()] = namespace.pop("_mask")
        assert np.ma.is_masked(masked)
    _NameOfTheMask.compared.clear()
    with pytest.raises(
        TypeError,
        match=r"namespace has a key that is not a str, as which of its entries "
        r"numpy\.ma reads as the mask, or as the class that it holds, is then not "
        r"known\. " + _advice_for(changes),
    ):
        _setup(**changes)
    assert not _NameOfTheMask.compared


def test_the_isocentre_is_taken_as_the_list_holds_it_when_given():
    # A value's conversion can run the caller's code, which here changes the
    # list; the values are those that the list held when it was given.
    values: list[object] = []

    class ChangesTheList(float):
        def __float__(self):
            values[1] = np.ma.masked
            del values[2]
            return float.__float__(self)

    values.extend([ChangesTheList(1.0), 2.0, 3.0])
    assert _setup(isocentre=values).isocentre == (1.0, 2.0, 3.0)


def test_each_isocentre_value_is_checked_before_it_is_kept():
    # The second value is masked while the first is converted, before the
    # second is read.
    second = np.ma.array(180.0, mask=False)

    class MasksTheNext(float):
        def __float__(self):
            second[...] = np.ma.masked
            return float.__float__(self)

    with pytest.raises(ValueError, match="isocentre must not be masked"):
        _setup(isocentre=(MasksTheNext(1.0), second, 3.0))


def test_a_pydicom_isocenter_position_is_accepted_as_it_is():
    pydicom = pytest.importorskip("pydicom")
    control_point = pydicom.Dataset()
    control_point.IsocenterPosition = ["1.5", "-2.25", "3"]
    # pylint: disable-next = unidiomatic-typecheck
    assert type(control_point.IsocenterPosition) is pydicom.multival.MultiValue
    setup = _setup(isocentre=control_point.IsocenterPosition)
    assert setup.isocentre == (1.5, -2.25, 3.0)
    # pylint: disable-next = unidiomatic-typecheck
    assert all(type(value) is float for value in setup.isocentre)


def test_a_subclass_of_multivalue_is_refused():
    multival = pytest.importorskip("pydicom.multival")

    class NamesItsValues(multival.MultiValue):
        pass

    isocentre = NamesItsValues(float, _ISOCENTRE[::-1])
    with pytest.raises(TypeError, match=_NOT_A_LIST):
        _setup(isocentre=isocentre)


class _LoadsWhenRead(types.ModuleType):
    """A module, such as a lazily loaded one, that loads when it is read."""

    def __getattribute__(self, name):
        raise ImportError(f"{name} was read")


def test_multivalue_is_found_without_loading_a_module(monkeypatch):
    # A MultiValue exists only once pydicom.multival is loaded, so its class
    # is looked up in the module's namespace as it is, without loading it.
    stand_in = _LoadsWhenRead("pydicom.multival")
    monkeypatch.setitem(sys.modules, "pydicom.multival", stand_in)
    with pytest.raises(TypeError, match=_NOT_A_LIST):
        _setup(isocentre=collections.deque(_ISOCENTRE))
    assert _setup(isocentre=list(_ISOCENTRE)).isocentre == _ISOCENTRE
    # Nor is anything else in its place taken for a module, or read.
    for odd in (None, _Unread()):
        monkeypatch.setitem(sys.modules, "pydicom.multival", odd)
        with pytest.raises(TypeError, match=_NOT_A_LIST):
            _setup(isocentre=collections.deque(_ISOCENTRE))


def test_a_missing_isocentre_is_named_as_missing():
    # pydicom reads an empty Isocenter Position (300A,012C), whose value is
    # unknown, as None, and Dataset.get gives None for an absent one, which
    # at a later control point is unchanged from control point 0.
    with pytest.raises(
        ValueError,
        match=(
            r"three values.*not None\. .*Isocenter Position \(300A,012C\)"
            r".*absent from a later control point.*control point 0"
            r".*empty.*unknown.*verified source in the same frame of reference"
        ),
    ):
        _setup(isocentre=None)


def test_a_dataclass_subclass_is_checked_too():
    @dataclasses.dataclass(frozen=True, kw_only=True)
    class _Labelled(PatientSetup):
        label: str = ""

    labelled = _Labelled(patient_position="HFS", isocentre=[1, 2, 3], label="a")
    assert labelled.isocentre == (1.0, 2.0, 3.0)
    assert labelled.label == "a"
    with pytest.raises(ValueError, match="three values"):
        _Labelled(patient_position="HFS", isocentre=None)  # type: ignore[arg-type]


def test_replace_checks_the_new_values():
    setup = _setup(isocentre=[1, 2, 3], table_top_pitch_angle=2)
    replaced = dataclasses.replace(setup, isocentre=np.array([4, 5, 6]))
    assert replaced.isocentre == (4.0, 5.0, 6.0)
    assert replaced.table_top_pitch_angle == 2.0
    with pytest.raises(ValueError, match="finite"):
        dataclasses.replace(setup, patient_support_angle=math.nan)


@pytest.mark.parametrize("value", [math.nan, math.inf, -math.inf])
def test_the_isocentre_is_finite(value):
    with pytest.raises(ValueError, match="finite"):
        _setup(isocentre=(0.0, value, 0.0))


@pytest.mark.parametrize(
    "isocentre",
    [
        *(
            (0.0, value, 0.0)
            for value in ("1", None, True, 1j, np.timedelta64(90, "ns"))
        ),
        (0.0, np.datetime64(90, "ns"), 0.0),
        np.array([1 + 0j, 2, 3]),
        np.array([True, False, True]),
    ],
    ids=[
        "str",
        "none",
        "bool",
        "complex",
        "duration",
        "date",
        "complex-array",
        "bools",
    ],
)
def test_the_isocentre_holds_real_numbers(isocentre):
    with pytest.raises(
        TypeError,
        match=r"^isocentre must hold real numbers, not \w+\. " + _GIVE_THE_ISOCENTRE,
    ):
        _setup(isocentre=isocentre)


@pytest.mark.parametrize("name", ANGLES)
@pytest.mark.parametrize("value", [math.nan, math.inf])
def test_angles_are_finite(name, value):
    with pytest.raises(ValueError, match=name):
        _setup(**{name: value})


@pytest.mark.parametrize("name", [*ANGLES, "isocentre"])
@pytest.mark.parametrize(
    "value",
    [10**400, fractions.Fraction(10**400, 3)],
    ids=["int", "fraction"],
)
def test_values_beyond_the_range_of_a_float_are_refused(name, value):
    changes = {name: (0.0, value, 0.0) if name == "isocentre" else value}
    with pytest.raises(ValueError, match="range of a float"):
        _setup(**changes)


@pytest.mark.parametrize("name", ANGLES)
@pytest.mark.parametrize(
    "value",
    [
        "90",
        None,
        False,
        1j,
        (90.0,),
        # NumPy counts timedelta64 among its integer types, and numbers.Real
        # admits it, so 90 ns would otherwise become 90 degrees.
        np.timedelta64(90, "ns"),
        np.datetime64(90, "ns"),
    ],
)
def test_angles_are_real_numbers(name, value):
    with pytest.raises(
        TypeError,
        match=rf"^{name} must be a real number, not \w+\. " + _give_the_angle(name),
    ):
        _setup(**{name: value})


@pytest.mark.parametrize("name", ANGLES)
def test_an_angle_may_be_a_0d_array(name):
    assert getattr(_setup(**{name: np.array(360.0)}), name) == 360.0


@pytest.mark.parametrize("name", ANGLES)
@pytest.mark.parametrize(
    "angle",
    [
        np.ma.array(90.0, mask=True),
        np.ma.masked,
        # Whatever its shape: not refused as other than a number first.
        np.ma.array([90.0], mask=[True]),
        np.ma.array([[90.0, 0.0]], mask=[[True, False]]),
    ],
    ids=["0d", "masked-constant", "shape-1", "shape-1-2"],
)
def test_a_masked_angle_is_refused(name, angle):
    with pytest.raises(ValueError, match=rf"^{name} must not be masked\.$"):
        _setup(**{name: angle})


@pytest.mark.parametrize("name", [*ANGLES, "isocentre"])
def test_a_decimal_is_refused_with_how_to_convert_it(name):
    # pydicom gives Decimal values (DSdecimal) when use_DS_decimal is set.
    value = decimal.Decimal("90")
    changes = {name: (0.0, value, 0.0) if name == "isocentre" else value}
    with pytest.raises(TypeError, match="Decimal.*float"):
        _setup(**changes)


def test_the_setup_is_keyword_only():
    with pytest.raises(TypeError):
        # pylint: disable-next = too-many-function-args, missing-kwoa
        PatientSetup("HFS", (1.0, 2.0, 3.0))


def test_the_setup_is_frozen():
    setup = _setup()
    with pytest.raises(dataclasses.FrozenInstanceError):
        setup.patient_support_angle = 90.0  # type: ignore[misc]


def test_equal_setups_are_equal_and_hash_equally():
    first = _setup(isocentre=np.array([1.0, 2.0, 3.0]), table_top_pitch_angle=2)
    second = _setup(isocentre=[1, 2, 3], table_top_pitch_angle=2.0)
    assert first == second
    assert hash(first) == hash(second)
    assert first != _setup(table_top_pitch_angle=2.5)


def test_the_setup_pickles():
    setup = _setup(patient_position="HFDL", patient_support_angle=270.0)
    assert pickle.loads(pickle.dumps(setup)) == setup


@pytest.mark.parametrize(
    "changes",
    [
        {"isocentre": _RaisesWhenRead()},
        {"isocentre": [_RaisesWhenRead(), 0.0, 0.0]},
        {"patient_support_angle": _RaisesWhenRead()},
        {"table_top_pitch_angle": _RaisesWhenRead()},
    ],
    ids=["isocentre", "isocentre-item", "support-angle", "pitch-angle"],
)
def test_a_value_that_is_not_a_number_is_refused_without_reading_it(changes):
    # Whatever its attributes would do if read, it gives the documented
    # TypeError, and none of them is read.
    _RaisesWhenRead.reads.clear()
    with pytest.raises(TypeError, match="not _RaisesWhenRead"):
        _setup(**changes)
    assert not _RaisesWhenRead.reads


@pytest.mark.parametrize(
    "changes",
    [
        {"isocentre": _NamedHostilely()},
        {"isocentre": [_NamedHostilely(), 0.0, 0.0]},
        {"patient_support_angle": _NamedHostilely()},
        {
            "isocentre": np.ma.MaskedArray([1.0, 2.0, 3.0]).view(
                type(_HostileName("_NamedHostilely"), (np.ma.MaskedArray,), {})
            )
        },
        {
            "isocentre": np.zeros(3).view(
                type(_HostileName("_NamedHostilely"), (np.ndarray,), {})
            )
        },
        {
            "isocentre": type(_HostileName("_NamedHostilely"), (tuple,), {})(
                (1.0, 2.0, 3.0)
            )
        },
        {"isocentre": type(_HostileName("_NamedHostilely"), (str,), {})("123")},
        {
            "isocentre": np.ma.array(
                np.zeros(3).view(
                    type(_HostileName("_NamedHostilely"), (np.ndarray,), {})
                )
            )
        },
    ],
    ids=[
        "isocentre",
        "isocentre-item",
        "angle",
        "masked-array-subclass",
        "array-subclass",
        "tuple-subclass",
        "str-subclass",
        "masked-array-of-an-array-subclass",
    ],
)
def test_a_refused_type_is_named_as_plain_text(changes):
    # A type's name may be a subclass of str, whose own formatting is not
    # used.
    _HostileName.formatted.clear()
    with pytest.raises(TypeError, match="_NamedHostilely"):
        _setup(**changes)
    assert not _HostileName.formatted
