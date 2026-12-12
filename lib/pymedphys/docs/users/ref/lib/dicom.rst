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
Read RT Dose into a labelled grid. The dose follows ascending patient z, y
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
quantities. Absent terms remain ``None``.

Selecting a slice or changing the layout preserves these attributes.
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

For pointwise interpolation use ``grid.sample(z=z, y=y, x=x)``. To reproduce
the Cartesian product returned by ``dicom_dose_interpolate``, pass
``zz, yy, xx = numpy.ix_(z, y, x)`` and then
``grid.sample(z=zz, y=yy, x=xx)``.

.. autofunction:: pymedphys.dicom.dose_grid

.. autoclass:: pymedphys.dicom.DoseGrid
    :no-members:

.. autofunction:: pymedphys.dicom.zyx_and_dose_from_dataset

.. autofunction:: pymedphys.dicom.depth_dose

.. autofunction:: pymedphys.dicom.profile

.. autofunction:: pymedphys.dicom.dicom_dose_interpolate
