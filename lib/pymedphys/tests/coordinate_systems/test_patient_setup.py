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

import dataclasses
import fractions
import math
import pickle

from pymedphys._imports import numpy as np
from pymedphys._imports import pytest

from pymedphys.coordinate_systems import PatientSetup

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
    with pytest.raises(ValueError) as raised:
        _setup(patient_position=position)
    message = str(raised.value)
    assert repr(position) in message
    for supported in SUPPORTED:
        assert supported in message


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
    [(1.0, 2.0), (1.0, 2.0, 3.0, 4.0), [[1.0, 2.0, 3.0]], 5.0],
    ids=["two", "four", "nested", "scalar"],
)
def test_the_isocentre_has_three_values(isocentre):
    with pytest.raises(ValueError, match="three"):
        _setup(isocentre=isocentre)


@pytest.mark.parametrize(
    "isocentre", [b"123", bytearray(b"123"), "123"], ids=["bytes", "bytearray", "str"]
)
def test_text_is_not_an_isocentre(isocentre):
    # Iterating b"123" gives its character codes, (49, 50, 51).
    with pytest.raises(TypeError, match="isocentre"):
        _setup(isocentre=isocentre)


def test_a_missing_isocentre_is_named_as_missing():
    # An empty or absent Isocenter Position (300A,012C) reads as None.
    with pytest.raises(ValueError, match="three values.*not None"):
        _setup(isocentre=None)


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
