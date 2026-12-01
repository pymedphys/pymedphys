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

import math
import numbers
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Final, Literal, cast, get_args

from pymedphys._imports import numpy as np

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


@dataclass(frozen=True, slots=True, kw_only=True)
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
        who lies exactly as the term says.
    isocentre : tuple of three floats
        The isocentre (x, y, z) in "DICOM patient" coordinates, in mm, as
        Isocenter Position (300A,012C) gives it. It is the origin of
        "IEC fixed", so it must be in the same patient frame as the points
        converted with this setup.
    patient_support_angle : float, optional
        Patient Support Angle (300A,0122), in degrees. It is read as
        increasing counter-clockwise, seen from above. Default 0.
    table_top_eccentric_angle : float, optional
        Table Top Eccentric Angle (300A,0125), in degrees. Default 0.
        Conversions between "IEC fixed" and either patient system support
        only a whole number of turns, and refuse other values, because the
        sense in which the angle increases is not yet confirmed.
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
        If ``patient_position`` is not a string, the isocentre is given as
        text or bytes, or the isocentre or an angle is not a real number. A
        bool, and a NumPy duration (timedelta64), are not accepted as
        numbers.
    ValueError
        If ``patient_position`` is not one of the eight supported terms, the
        isocentre does not hold three values, or the isocentre or an angle is
        not finite or is beyond the range of a float.

    Notes
    -----
    DICOM places no limit on the range of these angles (PS3.3 C.8.8.14.13),
    so any finite angle is accepted, and angles a whole number of turns apart
    give the same conversion. Each angle's default of 0 states that the angle
    is zero.
    """

    patient_position: PatientPosition
    isocentre: tuple[float, float, float]
    patient_support_angle: float = 0.0
    table_top_eccentric_angle: float = 0.0
    table_top_pitch_angle: float = 0.0
    table_top_roll_angle: float = 0.0

    def __post_init__(self) -> None:
        _check_position(self.patient_position)
        object.__setattr__(self, "isocentre", _isocentre(self.isocentre))
        for name in _ANGLES:
            object.__setattr__(self, name, _finite_real(getattr(self, name), name))


def _check_position(position: object) -> None:
    if not isinstance(position, str):
        raise TypeError(
            "patient_position must be a string, a Patient Position defined "
            f"term such as 'HFS', not {type(position).__name__}."
        )
    if position not in PATIENT_POSITIONS:
        supported = ", ".join(repr(term) for term in PATIENT_POSITIONS)
        raise ValueError(
            f"Patient position {position!r} is not supported. Use one of "
            f"the eight recumbent head first and feet first positions: "
            f"{supported}."
        )


def _isocentre(value: object) -> tuple[float, float, float]:
    if value is None:  # an empty or absent Isocenter Position reads as None
        raise ValueError(
            "isocentre must hold three values, the x, y, and z of the "
            "isocentre in DICOM patient coordinates in mm, not None."
        )
    if isinstance(value, (str, bytes, bytearray)):
        # Iterating text gives characters, or for bytes their codes.
        raise TypeError(
            "isocentre must hold three real numbers, the x, y, and z of the "
            "isocentre in DICOM patient coordinates in mm, not "
            f"{type(value).__name__}."
        )
    values: tuple[object, ...]
    try:
        values = tuple(cast(Iterable[object], value))
    except TypeError:  # not iterable, such as a single number
        values = (value,)
    if len(values) != 3:
        raise ValueError(
            "isocentre must hold three values, the x, y, and z of the "
            f"isocentre in DICOM patient coordinates in mm, not {len(values)}."
        )
    x, y, z = (_finite_real(item, "isocentre") for item in values)
    return (x, y, z)


def _finite_real(value: object, name: str) -> float:
    # NumPy registers timedelta64 as an integer type, so numbers.Real admits
    # a duration, which float() would read as its count of units.
    type_name = type(value).__name__
    if isinstance(value, (bool, np.timedelta64)) or not isinstance(value, numbers.Real):
        expected = "hold real numbers" if name == "isocentre" else "be a real number"
        raise TypeError(f"{name} must {expected}, not {type_name}.")
    beyond_a_float = ValueError(f"{name} must be within the range of a float.")
    try:
        result = float(value)
    except OverflowError:  # an int or a fraction too large for a float
        raise beyond_a_float from None
    if math.isinf(result) and abs(cast(float, value)) < math.inf:
        # Finite, but beyond a float, such as a large numpy.longdouble.
        raise beyond_a_float
    if not math.isfinite(result):
        raise ValueError(f"{name} must be finite, not {result}.")
    return result
