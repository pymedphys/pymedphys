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
changing. Choose a dtype that preserves the samples using the
:ref:`conversion guidance <grid-value-conversion>` below. Before conversion,
ensure that every masked or
excluded point of any masked array that they hold is filled, by the rule below,
since ``numpy.asarray`` can read a masked array without its mask or exclusions.
For text, first replace each ``StringDType`` array in the values with the list
its ``tolist()`` gives, and each missing entry, such as None or NaN, with a
label of your choosing, since ``numpy.asarray(values, dtype=str)`` would write
it as the text ``"None"`` or ``"nan"``; then convert with
``numpy.asarray(values, dtype=str)``. NumPy's variable-width ``StringDType`` is
refused too, since NumPy cannot give a view of it that stays read-only: once no
string is missing, convert such text to a fixed width, such as with
``numpy.array(values.tolist())`` for an array, or pass
``[row.tolist() for row in values]`` for a list or tuple of such rows.

.. _grid-value-conversion:

**What a grid accepts.** Values and coordinates are taken only as NumPy arrays
of no subclass, or as lists and tuples, since NumPy drops the mask of a masked
array that it converts or stacks, and a grid must be able to check every entry
for one. One rule covers every array that a grid refuses for what it keeps
beside its values: deal with every mask, exclusion, and unit in the class that
keeps it, with that class's own library, before taking a plain array with
``numpy.asarray``, since NumPy's own functions, such as ``filled`` and
``compressed``, read only NumPy's mask. Fill an excluded value, such as with
NaN, or, among integers beyond ``2**53`` in magnitude, with a code of their
integer dtype; remove an excluded coordinate, with its slice of the values. Both
are described below.

A masked array is refused. For NumPy's own masked array, passed as the values or
coordinates, the refusal gives NumPy's recipe, such as ``filled`` for values,
and names ``numpy.ma.getdata`` where its mask masks nothing. For integer values
beyond ``2**53`` in magnitude, it gives a fill that keeps their dtype (see
below). Where NumPy's own masked array holds its data in a subclass of ndarray,
such as ``numpy.memmap``, the refusal names that class, since ``getdata`` and
``filled`` keep it, with any mask or units that it keeps beside the array. A
subclass of ``numpy.ma.MaskedArray`` can keep exclusions or units of its own
beside NumPy's mask, which a grid does not read, so its refusal, where it is
passed as the values or coordinates, gives no NumPy recipe: deal with every mask
and exclusion with the library of each class that keeps it, the masked array's
own and that of the class that holds its data, since what its ``filled`` gives
can keep the class of its data, with a mask of its own. An instance of any other
subclass of ndarray is refused too, wherever it is met, since a grid cannot tell
what such a class keeps beside the array, such as a mask or units, and
``numpy.asarray`` drops both. For a class that carries neither, such as
``numpy.memmap`` or ``numpy.recarray``, ``numpy.asarray`` gives the plain array
without copying. A list or tuple is read once, and each of its entries is
checked, at any depth. An entry can be a list or tuple, a bool, int, float, or
complex number, text (a ``str``, or ``bytes`` itself), a scalar of one of
NumPy's own types, or an ndarray of no subclass; NumPy then stacks exactly the
entries checked. An entry of a subclass of ``str``, ``int``, ``float``, or
``complex`` is taken as the plain text or number it holds, since NumPy can read
it through the subclass's own methods: a member of an ``enum.Enum`` that mixes
in ``str`` gives the text it holds, such as ``"lung"``, not its display text.
Anything else such an entry keeps, such as units, is dropped. Another type of
number, such as a ``decimal.Decimal``, is refused, and so is a subclass of a
NumPy scalar type, since NumPy reads some of them, such as a subclass of
``numpy.int64`` or ``numpy.str_``, through the subclass's own methods. A list or
tuple that holds a masked array, or ``numpy.ma.masked``, is refused. Its refusal
names only one of them, so deal with every masked array that it holds by the
rule above, whatever its class, since NumPy's ``filled`` reads only NumPy's
mask; for values, the refusal gives NumPy's recipe for NumPy's own masked array
alone. Any other object is refused too, whether passed as the values or
coordinates or held as an entry, such as a ``collections.deque``, a subclass of
list or tuple, a named tuple included, a pydicom ``MultiValue`` (as
``ds.PixelSpacing`` gives), a ``range``, an ``array.array``, a ``memoryview``,
or an object with ``__array__``, such as a tensor, a table column, or a grid. A
grid does not look inside these, and NumPy can read some of them, such as a
deque of masked rows or a memoryview of a masked array, without the mask. Pass
``grid.values`` in place of a grid as values, and ``grid.coords[name]`` in place
of a grid as coordinates. Otherwise fill every masked or excluded value first,
by the rule above, since ``numpy.asarray`` drops a mask without a warning, then
convert the object to a NumPy array with a dtype that holds every value. Use
``numpy.asarray(values, dtype=float)`` for real numbers that float64 holds,
``numpy.asarray(values, dtype=complex)`` for complex numbers that complex128
holds, or an integer dtype for integers beyond ``2**53`` in magnitude (see
below). Replace a number of
another type with a float, such as ``float(entry)``, or, for an integer beyond
``2**53`` in magnitude, with an int, such as ``int(entry)``. In values, replace
a missing number, such as None, with ``numpy.nan``, or, among integers beyond
``2**53`` in magnitude, with a code of their integer dtype (see below); in a
list of text, ``numpy.nan`` would become the text ``"nan"``.

**Integers beyond** ``2**53`` **in magnitude.** float64 holds every integer of
at most ``2**53`` in magnitude exactly, but rounds some larger ones to other
integers, so that two distinct values can become one without a warning. Keep
such integers in values in one integer dtype throughout: ``numpy.int64`` holds
those from ``-2**63`` to ``2**63 - 1``, and ``numpy.uint64`` those from 0 to
``2**64 - 1``. No NumPy integer dtype holds an integer outside both ranges, nor
a set of integers that spans them, such as -1 beside ``2**63``, so replace such
integers with codes that one of them holds first. In practice:

- Where the values hold such integers, fill the masked points of each masked
  array of integers, keeping its dtype, with a code that no unmasked point of
  the values holds, such as ``values.filled(code)``, or with any value of the
  dtype, keeping ``numpy.ma.getmaskarray(values)`` to mark the masked points,
  rather than with NaN, which needs a floating-point dtype. A bool array holds
  no code beside True and False, so keep its mask, or convert it to the
  integers' dtype first. ``values.astype(float).filled(numpy.nan)`` suits bools
  and integers only where every integer in the values, in any entry, is of at
  most ``2**53`` in magnitude.
- Convert values of dtype object, or of another form, that hold only integers
  with ``numpy.asarray(values, dtype=numpy.int64)``, or ``numpy.uint64``, rather
  than with ``dtype=float``. Where they hold other numbers too, which a
  conversion to an integer dtype truncates, keep such integers apart, such as in
  a grid of their own.
- Replace an entry of another type that is an integer with ``int(entry)``
  rather than ``float(entry)``, and a missing number, such as None or
  ``numpy.ma.masked``, which is a float64 constant, with a code that no other
  entry holds, of the one integer dtype that holds them all, such as
  ``numpy.uint64(code)`` among ``numpy.uint64`` integers, rather than with
  ``numpy.nan``.
- NumPy stacks a list or tuple into one dtype, chosen from the dtypes of its
  entries rather than their values. It stacks ``numpy.uint64`` beside a signed
  integer dtype as float64, reading a Python int from ``2**63`` to
  ``2**64 - 1`` as ``numpy.uint64`` and one from ``-2**63`` to ``2**63 - 1`` as
  ``numpy.int64``, and integers beside floating-point or complex numbers as a
  floating-point or complex dtype, such as float64 or complex128. Either can
  round some of the integers, so a grid refuses such a list or tuple while it
  holds an integer beyond ``2**53`` in magnitude, rather than round it without a
  warning. Where the entries hold only integers, give every entry the one
  integer dtype that holds them all first, such as with
  ``numpy.asarray(entry, dtype=numpy.uint64)`` for integers from 0 to
  ``2**64 - 1``; a cast of a NumPy integer to a dtype that does not hold it
  wraps it without a warning. Where they hold other numbers too, keep the
  integers apart, such as in a grid of their own, and mark a missing number
  among them with a code rather than ``numpy.nan``. Where rounding is
  acceptable, convert the values first instead, such as with
  ``numpy.asarray(values, dtype=float)``, or ``dtype=complex`` for complex
  numbers. A long double that is wider than float64 holds larger integers
  exactly, and a grid accepts them in it, except Python ints beside a complex
  long double, which NumPy converts through float64: give each such int
  whichever of ``numpy.int64`` and ``numpy.uint64`` holds it first.

**Timestamps and durations.** A list or tuple must use one temporal kind
(``datetime64`` or ``timedelta64``) and one unit throughout. For example,
NumPy can turn a one-day duration beside a timestamp into 2 January 1970.
A numeric tick beside a duration can become ``NaT`` when its value is
``-2**63``. Choose an explicit temporal dtype for numeric ticks and check
that it represents each value. Use a common unit that represents every value
and create missing entries directly in that unit, for example with
``numpy.array([numpy.timedelta64(2, "s"), "NaT"], dtype="timedelta64[s]")``.
Pass the resulting plain array to the grid.

A grid holds coordinates as float64 (see below), whatever their dtype, and
refuses two that become one value, naming both as given where it can.

For a query with ``sel``, ``sample``, or ``interp``, positions must be
exactly representable in float64. Otherwise a position just outside the
grid could appear to lie on its last point. For large absolute coordinates,
subtract the same integer origin from the source and query positions
**before** constructing the grid. Use Python integers for the subtraction
to avoid overflow in fixed-width NumPy types. For example, with positions
``[2**53, 2**53 + 4]`` and query ``2**53 + 1``, subtracting ``2**53`` gives
``[0, 4]`` and ``1``. Keep the origin so that the original physical positions
can be recovered.

Exact subsets of an integer field keep their original dtype. Mixing a
coincident sample with interpolated points raises an error if the result
would round that exact sample. When integer values cannot be represented
exactly as float64, intermediate interpolation uses fractions. This costs
time and memory but keeps a small signed difference intact through later
dimensions. The final interpolated values still round to float64.

The coincident-sample check gives no relative error bound for interpolation
of signed data. For example, take values ``[[2**53, 1], [-2**53, 1]]``
with both coordinate vectors ``[0, 1]``. At the centre, each weight is
one quarter, so the exact answer is 0.5. All four values fit float64,
but rounding a row average before cancelling the large terms can give
0.25 with ``sample`` and 0.5 after transposition. This also affects integer
arrays of exactly representable values. Check small residuals against
higher precision arithmetic before interpreting their magnitude or sign.

**Every point needs a known position.** Coordinates are first checked for their
form, as values are, and then as coordinates: along each dimension, they must be
one-dimensional, real, finite, and strictly ascending or strictly descending,
with one coordinate for each point. Boolean flags are refused, including
flags mixed with real coordinates in a list or tuple. Boolean sample values
can represent masks. A missing coordinate cannot be
``numpy.nan``, as a missing number in values can. The grid holds coordinates as
float64, which rounds an integer beyond ``2**53`` in magnitude, or a long
double, to the nearest float64. It refuses coordinates that become equal, and a
long double beyond the range of float64. Where
a coordinate cannot be recovered, remove it, and its slice from the values along
that dimension, such as with ``numpy.delete(values, index, axis=n)``, where
``index`` is the coordinate's position and ``n`` is the dimension's position in
the coordinates; the refusal gives ``n``. Find every excluded coordinate before
removing any, since a step such as ``compressed()`` need not move the other
exclusions with the coordinates, so that removing them afterwards can remove the
wrong ones. For NumPy's own masked array of coordinates whose data is a plain
array, ``compressed()`` gives the coordinates that are not masked. Where it
holds its data in a subclass of ndarray, such as ``numpy.memmap``, which can
keep a mask or units of its own, start from ``numpy.ma.getdata``, which gives
every coordinate, and remove each that either ``numpy.ma.getmaskarray`` or the
class's own mask excludes. For a subclass of ``numpy.ma.MaskedArray``, find each
excluded coordinate with the library of each class that keeps it. Replace a
masked entry of a list or tuple of coordinates that is not excluded with the
number it holds, such as ``float(entry)``, once any units are converted. For
coordinates of another form, such as a deque or an array of dtype object, find
every masked, excluded, or missing coordinate in the same way, and remove each.
Establish that the remaining entries are real positions in the intended units
before converting with ``numpy.asarray(coordinates, dtype=float)``.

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

Working with named dimensions
=============================

Use a dimension name to select a plane, line or single point. A slice
keeps the dimension, even if only one index is selected. An integer
removes the dimension from the array and records its position in
``fixed_coords``. Both forms retain the physical location.

.. code-block:: python

    plane = dose.isel(z=2)
    z_position = plane.fixed_coords["z"]
    line = plane.isel(y=1).ascending()
    slab = dose.isel(z=slice(2, 3))
    point = dose.isel(z=2, y=1, x=0)
    value = point.values.item()

Use ``grid.shape``, ``grid.ndim``, ``grid.size`` and ``grid.dtype`` directly.
``grid.bounds`` gives the lowest and highest sample centres for each name,
including fixed positions. ``grid.spacing`` reports positive steps in coordinate
units. A step of ``None`` means a singleton or uneven dimension. A uniform grid
may have different steps along different dimensions. Steps exceeding the
finite range of float64 are reported as positive infinity.

For a physical coordinate, use ``sel``. Exact selection is the default.
If the z samples are 0, 2.5 and 5 mm, the following selections pick the
same stored slice.

.. code-block:: python

    plane = dose.sel(z=2.5)
    nearby = dose.sel(z=3, method="nearest", tolerance=0.5)
    assert nearby.fixed_coords["z"] == 2.5

Nearest selection refuses requests outside the grid. At a tie it chooses
the lower physical coordinate, even for a descending vector. A tolerance
limits the distance along each selected dimension separately. Fixed positions
must always match exactly, even with a tolerance.

After checking that both datasets describe the same physical frame and
quantity, use ``reorder_like`` for pointwise arithmetic. It permutes and
reverses dimensions as required. Coordinates must agree exactly by default.
An explicit ``atol`` allows an absolute difference per coordinate and keeps
the original positions. The check uses the grid coordinates alone. DICOM
operations that combine datasets must still check their encoded geometry.

.. code-block:: python

    aligned = evaluation.reorder_like(dose)
    difference = dose.with_values(aligned.values - dose.values)

Interpolating to new positions
==============================

Use ``interp`` for every combination of new coordinates. Omitted dimensions
stay unchanged, a scalar fixes a dimension, and a vector keeps it. The
target vectors may increase or decrease. Use ``resample_like`` to adopt the
coordinates and dimension order of another grid. Both methods preserve the
input dtype when every target is an existing sample. If any position lies
between samples, floating-point arithmetic can round integers beyond
``2**53``. A request that would round an exact sample in the same output
raises ``ValueError``. Use ``sel`` to select those samples separately.

.. code-block:: python

    plane = dose.interp(z=1.5)
    patch = plane.interp(y=[2, 3], x=[0, 1])  # four values on a grid
    on_reference = evaluation.resample_like(dose)

Both methods use linear interpolation within the source bounds. A missing
value propagates only where it contributes. Dose keeps the source units and
type. Interpolated gamma values have no measured pass counts and give a
plain grid. To obtain pass counts on a different reference, recompute gamma.

``resample_like`` checks the coordinate system and all coordinate names.
A fixed position can become a singleton dimension at the same position.
Establish physical alignment and compatible units separately. Passing two
grids directly to gamma allows the search to use their original samples.

For an array of values at individual points, use ``sample``.
``sample`` uses multilinear interpolation and refuses points outside the grid.
An exact hit only uses the value at that coordinate, even beside NaN or
infinity. Exact subsets retain their dtype. If a mixture of exact and
interpolated samples would round an exact integer, select those points
separately with ``sel``. Two equal-length
vectors specify pairs. Sparse arrays specify a Cartesian product. For
example, the following positions must lie within the plane.

.. code-block:: python

    import numpy as np

    pairs = plane.sample(x=[0, 1], y=[2, 3])
    yy, xx = np.ix_([2, 3], [0, 1])
    four_values = plane.sample(x=xx, y=yy)
    at_dose_points = evaluation.sample(**dose.meshgrid())

``meshgrid()`` returns arrays keyed by name, including the positions of fixed
dimensions. The arrays do not carry a coordinate system. Confirm alignment
and units before passing them between grids.

Summarising samples
===================

Use ``min``, ``max``, ``mean``, ``std`` or ``sum`` for the samples as stored.
A mean weights every sample equally. For values 2, 2, 2 and 0 at positions
0, 1, 2 and 10 mm the mean is 1.5. Integrating the linear segments over
those 10 mm and dividing by the length would give 1.2. The standard
deviation uses the population denominator. Integer sums raise
``OverflowError`` if the result exceeds the 64-bit result type. Means and
standard deviations use at least float64 precision. For example, the integers
``2**53`` and ``2**53 + 1`` both round to the same float64, giving a standard
deviation of zero. Complex samples support sums, means and real-valued
standard deviations based on the magnitudes of deviations. Extrema require
real or Boolean samples.

.. code-block:: python

    peak = dose.max_point()
    peak_value = peak.values.item()
    position = peak.fixed_coords
    projection = dose.max(dim="z")
    profile = dose.mean(dim=("y", "x"))

A full reduction gives a scalar. A partial reduction gives a plain grid with
surviving dimensions and existing fixed positions. A projected dimension
has no single location. In contrast, ``max_point()`` and ``min_point()`` select
actual samples with their original metadata. Ties favour the lowest
coordinates in z, y, x order, followed by other names alphabetically.

On every grid, a reduction skips NaNs by default and warns once if any
occur. Pass ``skipna=True`` to skip them silently or ``skipna=False`` to
propagate them. All-missing groups give NaN, even for a sum. A missing
extremum has no position and point selection raises ``ValueError``.

***
API
***

.. autoclass:: pymedphys.Grid
    :members: values, coords, dims, shape, ndim, size, dtype, spacing, bounds, is_uniform, sel, min, max, mean, std, sum, min_point, max_point, fixed_coords, coordinate_system, transpose, ascending, isel, drop_fixed, with_values, reorder_like, interp, resample_like, meshgrid, sample, with_coordinate_system
