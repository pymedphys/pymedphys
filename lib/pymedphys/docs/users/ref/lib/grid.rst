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
which views the field without copying it. Values of dtype object, or that NumPy
converts to it, are refused too, since a deep copy of the grid would not keep an
element's reference to the grid, and NumPy's write flag does not stop an element
from changing: convert them first, such as with ``numpy.asarray(values,
dtype=float)``.

**What a grid accepts.** Values and coordinates are best passed as NumPy arrays.
Any other object that NumPy converts with ``numpy.asanyarray`` is converted
once. A masked array is refused, since the grid would drop its mask, and so is
an object that NumPy converts to one. Where nothing in a masked array is masked,
the message names ``numpy.ma.getdata``, which gives its plain array. A list,
tuple, or other ``collections.abc.Sequence`` is read once and searched at any
depth before NumPy stacks it, and NumPy stacks the entries searched. The
sequence is refused if it holds a masked array, or ``numpy.ma.masked``, or holds
an object, other than a number or an ndarray, that has ``__array__``, such as a
tensor, a table column, or a grid. NumPy would convert such an object as it
stacks the sequence, after any check of its mask, so pass an ndarray in its
place, such as ``grid.values`` for a grid. A sequence that also offers NumPy
``__array__``, the buffer protocol, or the array interface is refused too, a
subclass of list or tuple included, since these could give other values than the
entries searched: pass an ndarray or a list in its place. Text, bytes, a
``bytearray``, a ``memoryview``, a ``range``, and an ``array.array`` are not
searched, and those that offer the buffer protocol are not refused for it: NumPy
reads them itself, as it reads an ndarray. A memoryview of a masked array is
refused, at any depth, since NumPy would read it without the mask, unless the
array's class defines ``__buffer__`` in Python, which hides the array from the
view. A subclass of ``bytearray`` or ``array.array`` is searched as any other
sequence is, and then refused, since it offers the buffer protocol. A mask
inside any other kind of object is not looked for, and NumPy drops it.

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
