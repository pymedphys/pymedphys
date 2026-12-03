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

# pyright: strict, reportMissingTypeStubs=false

"""Where the patient lies relative to the treatment machine, nominally."""

from __future__ import annotations

import collections
import decimal
import math
import mmap
import numbers
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, Literal, cast, get_args

from pymedphys._imports import numpy as np

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping
    from typing import Any, Self

    from numpy.typing import NDArray

PatientPosition = Literal["HFS", "HFP", "FFS", "FFP", "HFDR", "HFDL", "FFDR", "FFDL"]
"""The Patient Position (0018,5100) defined terms that are supported.

The eight recumbent head first and feet first positions of DICOM PS3.3
C.7.3.1.1.2.
"""

PATIENT_POSITIONS: Final[tuple[PatientPosition, ...]] = get_args(PatientPosition)

_ANGLES: Final = (
    "patient_support_angle",
    "table_top_eccentric_angle",
    "table_top_pitch_angle",
    "table_top_roll_angle",
)


# The constructor is written out, as it takes the isocentre as any sequence or
# array of three numbers, and stores it as a tuple. The checks stay in
# __post_init__, which the constructor of a dataclass subclass also calls.
@dataclass(frozen=True, slots=True, kw_only=True, init=False)
class PatientSetup:
    """Where the patient lies relative to the treatment machine, nominally.

    It holds what a conversion between "IEC fixed" and either patient
    system needs, in the units of the RT Plan attributes it mirrors. The
    values are checked, and stored as floats, when the setup is made. The
    isocentre and the angles are those of one beam and control point: the
    ones the converted points are wanted for.

    Parameters
    ----------
    patient_position : {"HFS", "HFP", "FFS", "FFP", "HFDR", "HFDL", "FFDR", "FFDL"}
        How the patient lies on the table top, as a Patient Position
        (0018,5100) defined term (DICOM PS3.3 C.7.3.1.1.2): head first (HF)
        or feet first (FF), and supine (S), prone (P), decubitus right (DR),
        or decubitus left (DL). Head first is read as the head toward the
        gantry. DICOM says of this attribute that it "does not provide an
        exact mathematical relationship of the patient to the imaging
        equipment", so a conversion that uses it is exact only for a patient
        who lies exactly as the term says, with the patient's axes along the
        table top's. A patient turned relative to the table top by other
        angles, such as on a pitched or rolled fixation device, is not
        covered.
    isocentre : sequence or numpy.ndarray of three floats
        The isocentre (x, y, z) in "DICOM patient" coordinates, in mm, as
        Isocenter Position (300A,012C) gives it, as a sequence, such as a
        list or a tuple, or as a NumPy array of shape (3,). A sequence's
        values are each read once, by index, and checked and kept as a float
        before the next is read; an array's values are read together. It is
        stored as a tuple of floats. It is the origin of "IEC fixed",
        so it must be in the same patient frame as the points converted
        with this setup, and must be known. Isocenter Position is Type 2C,
        and may be empty when its value is unknown; pydicom reads an empty
        value as None, which is refused with a ValueError.
    patient_support_angle : float, optional
        Patient Support Angle (300A,0122), in degrees. It is read as
        increasing counter-clockwise, seen from above. Default 0.
    table_top_eccentric_angle : float, optional
        Table Top Eccentric Angle (300A,0125), in degrees. Default 0. The
        supported domain for conversions between "IEC fixed" and either
        patient system is zero or a whole number of turns, and other values
        are refused there. The reference page says why.
    table_top_pitch_angle : float, optional
        Table Top Pitch Angle (300A,0140), in degrees. A positive pitch
        raises the table top's +y end, the end toward the gantry when the
        patient support angle is 0. Pitch turns the table top about its own
        x axis, which turns with the patient support. Default 0.
    table_top_roll_angle : float, optional
        Table Top Roll Angle (300A,0144), in degrees. A positive roll lowers
        the table top's +x side, on the right of an observer who faces the
        gantry when the patient support angle is 0. Roll turns the table top
        about its own y axis, after pitch. Default 0.

    Raises
    ------
    TypeError
        If ``patient_position`` is not a string; if the isocentre is neither
        None nor a sequence, such as a list or a tuple, or a NumPy array; if
        it is given as text or bytes, whose items would be read as characters
        or their codes, or as a memoryview or an mmap, which are buffers
        (convert a buffer to a list or a NumPy array first); if the
        isocentre, an item of it, or an angle is a subclass of
        numpy.ma.MaskedArray, or a masked array whose mask is neither
        numpy.ma.nomask nor a NumPy array of bools of its shape; or if an
        item of the isocentre or an angle is not a real number. A bool, a
        NumPy duration (timedelta64), and a :class:`decimal.Decimal`, such
        as pydicom gives with its ``use_DS_decimal`` option, are not
        accepted as numbers; convert a Decimal with :func:`float` first.
    ValueError
        If ``patient_position`` is not one of the eight supported terms; if
        the isocentre is None, as pydicom gives for an empty Isocenter
        Position, or does not hold three values, or is an array not of shape
        (3,); or if the isocentre or an angle is masked, is not finite, or is
        beyond the range of a float.

    Notes
    -----
    DICOM places no limit on the range of these angles (PS3.3 C.8.8.14.13),
    so any finite angle is accepted when the setup is made, and angles a
    whole number of turns apart give the same conversion. A conversion
    between "IEC fixed" and either patient system refuses a Table Top
    Eccentric Angle outside its supported domain, as above. Each angle's
    default of 0 states that the angle is zero.
    """

    patient_position: PatientPosition
    isocentre: tuple[float, float, float]
    patient_support_angle: float = 0.0
    table_top_eccentric_angle: float = 0.0
    table_top_pitch_angle: float = 0.0
    table_top_roll_angle: float = 0.0

    def __init__(
        self,
        *,
        patient_position: PatientPosition,
        isocentre: Sequence[float] | NDArray[Any],
        patient_support_angle: float = 0.0,
        table_top_eccentric_angle: float = 0.0,
        table_top_pitch_angle: float = 0.0,
        table_top_roll_angle: float = 0.0,
    ) -> None:
        given = {
            "patient_position": patient_position,
            "isocentre": isocentre,
            "patient_support_angle": patient_support_angle,
            "table_top_eccentric_angle": table_top_eccentric_angle,
            "table_top_pitch_angle": table_top_pitch_angle,
            "table_top_roll_angle": table_top_roll_angle,
        }
        for name, value in given.items():
            object.__setattr__(self, name, value)
        self.__post_init__()

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "patient_position", _checked_position(self.patient_position)
        )
        object.__setattr__(self, "isocentre", _isocentre(self.isocentre))
        for name in _ANGLES:
            object.__setattr__(self, name, _finite_real(getattr(self, name), name))

    if TYPE_CHECKING:
        # Type checkers do not make one for a dataclass without its own
        # constructor; dataclasses makes it at run time (Python 3.13+).
        def __replace__(  # pylint: disable = unused-argument
            self,
            *,
            patient_position: PatientPosition = ...,
            isocentre: Sequence[float] | NDArray[Any] = ...,
            patient_support_angle: float = ...,
            table_top_eccentric_angle: float = ...,
            table_top_pitch_angle: float = ...,
            table_top_roll_angle: float = ...,
        ) -> Self: ...


def _checked_position(position: object) -> PatientPosition:
    """The Patient Position as plain text, once it is a supported term."""
    if not issubclass(type(position), str):
        raise TypeError(
            "patient_position must be a string, a Patient Position defined "
            f"term such as 'HFS', not {type_name(type(position))}."
        )
    # Compared and kept as plain text, not as a subclass of str says it
    # compares; str.__str__ gives a subclass's text as a str.
    position = str.__str__(cast(str, position))
    for term in PATIENT_POSITIONS:
        if position == term:
            return term
    supported = ", ".join(repr(term) for term in PATIENT_POSITIONS)
    # The value is not repeated, as a malformed file may hold other text,
    # such as a name, in its place. str's own methods, not a subclass's.
    as_written = (
        " Give the term in capitals, without spaces, as DICOM writes it."
        if str.upper(str.strip(position)) in PATIENT_POSITIONS
        else ""
    )
    raise ValueError(
        "patient_position must be one of the eight supported Patient "
        "Position (0018,5100) defined terms, the recumbent head first and "
        f"feet first positions: {supported}.{as_written}"
    )


def _isocentre(value: object) -> tuple[float, float, float]:
    if value is None:  # an empty or absent Isocenter Position reads as None
        raise _not_three(None)
    values: tuple[object, ...]
    if issubclass(type(value), np.ndarray):
        # The array's own shape and values, as NumPy holds them, whatever a
        # subclass says of itself or gives when iterated.
        array = plain(value)
        if array.ndim == 0:  # A single number, counted as one value.
            raise _not_three(1)
        if array.ndim != 1:
            reshape = (
                " Reshape it with numpy.asarray(isocentre).reshape(3) first."
                if array.size == 3
                else ""
            )
            raise ValueError(
                "isocentre must be an array of shape (3,), the x, y, and z of "
                "the isocentre in DICOM patient coordinates in mm, not an "
                f"array of shape {array.shape}.{reshape}"
            )
        if len(array) != 3:
            raise _not_three(len(array))
        if masked_values_in(value, "isocentre"):
            raise ValueError("isocentre must not be masked.")
        # Read together: NumPy scalars, or an object array's own items.
        values = tuple(cast("Sequence[object]", array))
    elif is_a_sequence_type(type(value)):
        sequence = cast("Sequence[object]", value)
        count = len(sequence)
        if count != 3:  # Checked before the items are read.
            raise _not_three(count)
        # Each value is read once, and checked and kept as a float before
        # the next is read: a sequence may give one buffer, such as a 0-d
        # array, that it fills again for each value.
        kept: list[float] = []
        for index in range(3):
            try:
                item = sequence[index]
            except IndexError:  # A sequence whose length and items disagree.
                raise _not_three(index) from None
            except KeyError:  # Indexed by key, such as a proxy of a dict.
                raise _not_a_sequence(value) from None
            kept.append(_finite_real(item, "isocentre"))
        return (kept[0], kept[1], kept[2])
    else:
        # Iterating text gives characters, and iterating bytes, or a buffer
        # of them, their codes. A mapping gives its keys, a set an arbitrary
        # order, and a structured record its fields.
        raise _not_a_sequence(value)
    x, y, z = (_finite_real(item, "isocentre") for item in values)
    return (x, y, z)


def _not_a_sequence(value: object) -> TypeError:
    return TypeError(
        "isocentre must be a sequence, such as a list or a tuple, or a NumPy "
        "array, of three real numbers, the x, y, and z of the isocentre in "
        f"DICOM patient coordinates in mm, not {type_name(type(value))}."
    )


def _not_three(count: object) -> ValueError:
    # Isocenter Position is Type 2C, so may be present but empty.
    unknown = (
        " pydicom reads an empty Isocenter Position (300A,012C) as None, and "
        "Dataset.get gives None for an absent one. One absent from a later "
        "control point is unchanged from control point 0: take it from there. "
        "An empty one means that the isocentre is unknown: take it from a "
        "verified source in the same frame of reference as the points."
        if count is None
        else ""
    )
    return ValueError(
        "isocentre must hold three values, the x, y, and z of the "
        f"isocentre in DICOM patient coordinates in mm, not {count}.{unknown}"
    )


def is_a_sequence_type(kind: type) -> bool:
    """Whether an object of this type is read item by item, as a sequence.

    A sequence as Python's glossary defines it: items by integer index and
    a length, and not a mapping. Its __getitem__ and __len__ are those that
    the type or its bases define, as Python finds them for an object of the
    type; a metaclass's, such as an Enum's, serve the class itself, not its
    members. A type with keys is a mapping, as dict() reads it, such as a
    dict, a pandas DataFrame, or a pydicom Dataset. Text and binary data are
    not read as sequences here, as their items would be characters or their
    codes, nor is a memoryview or an mmap, which are buffers, nor a NumPy
    array or scalar, such as a structured record, which are read as
    themselves.
    """
    unnarrowed: type = kind  # Tested through this name, so ``kind`` is not narrowed.
    # UserString is an abstract base class's subclass, so is found by
    # identity among the type's bases, not by issubclass, which would hash
    # and compare the type.
    if issubclass(
        unnarrowed,
        (str, bytes, bytearray, memoryview, mmap.mmap, np.ndarray, np.generic),
    ) or any(base is collections.UserString for base in type_mro(kind)):
        return False
    names = names_defined_by(kind)
    return "keys" not in names and "__getitem__" in names and "__len__" in names


def _finite_real(value: object, name: str) -> float:
    if issubclass(type(value), np.ndarray):
        array = plain(value)
        if array.ndim == 0:
            # A 0-d array is a number: its item, unless that is masked.
            if masked_values_in(value, name):
                raise ValueError(f"{name} must not be masked.")
            value = array[()]
    # NumPy registers timedelta64 as an integer type, so numbers.Real admits
    # a duration, which float() would read as its count of units.
    # Decided from the type, so that no attribute of the value, such as its
    # __class__, is read.
    kind: type = type(value)
    value_type = type_name(kind)
    expected = "hold real numbers" if name == "isocentre" else "be a real number"
    if issubclass(kind, decimal.Decimal):
        raise TypeError(
            f"{name} must {expected}, not Decimal. Convert a Decimal with "
            "float() first."
        )
    if issubclass(kind, (bool, np.timedelta64)) or not issubclass(kind, numbers.Real):
        raise TypeError(f"{name} must {expected}, not {value_type}.")
    beyond_a_float = ValueError(f"{name} must be within the range of a float.")
    try:
        result = float(cast("numbers.Real", value))
    except OverflowError:  # an int or a fraction too large for a float
        raise beyond_a_float from None
    if math.isinf(result) and abs(cast(float, value)) < math.inf:
        # Finite, but beyond a float, such as a large numpy.longdouble.
        raise beyond_a_float
    if not math.isfinite(result):
        raise ValueError(f"{name} must be finite, not {result}.")
    return result


def plain(array: object) -> NDArray[Any]:
    """A NumPy array as a plain ndarray of its own data, in NumPy's own code.

    The view is made by ndarray's own method, so no code of a subclass, nor
    an attribute that the caller set on the array, takes part.
    """
    return np.ndarray.view(cast("NDArray[Any]", array), np.ndarray)


def masked_values_in(array: object, name: str) -> bool:
    """Whether a NumPy array has a masked value, found without the caller's code.

    numpy.ma's own functions, such as is_masked, call any() on the array's
    mask, an attribute that the caller can replace with an object of their
    own, and that could then say that nothing is masked, or change other
    values while it is asked. So the mask is read from the array's own
    attributes, and must be numpy.ma.nomask, or a NumPy array of bools of
    the array's shape, which is how numpy.ma keeps it. A subclass of
    MaskedArray could keep its mask elsewhere, so is refused. A structured
    array is left for the check of its dtype, which refuses it.
    """
    kind = type(array)
    unnarrowed: type = kind  # Tested through this name, so ``kind`` is not narrowed.
    if not issubclass(unnarrowed, np.ma.MaskedArray):
        return False
    # The masked constant's type is a subclass that numpy.ma makes itself.
    masked_constant = type(np.ma.masked)
    if kind is not np.ma.MaskedArray and kind is not masked_constant:
        raise TypeError(
            f"{name} must not be a subclass of numpy.ma.MaskedArray, such as "
            f"{type_name(kind)}. Convert it to a numpy.ma.MaskedArray or a plain "
            "NumPy array first, after dealing with any masked values."
        )
    values = plain(array)
    if values.dtype.names is not None:
        return False
    # Read from the instance's namespace by dict's own iteration, as the
    # namespace may be a subclass of dict whose methods are the caller's.
    # Attribute lookup, and so numpy.ma, compares a key that is not exactly
    # a str by that key's own code, so which entry it reads as the mask is
    # then not known, and such a namespace is refused.
    pairs = cast("Iterable[tuple[object, object]]", _DICT_ITEMS(vars(array)))
    mask: object = np.ma.nomask
    for key, value in pairs:
        if type(key) is not str:  # pylint: disable = unidiomatic-typecheck
            raise TypeError(
                f"{name} must not hold a masked array whose namespace has a key "
                "that is not a str, as which of its entries numpy.ma reads as "
                "the mask is then not known. Convert it to a plain NumPy array "
                "first, after dealing with any masked values."
            )
        if key == "_mask":
            mask = value
    if mask is np.ma.nomask:
        return False
    # Exactly an ndarray, whose any() is NumPy's own.
    if (
        type(mask) is not np.ndarray  # pylint: disable = unidiomatic-typecheck
        or mask.dtype != np.bool_
        or mask.shape != values.shape
    ):
        raise TypeError(
            f"{name} must not hold a masked array whose mask is not a NumPy "
            "array of bools of its shape, as which of its values are masked "
            "is then not known. Convert it to a plain NumPy array first, "
            "after dealing with any masked values."
        )
    return bool(mask.any())


# type's own descriptors, which read a type's bases, namespace, and name from
# the type object, so that no attribute lookup, which a metaclass could
# define, runs.
_TYPE_MRO: Final = type.__dict__["__mro__"]
_TYPE_NAMESPACE: Final = type.__dict__["__dict__"]
_TYPE_NAME: Final = type.__dict__["__name__"]
# dict's own items(), which reads a namespace's entries whatever subclass of
# dict it is.
_DICT_ITEMS: Final = dict.__dict__["items"]


def type_mro(kind: type) -> tuple[type, ...]:
    """A type and its bases, in order, read from the type object itself."""
    return cast("tuple[type, ...]", _TYPE_MRO.__get__(kind, type))


def type_name(kind: type) -> str:
    """A type's name, read from the type object itself, as plain text.

    A type's name may be a subclass of str, whose own methods, such as its
    formatting, are not used: str.__str__ gives its text as a str.
    """
    return str.__str__(cast(str, _TYPE_NAME.__get__(kind, type)))


def names_defined_by(kind: type) -> frozenset[str]:
    """The names that a type and its bases define, from their namespaces.

    Read without attribute lookup on the type or on any object of it, so
    that no property, __getattr__, or metaclass of the caller's runs.
    """
    return frozenset(
        name
        for base in type_mro(kind)
        for name in cast("Mapping[object, object]", _TYPE_NAMESPACE.__get__(base, type))
        # A namespace's keys are names, but need not be exactly str.
        if type(name) is str  # pylint: disable = unidiomatic-typecheck
    )
