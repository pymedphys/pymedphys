#####
DICOM
#####

*******
Summary
*******

.. automodule:: pymedphys.dicom
    :no-members:



***
API
***

Anonymisation
-------------

This is the legacy interface. It does not implement a DICOM confidentiality
profile, and each call emits an
:class:`~pymedphys.dicom.AnonymisationLimitationWarning` describing its
limitations; this is not a deprecation. Read its limitations in
:doc:`../../background/dicom-deidentification` before sharing output.

.. autofunction:: pymedphys.dicom.anonymise

.. autoclass:: pymedphys.dicom.AnonymisationLimitationWarning


Dose
----
Read RT Dose into a :class:`pymedphys.dicom.DoseGrid`. The dose follows ascending patient z, y
and x coordinates, which can differ from the dataset's pixel order.

.. code-block:: python

    grid = pymedphys.dicom.dose_grid(dataset)
    x = grid.coords["x"]
    dose = grid.values
    editable_dose = dose.copy()

``grid.dose_units``, ``grid.dose_type`` and ``grid.summation_type`` report
separate attributes from the
`RT Dose module <https://dicom.nema.org/medical/dicom/current/output/chtml/part03/sect_c.8.8.3.html>`_.
For example, a plan can contain physical dose in Gy (``GY``, ``PHYSICAL``,
``PLAN``) or signed dose differences in Gy (``GY``, ``ERROR``, ``PLAN``).
``RELATIVE`` has an implicit reference. Establish the reference and scale
before interpreting values as percentages. Check the codes for ``CODED``
quantities. Absent terms remain ``None``. A ``GY`` declaration may include
a unit code only for ``Gy`` in UCUM. A centigray file needs ``CODED`` and
the UCUM code ``cGy``. Re-export a file that declares both ``GY`` and
``cGy`` after verifying its actual scale in the source system. A coded
dose type requires both an interpreted type code and an intent code.

The dose readers reject Big Endian pixel data before decoding. For
32-bit samples stored as pairs of 16-bit words, the wrong word order
can turn 65,536 into 1. Re-export in Little Endian and compare a known
physical dose with the source before repeating analyses.

To express a dose in Gy as a fraction of 70 Gy, use the following.

.. code-block:: python

    relative = grid.relative_to(70)
    assert relative.dose_units == "RELATIVE"
    assert relative.normalisation_dose == 70
    assert relative.normalisation_units == "GY"

The reference always maps to 1.0. A value of 35 Gy becomes 0.5, 105 Gy
becomes 1.5 and a difference of -7 Gy becomes -0.1. The reference must
use the input units. A coded unit moves to ``normalisation_units_code``.
Dose type, modifiers, intent and summation type stay unchanged. An imported
relative dose keeps its original scale and has no known normalisation dose.
Calling ``relative_to`` on any already relative grid raises ``ValueError``.
A 70 Gy prescription corresponds to 7,000 cGy. Divide each by the
reference expressed in its own units. Normalising each field to its own
peak can hide a real discrepancy in absolute dose.

Selection, interpolation and layout changes preserve these attributes.
``grid.with_values(mask)`` returns a plain grid, so a mask cannot inherit
the original dose units.

When migrating from ``(z, y, x), dose = zyx_and_dose_from_dataset(dataset)``,
look up each coordinate by name. The tuple function still returns writable
arrays. For both interfaces, check code that assumes raw pixel order,
especially for decubitus orientations or decreasing slice offsets.

For an array in the dataset's original slice, row and column order,
including its coordinate directions, request the stored layout. Use the
same dataset for both grids.

.. code-block:: python

    stored = pymedphys.dicom.dose_grid(dataset, storage_order=True)
    in_pixel_order = grid.reorder_like(stored).values

Both grids keep a single slice as a length-one dimension. An application
writing DICOM pixel data must still account for scaling and pixel encoding.

Choose the operation by the points you need
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

Always check the physical frame, registration, dose units, dose type,
model, and summation context first. Coordinates are in mm. The reader
applies ``DoseGridScaling`` once. ``grid.values`` is read-only.

RT Dose declaring ``PixelPaddingValue`` or ``PixelPaddingRangeLimit``
is unsupported. Padding has no physical dose. It can set the maximum
used for gamma, change the analysed volume, and contaminate sums.
Obtain an unpadded export with verified coverage and repeat the analysis.
Deleting the attributes leaves the sentinel pixels in the dose field.

.. list-table::
    :header-rows: 1

    * - Task
      - Operation
      - Result
    * - Sample corresponding points on a line or path
      - ``grid.sample(z=z, y=y, x=x)``
      - Array with the broadcast shape. Repeated points are allowed.
    * - Evaluate every combination of new coordinates
      - ``grid.interp(z=z, x=x)``
      - Dose grid with y unchanged. A scalar fixes a position.
        A vector keeps a dimension and must be strictly monotonic.
    * - Evaluate the source on another grid within its bounds
      - ``grid.resample_like(target)``
      - Source dose interpretation with the target geometry.
    * - Reorder existing samples for an overlay or subtraction
      - ``grid.reorder_like(target)``
      - Same samples in the target order. No interpolation.

Use finite real positions inside the dose grid. Convert DICOM decimal
positions to numbers first. A masked position or Boolean flag cannot
identify a physical point. Equal-length vectors passed to ``sample``
specify corresponding points. To reproduce
the Cartesian product returned by ``dicom_dose_interpolate``, pass
``zz, yy, xx = numpy.ix_(z, y, x)`` and then
``grid.sample(z=zz, y=yy, x=xx)``.

For gamma, pass both original grids to the calculation. See the
:ref:`0.42 migration guide <grid-migration>` for the change from array inputs.

Dose readers and profiles
^^^^^^^^^^^^^^^^^^^^^^^^^^

.. autofunction:: pymedphys.dicom.dose_grid

.. autoclass:: pymedphys.dicom.DoseGrid
    :members: relative_to

.. autofunction:: pymedphys.dicom.zyx_and_dose_from_dataset

Before sampling a profile or depth dose, verify that the RT Plan and
RT Dose share a physical frame. The queries reject conflicting patient
or frame identifiers. Matching or missing identifiers alone cannot
establish registration.

Use head-first supine (HFS) geometry with a stationary gantry at zero.
The dose orientation must equal ``[1, 0, 0, 0, 1, 0]`` exactly, including
when pydicom reads ``ImageOrientationPatient`` as a NumPy array.
Each referenced patient setup must identify an HFS position. Depth runs
along positive patient y. The queries reject non-zero table pitch,
table roll, or gantry pitch even with an explicit surface point, since
that point alone cannot establish the direction of increasing depth.
Verify the patient position and any omitted tilt settings independently.

Beams marked ``SETUP`` do not contribute to sampling. All remaining beams
must specify the same entrance at their first control point. The x and
z coordinates of any recorded isocentre must match the entrance. If all
treatment beams omit the entrance, each must instead supply a consistent
isocentre and source distances. The surface y position is isocentre y plus
source-to-surface distance minus source-to-axis distance, all in mm.
When both descriptions are present, their decimal values must agree
exactly. For example, with isocentre y at 0 mm and a source-to-axis
distance of 1000 mm, a source-to-surface distance of 900.0 mm places
the entrance at −100 mm. If ``SurfaceEntryPoint`` gives −100.04 mm,
both queries raise ``ValueError``. Independent rounding could explain
the difference. Verify the entrance in the planning system and obtain
a consistent export before sampling.
After a gantry change, determine the new intersection independently
before repeating the query.

.. autofunction:: pymedphys.dicom.depth_dose

.. autofunction:: pymedphys.dicom.profile

.. autofunction:: pymedphys.dicom.dicom_dose_interpolate
