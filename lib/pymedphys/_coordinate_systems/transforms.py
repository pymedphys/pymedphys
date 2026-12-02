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

"""Conversions of points between "DICOM patient", "IEC patient", and "IEC fixed".

Each conversion is a rigid transformation, built from DICOM PS3.3 (2026e).
Where the meaning of a value comes from IEC 61217, the reference page of
:mod:`pymedphys.coordinate_systems` says so, and how far it was checked.
"""

from __future__ import annotations

import array as array_module
import collections
import functools
import inspect
import itertools
import math
import numbers
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any, Final, Literal, cast

from pymedphys._imports import numpy as np

from .setup import PatientPosition, PatientSetup, is_a_sequence_type

if TYPE_CHECKING:
    from collections.abc import Iterable

    from numpy.typing import ArrayLike, NDArray

DICOM_PATIENT: Final = "DICOM patient"
IEC_PATIENT: Final = "IEC patient"
IEC_FIXED: Final = "IEC fixed"

_SYSTEMS: Final = (DICOM_PATIENT, IEC_PATIENT, IEC_FIXED)

# Rows are IEC patient x, y, and z; columns are DICOM patient x, y, and z.
# PS3.3 C.8.8, note: (X, Y, Z) of DICOM equals (X, -Z, Y) of IEC patient, so
# IEC patient x is DICOM x, its y is DICOM z, and its z is DICOM -y.
_DICOM_TO_IEC_PATIENT: Final = ((1, 0, 0), (0, 0, 1), (0, -1, 0))

# Where the patient's left, posterior, and head point (DICOM patient +x, +y,
# and +z) in the axes of the table top at zero angles: x to the right of an
# observer who faces the gantry, y toward the gantry, and z up. Each row is
# written from the words of the defined term (PS3.3 C.7.3.1.1.2), with head
# first as the head toward the gantry.
_PATIENT_AXES_ON_TABLE_TOP: Final[
    dict[
        PatientPosition,
        tuple[tuple[int, int, int], tuple[int, int, int], tuple[int, int, int]],
    ]
] = {
    #        left          posterior     head
    "HFS": ((1, 0, 0), (0, 0, -1), (0, 1, 0)),
    "HFP": ((-1, 0, 0), (0, 0, 1), (0, 1, 0)),
    "FFS": ((-1, 0, 0), (0, 0, -1), (0, -1, 0)),
    "FFP": ((1, 0, 0), (0, 0, 1), (0, -1, 0)),
    "HFDR": ((0, 0, 1), (1, 0, 0), (0, 1, 0)),
    "HFDL": ((0, 0, -1), (-1, 0, 0), (0, 1, 0)),
    "FFDR": ((0, 0, 1), (-1, 0, 0), (0, -1, 0)),
    "FFDL": ((0, 0, -1), (1, 0, 0), (0, -1, 0)),
}

# Cosine and sine at 0, 90, 180, and 270 degrees, so that quarter turns keep
# the axes exactly.
_QUARTER_TURNS: Final = ((1.0, 0.0), (0.0, 1.0), (-1.0, 0.0), (0.0, -1.0))


def transform(
    source: str, target: str, *, setup: PatientSetup | None = None
) -> NDArray[np.float64]:
    r"""The matrix that converts points from one coordinate system to another.

    Parameters
    ----------
    source : {"DICOM patient", "IEC patient", "IEC fixed"}
        The coordinate system that the points are in. The name must match
        exactly; the constants ``DICOM_PATIENT``, ``IEC_PATIENT``, and
        ``IEC_FIXED`` hold the three names.
    target : {"DICOM patient", "IEC patient", "IEC fixed"}
        The coordinate system that the points are wanted in, named as
        ``source`` is.
    setup : PatientSetup, optional
        Where the patient lies relative to the treatment machine. Required
        when exactly one of ``source`` and ``target`` is "IEC fixed", and
        refused otherwise.

    Returns
    -------
    numpy.ndarray
        A new 4 by 4 float64 array, ``M``, such that
        ``M @ [x, y, z, 1]`` gives a point's coordinates in ``target`` from
        its coordinates ``(x, y, z)`` in ``source``, in mm. Its upper left
        3 by 3 block is a proper rotation, and its last row is
        ``[0, 0, 0, 1]``.

    Raises
    ------
    TypeError
        If ``source`` or ``target`` is not a string, or ``setup`` is neither
        a :class:`PatientSetup` nor None.
    ValueError
        If ``source`` or ``target`` is not one of the three names; if a
        conversion between "IEC fixed" and either patient system is not given
        a ``setup``; if a ``setup`` is given to a conversion that does not use
        one; or if a conversion between "IEC fixed" and either patient system
        is given a setup whose Table Top Eccentric Angle is outside the
        supported domain of zero or a whole number of turns.

    Notes
    -----
    With :math:`R_{pp}` the patient's axes on the table top for the stated
    position, :math:`\theta_s` the patient support angle, :math:`\psi` the
    table top pitch angle, :math:`\varphi` the table top roll angle, and
    :math:`R_x`, :math:`R_y`, and :math:`R_z` right-handed rotations about
    each axis,

    .. math::

        \mathbf{p}_{\mathrm{IEC\ fixed}} = R_z(\theta_s)\, R_x(\psi)\,
        R_y(\varphi)\, R_{pp}\, \left(\mathbf{p}_{\mathrm{DICOM}}
        - \mathbf{p}_{\mathrm{isocentre}}\right)

    Pitch is applied before roll, and roll turns about the pitched table
    top's own y axis. Rotations by whole quarter turns are exact.

    By the module's convention, "IEC patient" has the origin of
    "DICOM patient", following the relation in the note to PS3.3 C.8.8, a
    rotation with no offset. For an IEC patient frame with an origin of its
    own, convert that origin to "IEC patient" as a point: add it to the
    frame's coordinates before converting them, and subtract it to express
    converted points in the frame, as :func:`convert_points` shows.

    A conversion between "IEC fixed" and either patient system takes
    ``setup.isocentre`` to the origin of "IEC fixed". The points and the
    isocentre must therefore be in the same patient frame, and the setup
    must be that of the beam and control point the points are wanted for.
    The result is for isocentric equipment in the nominal pose: the planned
    isocentre at the machine's isocentre, and the patient lying as the
    Patient Position says.

    Examples
    --------
    Between the two patient systems no setup is needed:

    >>> from pymedphys import coordinate_systems as cs
    >>> matrix = cs.transform(cs.DICOM_PATIENT, cs.IEC_PATIENT)
    >>> for row in matrix.tolist():
    ...     print(row)
    [1.0, 0.0, 0.0, 0.0]
    [0.0, 0.0, 1.0, 0.0]
    [0.0, -1.0, 0.0, 0.0]
    [0.0, 0.0, 0.0, 1.0]

    Between "IEC fixed" and either patient system, the setup places the
    patient in the room. For a head first supine patient with the table at
    zero, the rotation is the same, and the isocentre becomes the origin:

    >>> setup = cs.PatientSetup(
    ...     patient_position="HFS", isocentre=(10.0, -20.0, 30.0)
    ... )
    >>> matrix = cs.transform(cs.DICOM_PATIENT, cs.IEC_FIXED, setup=setup)
    >>> for row in matrix.tolist():
    ...     print(row)
    [1.0, 0.0, 0.0, -10.0]
    [0.0, 0.0, 1.0, -30.0]
    [0.0, -1.0, 0.0, -20.0]
    [0.0, 0.0, 0.0, 1.0]
    """
    _check_system(source, "source")
    _check_system(target, "target")
    # For callers whose code is not type checked.
    if setup is not None and not isinstance(setup, PatientSetup):  # pyright: ignore[reportUnnecessaryIsInstance]
        raise TypeError(
            "setup must be a pymedphys.coordinate_systems.PatientSetup or None, "
            f"not {type(setup).__name__}."
        )

    uses_setup = (source == IEC_FIXED) != (target == IEC_FIXED)
    if uses_setup and setup is None:
        raise ValueError(
            f"Converting from {source!r} to {target!r} needs a PatientSetup. "
            f"{IEC_FIXED!r} is fixed in the treatment room, so where the patient "
            "is in it depends on the patient position, the isocentre, and the "
            "table angles. Pass setup=pymedphys.coordinate_systems.PatientSetup(...)."
        )
    if setup is not None and not uses_setup:
        reason = (
            "the points are already in that system"
            if source == target
            else "both systems move with the patient, so the relation between "
            "them is fixed"
        )
        raise ValueError(
            f"Converting from {source!r} to {target!r} does not use a patient "
            f"setup: {reason}. Remove the setup argument."
        )

    if source == target:
        return np.eye(4)

    iec_patient = np.array(_DICOM_TO_IEC_PATIENT, dtype=np.float64)
    from_dicom = {
        DICOM_PATIENT: np.eye(4),
        IEC_PATIENT: _rigid(iec_patient, np.zeros(3)),
    }
    to_dicom = {
        DICOM_PATIENT: np.eye(4),
        IEC_PATIENT: _rigid(iec_patient.T, np.zeros(3)),
    }
    if setup is not None:
        _check_eccentric_angle(setup)
        rotation = _dicom_patient_to_iec_fixed_rotation(setup)
        isocentre = np.array(setup.isocentre, dtype=np.float64)
        from_dicom[IEC_FIXED] = _rigid(rotation, -(rotation @ isocentre))
        to_dicom[IEC_FIXED] = _rigid(rotation.T, isocentre)

    return from_dicom[target] @ to_dicom[source]


def convert_points(
    points: NDArray[Any] | Sequence[Any],
    source: str,
    target: str,
    *,
    setup: PatientSetup | None = None,
) -> NDArray[np.float64]:
    """Convert points from one coordinate system to another.

    Parameters
    ----------
    points : numpy.ndarray or sequence
        Positions in mm, with (x, y, z) of ``source`` along the last
        dimension, so of shape ``(3,)`` for one point or ``(..., 3)`` for
        many. Give a NumPy array, or a sequence, such as a list or a tuple,
        of real numbers, of NumPy arrays, or of such sequences. Signed and
        unsigned integers and real floating-point numbers of any of NumPy's
        types are accepted, and are converted in float64. A masked array is
        accepted only if no value is masked. Convert other array-likes to a
        NumPy array of floats first, such as a pandas DataFrame with
        ``.to_numpy(dtype=float)``, after dealing with any missing values:
        some can give NumPy their values in a way that drops a mask. Convert
        a :class:`decimal.Decimal` or a :class:`fractions.Fraction` with
        :func:`float`. Each sequence is read once, and the items it gave
        are those converted. A NumPy array among them is checked as it is
        just before the conversion.
    source : {"DICOM patient", "IEC patient", "IEC fixed"}
        The coordinate system that the points are in, as for
        :func:`transform`.
    target : {"DICOM patient", "IEC patient", "IEC fixed"}
        The coordinate system that the points are wanted in, as for
        :func:`transform`.
    setup : PatientSetup, optional
        Where the patient lies relative to the treatment machine, as for
        :func:`transform`.

    Returns
    -------
    numpy.ndarray
        A new float64 array of the same shape as ``points``, with (x, y, z)
        of ``target`` along the last dimension. It never shares memory with
        ``points``.

    Raises
    ------
    TypeError
        If ``points`` are not real numbers in a NumPy array or in
        sequences, or for the reasons :func:`transform` gives. Arrays of
        dtype bool, complex, string, object, timedelta64, and datetime64,
        and structured arrays, are refused, and so are other array-likes,
        mappings, sets, and buffers such as memoryviews, wherever they
        appear. An :class:`array.array` is a sequence whose buffer holds the
        same items, and is accepted. Bools are refused anywhere in the
        points, including 0-d bool arrays, because NumPy would read them as
        0 or 1 beside numbers; so are bytes and bytearrays, as NumPy reads a
        bytearray as its character codes. NumPy counts timedelta64 among its
        integer types, so a duration would otherwise be read as its count of
        units. A Decimal or a Fraction is refused, as NumPy holds it as an
        object, and so is a Python integer beyond the range of NumPy's
        integer types, which makes an object array.
    ValueError
        If any value of ``points`` is masked, in a masked array or in any
        sequence that holds one; if ``points`` holds a sequence within
        itself; if the sequences are ragged, or nested deeper than NumPy
        allows; if the last dimension of ``points`` is not of length 3; if
        any value is not finite, or is finite but beyond the range of
        float64; or for the reasons :func:`transform` gives.
        Non-finite values are refused rather than carried, because a single
        NaN or infinity would spread to every coordinate of its point.

    Notes
    -----
    By the module's convention, "IEC patient" has the origin of
    "DICOM patient". A conversion between "IEC fixed" and either patient
    system takes ``setup.isocentre`` to the origin of "IEC fixed", so the
    points and the isocentre must be in the same patient frame, and the
    setup must be that of the beam and control point the points are wanted
    for. See :func:`transform`.

    Examples
    --------
    A point 50 mm toward the head of a head first supine patient, from the
    isocentre, is 50 mm toward the gantry in "IEC fixed":

    >>> from pymedphys import coordinate_systems as cs
    >>> setup = cs.PatientSetup(
    ...     patient_position="HFS", isocentre=(10.0, -20.0, 30.0)
    ... )
    >>> point = [10.0, -20.0, 80.0]
    >>> cs.convert_points(point, cs.DICOM_PATIENT, cs.IEC_FIXED, setup=setup)
    array([ 0., 50.,  0.])

    For a head first prone patient, the patient's left is to the left of an
    observer who faces the gantry, which is -x of "IEC fixed":

    >>> setup = cs.PatientSetup(
    ...     patient_position="HFP", isocentre=(0.0, 0.0, 0.0)
    ... )
    >>> points = [[25.0, 0.0, 0.0], [0.0, 0.0, 25.0]]  # left, and toward the head
    >>> cs.convert_points(points, cs.DICOM_PATIENT, cs.IEC_FIXED, setup=setup)
    array([[-25.,   0.,   0.],
           [  0.,  25.,   0.]])

    For an IEC patient frame whose origin is not that of "DICOM patient",
    here at (10, -20, 30) in "DICOM patient", convert that origin to
    "IEC patient" as a point. To express points in that frame, subtract it
    after converting them. A point 1 mm left, 2 mm anterior, and 3 mm toward
    the head of that origin is then (1, 3, 2):

    >>> origin = [10.0, -20.0, 30.0]
    >>> shift = cs.convert_points(origin, cs.DICOM_PATIENT, cs.IEC_PATIENT)
    >>> shift
    array([10., 30., 20.])
    >>> point = [11.0, -22.0, 33.0]
    >>> cs.convert_points(point, cs.DICOM_PATIENT, cs.IEC_PATIENT) - shift
    array([1., 3., 2.])

    To convert coordinates given in that frame, add it before converting
    them:

    >>> in_frame = [1.0, 3.0, 2.0]
    >>> cs.convert_points(in_frame + shift, cs.IEC_PATIENT, cs.DICOM_PATIENT)
    array([ 11., -22.,  33.])
    """
    matrix = transform(source, target, setup=setup)
    array = _as_points(points)
    return array @ matrix[:3, :3].T + matrix[:3, 3]


def _check_system(name: object, role: str) -> None:
    if not isinstance(name, str):
        raise TypeError(
            f"The {role} coordinate system must be a string, such as "
            f"{IEC_FIXED!r}, not {type(name).__name__}."
        )
    if name in _SYSTEMS:
        return
    known = f"{_SYSTEMS[0]!r}, {_SYSTEMS[1]!r}, or {_SYSTEMS[2]!r}"
    message = (
        f"The {role} coordinate system {name!r} is not one that "
        f"pymedphys.coordinate_systems converts. Use {known}."
    )
    for system in _SYSTEMS:
        if name.casefold() == system.casefold():
            message += f" Did you mean {system!r}? Names must match exactly."
    raise ValueError(message)


def _check_eccentric_angle(setup: PatientSetup) -> None:
    angle = setup.table_top_eccentric_angle
    if angle % 360.0 != 0.0:
        raise ValueError(
            f"The Table Top Eccentric Angle is {angle!r} degrees. The supported "
            f"domain for conversions between {IEC_FIXED!r} and either patient "
            "system is zero or a whole number of turns. The reference page of "
            "pymedphys.coordinate_systems says why."
        )


# NumPy's limit on the number of dimensions of an array.
_MAX_DIMENSIONS: Final = 64

_REAL_NUMBERS: Final = (
    "points must be real numbers, as integers or floating-point numbers"
)


# The scalars that may stand in points: Python's int and float, and NumPy's
# own integer and floating-point scalar types. A NumPy bool is not among
# them, and nor is timedelta64, which NumPy counts as an integer type.
@functools.cache  # Built when first needed: NumPy is imported lazily.
def _real_scalar_types() -> frozenset[type]:
    kinds: set[type] = {int, float}
    for kind in np.sctypeDict.values():
        tested: type = kind  # Tested through this name, so ``kind`` is not narrowed.
        if issubclass(tested, (np.integer, np.floating)) and not issubclass(
            tested, np.timedelta64
        ):
            kinds.add(kind)
    return frozenset(kinds)


# The attributes through which NumPy reads an object as an array, rather
# than as a sequence or a scalar. NumPy looks them up on the object, and
# finds a buffer through the object's type.
_ARRAY_ATTRIBUTES: Final = ("__array__", "__array_interface__", "__array_struct__")
# How an array.array gives its items: from its buffer, as NumPy reads it, and
# by iteration, as the points are searched.
_ARRAY_MODULE_ACCESS: Final[dict[str, object]] = {
    name: vars(array_module.array)[name]
    for name in ("__buffer__", "__iter__", "__getitem__", "__len__")
}
_TEXT: Final = (str, collections.UserString)
# What a type stands for in points.
_Role = Literal["number", "array", "sequence", "other"]


def _as_points(points: object) -> NDArray[np.float64]:
    array = _checked_array(points)
    # Signed and unsigned integers and real floats only: NumPy counts
    # timedelta64 among its integer types.
    if array.dtype.kind not in "iuf":
        raise _dtype_refused(array.dtype, where="")
    if array.ndim == 0 or array.shape[-1] != 3:
        raise ValueError(
            "points must hold (x, y, z) along their last dimension, so must be "
            f"of shape (3,) or (..., 3), not {array.shape}."
        )
    # A finite longdouble beyond the range of float64 becomes infinite here,
    # and is named below.
    with np.errstate(over="ignore"):
        converted = array.astype(np.float64)
    if not np.all(np.isfinite(converted)):
        if np.all(np.isfinite(array)):
            raise ValueError("points must be within the range of a float64.")
        raise ValueError("points must be finite.")
    return converted


def _checked_array(points: object) -> NDArray[Any]:
    """The points as an array, once nothing in them could mislead NumPy.

    Points are a NumPy array, or a sequence of real scalars, of NumPy
    arrays, or of such sequences. np.asarray gives the data beneath a mask,
    reads a bool among numbers as 0 or 1, and reads a bytearray as character
    codes, and none of these shows in the dtype of the array it returns.
    Other array-likes can give NumPy their values in more than one way, not
    all of which keep a mask, so they are refused, and the caller converts
    them. The sequences are searched level by level, and each is read once:
    NumPy converts a copy of the items read, as a sequence might give other
    items if read again. An array among them is checked again just before
    the conversion, as reading a later sequence could have changed it. The
    types of a level are found in one pass at C speed, which is all that a
    level of plain numbers costs; anything else costs a Python step for each.
    """
    if np.ndarray in type(points).__mro__:
        return np.asarray(_checked_ndarray(points, nested=False))
    real_scalar_types = _real_scalar_types()
    level: list[object] = [points]
    # The ids of the sequences found so far.
    seen: set[int] = set()
    # The items that each sequence gave when read, by the sequence's id, and
    # the ids of the sequences at each depth. During the search, holding the
    # items keeps alive any sequence built when its parent was read, so that
    # its id is not given to another.
    contents: dict[int, list[object]] = {}
    depths: list[list[int]] = []
    # The arrays among the points, each with whether it is nested.
    arrays: list[tuple[object, bool]] = []
    for depth in range(_MAX_DIMENSIONS + 1):
        nested = depth > 0
        all_kinds = set(map(type, level))
        kinds = all_kinds - real_scalar_types
        if not kinds:
            break
        # In a fixed order, so that the same points give the same error.
        roles = {
            kind: _role(kind)
            for kind in sorted(
                kinds, key=lambda kind: (kind.__module__, kind.__qualname__)
            )
        }
        refused = {kind for kind, role in roles.items() if role == "other"}
        if refused:
            raise _refused(
                next(item for item in level if type(item) in refused), nested=nested
            )
        array_kinds = {kind for kind, role in roles.items() if role == "array"}
        if array_kinds:
            for item in level:
                if type(item) in array_kinds:
                    _checked_ndarray(item, nested=nested)
                    arrays.append((item, nested))
        sequence_kinds = {kind for kind, role in roles.items() if role == "sequence"}
        if not sequence_kinds:
            break
        sequences = (
            level
            if all_kinds == sequence_kinds
            else [item for item in level if type(item) in sequence_kinds]
        )
        # The same sequence may appear twice at one depth, as a repeated
        # row, but not at two depths.
        unique = dict(zip(map(id, sequences), sequences))
        if not seen.isdisjoint(unique):
            raise ValueError(
                "points must not hold a sequence within itself, or the same "
                "sequence at two depths."
            )
        seen.update(unique)
        # A list or a tuple cannot carry an array attribute of its own.
        other_sequence_kinds = sequence_kinds - {list, tuple}
        if other_sequence_kinds:
            for item in unique.values():
                if type(item) in other_sequence_kinds:
                    _check_no_array_attributes(item)
        read = list(map(list, cast("Iterable[Iterable[object]]", unique.values())))
        contents.update(zip(unique, read))
        depths.append(list(unique))
        level = list(itertools.chain.from_iterable(read))
    as_read = _as_read(points, contents, depths)
    # Reading the sequences could have changed an array searched before
    # them, such as by masking a value. No code of the caller's runs between
    # this check and the conversion.
    for item, nested in arrays:
        _checked_ndarray(item, nested=nested)
    # Deeper than any array can be if the loop ran out, so np.asarray
    # refuses it then.
    return np.asarray(cast("ArrayLike", as_read))


def _as_read(
    points: object, contents: dict[int, list[object]], depths: list[list[int]]
) -> object:
    """The points with each sequence in them replaced by the items it gave.

    The deepest sequences hold no sequences that were read. Each level above
    takes the lists of the level below, built first, in place of the
    sequences it holds. Each id looked up is that of an item read during the
    search, when every sequence read was alive, so it is the id of a
    sequence only if the item is that sequence. A sequence built when its
    parent was read may be freed here once the parent is rebuilt, but its
    id is not looked up again.
    """
    for ids in reversed(depths[:-1]):
        for sequence_id in ids:
            items = contents[sequence_id]
            contents[sequence_id] = list(map(contents.get, map(id, items), items))
    return contents.get(id(points), points)


def _role(kind: type) -> _Role:
    """What a type stands for in points, or a TypeError if it cannot stand there."""
    # Each test is made through a separate name, so that ``kind`` is not
    # narrowed to a generic NumPy type.
    tested: type = kind
    if issubclass(tested, (bool, np.bool_)):
        raise TypeError(f"{_REAL_NUMBERS}, not bools, which would be read as 0 or 1.")
    tested = kind
    if issubclass(tested, (bytes, bytearray)):
        raise TypeError(
            f"{_REAL_NUMBERS}, not {kind.__name__}: NumPy reads bytes as text, "
            "and a bytearray as character codes."
        )
    if np.ndarray in kind.__mro__:
        return "array"
    tested = kind
    if issubclass(tested, (int, float, np.integer, np.floating)) and not issubclass(
        tested, np.timedelta64
    ):
        # NumPy reads a number of any subclass as that number, whatever
        # array attributes the subclass also has.
        return "number"
    tested = kind
    if issubclass(tested, (*_TEXT, complex, np.generic, type(None))):
        raise TypeError(f"{_REAL_NUMBERS}, not {kind.__name__}.")
    tested = kind
    if issubclass(tested, numbers.Number):
        # Such as a Decimal, as pydicom gives with its use_DS_decimal
        # option, or a Fraction, which NumPy would hold as objects.
        raise TypeError(
            f"{_REAL_NUMBERS}, not {kind.__name__}. Convert each value with "
            "float() first."
        )
    if is_a_sequence_type(kind):
        _check_no_buffer(kind)
        return "sequence"
    return "other"


def _refused(item: object, *, nested: bool) -> TypeError:
    """The error for an item of a type that cannot stand in points."""
    name = type(item).__name__
    where = " among them" if nested else ""
    container = any(
        hasattr(item, attribute)
        for attribute in ("__len__", "__iter__", "__buffer__", *_ARRAY_ATTRIBUTES)
    )
    if not container:
        return TypeError(f"{_REAL_NUMBERS}, not {name}{where}.")
    return TypeError(
        f"points must be a NumPy array, or a sequence, such as a list or a "
        f"tuple, of real numbers, of NumPy arrays, or of such sequences, not "
        f"{name}{where}. Convert other array-likes to a NumPy array of floats "
        "first, such as a pandas DataFrame with .to_numpy(dtype=float), after "
        "dealing with any missing values."
    )


def _check_no_buffer(kind: type) -> None:
    # NumPy reads a sequence whose type gives a buffer from that buffer, not
    # item by item, so the sequence could stand for two sets of values. An
    # array.array's buffer holds the items that iterating it gives, unless a
    # subclass changes how they are read.
    if inspect.getattr_static(kind, "__buffer__", None) is None:
        return
    if all(
        inspect.getattr_static(kind, name, None) is access
        for name, access in _ARRAY_MODULE_ACCESS.items()
    ):
        return
    raise _gives_an_array(kind, "a buffer")


def _check_no_array_attributes(item: object) -> None:
    # np.asarray reads a sequence with any of these as an array, not item
    # by item, so the sequence could stand for two sets of values.
    for name in _ARRAY_ATTRIBUTES:
        if hasattr(item, name):
            raise _gives_an_array(type(item), name)


def _gives_an_array(kind: type, through: str) -> TypeError:
    return TypeError(
        f"points must be a NumPy array, or a sequence, such as a list or a "
        f"tuple, of real numbers, of NumPy arrays, or of such sequences, not "
        f"{kind.__name__}, which also gives NumPy an array through "
        f"{through}. Convert it to a NumPy array first."
    )


def _dtype_refused(dtype: np.dtype[Any], *, where: str) -> TypeError:
    if dtype.names is not None:
        return TypeError(
            f"{_REAL_NUMBERS}, not a structured array{where}, whose fields "
            "are not read as coordinates. Convert it with "
            "numpy.lib.recfunctions.structured_to_unstructured first."
        )
    if dtype.kind == "O":
        return TypeError(
            f"{_REAL_NUMBERS}, not an array of dtype object{where}, as NumPy "
            "makes from numbers that it cannot hold as numbers, such as a "
            "Decimal or an integer beyond 64 bits, and as pandas gives for "
            "nullable or pyarrow columns. Convert the points to an array of "
            "floats first, such as with numpy.asarray(points, dtype=float), "
            "after dealing with any missing values."
        )
    return TypeError(f"{_REAL_NUMBERS}, not an array of dtype {dtype}{where}.")


def _checked_ndarray(item: object, *, nested: bool) -> NDArray[Any]:
    """Refuse a NumPy array with a masked value, or among numbers, of bools."""
    array = cast("NDArray[Any]", item)
    if np.ma.MaskedArray in type(array).__mro__:
        masked = cast("np.ma.MaskedArray[tuple[int, ...], np.dtype[np.generic]]", array)
        # A structured dtype is left for the dtype check to refuse.
        if masked.dtype.names is None and np.ma.is_masked(masked):
            raise ValueError(
                "points must not have masked values, because a masked value's "
                "coordinate is not known."
            )
    # An array beside other values takes their common dtype, so a bool
    # array beside numbers would become numbers. At the top level, the
    # array's own dtype is checked instead.
    if nested and array.dtype.kind not in "iuf":
        if array.dtype.kind == "b":
            raise TypeError(
                f"{_REAL_NUMBERS}, not bools, which would be read as 0 or 1."
            )
        raise _dtype_refused(array.dtype, where=" among them")
    return array


def _rotation(axis: Literal["x", "y", "z"], degrees: float) -> NDArray[np.float64]:
    """A right-handed rotation by ``degrees`` about one axis."""
    # A negative angle very near zero gives exactly 360.0 here, hence the
    # modulo on the index.
    turned = degrees % 360.0
    quarter, remainder = divmod(turned, 90.0)
    if remainder == 0.0:
        cosine, sine = _QUARTER_TURNS[int(quarter) % 4]
    else:
        radians = math.radians(turned)
        cosine, sine = math.cos(radians), math.sin(radians)
    if axis == "x":
        rows = ((1.0, 0.0, 0.0), (0.0, cosine, -sine), (0.0, sine, cosine))
    elif axis == "y":
        rows = ((cosine, 0.0, sine), (0.0, 1.0, 0.0), (-sine, 0.0, cosine))
    else:
        rows = ((cosine, -sine, 0.0), (sine, cosine, 0.0), (0.0, 0.0, 1.0))
    return np.array(rows, dtype=np.float64)


def _dicom_patient_to_iec_fixed_rotation(setup: PatientSetup) -> NDArray[np.float64]:
    # The table top turns with the patient support about the vertical axis,
    # and pitch and roll turn the table top about its own axes (PS3.3
    # C.8.8.14.12). The eccentric angle is a whole number of turns here
    # (_check_eccentric_angle), so it does not change the orientation.
    patient_axes = np.array(
        _PATIENT_AXES_ON_TABLE_TOP[setup.patient_position], dtype=np.float64
    ).T
    return (
        _rotation("z", setup.patient_support_angle)
        @ _rotation("x", setup.table_top_pitch_angle)
        @ _rotation("y", setup.table_top_roll_angle)
        @ patient_axes
    )


def _rigid(
    rotation: NDArray[np.float64], translation: NDArray[np.float64]
) -> NDArray[np.float64]:
    matrix = np.eye(4)
    matrix[:3, :3] = rotation
    matrix[:3, 3] = translation
    return matrix
