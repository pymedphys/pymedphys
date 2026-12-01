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
Where the meaning of a value comes from IEC 61217, which was not available
when this was written, the reference page of
:mod:`pymedphys.coordinate_systems` says so.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from typing import TYPE_CHECKING, Final, Literal, cast

from pymedphys._imports import numpy as np

from .setup import PatientPosition, PatientSetup

if TYPE_CHECKING:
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
        is given a setup whose Table Top Eccentric Angle is not a whole number
        of turns.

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

    The module's "IEC patient" has the origin of "DICOM patient", following
    the relation in the note to PS3.3 C.8.8, a rotation with no offset. For
    an IEC patient frame with an origin of its own, convert that origin to
    "IEC patient" as a point: add it to the frame's coordinates before
    converting them, and subtract it to express converted points in the
    frame, as :func:`convert_points` shows.

    A conversion between "IEC fixed" and either patient system takes
    ``setup.isocentre`` to the origin of "IEC fixed". The points and the
    isocentre must therefore be in the same patient frame, and the setup
    must be that of the beam and control point the points are wanted for.
    The result places the patient as the plan does: the planned isocentre at
    the machine's isocentre, and the patient lying as the Patient Position
    says.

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
    points: ArrayLike,
    source: str,
    target: str,
    *,
    setup: PatientSetup | None = None,
) -> NDArray[np.float64]:
    """Convert points from one coordinate system to another.

    Parameters
    ----------
    points : array_like
        Positions in mm, with (x, y, z) of ``source`` along the last
        dimension, so of shape ``(3,)`` for one point or ``(..., 3)`` for
        many. Signed and unsigned integers and real floating-point numbers
        of any of NumPy's types are accepted, and are converted in float64.
        A masked array is accepted only if no value is masked.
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
        If ``points`` are not real numbers, or for the reasons
        :func:`transform` gives. Arrays of dtype bool, complex, string,
        object, timedelta64, and datetime64 are refused. So are bools and
        bytes anywhere in a sequence, including 0-d bool arrays, which NumPy
        would read as 0 or 1 and as character codes. NumPy counts
        timedelta64 among its integer types, so a duration would otherwise
        be read as its count of units. A Python integer beyond the range of
        NumPy's integer types makes an object array.
    ValueError
        If any value of ``points`` is masked, in a masked array or in any
        sequence that holds one; if the last dimension of ``points`` is not
        of length 3; if any value is not finite, or is finite but beyond the
        range of float64; or for the reasons :func:`transform` gives.
        Non-finite values are refused rather than carried, because a single
        NaN or infinity would spread to every coordinate of its point.

    Notes
    -----
    The module's "IEC patient" has the origin of "DICOM patient". A
    conversion between "IEC fixed" and either patient system takes
    ``setup.isocentre`` to the origin of "IEC fixed", so the points and the
    isocentre must be in the same patient frame, and the setup must be that
    of the beam and control point the points are wanted for. See
    :func:`transform`.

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

    "IEC patient" has the origin of "DICOM patient". For an IEC patient frame
    whose origin is elsewhere, here at (10, -20, 30) in "DICOM patient",
    convert that origin to "IEC patient" as a point. To express points in
    that frame, subtract it after converting them. A point 1 mm left, 2 mm
    anterior, and 3 mm toward the head of that origin is then (1, 3, 2):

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
            f"The Table Top Eccentric Angle is {angle!r} degrees. Conversions "
            f"between {IEC_FIXED!r} and either patient system support only a "
            "Table Top Eccentric Angle of a whole number of turns. Other values "
            "are outside what this module supports, because DICOM's text does not "
            "state the sense in which the angle increases, and that has not yet "
            "been checked against IEC 61217."
        )


# NumPy's limit on the number of dimensions of an array.
_MAX_DIMENSIONS: Final = 64

_REAL_NUMBERS: Final = (
    "points must be real numbers, as integers or floating-point numbers"
)


def _as_points(points: ArrayLike) -> NDArray[np.float64]:
    _refuse_what_numpy_would_hide(points)
    array = np.asarray(points)
    # Signed and unsigned integers and real floats only: NumPy counts
    # timedelta64 among its integer types.
    if array.dtype.kind not in "iuf":
        raise TypeError(f"{_REAL_NUMBERS}, not an array of dtype {array.dtype}.")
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


def _refuse_what_numpy_would_hide(points: ArrayLike) -> None:
    """Refuse values that np.asarray would turn into plausible numbers.

    np.asarray gives the data beneath a mask, reads a bool among numbers as
    0 or 1, and reads bytes as character codes, and none of these shows in
    the dtype of the array it returns. So the sequences it would descend are
    searched first, level by level, each container once. Each level's types
    are found first, so a level of plain numbers costs one pass at C speed.
    """
    level: list[object] = [points]
    seen: set[int] = set()
    for depth in range(_MAX_DIMENSIONS + 1):
        kinds = set(map(type, level))
        if any(issubclass(kind, (bytes, bytearray)) for kind in kinds):
            raise TypeError(
                f"{_REAL_NUMBERS}, not bytes, whose items would be read as "
                "character codes."
            )
        if any(issubclass(kind, (bool, np.bool_)) for kind in kinds):
            raise TypeError(
                f"{_REAL_NUMBERS}, not bools, which would be read as 0 or 1."
            )
        array_kinds = {kind for kind in kinds if _gives_numpy_an_array(kind)}
        for item in level:
            if type(item) in array_kinds:
                _refuse_hidden_array_values(item, nested=depth > 0)
        sequences = {kind for kind in kinds if _is_a_sequence(kind)}
        if not sequences:
            return
        next_level: list[object] = []
        for item in level:
            if type(item) in sequences and id(item) not in seen:
                seen.add(id(item))
                next_level.extend(cast(Iterable[object], item))
        level = next_level
    # Deeper than any array can be, so np.asarray refuses it.


def _gives_numpy_an_array(kind: type) -> bool:
    # Read from the method resolution order, so that the generic ndarray
    # type does not narrow ``kind``.
    return np.ndarray in kind.__mro__ or any(
        hasattr(kind, name)
        for name in ("__array__", "__array_interface__", "__array_struct__")
    )


def _is_a_sequence(kind: type) -> bool:
    # The containers that np.asarray descends into item by item.
    not_descended: tuple[type, ...] = (str, bytes, bytearray, memoryview, Mapping)
    # Tested through a separate name, so that ``kind`` is not narrowed.
    unnarrowed: type = kind
    if issubclass(unnarrowed, not_descended) or _gives_numpy_an_array(kind):
        return False
    return hasattr(kind, "__getitem__") and hasattr(kind, "__len__")


def _refuse_hidden_array_values(item: object, *, nested: bool) -> None:
    if np.ma.MaskedArray in type(item).__mro__:
        masked = cast("np.ma.MaskedArray[tuple[int, ...], np.dtype[np.generic]]", item)
        # A structured dtype is left for the dtype check to refuse.
        if masked.dtype.names is None and np.ma.is_masked(masked):
            raise ValueError(
                "points must not have masked values, because a masked value's "
                "coordinate is not known."
            )
    if nested:
        # An array of bools beside numbers takes their dtype. At the top
        # level, its own dtype refuses it.
        if np.asarray(cast("ArrayLike", item)).dtype.kind == "b":
            raise TypeError(
                f"{_REAL_NUMBERS}, not bools, which would be read as 0 or 1."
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
