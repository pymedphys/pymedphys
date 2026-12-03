..
   Copyright (C) 2026 Matthew Jennings

   Licensed under the Apache License, Version 2.0 (the "License");
   you may not use this file except in compliance with the License.
   You may obtain a copy of the License at

       http://www.apache.org/licenses/LICENSE-2.0

   Unless required by applicable law or agreed to in writing, software
   distributed under the License is distributed on an "AS IS" BASIS,
   WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
   See the License for the specific language governing permissions and
   limitations under the License.

####
Grid
####

*******
Summary
*******

A :class:`pymedphys.Grid` holds an array together with a name and
coordinates for each of its dimensions, and the coordinate system those
coordinates are in, where it is stated. Code that receives a grid can find a
dimension by its name instead of by its position, so it does not depend on
the order in which the array happens to be stored.

.. code-block:: python

    import pymedphys

    dose = pymedphys.Grid(
        values,  # indexed [z, y, x]
        {"z": z, "y": y, "x": x},  # name -> coordinates, in the order of the dimensions
        coordinate_system="DICOM patient",
    )

    dose.values  # the array, as a read-only view
    dose.dims  # ("z", "y", "x")
    dose.coords["x"]  # the coordinates along x
    dose.coordinate_system  # "DICOM patient"
    dose.transpose("x", "y", "z")  # the same grid, with its dimensions reordered

A grid has one value for every combination of one coordinate from each
dimension: ``dose.values[i, j, k]`` is the value at ``dose.coords["z"][i]``,
``dose.coords["y"][j]``, and ``dose.coords["x"][k]``. When the grid is made,
each dimension must have one coordinate for each point along it, so coordinates
listed in the wrong order are refused unless the dimensions they confuse have
the same length, such as the rows and columns of a square slice. Names cannot
catch that mislabelling: they move the statement of what each dimension is to
the one place where the grid is made. Values of a structured dtype are refused,
so make a grid of each field, such as ``pymedphys.Grid(table["dose"], coords)``,
which views the field without copying it; for a list or tuple of records, take
the field from each, such as ``[record["dose"] for record in records]``, or take
it from the stacked array, such as ``numpy.asarray(records)["dose"]``, for
records nested more deeply. Values of dtype object, or that NumPy converts to
it, are refused too, since a deep copy of the grid would not keep an element's
reference to the grid, and NumPy's write flag does not stop an element from
changing: convert them first, such as with ``numpy.asarray(values,
dtype=float)`` for numbers, once every masked or excluded point of any masked
array that they hold is filled, by the rule below, since ``numpy.asarray`` can
read a masked array without its mask or exclusions. For text, first replace each
``StringDType`` array in the values with the list its ``tolist()`` gives, and
each missing entry, such as None or NaN, with a label of your choosing, since
``numpy.asarray(values, dtype=str)`` would write it as the text ``"None"`` or
``"nan"``; then convert with ``numpy.asarray(values, dtype=str)``. NumPy's
variable-width ``StringDType`` is refused too, since NumPy cannot give a view of
it that stays read-only: once no string is missing, convert such text to a fixed
width, such as with ``numpy.array(values.tolist())`` for an array, or pass
``[row.tolist() for row in values]`` for a list or tuple of such rows.

**What a grid accepts.** Values and coordinates are taken only as NumPy arrays
of no subclass, or as lists and tuples, since NumPy drops the mask of a masked
array that it converts or stacks, and a grid must be able to check every entry
for one. One rule covers every array that a grid refuses for what it keeps
beside its values: deal with every mask, exclusion, and unit in the class that
keeps it, with that class's own library, before taking a plain array with
``numpy.asarray``, since NumPy's own functions, such as ``filled`` and
``compressed``, read only NumPy's mask. Fill an excluded value, such as with
NaN; remove an excluded coordinate, with its slice of the values (see below).

A masked array is refused. For NumPy's own masked array, passed as the values or
coordinates, the refusal gives NumPy's recipe, such as ``filled`` for values,
and names ``numpy.ma.getdata`` where its mask masks nothing. Where it holds its
data in a subclass of ndarray, such as ``numpy.memmap``, the refusal names that
class, since ``getdata`` and ``filled`` keep it, with any mask or units that it
keeps beside the array. A subclass of ``numpy.ma.MaskedArray`` can keep
exclusions or units of its own beside NumPy's mask, which a grid does not read,
so its refusal, where it is passed as the values or coordinates, gives no NumPy
recipe: deal with every mask and exclusion with the library of each class that
keeps it, the masked array's own and that of the class that holds its data,
since what its ``filled`` gives can keep the class of its data, with a mask of
its own. An instance of any other subclass of ndarray is refused too, wherever
it is met, since a grid cannot tell what such a class keeps beside the array,
such as a mask or units, and ``numpy.asarray`` drops both. For a class that
carries neither, such as ``numpy.memmap`` or ``numpy.recarray``,
``numpy.asarray`` gives the plain array without copying. A list or tuple is read
once, and each of its entries is checked, at any depth. An entry can be a list
or tuple, a bool, int, float, or complex number, text (a ``str``, or ``bytes``
itself), a scalar of one of NumPy's own types, or an ndarray of no subclass;
NumPy then stacks exactly the entries checked. An entry of a subclass of
``str``, ``int``, ``float``, or ``complex`` is taken as the plain text or number
it holds, since NumPy can read it through the subclass's own methods: a member
of an ``enum.Enum`` that mixes in ``str`` gives the text it holds, such as
``"lung"``, not its display text. Anything else such an entry keeps, such as
units, is dropped. Another type of number, such as a ``decimal.Decimal``, is
refused, and so is a subclass of a NumPy scalar type, since NumPy reads some of
them, such as a subclass of ``numpy.int64`` or ``numpy.str_``, through the
subclass's own methods. A list or tuple that holds a masked array, or
``numpy.ma.masked``, is refused. Its refusal names only one of them, so deal
with every masked array that it holds by the rule above, whatever its class,
since NumPy's ``filled`` reads only NumPy's mask; for values, the refusal gives
NumPy's recipe for NumPy's own masked array alone. Any other object is refused
too, whether passed as the values or coordinates or held as an entry, such as a
``collections.deque``, a subclass of list or tuple, a named tuple included, a
pydicom ``MultiValue`` (as ``ds.PixelSpacing`` gives), a ``range``, an
``array.array``, a ``memoryview``, or an object with ``__array__``, such as a
tensor, a table column, or a grid. A grid does not look inside these, and NumPy
can read some of them, such as a deque of masked rows or a memoryview of a
masked array, without the mask. Pass ``grid.values`` in place of a grid as
values, and ``grid.coords[name]`` in place of a grid as coordinates. Otherwise
fill every masked or excluded value first, by the rule above, then convert the
object to a NumPy array, such as with ``numpy.asarray(values, dtype=float)`` for
numbers, since ``numpy.asarray`` drops a mask without a warning. Replace a
number of another type with a float, such as ``float(entry)``. In values,
replace a missing number, such as None, with ``numpy.nan``; in a list of text,
``numpy.nan`` would become the text ``"nan"``.

**Every point needs a known position.** Coordinates are first checked for their
form, as values are, and then as coordinates: along each dimension, they must be
one-dimensional, real, finite, and strictly ascending or strictly descending,
with one coordinate for each point. So a missing coordinate cannot be
``numpy.nan``, as a missing number in values can. Where a coordinate cannot be
recovered, remove it, and its slice from the values along that dimension, such
as with ``numpy.delete(values, index, axis=n)``, where ``index`` is the
coordinate's position and ``n`` is the dimension's position in the coordinates;
the refusal gives ``n``. Find every excluded coordinate before removing any,
since a step such as ``compressed()`` need not move the other exclusions with
the coordinates, so that removing them afterwards can remove the wrong ones. For
NumPy's own masked array of coordinates whose data is a plain array,
``compressed()`` gives the coordinates that are not masked. Where it holds its
data in a subclass of ndarray, such as ``numpy.memmap``, which can keep a mask
or units of its own, start from ``numpy.ma.getdata``, which gives every
coordinate, and remove each that either ``numpy.ma.getmaskarray`` or the class's
own mask excludes. For a subclass of ``numpy.ma.MaskedArray``, find each
excluded coordinate with the library of each class that keeps it. Replace a
masked entry of a list or tuple of coordinates that is not excluded with the
number it holds, such as ``float(entry)``, once any units are converted. For
coordinates of another form, such as a deque or an array of dtype object, find
every masked, excluded, or missing coordinate in the same way, and remove each,
before converting the rest, such as with ``numpy.asarray(coordinates,
dtype=float)``.

**A grid is not an array.** Unpacking, iterating, or indexing a grid,
NumPy functions, arithmetic, and ``numpy.asarray`` all raise ``TypeError``,
with a message that points to ``grid.values``. Unpacking ``grid.coords``
gives the names of the dimensions, not their coordinates:
``z, y, x = dose.coords`` gives ``"z"``, ``"y"``, and ``"x"``.

**A grid is read-only, and shares its values.** Nothing can be set on a grid,
and its values are a read-only view of the array it was made from. That array is
not copied, so a later write to it shows through the grid: pass a copy of an
array that will change. The coordinates are copied as read-only float64 arrays.
Each access to ``values`` gives a new read-only view, and each access to
``coords`` gives new copies, so assigning a new shape, strides, or dtype to an
array they return changes nothing in the grid. ``grid.values.copy()`` gives
separate numbers that can be changed. Every array of the dtype, a deep copy
included, shares any mutable object in the dtype's metadata, as NumPy shares it.

**Copies and pickles.** A shallow copy of a grid shares its values. A deep copy,
by ``copy.deepcopy``, copies them, and so does loading a pickle, unless pickle
protocol 5 passed the values out of band. ``grid.values`` keeps the dtype of the
array the grid was made from, but a copy or a pickle holds the dtype that NumPy
gives when it copies or pickles ``grid.values``: pickle protocols 2 to 4, for
one, give big-endian values back in native byte order on a little-endian
machine.

NumPy's write flag does not stop every write. On NumPy 2.5, the ``ufunc.at``
methods, such as ``numpy.add.at``, write into a read-only array, and so into
the grid's values and the array they view. Copy ``grid.values`` before
processing it in place.

**Coordinate systems.** ``coordinate_system`` is a name such as
``"DICOM patient"``, ``"IEC patient"``, or ``"IEC fixed"``, or ``None`` when it
is not stated. :meth:`~pymedphys.Grid.with_coordinate_system` states the
system of a grid that states none. It never removes or replaces a stated
system, and when it refuses, its message shows how to rebuild the grid
instead.

The name is a statement by the code that makes the grid, and the grid does
not check it. A grid holds no frame of reference, orientation, or units, so
the coordinates must already be in the stated system, and two grids that
both state ``"DICOM patient"`` can still belong to different frames of
reference, such as two scans of one patient.

***
API
***

.. autoclass:: pymedphys.Grid
    :members: values, coords, dims, coordinate_system, transpose, with_coordinate_system
