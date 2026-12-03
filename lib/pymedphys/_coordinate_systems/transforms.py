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

import collections
import functools
import itertools
import decimal
import math
import numbers
from typing import TYPE_CHECKING, Any, Final, Literal, cast

from pymedphys._imports import numpy as np

from .setup import (
    PatientPosition,
    PatientSetup,
    masked_values_in,
    names_defined_by,
    plain,
    type_mro,
    type_name,
)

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
        one; if a conversion between "IEC fixed" and either patient system
        is given a setup whose Table Top Eccentric Angle is outside the
        supported domain of zero or a whole number of turns; or if, for a
        conversion to "IEC fixed", turning the isocentre into "IEC fixed"
        overflows a float64.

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
    Patient Position says, with the patient's axes along the table top's. A
    patient turned relative to the table top by other angles, such as on a
    pitched or rolled fixation device (Fixation Device Pitch Angle and
    Fixation Device Roll Angle, PS3.3 C.8.8.12), is not in that pose, and
    points for such a setup need a verified mapping of the patient to the
    room instead.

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
    source = _checked_system(source, "source")
    target = _checked_system(target, "target")
    # For callers whose code is not type checked. Decided from the type, so
    # that no attribute of the object, such as its __class__, is read.
    if setup is not None and not issubclass(type(setup), PatientSetup):  # pyright: ignore[reportUnnecessaryIsInstance]
        raise TypeError(
            "setup must be a pymedphys.coordinate_systems.PatientSetup or None, "
            f"not {type_name(type(setup))}."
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
        # Refused below if the isocentre, turned, is beyond a float64.
        with np.errstate(over="ignore", invalid="ignore"):
            from_dicom[IEC_FIXED] = _rigid(rotation, -(rotation @ isocentre))
        to_dicom[IEC_FIXED] = _rigid(rotation.T, isocentre)

    with np.errstate(over="ignore", invalid="ignore"):
        matrix = from_dicom[target] @ to_dicom[source]
    if not np.all(np.isfinite(matrix)):
        raise ValueError(
            'The isocentre is too far from the origin of "DICOM patient" to '
            f"convert from {source!r} to {target!r}: turning it into "
            f"{IEC_FIXED!r} overflows a float64. Coordinates in mm are far "
            "smaller; check the isocentre."
        )
    return matrix


def convert_points(
    points: NDArray[Any] | list[Any] | tuple[Any, ...],
    source: str,
    target: str,
    *,
    setup: PatientSetup | None = None,
) -> NDArray[np.float64]:
    """Convert points from one coordinate system to another.

    Parameters
    ----------
    points : numpy.ndarray, list, or tuple
        Positions in mm, with (x, y, z) of ``source`` along the last
        dimension, so of shape ``(3,)`` for one point or ``(..., 3)`` for
        many. Give a NumPy array, or a list or a tuple of real numbers, of
        NumPy arrays, or of such lists or tuples. A NumPy array is a
        :class:`numpy.ndarray`, a :class:`numpy.memmap`, or a
        :class:`numpy.ma.MaskedArray`, which is accepted only if no value is
        masked, and, among other values, only if it has a dimension. A real
        number is a Python :class:`int` or :class:`float`, or a NumPy
        integer or real floating-point scalar. Each of these types is
        accepted itself, not a subclass of it, and a masked array's mask is
        read as numpy.ma keeps it, so that no code of the caller's runs while
        the points are checked and converted: the values checked are the
        values converted. Signed and unsigned
        integers and real floating-point numbers of any of NumPy's types
        are converted in float64. Convert anything else first: another
        sequence, such as a pydicom ``MultiValue``, or an array-like, to a
        NumPy array of floats, such as with
        ``numpy.asarray(points, dtype=float)``, or a pandas DataFrame with
        ``.to_numpy(dtype=float)``, after dealing with any missing values;
        and a subclass of a number, such as pydicom's ``DSfloat``, a
        :class:`decimal.Decimal`, or a :class:`fractions.Fraction`, with
        :func:`float`.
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
        If ``points`` are not real numbers in a NumPy array or in lists and
        tuples, as above, or for the reasons :func:`transform` gives. An
        object refused as points gives this TypeError whatever its
        attributes would do if read, as none of them is read. Other
        sequences, subclasses of list, tuple, the numbers, or ndarray (other
        than a memmap or a MaskedArray), other array-likes, mappings, sets,
        iterators, and buffers such as memoryviews are refused wherever they
        appear, and so are a 0-d masked array among other values, and a
        masked array whose mask is neither numpy.ma.nomask nor a NumPy array
        of bools of its shape. Arrays of dtype bool, complex, string, object, timedelta64, and
        datetime64, and structured arrays, are refused. Bools are refused
        anywhere in the points, including 0-d bool arrays, because NumPy
        would read them as 0 or 1 beside numbers; so are bytes and
        bytearrays, as NumPy reads a bytearray as its character codes. NumPy
        counts timedelta64 among its integer types, so a duration would
        otherwise be read as its count of units. A Decimal or a Fraction is
        refused, as NumPy holds it as an object, and so is a Python integer
        beyond the range of NumPy's integer types, which makes an object
        array.
    ValueError
        If any value of ``points`` is masked, in a masked array or in any
        list or tuple that holds one; if ``points`` holds a list or a tuple
        within itself; if the lists and tuples are ragged, or nested deeper
        than NumPy allows; if the last dimension of ``points`` is not of length 3; if
        any value is not finite, or is finite but beyond the range of
        float64; if converting the points overflows a float64; or for the
        reasons :func:`transform` gives. Non-finite
        values are refused rather than carried, because a single NaN or
        infinity would spread to every coordinate of its point.

    Notes
    -----
    By the module's convention, "IEC patient" has the origin of
    "DICOM patient". A conversion between "IEC fixed" and either patient
    system takes ``setup.isocentre`` to the origin of "IEC fixed", so the
    points and the isocentre must be in the same patient frame, and the
    setup must be that of the beam and control point the points are wanted
    for. The result is for the nominal pose, with the patient's axes along
    the table top's as the Patient Position says; a patient turned relative
    to the table top by other angles, such as on a pitched or rolled
    fixation device, is not covered. See :func:`transform`.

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
    # The names as plain text, which the message below gives.
    source = _checked_system(source, "source")
    target = _checked_system(target, "target")
    matrix = transform(source, target, setup=setup)
    array = _as_points(points)
    # Finite points and a finite matrix can still overflow a float64, which
    # is refused rather than returned as an infinity.
    with np.errstate(over="ignore", invalid="ignore"):
        converted = array @ matrix[:3, :3].T + matrix[:3, 3]
    if not np.all(np.isfinite(converted)):
        raise ValueError(
            f"Converting the points to {target!r} overflows a float64. "
            "Coordinates in mm are far smaller; check the points and the "
            "isocentre."
        )
    return converted


def _checked_system(name: object, role: str) -> str:
    """The system's name, one of the three, once the given name matches it."""
    if not issubclass(type(name), str):
        raise TypeError(
            f"The {role} coordinate system must be a string, such as "
            f"{IEC_FIXED!r}, not {type_name(type(name))}."
        )
    # Compared as plain text, not as a subclass of str says it compares;
    # str.__str__ gives a subclass's text as a str.
    plain_name = str.__str__(cast(str, name))
    for system in _SYSTEMS:
        if plain_name == system:
            return system
    known = f"{_SYSTEMS[0]!r}, {_SYSTEMS[1]!r}, or {_SYSTEMS[2]!r}"
    message = (
        f"The {role} coordinate system {plain_name!r} is not one that "
        f"pymedphys.coordinate_systems converts. Use {known}."
    )
    for system in _SYSTEMS:
        if plain_name.casefold() == system.casefold():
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
_CONTAINERS: Final = (
    "points must be a NumPy array, or a list or a tuple of real numbers, of "
    "NumPy arrays, or of such lists or tuples"
)
_HOW_TO_CONVERT: Final = (
    "Convert other sequences and array-likes to a NumPy array of floats "
    "first, such as with numpy.asarray(points, dtype=float), or a pandas "
    "DataFrame with .to_numpy(dtype=float), after dealing with any missing "
    "values."
)
_HOW_TO_GIVE: Final = "Give each point's x, y, and z as numbers in mm, in one of these."
# The attributes through which NumPy reads an object as an array, rather
# than as a sequence or a scalar, or as a buffer.
_ARRAY_ATTRIBUTES: Final = (
    "__array__",
    "__array_interface__",
    "__array_struct__",
    "__buffer__",
)
# What a type stands for in points.
_Role = Literal["number", "array", "sequence"]


@functools.cache  # Built when first needed: NumPy is imported lazily.
def _roles() -> dict[int, _Role]:
    """The types that may stand in points, by their ids, and what each is.

    Python's int and float, and NumPy's own integer and floating-point
    scalar types, are numbers; a NumPy bool is not among them, and nor is
    timedelta64, which NumPy counts as an integer type. A list and a tuple
    are sequences, and a numpy.ndarray, a numpy.memmap, and a
    numpy.ma.MaskedArray, with the masked constant, are arrays. Only these
    types themselves stand in points, not their subclasses. A type is found
    by its id, so that no __hash__ or __eq__ of the caller's runs.
    """
    roles: dict[int, _Role] = {id(list): "sequence", id(tuple): "sequence"}
    for kind in (int, float, *np.sctypeDict.values()):
        # Tested through this name, so ``kind`` is not narrowed.
        tested = cast("type[Any]", kind)
        if issubclass(tested, (int, float, np.integer, np.floating)) and not issubclass(
            tested, np.timedelta64
        ):
            roles[id(kind)] = "number"
    for kind in (np.ndarray, np.memmap, np.ma.MaskedArray, type(np.ma.masked)):
        roles[id(kind)] = "array"
    return roles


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

    Points are a NumPy array, or a list or a tuple of real numbers, of NumPy
    arrays, or of such lists or tuples, each of the types that _roles names,
    not a subclass. Then no code of the caller's runs while they are checked
    and converted, beyond what Python can run anywhere, such as another
    thread, so the values checked are the values converted. Another
    sequence could give other values each time it is read, or one buffer
    that it fills again for each row; a subclass of a number could run code
    while NumPy converts it, such as code that masks an array already
    checked; and an array-like can give NumPy its values in more than one
    way, not all of which keep a mask. A masked array's mask is the caller's
    to set, so it is read as numpy.ma keeps it, without calling it, and the
    arrays are converted from their memory. Within these types, np.asarray
    gives the data beneath a mask and reads a bool among numbers as 0 or 1,
    and neither shows in the dtype of the array it returns, so both are
    refused here. The lists and tuples are searched level by level. The types of a
    level are found in one pass at C speed, which is all that a level of
    plain numbers costs; arrays and sequences cost a Python step for each.
    """
    roles = _roles()
    level: list[object] = [points]
    # The ids of the lists and tuples found so far, all held by the points.
    seen: set[int] = set()
    for depth in range(_MAX_DIMENSIONS + 1):
        nested = depth > 0
        found = {roles.get(type_id) for type_id in set(map(id, map(type, level)))}
        if None in found:
            raise _refused(
                next(item for item in level if id(type(item)) not in roles),
                nested=nested,
            )
        if "array" in found:
            for item in level:
                if roles[id(type(item))] == "array":
                    _checked_ndarray(item, nested=nested)
        if "sequence" not in found:
            break
        sequences = (
            level
            if found == {"sequence"}
            else [item for item in level if roles[id(type(item))] == "sequence"]
        )
        # The same list may appear twice at one depth, as a repeated row,
        # but not at two depths.
        unique = dict(zip(map(id, sequences), sequences))
        if not seen.isdisjoint(unique):
            raise ValueError(
                "points must not hold a list or a tuple within itself, or the "
                "same list or tuple at two depths."
            )
        seen.update(unique)
        level = list(
            itertools.chain.from_iterable(
                cast("Iterable[Iterable[object]]", unique.values())
            )
        )
    if roles.get(id(type(points))) == "array":
        return plain(points)
    # Deeper than any array can be if the loop ran out, so np.asarray
    # refuses it then. NumPy copies each array among the lists and tuples
    # from its memory, as its own data.
    return np.asarray(cast("ArrayLike", points))


def _refused(  # pylint: disable = too-many-return-statements
    item: object, *, nested: bool
) -> TypeError:
    """The error for an item of a type that cannot stand in points.

    The message is chosen from the item's type, through ``type`` and
    ``issubclass`` of NumPy's and Python's own types, which read the type
    object itself, and the names that the type's namespaces define; for a
    subclass of ndarray, the advice also depends on its dtype, read through
    ndarray's own view. No attribute of the item, nor of its type, is
    looked up, and the type is
    neither hashed nor compared, as an abstract base class's issubclass
    would, so that nothing of the caller's runs, and the error is this
    TypeError whatever the item's attributes would do if read.
    """
    kind = type(item)
    name = type_name(kind)
    where = " among them" if nested else ""
    # Each test is made through a separate name, so that ``kind`` is not
    # narrowed to a generic NumPy type.
    tested: type = kind
    if issubclass(tested, (bool, np.bool_)):
        return TypeError(f"{_REAL_NUMBERS}, not bools, which would be read as 0 or 1.")
    tested = kind
    if issubclass(tested, (bytes, bytearray)):
        return TypeError(
            f"{_REAL_NUMBERS}, not {name}: NumPy reads bytes as text, and a "
            "bytearray as character codes."
        )
    roles = _roles()
    # The first of the type's bases that may stand in points, if any: a
    # metaclass's mro() can give a type no such base.
    base = next((base for base in type_mro(kind) if id(base) in roles), None)
    tested = kind
    if issubclass(tested, np.ndarray) and base is not None:
        how = (
            "numpy.lib.recfunctions.structured_to_unstructured(numpy.asarray(points))"
            if plain(item).dtype.names is not None
            else "numpy.asarray(points, dtype=float)"
        )
        return TypeError(
            "points must be a NumPy array of type numpy.ndarray, numpy.memmap, "
            f"or numpy.ma.MaskedArray, not {name}{where}, which is a subclass "
            f"of {type_name(base)}. Convert it to a plain NumPy array of floats "
            f"in mm first, such as with {how}, after dealing with any missing "
            "values."
        )
    tested = kind
    if (
        issubclass(tested, (int, float, np.integer, np.floating))
        and not issubclass(tested, np.timedelta64)
        and base is not None
    ):
        return TypeError(
            f"{_REAL_NUMBERS} of Python's or NumPy's own types, not "
            f"{name}{where}, which is a subclass of {type_name(base)}: NumPy can "
            "run a subclass's code while it converts the points. Convert each "
            "value with float() first."
        )
    tested = kind
    # UserString is an abstract base class's subclass, so is found by
    # identity among the type's bases, as numbers.Number is below.
    if issubclass(tested, (str, complex, np.generic, type(None))) or any(
        base is collections.UserString for base in type_mro(kind)
    ):
        return TypeError(f"{_REAL_NUMBERS}, not {name}{where}.")
    tested = kind
    # Such as a Decimal, which numbers.Number registers, as pydicom gives
    # with its use_DS_decimal option, or a Fraction, a subclass of it, which
    # NumPy would hold as objects. A registration is not looked up, as that
    # can run the __subclasshook__ of any subclass of an abstract base class.
    if issubclass(tested, decimal.Decimal) or any(
        base is numbers.Number for base in type_mro(kind)
    ):
        return TypeError(
            f"{_REAL_NUMBERS}, not {name}{where}. Convert each value with "
            "float() first."
        )
    names = names_defined_by(kind)
    if not names.isdisjoint(_ARRAY_ATTRIBUTES):
        return TypeError(f"{_CONTAINERS}, not {name}{where}. {_HOW_TO_CONVERT}")
    # A set, a frozenset, a collections.abc.Set, and a dict's keys and items
    # each define isdisjoint.
    if "keys" in names or "isdisjoint" in names:
        return TypeError(
            f"{_CONTAINERS}, not {name}{where}: a mapping or a set does not "
            "give coordinates as x, y, and z in order."
        )
    if "__getitem__" in names and "__len__" in names:
        return TypeError(f"{_CONTAINERS}, not {name}{where}. {_HOW_TO_CONVERT}")
    if "__iter__" in names or "__next__" in names:
        # Such as a generator, which NumPy would hold as an object.
        return TypeError(
            f"{_CONTAINERS}, not {name}{where}. Convert it to a list first, "
            "such as with list()."
        )
    return TypeError(f"{_CONTAINERS}, not {name}{where}. {_HOW_TO_GIVE}")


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


def _checked_ndarray(item: object, *, nested: bool) -> None:
    """Refuse a NumPy array with a masked value, or among numbers, of bools."""
    if masked_values_in(item, "points"):
        raise ValueError(
            "points must not have masked values, because a masked value's "
            "coordinate is not known."
        )
    array = plain(item)
    if not nested:  # Its own dtype is checked once it is converted.
        return
    # An array beside other values takes their common dtype, so a bool
    # array beside numbers would become numbers.
    if array.dtype.kind not in "iuf":
        if array.dtype.kind == "b":
            raise TypeError(
                f"{_REAL_NUMBERS}, not bools, which would be read as 0 or 1."
            )
        raise _dtype_refused(array.dtype, where=" among them")
    # NumPy converts a 0-d masked array among other values through numpy.ma's
    # own code, which reads attributes that the caller can set on the array.
    if array.ndim == 0 and issubclass(type(item), np.ma.MaskedArray):
        raise TypeError(
            "points must not hold a 0-d masked array among other values. Give "
            "its value as a number instead, such as with "
            "float(numpy.ma.getdata(value))."
        )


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
