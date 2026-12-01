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

# The repository's pyright settings accept code that strict mode refuses, so
# this module asks for strict mode itself. Pyright reaches pymedphys through
# the editable install and so asks for a stub for the lazy pymedphys._imports
# module, which strict mode would otherwise report.
# pyright: strict, reportMissingTypeStubs=false

"""Values with a name and coordinates for each dimension: `pymedphys.Grid`.

A grid depends on NumPy only. Everything that selects or rearranges a grid's
points goes through one protected method, ``Grid._derive``, which receives a
:class:`Rearrangement`. A subclass with state of its own overrides that
method, and its state travels through copies and pickles with no further
code.
"""

from __future__ import annotations

import collections
import math
import numbers
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, NoReturn, Self, cast

from pymedphys._imports import numpy as np

if TYPE_CHECKING:
    from collections.abc import Sequence

    from numpy.typing import ArrayLike, NDArray

_NOT_AN_ARRAY = (
    "A Grid is not an array. Use grid.values for its values, and "
    "grid.coords[name] for the coordinates along the dimension called name."
)
_NOT_ITERABLE = (
    "A Grid cannot be iterated or unpacked. grid.dims gives the names of its "
    "dimensions, as does unpacking grid.coords; grid.coords[name] gives the "
    "coordinates along the dimension called name; and grid.values gives the "
    "values."
)
_NOT_INDEXABLE = (
    "A Grid cannot be indexed. Index grid.values for its values, and use "
    "grid.coords[name] for the coordinates along the dimension called name."
)


@dataclass(frozen=True, slots=True)
class Rearrangement:
    """How the points of a derived grid are taken from the grid it derives from.

    It is applied in two steps. First, each dimension of the source grid, in
    the source's order, is indexed by its entry of ``selection``: a slice
    keeps the dimension, perhaps shortened or reversed, and an integer
    selects one index and drops the dimension. Then the dimensions kept are
    put in the order of ``order``, which lists them by their number in the
    source grid.

    Parameters
    ----------
    selection : tuple of slice or int
        One entry for each dimension of the source grid, in its order.
    order : tuple of int
        The dimensions kept, by their number in the source grid, in the
        order of the derived grid's dimensions. Every dimension that
        ``selection`` slices is listed once, and no other.

    Raises
    ------
    TypeError
        If an entry of ``selection`` is neither a slice nor an integer, or
        an entry of ``order`` is not an integer. A bool is refused in both.
    ValueError
        If ``order`` does not list each dimension kept exactly once.
    """

    selection: tuple[slice | int, ...]
    order: tuple[int, ...]

    def __post_init__(self) -> None:
        selection = tuple(_selection_entry(entry) for entry in self.selection)
        order = tuple(_dimension_number(entry) for entry in self.order)
        kept = _kept(selection)
        if sorted(order) != list(kept):
            raise ValueError(
                f"order must list each dimension that the selection keeps, "
                f"{kept}, once, but is {order}."
            )
        object.__setattr__(self, "selection", selection)
        object.__setattr__(self, "order", order)

    def apply(self, array: NDArray[Any]) -> NDArray[Any]:
        """Rearrange an array with one entry for each point of the source grid.

        Parameters
        ----------
        array : numpy.ndarray
            An array whose dimensions are those of the source grid, in its
            order.

        Returns
        -------
        numpy.ndarray
            A view of ``array``, rearranged as the derived grid's values
            are, so that it keeps one entry for each of its points. It has
            no dimensions where ``selection`` holds only integers.

        Raises
        ------
        ValueError
            If ``array`` does not have one dimension for each entry of
            ``selection``.
        IndexError
            If an integer of ``selection`` is out of range for ``array``.
        """
        if array.ndim != len(self.selection):
            raise ValueError(
                f"This rearrangement describes {len(self.selection)} "
                f"dimensions, but the array has {array.ndim}."
            )
        kept = _kept(self.selection)
        # The trailing Ellipsis keeps the result an array view even where
        # every dimension is selected by an integer.
        selected = array[(*self.selection, Ellipsis)]

        return selected.transpose([kept.index(number) for number in self.order])


def _selection_entry(entry: object) -> slice | int:
    if isinstance(entry, slice):
        return cast("slice[Any, Any, Any]", entry)
    if not isinstance(entry, bool) and isinstance(entry, numbers.Integral):
        return int(entry)
    raise TypeError(
        f"Each entry of selection must be a slice or an int, but one is {entry!r}."
    )


def _dimension_number(entry: object) -> int:
    if not isinstance(entry, bool) and isinstance(entry, numbers.Integral):
        return int(entry)
    raise TypeError(f"Each entry of order must be an int, but one is {entry!r}.")


def _kept(selection: tuple[slice | int, ...]) -> tuple[int, ...]:
    return tuple(
        number for number, entry in enumerate(selection) if isinstance(entry, slice)
    )


class Grid:
    """Values with a name and coordinates for each of their dimensions.

    A grid holds one value for every combination of one coordinate from
    each of its dimensions. ``values[i, j, k]`` is the value at the point
    whose coordinate along ``dims[0]`` is ``coords[dims[0]][i]``, along
    ``dims[1]`` is ``coords[dims[1]][j]``, and along ``dims[2]`` is
    ``coords[dims[2]][k]``. A grid can have any number of dimensions from
    one upwards, with any names, such as ``("z", "y", "x")``,
    ``("jaw", "mlc")``, or ``("depth",)``.

    Each dimension carries its name, so code that receives a grid can find
    a dimension by its name instead of by its position, and need not know
    the order in which the array is stored. A name cannot show that two
    dimensions of the same length, such as the rows and columns of a square
    slice, were labelled the wrong way round. It moves the statement of what
    each dimension is to the one place where the grid is made.

    Parameters
    ----------
    values : array_like
        The values, with one dimension for each entry of ``coords``. An
        array is not copied: the grid holds a read-only view of it, with its
        dtype and memory layout unchanged. A later write to the caller's
        array changes the grid's values too, so pass a copy of an array
        that will change. A masked array is refused, because the view would
        drop its mask, and so is a list or tuple that holds one. So is an
        array of NumPy's variable-width ``StringDType``, of which NumPy
        cannot give a view that stays read-only.
    coords : Mapping[str, array_like]
        The coordinates along each dimension, keyed by the dimension's name,
        in the order of the dimensions of ``values``, such as
        ``{"z": z, "y": y, "x": x}``. A name is a non-empty string, and
        names are compared exactly, so ``"X"`` and ``"x"`` are different
        dimensions. The coordinates along a dimension are one-dimensional,
        real, finite, and strictly ascending or strictly descending, with
        one coordinate for each point along it. Their spacing need not be
        even, and a dimension can have a single coordinate. The grid holds
        a float64 copy of them. Masked coordinates are refused, and so is a
        list or tuple that holds ``numpy.ma.masked``.
    coordinate_system : str, optional
        The coordinate system the coordinates are in, such as
        ``"DICOM patient"`` or ``"IEC fixed"``. None, the default, means
        that it is not stated. Names are compared exactly. The grid takes
        the name as the caller states it, and checks nothing about it: the
        coordinates must already be in that system.

    Raises
    ------
    TypeError
        If ``coords`` is not a mapping, and so does not name the dimensions;
        if a name, or ``coordinate_system``, is not a string; if the
        coordinates along a dimension are not real numbers; if ``values``,
        or the coordinates along a dimension, are a masked array or hold
        one; or if ``values`` has a dtype of which NumPy cannot give a view
        that stays read-only, such as ``StringDType``.
    ValueError
        If ``values`` has no dimensions, or does not have one for each name;
        if a name, or ``coordinate_system``, is an empty string; or if the
        coordinates along a dimension are not one-dimensional, do not have
        one coordinate for each point along it, are empty, are not finite,
        or are not strictly ascending or strictly descending, including when
        two coordinates become equal on conversion to float64.

    Notes
    -----
    A grid is not an array, and it cannot be changed:

    - Iterating, unpacking, and indexing a grid raise ``TypeError``.
      Unpacking ``grid.coords`` gives the names of the dimensions:
      ``z, y, x = grid.coords`` gives ``"z"``, ``"y"``, and ``"x"``.
    - NumPy functions, ufuncs, conversion by ``numpy.asarray``, arithmetic,
      and ordering comparisons raise ``TypeError``, with a message that
      says to use ``grid.values``.
    - Setting or deleting an attribute raises ``AttributeError``. The values
      and the coordinates are read-only arrays that NumPy refuses to make
      writeable again, and ``coords`` is a read-only mapping.
      ``grid.values.copy()`` gives an array that can be changed. The values
      still change with the caller's own array, which the grid does not
      copy.
    - Two grids are equal only if they are the same object.

    Grids can be pickled and copied, and a subclass keeps its own
    attributes. A deep copy holds a copy of the values, and so does a grid
    loaded from a pickle, unless pickle protocol 5 passed the values out of
    band. A shallow copy shares them. Copying or pickling a subclass raises
    ``TypeError`` where one of its attributes is a masked array, whose mask
    the copy would drop.

    Examples
    --------
    >>> import numpy as np
    >>> import pymedphys
    >>> dose = pymedphys.Grid(
    ...     np.arange(24.0).reshape(2, 3, 4),
    ...     {
    ...         "z": [-7.5, 2.5],
    ...         "y": [40.0, 42.5, 46.0],
    ...         "x": [12.0, 9.0, 3.0, -6.0],
    ...     },
    ...     coordinate_system="DICOM patient",
    ... )
    >>> dose
    <Grid of float64, coordinate system 'DICOM patient'
        'z': 2 points, from -7.5 to 2.5
        'y': 3 points, from 40 to 46
        'x': 4 points, from 12 to -6>
    >>> dose.dims
    ('z', 'y', 'x')
    >>> dose.coords["y"]
    array([40. , 42.5, 46. ])
    >>> z, y, x = dose.coords
    >>> z
    'z'

    The dimensions are reordered by name, and every value stays at its
    coordinates:

    >>> by_x = dose.transpose("x", "y", "z")
    >>> by_x.dims
    ('x', 'y', 'z')
    >>> float(dose.values[1, 0, 3]), float(by_x.values[3, 0, 1])
    (15.0, 15.0)
    """

    __slots__ = ("_values", "_dims", "_coords", "_fixed_coords", "_coordinate_system")

    _values: NDArray[Any]
    _dims: tuple[str, ...]
    _coords: Mapping[str, NDArray[np.float64]]
    # Scalar coordinates of dimensions that a selection has dropped, by name.
    # Always empty until selection by index exists: it is here so that
    # adding them changes neither the constructor's checks nor the pickled
    # form.
    _fixed_coords: Mapping[str, float]
    _coordinate_system: str | None

    def __init__(
        self,
        values: ArrayLike,
        coords: Mapping[str, ArrayLike],
        *,
        coordinate_system: str | None = None,
    ) -> None:
        self._initialise(
            values=values,
            coords=coords,
            fixed_coords={},
            coordinate_system=coordinate_system,
        )

    @classmethod
    def _from_parts(
        cls,
        *,
        values: ArrayLike,
        coords: Mapping[str, ArrayLike],
        fixed_coords: Mapping[str, float],
        coordinate_system: str | None,
    ) -> Self:
        """Make a grid of this type with every check, without ``__init__``."""
        grid = cls.__new__(cls)
        grid._initialise(
            values=values,
            coords=coords,
            fixed_coords=fixed_coords,
            coordinate_system=coordinate_system,
        )

        return grid

    def _initialise(
        self,
        *,
        values: ArrayLike,
        coords: Mapping[str, ArrayLike],
        fixed_coords: Mapping[str, float],
        coordinate_system: str | None,
    ) -> None:
        named = _named_coordinates(coords)
        array = _read_only_view(values)
        if array.ndim == 0:
            raise ValueError("values must have at least one dimension.")
        if array.ndim != len(named):
            raise ValueError(
                f"values has {array.ndim} dimensions, but coords has "
                f"{len(named)} names: {tuple(name for name, _ in named)}."
            )

        checked = {
            name: _coordinates(name, coordinates, axis, array.shape)
            for axis, (name, coordinates) in enumerate(named)
        }
        fixed = _fixed_coordinates(fixed_coords, tuple(checked))
        system = _stated_system(coordinate_system)

        object.__setattr__(self, "_values", array)
        object.__setattr__(self, "_dims", tuple(checked))
        object.__setattr__(self, "_coords", MappingProxyType(checked))
        object.__setattr__(self, "_fixed_coords", MappingProxyType(fixed))
        object.__setattr__(self, "_coordinate_system", system)

    @property
    def values(self) -> NDArray[Any]:
        """The values, as a read-only view of the array the grid was made from.

        ``values[i, j, k]`` is the value at the coordinates
        ``coords[dims[0]][i]``, ``coords[dims[1]][j]``, and
        ``coords[dims[2]][k]``. ``grid.values.copy()`` gives an array that
        can be changed. Each access gives a new view, so changing the shape
        of the array returned changes nothing in the grid.
        """
        return self._values.view()

    @property
    def coords(self) -> Mapping[str, NDArray[np.float64]]:
        """The coordinates along each dimension, by name.

        A read-only mapping from the name of each dimension, in the order of
        the dimensions, to its coordinates: a read-only, one-dimensional
        float64 array. Iterating over it, or unpacking it, gives the names.
        Each access gives new views of the coordinates, so changing the
        shape of an array returned changes nothing in the grid.
        """
        return MappingProxyType(
            {name: coordinates.view() for name, coordinates in self._coords.items()}
        )

    @property
    def dims(self) -> tuple[str, ...]:
        """The names of the dimensions, in the order of the dimensions of ``values``."""
        return self._dims

    @property
    def coordinate_system(self) -> str | None:
        """The coordinate system the coordinates are in, or None if it is not stated."""
        return self._coordinate_system

    def transpose(self, *dims: str) -> Self:
        """The grid with its dimensions in the order named.

        Parameters
        ----------
        *dims : str
            The name of every dimension, once each, in the new order.

        Returns
        -------
        Grid
            A grid of the same type, whose values are a view of this grid's
            values with the dimensions reordered, so that every value stays
            at its coordinates. Only the coordinates are copied.

        Raises
        ------
        TypeError
            If a name is not a string, as when the names are passed as one
            sequence instead of as separate arguments.
        ValueError
            If a dimension of the grid is not named, is named more than
            once, or a name is not one of the grid's dimensions.
        """
        for name in dims:
            if not _is_str(name):
                raise TypeError(
                    "transpose takes the name of each dimension as a separate "
                    "argument, such as grid.transpose('x', 'y'). To pass a "
                    "sequence of names, unpack it: grid.transpose(*names)."
                )

        problems: list[str] = []
        unknown = [name for name in dict.fromkeys(dims) if name not in self._dims]
        repeated = [
            name
            for name, count in collections.Counter(dims).items()
            if count > 1 and name in self._dims
        ]
        missing = [name for name in self._dims if name not in dims]
        if unknown:
            problems.append(f"the grid has no {_names(unknown)}")
        if repeated:
            problems.append(f"the call repeats {_names(repeated)}")
        if missing:
            problems.append(f"the call is missing {_names(missing)}")
        if problems:
            raise ValueError(
                "transpose needs every dimension of the grid named once, in "
                f"the new order. The grid's dimensions are {self._dims}, and "
                f"{'; '.join(problems)}."
            )

        return self._derive(
            Rearrangement(
                selection=(slice(None),) * len(self._dims),
                order=tuple(self._dims.index(name) for name in dims),
            )
        )

    def with_coordinate_system(self, coordinate_system: str) -> Self:
        """The grid, stating the coordinate system its coordinates are in.

        It states a coordinate system on a grid that states none, and
        accepts the system a grid already states. It never removes or
        replaces a stated system: relabelling the coordinates with another
        system would misstate where every point is, and removing a stated
        system would discard what is known about them.

        Parameters
        ----------
        coordinate_system : str
            The name of the coordinate system, such as ``"DICOM patient"``.

        Returns
        -------
        Grid
            On a grid that states no coordinate system, a grid of the same
            type, with the same coordinates and with values that share this
            grid's memory, that states ``coordinate_system``. On a grid that
            already states ``coordinate_system``, the grid itself.

        Raises
        ------
        ValueError
            If the grid states another coordinate system, or if
            ``coordinate_system`` is None on a grid that states one. The
            message says how to rebuild the grid where that is what is
            meant. ``pymedphys.Grid(grid.values, grid.coords)`` gives a grid
            that states no coordinate system, and
            ``pymedphys.Grid(grid.values, grid.coords,
            coordinate_system="IEC fixed")`` corrects a system stated in
            error. Where the coordinates are in the stated system and are
            wanted in another, they must be converted, which this method
            does not do. Also if ``coordinate_system`` is an empty string.
        TypeError
            If ``coordinate_system`` is not a string, including None on a
            grid that states no coordinate system.
        """
        requested = cast(object, coordinate_system)
        stated = self._coordinate_system
        if requested is None and stated is not None:
            raise ValueError(_removal_refused(stated))

        name = _system_name(requested)
        if stated == name:
            return self
        if stated is not None:
            raise ValueError(_replacement_refused(stated, name))

        derived = self._derive(
            Rearrangement(
                selection=(slice(None),) * len(self._dims),
                order=tuple(range(len(self._dims))),
            )
        )
        object.__setattr__(derived, "_coordinate_system", name)

        return derived

    def _derive(self, rearrangement: Rearrangement) -> Self:
        """A grid of this type from this grid's points, rearranged.

        Every method that selects or rearranges a grid's points makes its
        result here. A subclass with state of its own, such as settings that
        stay true of the rearranged points or another array with one entry
        for each point, overrides this method: it calls
        ``super()._derive(rearrangement)``, then sets its own state on the
        grid that returns with ``object.__setattr__``, moving each such
        array with ``rearrangement.apply``. A subclass with no state of its
        own needs no override. The grid returned is made without calling
        the subclass's ``__init__``, so state that an override does not set
        is missing, and reading it raises ``AttributeError``.

        ``with_coordinate_system`` also comes here, with every point kept in
        place, and states the new system on the grid that returns after the
        override has run. A subclass should therefore hold other values for
        each point as arrays, and make any grid of them when asked, from
        its own coordinates and coordinate system.

        Copies and pickles need no override: they carry a subclass's own
        attributes, and make each ndarray among them a read-only
        ``numpy.ndarray``. They refuse a masked array, whose mask that would
        drop, so hold the values and the mask as two arrays. Arrays inside
        another container, such as a list, are neither checked nor made
        read-only.

        Parameters
        ----------
        rearrangement : Rearrangement
            Which points to take, and in what order.

        Returns
        -------
        Grid
            A grid of the same type and coordinate system, whose values are
            a view of this grid's values.

        Raises
        ------
        ValueError
            If ``rearrangement`` does not describe this grid's number of
            dimensions.
        NotImplementedError
            If ``rearrangement`` selects a single index along a dimension.
            That arrives with selection by index, which keeps the dropped
            dimension's coordinate as a fixed coordinate.
        """
        selection = rearrangement.selection
        if len(selection) != len(self._dims):
            raise ValueError(
                f"The grid has {len(self._dims)} dimensions, but the "
                f"rearrangement describes {len(selection)}."
            )
        if len(_kept(selection)) != len(selection):
            raise NotImplementedError(
                "A grid cannot yet select a single index along a dimension."
            )

        coords = {
            self._dims[number]: self._coords[self._dims[number]][selection[number]]
            for number in rearrangement.order
        }

        return self._from_parts(
            values=rearrangement.apply(self._values),
            coords=coords,
            fixed_coords=self._fixed_coords,
            coordinate_system=self._coordinate_system,
        )

    def __repr__(self) -> str:
        if self._coordinate_system is None:
            system = "coordinate system not stated"
        else:
            system = f"coordinate system {self._coordinate_system!r}"
        lines = [f"<{type(self).__name__} of {self._values.dtype}, {system}"]
        for name, coordinates in self._coords.items():
            if coordinates.size == 1:
                extent = f"1 point, at {_number(coordinates[0])}"
            else:
                extent = (
                    f"{coordinates.size} points, from {_number(coordinates[0])} "
                    f"to {_number(coordinates[-1])}"
                )
            lines.append(f"    {name!r}: {extent}")
        for name, value in self._fixed_coords.items():
            lines.append(f"    {name!r}: fixed at {_number(value)}")

        return "\n".join(lines) + ">"

    # Read-only flags do not survive pickling or copying, so a grid is rebuilt
    # with every check by a bound class method, which pickle stores by name,
    # Streamlit's cache can hash, and skips a subclass's __init__. A subclass's
    # own attributes travel among its arguments, not as state for __setstate__,
    # which a subclass can override, as a frozen dataclass with slots does.
    def __reduce__(self) -> tuple[Any, ...]:
        return (
            type(self)._unpickle,
            (
                self._values,
                dict(self._coords),
                dict(self._fixed_coords),
                self._coordinate_system,
                self._subclass_state(),
            ),
        )

    @classmethod
    def _unpickle(
        cls,
        values: NDArray[Any],
        coords: dict[str, NDArray[np.float64]],
        fixed_coords: dict[str, float],
        coordinate_system: str | None,
        state: dict[str, object],
    ) -> Self:
        grid = cls._from_parts(
            values=values,
            coords=coords,
            fixed_coords=fixed_coords,
            coordinate_system=coordinate_system,
        )
        for name, value in state.items():
            if isinstance(value, np.ndarray):
                value = _frozen(cast("NDArray[Any]", value), f"self.{name}")
            object.__setattr__(grid, name, value)

        return grid

    def _subclass_state(self) -> dict[str, object]:
        """The attributes a subclass holds, by name, for copies and pickles."""
        state: dict[str, object] = {}
        for cls in type(self).__mro__:
            if cls is Grid or cls is object:
                continue
            slots: object = cls.__dict__.get("__slots__", ())
            names = (slots,) if isinstance(slots, str) else cast("tuple[str]", slots)
            for slot in names:
                if slot in ("__dict__", "__weakref__"):
                    continue
                if slot.startswith("__") and not slot.endswith("__"):
                    slot = f"_{cls.__name__.lstrip('_')}{slot}"
                try:
                    state[slot] = object.__getattribute__(self, slot)
                except AttributeError:
                    continue
        state.update(cast("dict[str, object]", getattr(self, "__dict__", {})))

        # A copy holds each array as a read-only view, so an array whose
        # meaning such a view would change is refused here, before
        # pickle.loads would fail or a mask would be dropped.
        for name, value in state.items():
            if isinstance(value, np.ma.MaskedArray):
                raise TypeError(
                    f"A copy or pickle of this {type(self).__name__} would drop "
                    f"the mask of its attribute {name!r}, which is a masked "
                    "array. Hold the values and the mask as two arrays instead."
                )
            if isinstance(value, np.ndarray):
                _frozen(cast("NDArray[Any]", value), f"self.{name}")

        return state

    def __setattr__(self, name: str, value: object) -> NoReturn:
        raise AttributeError(_cannot_change(name))

    def __delattr__(self, name: str) -> NoReturn:
        raise AttributeError(_cannot_change(name))

    def __iter__(self) -> NoReturn:
        raise TypeError(_NOT_ITERABLE)

    def __contains__(self, item: object) -> NoReturn:
        raise TypeError(
            "A Grid cannot be searched with in. Use name in grid.dims to ask "
            "whether it has a dimension called name."
        )

    def __getitem__(self, key: object) -> NoReturn:
        raise TypeError(_NOT_INDEXABLE)

    def __array__(self, dtype: object = None, copy: object = None) -> NoReturn:
        raise TypeError(_NOT_AN_ARRAY)

    def __array_ufunc__(
        self, ufunc: object, method: str, *inputs: object, **kwargs: object
    ) -> NoReturn:
        raise TypeError(_NOT_AN_ARRAY)

    def __array_function__(
        self, func: object, types: object, args: object, kwargs: object
    ) -> NoReturn:
        raise TypeError(_NOT_AN_ARRAY)

    def _refuse_operation(self, *operands: object) -> NoReturn:
        raise TypeError(_NOT_AN_ARRAY)

    # Equality stays identity: elementwise == would be an array operation.
    __add__ = __radd__ = __sub__ = __rsub__ = _refuse_operation
    __mul__ = __rmul__ = __truediv__ = __rtruediv__ = _refuse_operation
    __floordiv__ = __rfloordiv__ = __mod__ = __rmod__ = _refuse_operation
    __divmod__ = __rdivmod__ = __pow__ = __rpow__ = _refuse_operation
    __matmul__ = __rmatmul__ = __lshift__ = __rlshift__ = _refuse_operation
    __rshift__ = __rrshift__ = __and__ = __rand__ = _refuse_operation
    __or__ = __ror__ = __xor__ = __rxor__ = _refuse_operation
    __lt__ = __le__ = __gt__ = __ge__ = _refuse_operation
    __neg__ = __pos__ = __abs__ = __invert__ = _refuse_operation


def _named_coordinates(coords: object) -> list[tuple[str, object]]:
    if not isinstance(coords, Mapping):
        raise TypeError(
            "coords must map the name of each dimension to its coordinates, "
            "in the order of the dimensions of values, such as "
            "{'z': z, 'y': y, 'x': x}, but coords has type "
            f"{type(coords).__name__}, which does not name them."
        )

    named: list[tuple[str, object]] = []
    items = cast("Mapping[object, object]", coords)
    for key, coordinates in items.items():
        name = _non_empty_str(key, "Each dimension name")
        if name in (existing for existing, _ in named):
            raise ValueError(f"Dimension names must be unique, but {name!r} repeats.")
        named.append((name, coordinates))

    return named


def _read_only_view(values: object) -> NDArray[Any]:
    if isinstance(values, np.ma.MaskedArray):
        raise TypeError(
            "values is a masked array, and a grid would drop its mask. Fill "
            "the masked points first with a value of its dtype, such as "
            "values.filled(numpy.nan) for floating-point values, or "
            "values.astype(float).filled(numpy.nan) for integers or bools."
        )
    if _holds_masked(values):
        raise TypeError(
            "values holds a masked array, or numpy.ma.masked, and a grid "
            "would drop its mask. Fill the masked points first with a value "
            "of each array's dtype, such as with .filled(numpy.nan) on each "
            "floating-point masked array it holds, or with "
            ".astype(float).filled(numpy.nan) on each one of integers or "
            "bools."
        )

    return _frozen(np.asarray(values), "values")


def _holds_masked(value: object) -> bool:
    """Whether a list or tuple holds a masked array at any depth.

    NumPy drops the mask of a masked array nested in a sequence without a
    warning. An array is not searched, so an ndarray stays a view.
    """
    if isinstance(value, np.ma.MaskedArray):
        return True
    if isinstance(value, (list, tuple)):
        return any(_holds_masked(item) for item in cast("Sequence[object]", value))

    return False


def _frozen(array: NDArray[Any], what: str) -> NDArray[Any]:
    """A read-only view of an array, which NumPy refuses to make writeable.

    Clearing the writeable flag of a plain view is not enough: NumPy lets
    any holder of the view set it again where the base is writeable.
    """
    try:
        return np.lib.stride_tricks.as_strided(array.view(np.ndarray), writeable=False)
    except TypeError as error:
        # The view goes through the array interface, which NumPy's
        # variable-width StringDType, for one, does not support.
        raise TypeError(
            f"{what} has dtype {array.dtype}, and a grid cannot hold a view "
            "of it that NumPy keeps read-only. Convert it first, such as "
            f"with {what}.astype(object), or with numpy.array({what}.tolist()) "
            "for strings of fixed width."
        ) from error


def _coordinates(
    name: str, coordinates: object, axis: int, shape: tuple[int, ...]
) -> NDArray[np.float64]:
    if isinstance(coordinates, np.ma.MaskedArray):
        raise TypeError(
            f"coords[{name!r}] is a masked array, and a grid would drop its "
            "mask. Coordinates need a value at every point."
        )
    if _holds_masked(coordinates):
        raise TypeError(
            f"coords[{name!r}] holds a masked array, or numpy.ma.masked, and "
            "a grid would drop its mask. Coordinates need a value at every "
            "point."
        )
    raw = np.asarray(coordinates)
    if raw.dtype.kind not in "iuf":
        raise TypeError(
            f"coords[{name!r}] must hold real numbers, but has dtype {raw.dtype}."
        )
    if raw.ndim != 1:
        raise ValueError(
            f"coords[{name!r}] must be one-dimensional, but has shape {raw.shape}."
        )
    if raw.size != shape[axis]:
        raise ValueError(
            f"values has {shape[axis]} points along dimension {axis}, which "
            f"coords names {name!r}, but coords[{name!r}] has {raw.size}. coords "
            "must list the dimensions in the order of the dimensions of values, "
            f"whose shape is {shape}."
        )
    if raw.size == 0:
        raise ValueError(
            f"coords[{name!r}] is empty. Every dimension needs at least one coordinate."
        )

    converted = np.array(raw, dtype=np.float64)
    if not np.isfinite(converted).all():
        raise ValueError(f"coords[{name!r}] must be finite, but holds NaN or infinity.")

    # Comparing neighbours, rather than subtracting them, cannot overflow.
    ascending = converted[1:] > converted[:-1]
    descending = converted[1:] < converted[:-1]
    if not (ascending.all() or descending.all()):
        direction = ascending if ascending[0] else descending
        first = int(np.argmin(direction))
        raise ValueError(
            f"coords[{name!r}] must be strictly ascending or strictly "
            f"descending, but coordinates {first} and {first + 1} are "
            f"{float(converted[first])!r} and {float(converted[first + 1])!r}."
        )

    # An array built on bytes cannot be made writeable again.
    return np.frombuffer(converted.tobytes(), dtype=np.float64)


def _fixed_coordinates(
    fixed_coords: Mapping[str, float], dims: tuple[str, ...]
) -> dict[str, float]:
    fixed: dict[str, float] = {}
    for key, value in fixed_coords.items():
        name = _non_empty_str(key, "Each fixed coordinate's name")
        if name in dims:
            raise ValueError(
                f"{name!r} is also a dimension, so it cannot be a fixed coordinate."
            )
        fixed[name] = _real_number(value, f"The fixed coordinate {name!r}")

    return fixed


def _real_number(value: object, what: str) -> float:
    if isinstance(value, bool) or not isinstance(value, numbers.Real):
        raise TypeError(f"{what} must be a real number, but is {value!r}.")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"{what} must be finite, but is {number!r}.")

    return number


def _stated_system(value: object) -> str | None:
    if value is None:
        return None

    return _system_name(value, ", or None where it is not stated")


def _system_name(value: object, alternative: str = "") -> str:
    if not isinstance(value, str):
        raise TypeError(
            "coordinate_system must be a str naming the coordinate system, such "
            f"as 'DICOM patient'{alternative}, but is {value!r}."
        )
    if not value:
        raise ValueError(
            "coordinate_system must not be an empty string. A grid that "
            "states no coordinate system has None."
        )

    return _text(value)


def _is_str(value: object) -> bool:
    return isinstance(value, str)


def _non_empty_str(value: object, what: str) -> str:
    if not isinstance(value, str):
        raise TypeError(
            f"{what} must be a str, but {value!r} has type {type(value).__name__}."
        )
    if not value:
        raise ValueError(f"{what} must not be empty.")

    return _text(value)


def _text(value: str) -> str:
    """The characters of a str, as a plain str.

    ``str()`` of a subclass can give other text: for an enumeration that
    mixes in str, it gives the member's name, such as ``'Axis.X'``.
    """
    return str.__str__(value)


def _number(value: object) -> str:
    """The shortest text that reads back as the same float, without a ".0"."""
    text = repr(float(cast("float", value)))

    return text.removesuffix(".0")


def _names(names: list[str]) -> str:
    return ", ".join(repr(name) for name in names)


def _cannot_change(name: str) -> str:
    if name == "coordinate_system":
        return (
            "A Grid cannot be changed, so 'coordinate_system' cannot be set or "
            "deleted. grid.with_coordinate_system(name) gives the grid "
            "stating a system, where it states none."
        )

    return (
        f"A Grid cannot be changed, so {name!r} cannot be set or deleted. Make "
        "a new grid instead, such as pymedphys.Grid(new_values, grid.coords, "
        "coordinate_system=grid.coordinate_system)."
    )


# When isel brings fixed coordinates, these instructions must carry them too,
# since a rebuild that dropped one would place the grid's points wrongly.
def _removal_refused(stated: str) -> str:
    return (
        f"This grid states the coordinate system {stated!r}, and "
        "with_coordinate_system cannot remove it. To make a grid that states "
        "no coordinate system, rebuild it:\n"
        "\n"
        "    pymedphys.Grid(grid.values, grid.coords)\n"
        "\n"
        "To compare it with a grid that states none, state that grid's "
        "coordinate system instead, where you know it:\n"
        "\n"
        f"    other.with_coordinate_system({stated!r})"
    )


# When pymedphys.coordinate_systems.convert_grid exists, the last paragraph
# should name it, with setup only where the conversion needs one.
def _replacement_refused(stated: str, requested: str) -> str:
    return (
        f"This grid states the coordinate system {stated!r}, and "
        f"with_coordinate_system cannot replace it with {requested!r}. It "
        "states a coordinate system only on a grid that states none.\n"
        "\n"
        f"If {stated!r} was stated in error, and the coordinates are in "
        f"{requested!r}, rebuild the grid with the right system:\n"
        "\n"
        f"    pymedphys.Grid(grid.values, grid.coords, "
        f"coordinate_system={requested!r})\n"
        "\n"
        "If the grid should state no coordinate system, rebuild it without "
        "one:\n"
        "\n"
        "    pymedphys.Grid(grid.values, grid.coords)\n"
        "\n"
        f"If the coordinates are in {stated!r} and are wanted in "
        f"{requested!r}, they must be converted, not relabelled, and "
        "with_coordinate_system does not convert them."
    )
