###########
MetersetMap
###########

*******
Summary
*******

.. automodule:: pymedphys.metersetmap
    :no-members:


Calculate, display, and compare maps
====================================

A MetersetMap weights the monitor units (MU) delivered in each interval
by the fraction of each cell exposed through the aperture.
Distances are projected to isocentre in mm. The result is
a :class:`pymedphys.Grid` with dimensions ``("jaw", "mlc")``. The first
dimension follows jaw travel, and the second follows leaf travel. For
example, ``field.values[i, j]`` is the MU at ``field.coords["jaw"][i]``
and ``field.coords["mlc"][j]``.

This example combines two static fields delivering 12 and 20 MU. In the
comparison, one bank opens 1 mm further during the second field.

.. code-block:: python

    import matplotlib.pyplot as plt
    import numpy as np
    import pymedphys

    mu = [0, 12, 12, 32]
    gantry = [15, 15, 90, 90]
    collimator = [0] * 4
    mlc = np.empty((4, 3, 2))
    mlc[:2] = [4, 3]
    mlc[2:] = [9, 5]
    jaw = [[3, 4]] * 4
    geometry = dict(spacing=1, max_leaf_gap=40, leaf_pair_widths=(4, 4, 4))

    delivery = pymedphys.Delivery(mu, gantry, collimator, mlc, jaw)
    field = delivery.metersetmap_grid(**geometry)
    assert field.dims == ("jaw", "mlc")
    assert field.shape == (14, 41)
    pymedphys.metersetmap.display(field)
    plt.show()

    changed = mlc.copy()
    changed[2:, :, 1] += 1
    comparison = pymedphys.metersetmap.calculate_grid(mu, changed, jaw, **geometry)
    result = pymedphys.gamma(
        field, comparison, dose_criterion_percent=2, distance_criterion_mm=1
    )
    counts = result.counts
    if counts.analysed:
        print(f"{counts.passed} of {counts.analysed} passed ({counts.percent_passed:.1f}%)")
    else:
        print("No points analysed")

For the previous array interface, see the
:ref:`0.42 migration guide <grid-migration>`.

Here the gamma criteria are 2% of the maximum reference MU and 1 mm.
The default cutoff excludes points below 20% of that maximum. Use maps
with the same physical directions, origin, and MU scale. The grid carries
no machine identity or gantry angle. A comparison of these maps tests
aperture and MU agreement. It cannot verify absorbed dose in the patient.

For your own machine, provide one physical width per leaf pair. The
calculation assigns rows using cumulative leaf edges, including where
the width changes. Use the same spacing for both directions. For a
one-cell crop, pass its original cell width explicitly.

.. code-block:: python

    cell = field.isel(jaw=slice(6, 7), mlc=slice(20, 21))
    plt.figure()
    pymedphys.metersetmap.display(cell, spacing=geometry["spacing"])
    plt.show()

Moving apertures
----------------

``min_step_per_pixel`` is a positive integer. The calculation samples
both ends of each control-point interval with equal weights. For two
perpendicular openings varying as *t* and *1 − t* over 60 MU, the
continuous integral is 10 MU. The ten-sample mean gives 8.889 MU and
1,000 samples give 9.990 MU. Increase the number of samples and check
convergence where a decision depends on a moving aperture. This model
assumes linear motion between recorded positions.

Rechecking historical maps
--------------------------

Recalculate maps and any subsequent gamma or acceptance results from the
original control points and the machine geometry in these cases.

* **Unequal neighbouring leaf widths.** Earlier versions could assign a
  row to the wrong leaf pair. Recheck all deliveries with such widths,
  even if the exposed region lies entirely on one side of a transition.
  Which leaves are included also affects how many time samples the
  calculation uses when the leaves move.
* **Closed or crossed devices.** A non-positive opening of either the
  jaws or a leaf pair gives zero exposure through that aperture. Previously
  two negative fractions could multiply to give positive exposure. The
  calculation clips each opening independently. A crossed reading may
  also indicate a bank order, sign convention, or calibration problem.
  Inspect those inputs and the recorded positions before relying on the
  map. Clipping alone cannot diagnose or correct a recording error.
* **Integer input.** Motion is calculated in floating point. In an earlier
  calculation with 8-bit signed positions, a 200 mm leaf sweep over 100 MU
  could give 100 MU at the centre where 50 MU was expected.

For a delivery with two positions per device pair, inspect the largest
crossings in mm. Compare them with the source records, the machine's
permitted travel, and the uncertainty of its position measurements.

.. code-block:: python

    for device in ("mlc", "jaw"):
        positions = np.asarray(getattr(delivery, device), dtype=float)
        openings = positions.sum(axis=-1)
        largest_crossing = max(0.0, -openings.min())
        print(device, largest_crossing, "mm")

Migrating integrated maps
-------------------------

An integrated map uses the entire delivery. Before 0.42, omitting
``gantry_angles`` applied a window of ±500 degrees. With Python assertions
disabled, a field outside that window could disappear from an otherwise
plausible map. Recalculate from the original measurements if a reading was
outside this range and you used ``python -O``, set ``PYTHONOPTIMIZE``, or
cannot establish how Python was run. Check the peak and integrated MU
against independently calculated fields, then repeat downstream comparisons.

Select fields by gantry angle
=============================

A sequence of angles returns a tuple of grids in the requested order.
Distances are circular, so +180 and -180 degrees refer to the same
field. Include all fields exactly once and split them only across
intervals with zero MU delivered. In this example the cumulative MU stays
at 12 while the gantry changes angle.

.. code-block:: python

    at_90, at_15 = delivery.metersetmap_grid(gantry_angles=(90, 15), **geometry)
    np.testing.assert_allclose(at_90.values + at_15.values, field.values)

    first = pymedphys.Delivery(mu[:2], gantry[:2], collimator[:2], mlc[:2], jaw[:2])
    (at_15_only,) = first.metersetmap_grid(gantry_angles=(15,), **geometry)
    np.testing.assert_allclose(at_15_only.values, at_15.values)

Both delivery methods reject a split between cumulative MU 10 and 20
because that would omit 10 MU. Calculate the whole arc for a continuous
delivery. For an Elekta Agility log file, start with
``delivery = pymedphys.Delivery.from_trf(filepath)`` and call
``delivery.metersetmap_grid(**geometry)`` with the machine's own geometry.

***
API
***

.. autofunction:: pymedphys.metersetmap.calculate_grid

.. automethod:: pymedphys.Delivery.metersetmap_grid

.. autofunction:: pymedphys.metersetmap.display

Array interfaces
================

Existing array callers can keep ``grid_resolution`` and the original
positional arguments. For gamma, switch to the grid functions and use
``spacing`` in mm. This keeps each value paired with its coordinates.

.. autofunction:: pymedphys.metersetmap.calculate

.. automethod:: pymedphys.Delivery.metersetmap

.. autofunction:: pymedphys.metersetmap.grid
