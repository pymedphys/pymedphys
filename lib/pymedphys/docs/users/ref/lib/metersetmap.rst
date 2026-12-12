###########
MetersetMap
###########

*******
Summary
*******

.. automodule:: pymedphys.metersetmap
    :no-members:


Calculate, display, and compare maps
************************************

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

For the previous array interface, see the :ref:`0.42 migration guide <grid-migration>`.

Here the gamma criteria are 2% of the maximum reference MU and 1 mm.
The default cutoff excludes points below 20% of that maximum. Use maps
with the same physical directions, origin, and MU scale. The grid carries
no machine identity or gantry angle. A comparison of these maps tests
aperture and MU agreement. It cannot verify absorbed dose in the patient.

For your own machine, provide one physical width per leaf pair. The
calculation assigns rows using cumulative leaf edges, including where
the width changes. Recheck maps from earlier versions near those
transitions. Use the same spacing for both directions. For a one-cell
crop, pass its original cell width explicitly.

.. code-block:: python

    cell = field.isel(jaw=slice(6, 7), mlc=slice(20, 21))
    plt.figure()
    pymedphys.metersetmap.display(cell, spacing=geometry["spacing"])
    plt.show()

Select fields by gantry angle
*****************************

A sequence of angles returns a tuple of grids in the requested order.
Include all fields and split them only across intervals with zero MU
delivered. In this example the cumulative MU stays at 12 while the
gantry changes angle.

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
