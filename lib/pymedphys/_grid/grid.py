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

# Public method docstrings and the construction contract live with Grid.
# pylint: disable=too-many-lines
# The repository's pyright settings accept code that strict mode refuses, so
# this module asks for strict mode itself. Pyright reaches pymedphys through
# the editable install and so asks for a stub for the lazy pymedphys._imports
# module, which strict mode would otherwise report.
# pyright: strict, reportMissingTypeStubs=false

"""Values with a name and coordinates for each dimension: `pymedphys.Grid`.

Grid construction and rearrangement depend on NumPy only. Selecting or
rearranging points goes through one protected method, ``Grid._derive``, which receives a
:class:`~pymedphys._grid.rearrangement.Rearrangement`. A subclass with state
of its own overrides that method, and defines ``__reduce__`` if it is to be
copied or pickled.
"""

from __future__ import annotations

import collections
import functools
import math
import numbers
from collections.abc import Mapping
from types import MappingProxyType, MemberDescriptorType
from typing import TYPE_CHECKING, Any, NoReturn, Self, TypeVar, cast

from pymedphys._imports import numpy as np

from .arrays import checked_coordinates, public_view, read_only_copy, read_only_values
from .operations import (
    coordinate_indices,
    interpolation_coords,
    matching_order,
    resample_values,
    sample_values,
    sparse_coordinates,
    uniform_step,
)
from .rearrangement import Rearrangement
from .reductions import extremum_indices, reduce_values

if TYPE_CHECKING:
    from numpy.typing import NDArray

_T = TypeVar("_T")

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


# Geometry properties and named operations share one public grid API.
class Grid:  # pylint: disable=too-many-public-methods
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
    values : numpy.ndarray, list, or tuple
        One dimension per entry of ``coords``. The grid holds a read-only
        view of a plain NumPy array with its original dtype. Pass a copy if
        later writes to the original should be invisible to the grid.
        Lists and tuples may contain nested sequences, plain arrays, and
        supported numbers and text. The grid checks each entry before NumPy
        stacks it. Resolve masks, exclusions, and units with the library
        that owns them before converting to a plain array. The
        :ref:`conversion guidance <grid-value-conversion>` covers masked
        values, large integers, and unsupported dtypes.

        A list or tuple of timestamps or durations uses one temporal kind
        and unit throughout. Give numeric ticks an explicit ``datetime64``
        or ``timedelta64`` dtype before passing a plain array.
    coords : Mapping[str, numpy.ndarray | list | tuple]
        The coordinates along each dimension, keyed by the dimension's name, in
        the order of the dimensions of ``values``, such as ``{"z": z, "y": y,
        "x": x}``. A name is a non-empty string, and names are compared exactly,
        so ``"X"`` and ``"x"`` are different dimensions. The coordinates along a
        dimension are first checked for their form, and are taken, or refused,
        in the same forms as values. They are then checked as coordinates: they
        must be one-dimensional, real, finite, and strictly ascending or
        strictly descending, with one coordinate for each point along the
        dimension. Boolean flags are refused as coordinates. Spacing need
        not be even, and a dimension can have a single coordinate. The grid
        holds a float64 copy of the coordinates, which rounds an integer
        beyond ``2**53`` in magnitude, or a long double, to the
        nearest float64, and refuses a long double beyond the range of
        float64. Pass ``grid.coords[name]`` in place of a grid. Every
        point needs a known, finite coordinate. Find every missing or
        excluded coordinate before removing it and its matching slice of
        ``values``. The :ref:`conversion guidance <grid-value-conversion>`
        gives the procedure for masked coordinates and array subclasses.
    coordinate_system : str, optional
        The coordinate system the coordinates are in, such as
        ``"DICOM patient"`` or ``"IEC fixed"``. None, the default, means
        that it is not stated. Names are compared exactly. The grid takes
        the name as the caller states it, and checks nothing about it: the
        coordinates must already be in that system.

    Raises
    ------
    TypeError
        If ``coords`` is not a mapping, and so does not name the dimensions; if
        a name, or ``coordinate_system``, is not a string; if NumPy does not
        convert the coordinates along a dimension to a dtype of real numbers, as
        for complex numbers, text, or an integer past 64 bits; if the
        coordinates contain a Boolean flag; if ``values``, or
        the coordinates along a dimension, are a masked array, an ndarray of any
        other subclass, or any other object than an ndarray, a list or tuple
        (not a subclass of either, such as a named tuple), a bool, int, float,
        or complex number, a scalar of one of NumPy's own types (not a subclass
        of one), or text (a ``str``, or ``bytes`` but not a subclass of it),
        such as a ``pymedphys.Grid`` passed in place of ``grid.values``; if they
        are a list or tuple that holds, at any depth, a masked array, an ndarray
        of any other subclass, or an entry of any other type than those taken;
        if ``values`` has, or NumPy converts it to, a structured dtype or dtype
        object; or if ``values`` has a dtype of which NumPy cannot give a view
        that stays read-only, such as ``StringDType``.
    ValueError
        If ``values`` has no dimensions, or does not have one for each name; if
        ``values``, or the coordinates along a dimension, are lists or tuples
        nested more deeply than the 64 dimensions NumPy allows, such as a list
        that holds itself; if NumPy cannot convert or stack the entries of a
        list or tuple, as when they differ in shape; if a list or tuple of
        ``values`` holds an integer that NumPy can round as it stacks the
        entries, as float64 or complex128 rounds some beyond ``2**53`` in
        magnitude; if a list or tuple of ``values`` mixes temporal kinds or
        units, or contains both temporal and numeric entries; if a name or
        ``coordinate_system`` is an empty string, or a name repeats; or if
        the coordinates along a
        dimension are not one-dimensional, do not have one coordinate for
        each point along it, are empty, are not finite, are beyond the range of
        float64, or are not strictly ascending or strictly descending,
        including when two coordinates become equal on conversion to float64.

    Notes
    -----
    A grid is not an array, and nothing can be set on it:

    - Iterating, unpacking, and indexing a grid raise ``TypeError``.
      Unpacking ``grid.coords`` gives the names of the dimensions:
      ``z, y, x = grid.coords`` gives ``"z"``, ``"y"``, and ``"x"``.
    - NumPy functions, ufuncs, conversion by ``numpy.asarray``, arithmetic,
      and ordering comparisons raise ``TypeError``, with a message that
      says to use ``grid.values``.
    - Setting or deleting an attribute raises ``AttributeError``. The values
      and the coordinates are read-only arrays that NumPy refuses to make
      writeable again, and ``coords`` is a read-only mapping. Each access to
      ``values`` or ``coords`` gives new arrays, so assigning a new shape,
      strides, or dtype to one changes nothing in the grid.
      ``grid.values.copy()`` gives separate numbers that can be changed.
      The values still change with the caller's own array, which the grid
      does not copy, and with a write that gets past NumPy's write flag, as
      ``numpy.add.at`` does on NumPy 2.5. Copy an array before processing
      it in place.
    - Every array of the dtype, ``grid.values.copy()`` and a deep copy
      included, shares any mutable object inside the dtype's metadata, as
      NumPy shares it. Changing such an object changes what the grid gives.
    - Two grids are equal only if they are the same object.

    Grids can be pickled and copied. A shallow copy shares the values. A
    deep copy holds a copy of them, made by ``copy.deepcopy``. A grid loaded
    from a pickle holds a copy, unless pickle protocol 5 passed the values
    out of band.
    ``grid.values`` keeps the dtype of the array the grid was made from, but
    the dtype of a copy, or of a grid loaded from a pickle, is the one that
    NumPy gives when it copies or pickles ``grid.values``: pickle protocols
    2 to 4, for one, give big-endian values back in native byte order on a
    little-endian machine. Copying or pickling a subclass that holds
    attributes of its own raises ``TypeError``, unless the subclass defines
    ``__reduce__``. A value cached by ``functools.cached_property`` is not
    counted: copies leave it out, and compute it again.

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
    _fixed_coords: Mapping[str, float]
    _coordinate_system: str | None

    def __init__(
        self,
        values: NDArray[Any] | list[Any] | tuple[Any, ...],
        coords: Mapping[str, NDArray[Any] | list[Any] | tuple[Any, ...]],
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
        values: NDArray[Any] | list[Any] | tuple[Any, ...],
        coords: Mapping[str, NDArray[Any] | list[Any] | tuple[Any, ...]],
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
        values: NDArray[Any] | list[Any] | tuple[Any, ...],
        coords: Mapping[str, NDArray[Any] | list[Any] | tuple[Any, ...]],
        fixed_coords: Mapping[str, float],
        coordinate_system: str | None,
    ) -> None:
        named = _named_coordinates(coords)
        array = read_only_values(_not_a_grid(values, "values", "grid.values"))
        if array.ndim == 0 and not fixed_coords:
            raise ValueError("values must have at least one dimension.")
        if array.ndim != len(named):
            raise ValueError(
                f"values has {array.ndim} dimensions, but coords has "
                f"{len(named)} names: {tuple(name for name, _ in named)}."
            )

        checked = {
            name: checked_coordinates(
                name,
                _not_a_grid(coordinates, f"coords[{name!r}]", "grid.coords[name]"),
                axis,
                array.shape,
            )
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
        ``coords[dims[2]][k]``. Each access gives a new view, with the
        dtype of the array the grid was made from, and no array that its
        ``base`` leads to is one the grid holds, so assigning a new shape,
        strides, or dtype to the array returned, or to its base, changes
        nothing in the grid. ``grid.values.copy()`` gives separate numbers
        that can be changed. It shares any mutable object in the dtype's
        metadata, as NumPy's copies do.
        """
        return public_view(self._values)

    @property
    def coords(self) -> Mapping[str, NDArray[np.float64]]:
        """The coordinates along each dimension, by name.

        A read-only mapping from the name of each dimension, in the order of
        the dimensions, to its coordinates: a read-only, one-dimensional
        float64 array. Iterating over it, or unpacking it, gives the names.
        Each access gives new copies of the coordinates, so nothing done to
        an array returned changes the grid.
        """
        return MappingProxyType(
            {name: read_only_copy(points) for name, points in self._coords.items()}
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
        # A str subclass can define equality other than by its characters.
        dims = tuple(_text(name) for name in dims)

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

    @property
    def shape(self) -> tuple[int, ...]:
        """Sample counts in dimension order, or an empty tuple for a point."""
        return self._values.shape

    @property
    def ndim(self) -> int:
        """The number of array dimensions, excluding fixed coordinates."""
        return self._values.ndim

    @property
    def size(self) -> int:
        """The total number of samples, including any missing values."""
        return self._values.size

    @property
    def dtype(self) -> np.dtype[Any]:
        """The NumPy dtype of the sample values."""
        return self._values.dtype

    @property
    def bounds(self) -> Mapping[str, tuple[float, float]]:
        """Lowest and highest sample centres by name, including fixed positions."""
        limits = {
            name: (float(min(v[0], v[-1])), float(max(v[0], v[-1])))
            for name, v in self._coords.items()
        }
        limits.update({name: (v, v) for name, v in self._fixed_coords.items()})
        return MappingProxyType(limits)

    @property
    def spacing(self) -> Mapping[str, float | None]:
        """Positive step by dimension, or None for uneven or singleton dimensions.

        Compare each step with the first in ascending order using relative
        tolerance 1e-5 and absolute tolerance 1e-8. Fixed positions are omitted.
        A uniform step beyond the range of float64 is positive infinity.
        """
        return MappingProxyType(
            {name: uniform_step(v) for name, v in self._coords.items()}
        )

    @property
    def is_uniform(self) -> bool:
        """Whether each dimension with at least two points has uniform spacing."""
        return all(
            len(v) == 1 or uniform_step(v) is not None for v in self._coords.values()
        )

    @property
    def fixed_coords(self) -> Mapping[str, float]:
        """Read-only positions of dimensions selected by a single index."""
        return self._fixed_coords

    def isel(self, /, **indexers: int | slice) -> Self:
        """Select by integer index or slice along named dimensions.

        An integer fixes the coordinate and removes the array dimension.
        A slice retains it. Unspecified dimensions stay unchanged. Selecting
        one point leaves a zero-dimensional array and its fixed coordinates.

        Parameters
        ----------
        **indexers : int or slice
            One selection per named dimension, e.g. ``grid.isel(z=2, x=slice(1, 5))``.

        Returns
        -------
        Grid
            A view of the same type. A gamma selection counts its own points.

        Raises
        ------
        ValueError
            For an unknown dimension, empty selection or zero slice step.
        IndexError
            For an out-of-bounds index.
        TypeError
            For Boolean or non-integer indices.
        """
        indexers = _plain_names(indexers)
        unknown = indexers.keys() - self._coords.keys()
        if unknown:
            raise ValueError(f"Unknown dimensions for isel: {sorted(unknown)}.")
        selection = tuple(indexers.get(name, slice(None)) for name in self._dims)
        kept = tuple(i for i, item in enumerate(selection) if isinstance(item, slice))
        return self._derive(Rearrangement(selection, kept))

    def sel(
        self,
        indexers: Mapping[str, object] | None = None,
        /,
        *,
        method: str = "exact",
        tolerance: float | None = None,
        **positions: object,
    ) -> Self:
        """Select existing samples by named coordinate, retaining their positions.

        Parameters
        ----------
        indexers : mapping, optional
            Positional mapping for names such as ``{"method": 3}``.
        method : {"exact", "nearest"}
            Require exact coordinates by default. Nearest breaks ties towards
            the lower physical coordinate, regardless of storage direction.
            A fixed coordinate must always match exactly, even with a
            tolerance, because the grid has no support beyond that position.
        tolerance : float, optional
            Maximum absolute distance per dimension for nearest selection.
        **positions : float
            One coordinate per selected dimension, e.g. ``grid.sel(z=2.5)``.

        Returns
        -------
        Grid
            A view of the original type with the selected sample positions
            in ``fixed_coords``. Unselected dimensions keep their order.

        Raises
        ------
        ValueError
            For unknown or repeated names, out-of-bounds requests, unmatched
            positions, an invalid method or an invalid tolerance. Integer
            positions must be exactly representable in float64.
        TypeError
            For non-numeric or non-scalar positions.
        """
        positions = _plain_names(positions)
        if indexers is not None:
            indexers = _plain_names(indexers)
            if positions.keys() & indexers.keys():
                raise ValueError("Each coordinate can only be selected once.")
            positions = {**indexers, **positions}
        limit = None if tolerance is None else _real_number(tolerance, "tolerance")
        return self.isel(**coordinate_indices(self, positions, method, limit))

    def ascending(self) -> Self:
        """Return a view with each descending dimension and its values reversed."""
        reverse = {
            name: slice(None, None, -1)
            for name, points in self._coords.items()
            if points[0] > points[-1]
        }
        return self.isel(**reverse)

    def drop_fixed(self, *names: str) -> Self:
        """Forget named fixed positions, explicitly reducing the physical space.

        For example, ``plane.drop_fixed("z")`` makes gamma ignore the position
        of that plane along z. The values stay in place. Raises ``ValueError``
        for missing, repeated or unknown names or if no coordinates remain.
        """
        names = tuple(_text(name) for name in names)
        unknown = set(names) - self._fixed_coords.keys()
        if not names or len(set(names)) != len(names) or unknown:
            raise ValueError(
                f"Name each fixed coordinate to drop once: {tuple(self._fixed_coords)}."
            )
        remaining = {k: v for k, v in self._fixed_coords.items() if k not in names}
        if not remaining and not self._dims:
            raise ValueError("A grid needs at least one physical coordinate.")
        derived = self.isel()
        object.__setattr__(derived, "_fixed_coords", MappingProxyType(remaining))
        return derived

    def _statistic_caution(self) -> str:
        """A subclass can explain limitations of the values it holds."""
        return ""

    def _reduce(
        self, operation: str, dim: str | tuple[str, ...] | None, skipna: bool | None
    ) -> Grid | np.generic:
        result, names = reduce_values(
            self, operation, dim, skipna, self._statistic_caution()
        )
        if not names:
            return cast(np.generic, result[()])
        return Grid._from_parts(
            values=result,
            coords={name: self._coords[name] for name in names},
            fixed_coords=self.fixed_coords,
            coordinate_system=self.coordinate_system,
        )

    def max(
        self, dim: str | tuple[str, ...] | None = None, *, skipna: bool | None = None
    ) -> Grid | np.generic:
        """Find the largest sampled value.

        Parameters
        ----------
        dim : str or tuple of str, optional
            Active dimensions to reduce. Defaults to all dimensions.
        skipna : bool, optional
            By default, skip NaNs and warn once if any occur. True skips
            silently and False propagates. All-missing groups give NaN.

        Returns
        -------
        scalar or Grid
            A scalar when all dimensions are reduced, otherwise a plain
            grid with the remaining dimensions and prior fixed positions.

        Raises
        ------
        TypeError
            For invalid argument types or samples other than real numeric or Boolean.
        ValueError
            For empty, unknown or repeated dimension names.
        """
        return self._reduce("max", dim, skipna)

    def min(
        self, dim: str | tuple[str, ...] | None = None, *, skipna: bool | None = None
    ) -> Grid | np.generic:
        """Find the smallest sampled value.

        Parameters
        ----------
        dim : str or tuple of str, optional
            Active dimensions to reduce. Defaults to all dimensions.
        skipna : bool, optional
            By default, skip NaNs and warn once if any occur. True skips
            silently and False propagates. All-missing groups give NaN.

        Returns
        -------
        scalar or Grid
            A scalar when all dimensions are reduced, otherwise a plain
            grid with the remaining dimensions and prior fixed positions.

        Raises
        ------
        TypeError
            For invalid argument types or samples other than real numeric or Boolean.
        ValueError
            For empty, unknown or repeated dimension names.
        """
        return self._reduce("min", dim, skipna)

    def mean(
        self, dim: str | tuple[str, ...] | None = None, *, skipna: bool | None = None
    ) -> Grid | np.generic:
        """Compute the arithmetic mean, giving each sample equal weight.

        Computation uses at least float64 precision. Integers beyond
        ``2**53`` in magnitude can round to the same floating-point value.

        Parameters
        ----------
        dim : str or tuple of str, optional
            Active dimensions to reduce. Defaults to all dimensions.
        skipna : bool, optional
            By default, skip NaNs and warn once if any occur. True skips
            silently and False propagates. All-missing groups give NaN.

        Returns
        -------
        scalar or Grid
            A scalar when all dimensions are reduced, otherwise a plain
            grid with the remaining dimensions and prior fixed positions.

        Raises
        ------
        TypeError
            For invalid argument types or samples other than numeric or Boolean.
        ValueError
            For empty, unknown or repeated dimension names.
        """
        return self._reduce("mean", dim, skipna)

    def sum(
        self, dim: str | tuple[str, ...] | None = None, *, skipna: bool | None = None
    ) -> Grid | np.generic:
        """Sum sampled values without weighting by volume.

        Parameters
        ----------
        dim : str or tuple of str, optional
            Active dimensions to reduce. Defaults to all dimensions.
        skipna : bool, optional
            By default, skip NaNs and warn once if any occur. True skips
            silently and False propagates. All-missing groups give NaN.

        Returns
        -------
        scalar or Grid
            A scalar when all dimensions are reduced, otherwise a plain
            grid with the remaining dimensions and prior fixed positions.

        Raises
        ------
        TypeError
            For invalid argument types or samples other than numeric or Boolean.
        ValueError
            For empty, unknown or repeated dimension names.
        OverflowError
            If an integer total exceeds its 64-bit result type.
        """
        return self._reduce("sum", dim, skipna)

    def std(
        self, dim: str | tuple[str, ...] | None = None, *, skipna: bool | None = None
    ) -> Grid | np.generic:
        """Compute the population standard deviation of samples (ddof=0).

        Computation uses at least float64 precision. Integers beyond
        ``2**53`` in magnitude can round to the same floating-point value.

        Parameters
        ----------
        dim : str or tuple of str, optional
            Active dimensions to reduce. Defaults to all dimensions.
        skipna : bool, optional
            By default, skip NaNs and warn once if any occur. True skips
            silently and False propagates. All-missing groups give NaN.

        Returns
        -------
        scalar or Grid
            A scalar when all dimensions are reduced, otherwise a plain
            grid with the remaining dimensions and prior fixed positions.

        Raises
        ------
        TypeError
            For invalid argument types or samples other than numeric or Boolean.
        ValueError
            For empty, unknown or repeated dimension names.
        """
        return self._reduce("std", dim, skipna)

    def _extremum_point(self, operation: str, skipna: bool | None) -> Self:
        value = self._reduce(operation, None, skipna)
        point = self.isel(**extremum_indices(self, value))
        if point.values.item() != value:
            raise RuntimeError("Grid values changed while locating the extremum.")
        return point

    def min_point(self, *, skipna: bool | None = None) -> Self:
        """Select a sampled minimum as a point with fixed coordinates.

        The NaN policy matches ``min``. A NaN result raises ``ValueError``.
        Break ties by the lowest physical coordinates in z, y, x order,
        then other names alphabetically. The point retains its grid type.

        Raises
        ------
        TypeError
            For non-real samples or an invalid skipna argument.
        ValueError
            If the extremum is NaN.
        RuntimeError
            If the selected sample no longer matches the extremum.
            Do not modify the underlying array during selection.
        """
        return self._extremum_point("min", skipna)

    def max_point(self, *, skipna: bool | None = None) -> Self:
        """Select a sampled maximum as a point with fixed coordinates.

        The NaN policy matches ``max``. A NaN result raises ``ValueError``.
        Break ties by the lowest physical coordinates in z, y, x order,
        then other names alphabetically. The point retains its grid type.

        Raises
        ------
        TypeError
            For non-real samples or an invalid skipna argument.
        ValueError
            If the extremum is NaN.
        RuntimeError
            If the selected sample no longer matches the extremum.
            Do not modify the underlying array during selection.
        """
        return self._extremum_point("max", skipna)

    def with_values(self, values: NDArray[Any] | list[Any] | tuple[Any, ...]) -> Grid:
        """Return a plain Grid holding new values on this geometry.

        All coordinates, including fixed positions, and the coordinate system
        are preserved. Replacement values follow the constructor's checks and
        must have the original shape. Metadata about the original values,
        such as dose units or gamma settings, is discarded.
        """
        return Grid._from_parts(
            values=values,
            coords=self._coords,
            fixed_coords=self._fixed_coords,
            coordinate_system=self._coordinate_system,
        )

    def reorder_like(self, other: Grid, *, atol: float = 0.0) -> Self:
        """Rearrange this grid to index the same points in the order of another.

        Parameters
        ----------
        other : Grid
            Target layout with the same coordinate system, dimensions and
            fixed coordinate names.
        atol : float, optional
            Maximum absolute difference per coordinate in coordinate units.
            Defaults to exact equality. No relative tolerance is applied.

        Returns
        -------
        Grid
            A view in the target order and direction. Original coordinate
            values are retained even within tolerance. No points are
            interpolated, added or removed.

        Raises
        ------
        ValueError
            For mismatched systems, names or positions, or invalid tolerance.
        TypeError
            For a non-grid target or a non-numeric tolerance.
        """
        if not isinstance(cast(object, other), Grid):
            raise TypeError("reorder_like requires a Grid.")
        order = matching_order(self, other, _real_number(atol, "atol"))
        return self._derive(order)

    def interp(self, /, **positions: object) -> Grid:
        """Linearly interpolate at every combination of the given coordinates.

        Exact subsets retain their dtype. Interpolating between samples
        uses floating-point arithmetic and can round large integers.

        Parameters
        ----------
        **positions : float or one-dimensional array_like
            A scalar fixes a dimension. A strictly monotonic vector retains
            it, even with one element. Omitted dimensions stay unchanged.

        Returns
        -------
        Grid
            A grid in source order. Interpolated dose retains its metadata.
            Interpolated gamma gives a plain grid without pass counts.

        Raises
        ------
        ValueError
            For unknown names, invalid vectors or points outside the grid.
            Integer positions must be exactly representable in float64.
            Also raised if mixing exact and interpolated positions would
            round an exact integer sample.
        TypeError
            For masked or non-real positions or non-numeric grid values.
        """
        coords, fixed = interpolation_coords(self, _plain_names(positions))
        return self._interpolated(resample_values(self, coords, fixed), coords, fixed)

    def resample_like(self, other: Grid) -> Grid:
        """Linearly interpolate to another grid's coordinates and layout.

        Parameters
        ----------
        other : Grid
            Target in the same coordinate system with the same physical
            coordinate names, including fixed positions. Establish a common
            physical frame before resampling.

        Returns
        -------
        Grid
            Source values on the target geometry. Dose metadata comes from
            the source. Interpolating gamma gives a plain grid.

        Raises
        ------
        ValueError
            For incompatible geometry or points outside the source extent.
            Also raised if mixing exact and interpolated positions would
            round an exact integer sample.
        TypeError
            For a non-grid target or non-numeric source values.
        """
        if not isinstance(cast(object, other), Grid):
            raise TypeError("resample_like requires a Grid.")
        if self.coordinate_system != other.coordinate_system:
            raise ValueError("Grids must have the same coordinate system.")
        coords, fixed = other.coords, other.fixed_coords
        return self._interpolated(resample_values(self, coords, fixed), coords, fixed)

    def _interpolated(
        self,
        values: NDArray[Any],
        coords: Mapping[str, NDArray[np.float64]],
        fixed: Mapping[str, float],
    ) -> Grid:
        return Grid._from_parts(
            values=values,
            coords=coords,
            fixed_coords=fixed,
            coordinate_system=self.coordinate_system,
        )

    def meshgrid(self) -> dict[str, NDArray[np.float64]]:
        """Return sparse coordinates by name, broadcastable to the values.

        Each dimension has its own length and singleton lengths elsewhere.
        Fixed coordinates are scalar arrays. For example, after checking
        frames and units, ``other.sample(**grid.meshgrid())`` evaluates
        ``other`` at the points of ``grid``.
        """
        return sparse_coordinates(self)

    def sample(self, /, **positions: object) -> NDArray[Any]:
        """Linearly interpolate at named, broadcastable positions.

        Parameters
        ----------
        **positions : array_like
            Give one finite real position or array for each dimension.
            Fixed coordinates may be omitted or supplied at their fixed
            value. Two equal-length vectors sample pairs. Use sparse arrays
            such as ``np.ix_(y, x)`` for every combination.

        Returns
        -------
        numpy.ndarray
            Values at the broadcast positions, including a scalar array
            for a single point. Exact subsets retain their dtype. Mixed
            requests refuse rounding an exact integer sample.

        Raises
        ------
        ValueError
            If names or shapes disagree or any point lies outside the grid.
            Integer positions must be exactly representable in float64.
        TypeError
            For masked or non-real positions or non-numeric values.
        """
        return sample_values(self, _plain_names(positions))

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

        Copies and pickles do not carry a subclass's own attributes, which
        could refer back to the grid: copying or pickling a subclass that
        has any raises ``TypeError``, so such a subclass defines
        ``__reduce__`` for itself. That method adds the subclass's state to
        the result of ``super().__reduce__()``, which carries the grid's
        own parts, and the subclass's ``__setstate__`` sets that state with
        ``object.__setattr__``. A subclass of that subclass inherits its
        ``__reduce__``, and so extends it if it has state of its own.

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
        IndexError
            If an integer selection is outside its dimension.
        """
        selection = rearrangement.selection
        if len(selection) != len(self._dims):
            raise ValueError(
                f"The grid has {len(self._dims)} dimensions, but the "
                f"rearrangement describes {len(selection)}."
            )
        fixed = dict(self._fixed_coords)
        for name, index in zip(self._dims, selection, strict=True):
            if isinstance(index, int):
                fixed[name] = float(self._coords[name][index])

        coords = {
            self._dims[number]: self._coords[self._dims[number]][selection[number]]
            for number in rearrangement.order
        }

        return self._from_parts(
            values=rearrangement.apply(self._values),
            coords=coords,
            fixed_coords=fixed,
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
    # Streamlit's cache can hash, and skips a subclass's __init__.
    # A subclass that defines __reduce__ adds its own state to this result.
    def __reduce__(self) -> tuple[Any, ...]:
        own = self._own_attributes()
        if own and type(self).__reduce__ is Grid.__reduce__:
            name = type(self).__name__
            raise TypeError(
                f"Grid cannot copy or pickle this {name}, because it holds "
                f"attributes of its own: {_names(own)}. Give {name} a "
                "__reduce__ method that adds them to the result of "
                "super().__reduce__(), and a __setstate__ method that sets "
                "them."
            )

        return (
            type(self)._unpickle,
            (
                self.values,
                dict(self.coords),
                dict(self._fixed_coords),
                self._coordinate_system,
            ),
        )

    @classmethod
    def _unpickle(
        cls,
        values: NDArray[Any],
        coords: dict[str, NDArray[np.float64]],
        fixed_coords: dict[str, float],
        coordinate_system: str | None,
    ) -> Self:
        return cls._from_parts(
            values=values,
            coords=coords,
            fixed_coords=fixed_coords,
            coordinate_system=coordinate_system,
        )

    def _own_attributes(self) -> list[str]:
        """The names of the attributes that a subclass has set on this grid.

        Slots are found by their descriptors, which carry the names Python
        gave them. A value that ``functools.cached_property`` cached is left
        out, since it is computed again from the grid.
        """
        names: list[str] = []
        for cls in type(self).__mro__:
            if cls is Grid:
                continue
            for descriptor in vars(cls).values():
                if isinstance(descriptor, MemberDescriptorType):
                    try:
                        descriptor.__get__(self, cls)
                    except AttributeError:
                        continue
                    names.append(descriptor.__name__)
        attributes = cast("dict[str, object]", getattr(self, "__dict__", {}))
        names += [name for name in attributes if not _cached(type(self), name)]

        return list(dict.fromkeys(names))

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


def _not_a_grid(value: object, what: str, instead: str) -> object:
    """``value``, once it is known not to be a grid, which is not an array."""
    if issubclass(type(value), Grid):
        raise TypeError(
            f"{what} is a pymedphys.Grid, which is not an array. Pass {instead} "
            "in its place."
        )

    return value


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


def _cached(cls: type, name: str) -> bool:
    """Whether the class gives an attribute by ``functools.cached_property``."""
    for owner in cls.__mro__:
        if name in vars(owner):
            return isinstance(vars(owner)[name], functools.cached_property)

    return False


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
    if isinstance(value, (bool, np.timedelta64)) or not isinstance(value, numbers.Real):
        raise TypeError(f"{what} must be a real number, but is {value!r}.")
    try:
        number = float(value)
    except OverflowError as exc:
        raise ValueError(
            f"{what} must be finite and representable as a float."
        ) from exc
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
    # The text is checked, not the truth value, which a subclass can change.
    name = _text(value)
    if not name:
        raise ValueError(
            "coordinate_system must not be an empty string. A grid that "
            "states no coordinate system has None."
        )

    return name


def _is_str(value: object) -> bool:
    return isinstance(value, str)


def _non_empty_str(value: object, what: str) -> str:
    if not isinstance(value, str):
        raise TypeError(
            f"{what} must be a str, but {value!r} has type {type(value).__name__}."
        )
    # The text is checked, not the truth value, which a subclass can change.
    name = _text(value)
    if not name:
        raise ValueError(f"{what} must not be empty.")

    return name


def _plain_names(indexers: Mapping[str, _T]) -> dict[str, _T]:
    """Match by the text of a name even when a subclass overrides equality."""
    result: dict[str, _T] = {}
    for key, value in indexers.items():
        name = _non_empty_str(key, "Dimension name")
        if name in result:
            raise ValueError(f"Repeated dimension {name!r}.")
        result[name] = value
    return result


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
    # setattr takes a subclass of str, whose comparison and repr may not be
    # those of its text.
    name = _text(name)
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
