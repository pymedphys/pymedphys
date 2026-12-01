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
dimension: ``dose.values[i, j, k]`` is the value at
``dose.coords["z"][i]``, ``dose.coords["y"][j]``, and ``dose.coords["x"][k]``.
When the grid is made, each dimension must have one coordinate for each point
along it, so coordinates listed in the wrong order are refused unless the
dimensions they confuse have the same length, such as the rows and columns of
a square slice. Names cannot catch that mislabelling: they move the statement
of what each dimension is to the one place where the grid is made. Values with
named fields, of a structured dtype, are refused, so make a grid of each field,
such as ``pymedphys.Grid(table["dose"], coords)``, which views the field
without copying it.

**A grid is not an array.** Unpacking, iterating, or indexing a grid,
NumPy functions, arithmetic, and ``numpy.asarray`` all raise ``TypeError``,
with a message that points to ``grid.values``. Unpacking ``grid.coords``
gives the names of the dimensions, not their coordinates:
``z, y, x = dose.coords`` gives ``"z"``, ``"y"``, and ``"x"``.

**A grid is read-only, and shares its values.** Nothing can be set on a grid,
and its values are a read-only view of the array it was made from. That array
is not copied, so a later write to it shows through the grid: pass a copy of
an array that will change. The coordinates are copied as read-only float64
arrays. Each access to ``values`` gives a new read-only view, and each access
to ``coords`` gives new copies, so assigning a new shape, strides, or dtype to
an array they return changes nothing in the grid. ``grid.values.copy()`` gives
separate elements that can be changed. Python objects that the values refer
to, such as the elements of an object array or a mutable object in the dtype's
metadata, are shared with every view and copy, as NumPy shares them.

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
