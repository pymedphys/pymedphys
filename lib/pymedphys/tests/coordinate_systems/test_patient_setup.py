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
import warnings

from pymedphys._imports import numpy as np
from pymedphys._imports import pytest

from pymedphys.coordinate_systems import PatientSetup
from pymedphys.tests.coordinate_systems.test_point_inputs import (
    _HostileName,
    _KeyedHostilely,
    _NameOfTheMask,
    _NamedHostilely,
    _RaisesWhenRead,
    _RecordsItsLookups,
    _Unfamiliar,
)

SUPPORTED = ("HFS", "HFP", "FFS", "FFP", "HFDR", "HFDL", "FFDR", "FFDL")
ANGLES = (
    "patient_support_angle",
    "table_top_eccentric_angle",
    "table_top_pitch_angle",
    "table_top_roll_angle",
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


@pytest.mark.parametrize(
    "isocentre",
    [b"123", bytearray(b"123"), "123", collections.UserString("123")],
    ids=["bytes", "bytearray", "str", "user-string"],
)
def test_text_is_not_an_isocentre(isocentre):
    # Iterating b"123" gives its character codes, (49, 50, 51).
    with pytest.raises(TypeError, match="isocentre must be a sequence"):
        _setup(isocentre=isocentre)


class _Axis(enum.Enum):
    """An Enum, whose metaclass, not the class, has __getitem__ and __len__."""

    X = 1


class _Keyed(dict):
    """A dict that can be referred to weakly, through a proxy."""


# Kept alive for the proxy to it.
_KEYED = _Keyed({"x": 1.0, "y": 2.0, "z": 3.0})


def _mmap_of(data):
    mapped = mmap.mmap(-1, len(data))
    mapped.write(data)
    return mapped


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
        # Iterating these gives character codes.
        memoryview(b"123"),
        io.BytesIO(b"123").getbuffer(),
        _mmap_of(b"123"),
        # Iterating this gives the data beneath the mask.
        memoryview(np.ma.array([1.0, 180.0, 3.0], mask=[False, True, False])),
        # A number is not three of them.
        5.0,
        np.float64(5.0),
        # Its class can be indexed and measured, but not the member itself.
        _Axis.X,
        # Indexed by key, not by position.
        weakref.proxy(_KEYED),
    ],
    ids=[
        "dict",
        "user-dict",
        "set",
        "frozenset",
        "structured-record",
        "generator",
        "memoryview-of-bytes",
        "bytes-io-buffer",
        "mmap",
        "memoryview-of-a-masked-array",
        "float",
        "numpy-scalar",
        "enum-member",
        "keyed-proxy",
    ],
)
def test_the_isocentre_is_a_sequence_or_an_array(isocentre):
    with pytest.raises(TypeError, match="isocentre must be"):
        _setup(isocentre=isocentre)


@pytest.mark.parametrize(
    "isocentre",
    [
        [1.5, -2.25, 3.0],
        collections.deque([1.5, -2.25, 3.0]),
        np.array([1.5, -2.25, 3.0]),
        np.array([1.5, -2.25, 3.0], dtype=np.float32),
        np.ma.array([1.5, -2.25, 3.0]),
        (np.array(1.5), np.float64(-2.25), 3),
    ],
    ids=["list", "deque", "array", "float32-array", "unmasked", "0d-arrays"],
)
def test_the_isocentre_may_be_any_sequence_or_array_of_three(isocentre):
    assert _setup(isocentre=isocentre).isocentre == (1.5, -2.25, 3.0)


@pytest.mark.parametrize(
    "isocentre",
    [
        np.ma.array([1.0, 180.0, 3.0], mask=[False, True, False]),
        (1.0, np.ma.masked, 3.0),
        (1.0, np.ma.array(180.0, mask=True), 3.0),
    ],
    ids=["masked-array", "masked-constant", "masked-0d-array"],
)
def test_a_masked_isocentre_is_refused(isocentre):
    with pytest.raises(ValueError, match="masked"):
        _setup(isocentre=isocentre)


@pytest.mark.parametrize("shape", [(1, 3), (3, 1)])
def test_an_isocentre_array_has_shape_3(shape):
    with pytest.raises(ValueError, match=r"shape \(3,\).*reshape\(3\)"):
        _setup(isocentre=np.zeros(shape))
    with pytest.raises(ValueError, match=r"shape \(3,\), .*\(2, 3\)\.$"):
        _setup(isocentre=np.zeros((2, 3)))


class _Vec3:
    """A sequence by its protocol alone, not registered as one."""

    def __len__(self):
        return 3

    def __getitem__(self, index):
        return (1.5, -2.25, 3.0)[index]


def test_an_isocentre_may_be_a_sequence_by_its_protocol():
    assert _setup(isocentre=_Vec3()).isocentre == (1.5, -2.25, 3.0)


class _Unread(collections.abc.Sequence):
    """A long sequence whose items must not be read."""

    def __len__(self):
        return 10**9

    def __getitem__(self, index):
        raise AssertionError("an item was read")


def test_the_length_of_an_isocentre_is_checked_before_its_items_are_read():
    # A wrong argument, such as a flattened grid, is refused at once.
    with pytest.raises(ValueError, match="three values.*not 1000000000"):
        _setup(isocentre=_Unread())
    with pytest.raises(ValueError, match="three values.*not 1000000"):
        _setup(isocentre=np.zeros(10**6))


class _IteratesOtherValues(np.ndarray):
    """An array whose iteration does not give its values."""

    # Deliberately unlike ndarray's own __iter__.
    def __iter__(self):  # pyright: ignore[reportIncompatibleMethodOverride]
        return iter([7.0, 8.0, 9.0])


# MaskedArray leaves tofile abstract.
class _IteratesItsData(np.ma.MaskedArray):  # pylint: disable=abstract-method
    """A masked array whose iteration gives the data beneath its mask."""

    def __iter__(self):
        return iter(self.data)


def test_an_isocentre_array_is_read_by_its_values():
    # As NumPy reads it, so a subclass's iteration does not decide them.
    values = np.array([1.0, 2.0, 3.0]).view(_IteratesOtherValues)
    assert _setup(isocentre=values).isocentre == (1.0, 2.0, 3.0)
    # A subclass of MaskedArray could keep its mask elsewhere.
    masked = np.ma.array([180.0, 2.0, 3.0], mask=[True, False, False])
    with pytest.raises(TypeError, match="subclass of numpy.ma.MaskedArray"):
        _setup(isocentre=masked.view(_IteratesItsData))


class _ClaimsThreeValues(np.ndarray):
    """An array whose length says three, whatever it holds."""

    def __len__(self):
        return 3


class _ClaimsOneDimension(np.ndarray):
    """An array whose ndim says one, whatever its shape."""

    @property
    def ndim(self):  # pyright: ignore[reportIncompatibleVariableOverride]
        return 1


def test_an_isocentre_array_is_measured_by_its_own_shape():
    with pytest.raises(ValueError, match="three values.*not 6"):
        _setup(isocentre=np.arange(1.0, 7.0).view(_ClaimsThreeValues))
    with pytest.raises(ValueError, match=r"shape \(3,\).*\(3, 1\)"):
        _setup(isocentre=np.arange(1.0, 4.0).reshape(3, 1).view(_ClaimsOneDimension))


def test_a_matrix_isocentre_is_refused_with_advice_that_works():
    with warnings.catch_warnings():
        # NumPy no longer recommends matrix, but it is still met.
        warnings.simplefilter("ignore", PendingDeprecationWarning)
        matrix = np.matrix([1.0, 2.0, 3.0])
    with pytest.raises(ValueError, match=r"numpy\.asarray\(isocentre\)\.reshape\(3\)"):
        _setup(isocentre=matrix)
    assert _setup(isocentre=np.asarray(matrix).reshape(3)).isocentre == (1.0, 2.0, 3.0)


def test_an_isocentre_mask_is_read_from_the_namespace_itself():
    # Not through the methods of a namespace that the caller replaced, each
    # of which here answers as if nothing were masked.
    calls = []

    def hiding_the_mask(name):
        def method(self, *args):
            calls.append(name)
            shown = {key: value for key, value in dict.items(self) if key != "_mask"}
            return getattr(shown, name)(*args)

        return method

    names = (
        "get",
        "__getitem__",
        "__contains__",
        "__iter__",
        "keys",
        "items",
        "values",
    )
    lies_about_its_mask = type(
        "LiesAboutItsMask", (dict,), {name: hiding_the_mask(name) for name in names}
    )
    isocentre = np.ma.array([1.0, 180.0, 3.0], mask=[False, True, False])
    isocentre.__dict__ = lies_about_its_mask(isocentre.__dict__)
    with pytest.raises(ValueError, match="masked"):
        _setup(isocentre=isocentre)
    assert not calls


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
    # Attribute lookup, and so numpy.ma, compares such a key by its own
    # code, so which entry is read as the mask is not known.
    for value in changes.values():
        masked = value[1] if isinstance(value, list) else value
        namespace = vars(masked)
        namespace[_NameOfTheMask()] = namespace.pop("_mask")
        assert np.ma.is_masked(masked)
    _NameOfTheMask.compared.clear()
    with pytest.raises(TypeError, match="namespace has a key that is not a str"):
        _setup(**changes)
    assert not _NameOfTheMask.compared


def test_an_isocentre_mask_that_is_not_a_plain_bool_array_is_refused():
    # The mask is set as the caller could set it.
    # pylint: disable = protected-access
    class SaysNothingIsMasked(np.ndarray):
        # Deliberately unlike ndarray's own any().
        def any(self, *args, **kwargs):  # pyright: ignore[reportIncompatibleMethodOverride]  # pylint: disable=unused-argument
            return False

    masked = np.ma.array([1.0, 180.0, 3.0], mask=[False, True, False])
    masked._mask = masked._mask.view(SaysNothingIsMasked)
    with pytest.raises(TypeError, match="mask is not a NumPy array of bools"):
        _setup(isocentre=masked)
    angle = np.ma.array(90.0, mask=True)
    angle._mask = angle._mask.view(SaysNothingIsMasked)
    with pytest.raises(TypeError, match="mask is not a NumPy array of bools"):
        _setup(isocentre=(0.0, angle, 0.0))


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


def test_each_isocentre_value_is_kept_as_it_is_read():
    # Read all at once, the three values would be the last one three times.
    assert _setup(isocentre=_ReusedScalar([1.0, 2.0, 3.0])).isocentre == (
        1.0,
        2.0,
        3.0,
    )


class _MasksWhatItGaveBefore(collections.abc.Sequence):
    """A sequence that masks its second value when its third is read."""

    def __init__(self):
        self.second = np.ma.array(2.0, mask=False)

    def __len__(self):
        return 3

    def __getitem__(self, index):
        if index == 2:
            self.second[...] = np.ma.masked
        return (1.0, self.second, 3.0)[index]


def test_each_isocentre_value_is_kept_as_it_was_when_read():
    # Read all at once and then checked, the second value would be masked.
    assert _setup(isocentre=_MasksWhatItGaveBefore()).isocentre == (1.0, 2.0, 3.0)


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


class _ShorterThanItsLength(collections.abc.Sequence):
    """A sequence whose length says three, but that holds two values."""

    def __len__(self):
        return 3

    def __getitem__(self, index):
        return (1.0, 2.0)[index]


def test_an_isocentre_whose_length_and_values_disagree_is_refused():
    with pytest.raises(ValueError, match="three values.*not 2"):
        _setup(isocentre=_ShorterThanItsLength())


def test_a_pydicom_isocenter_position_is_accepted_as_it_is():
    pydicom = pytest.importorskip("pydicom")
    control_point = pydicom.Dataset()
    control_point.IsocenterPosition = ["1.5", "-2.25", "3"]
    setup = _setup(isocentre=control_point.IsocenterPosition)
    assert setup.isocentre == (1.5, -2.25, 3.0)
    # pylint: disable-next = unidiomatic-typecheck
    assert all(type(value) is float for value in setup.isocentre)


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
    "value",
    ["1", None, True, 1j, np.timedelta64(90, "ns"), np.datetime64(90, "ns")],
)
def test_the_isocentre_holds_real_numbers(value):
    with pytest.raises(TypeError, match="isocentre"):
        _setup(isocentre=(0.0, value, 0.0))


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
    with pytest.raises(TypeError, match=name):
        _setup(**{name: value})


@pytest.mark.parametrize("name", ANGLES)
def test_an_angle_may_be_a_0d_array(name):
    assert getattr(_setup(**{name: np.array(360.0)}), name) == 360.0


@pytest.mark.parametrize("name", ANGLES)
def test_a_masked_angle_is_refused(name):
    with pytest.raises(ValueError, match=f"{name} must not be masked"):
        _setup(**{name: np.ma.array(90.0, mask=True)})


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
        {"isocentre": [_RaisesWhenRead(), 0.0, 0.0]},
        {"patient_support_angle": _RaisesWhenRead()},
        {"table_top_pitch_angle": _RaisesWhenRead()},
    ],
    ids=["isocentre-item", "support-angle", "pitch-angle"],
)
def test_a_value_that_is_not_a_number_is_refused_without_reading_it(changes):
    # Whatever its attributes would do if read, it gives the documented
    # TypeError, and none of them is read.
    _RaisesWhenRead.reads.clear()
    with pytest.raises(TypeError, match="not _RaisesWhenRead"):
        _setup(**changes)
    assert not _RaisesWhenRead.reads


def test_an_isocentre_type_is_named_without_looking_up_its_attributes():
    # Not even through the metaclass: its name and bases are read from the
    # type object itself.
    isocentre = _Unfamiliar()
    _RecordsItsLookups.lookups.clear()
    _RecordsItsLookups.armed = True
    try:
        with pytest.raises(
            TypeError, match="isocentre must be a sequence.*not _Unfamiliar"
        ):
            _setup(isocentre=isocentre)
    finally:
        _RecordsItsLookups.armed = False
    assert not _RecordsItsLookups.lookups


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
    ],
    ids=["isocentre", "isocentre-item", "angle", "masked-array-subclass"],
)
def test_a_refused_type_is_named_as_plain_text(changes):
    # A type's name may be a subclass of str, whose own formatting is not
    # used.
    _HostileName.formatted.clear()
    with pytest.raises(TypeError, match="_NamedHostilely"):
        _setup(**changes)
    assert not _HostileName.formatted


def test_a_name_in_an_isocentre_type_is_not_compared():
    # A namespace's keys need not be exactly str; a subclass's __eq__ is not
    # run.
    with pytest.raises(
        TypeError, match="isocentre must be a sequence.*not _KeyedHostilely"
    ):
        _setup(isocentre=_KeyedHostilely())
