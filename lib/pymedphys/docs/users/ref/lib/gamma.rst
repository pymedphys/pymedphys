#####
Gamma
#####

*******
Summary
*******

:func:`pymedphys.gamma` compares two dose grids with the gamma index. It
returns a :class:`pymedphys.GammaGrid`, which holds the gamma values
together with the numbers of analysed and passing points, the criteria,
normalisation, and search settings used for the comparison.

.. code-block:: python

    reference = pymedphys.dicom.dose_grid(reference_dataset)
    evaluation = pymedphys.dicom.dose_grid(evaluation_dataset)
    result = pymedphys.gamma(reference, evaluation, 3, 2)

    result.values  # gamma on the reference grid; NaN where a point was not analysed
    counts = result.counts
    counts.passed, counts.analysed  # the counts behind the percentage
    if counts.analysed:
        print(f"{counts.percent_passed:.1f}% passed")
    else:
        print("No points analysed")
    result.settings  # criteria, normalisation, search, and subset selection

For a random subset, the settings record an integer seed you supply.
With a generator or NumPy's global random state, they record the source
only. To repeat a sample, use the same NumPy version, integer seed, subset
size, and eligible reference points with the same dimension names.
Gamma orders the coordinates before sampling, so reversing or transposing
a grid keeps the same physical sample. The memory budget controls how
the search divides its work and is omitted from the settings.

A seed alone cannot reproduce an older result. For example, reset
``np.random.seed(42)`` before selecting two eligible points from a constant
profile on ``x = [5, 4, 3, 2, 1, 0]`` with the global generator. Version
0.41 selected positions 5 and 4 in storage order. Version 0.42 selects 0
and 1 in ascending order. Keep the sampled coordinates or repeat the
comparison on all eligible points.

For other sources, construct each ``Grid`` with the coordinate vectors in
the order of that array's dimensions. Gamma matches names and searches both
in a common working order. It returns the reference layout and reports
the eligible count before sampling in ``result.settings.eligible``. Use
matching dose units and a common physical frame for the two inputs.

For two DICOM dose grids, gamma checks Dose Units and Dose Type, including
coded quantities, modifiers, and equivalent codes. A local unit with an
explicit UCUM equivalent declares that scale. Two identical local codes
can therefore disagree. Translations of Code Meaning do not set the scale.
Check local dictionaries with both sources, especially when both omit
definitions. Gamma rejects missing terms or incompatible quantities.
Check the physical frame, summation context, models, and relative
normalisation yourself. A plain grid carries no dose interpretation.
If either input is a plain ``Grid``, including one created with
``with_values``, verify that the units, dose types, and scales agree
before the call.

Gamma refuses to mix an imported ``RELATIVE`` dose of unknown scale with
one scaled by ``relative_to``. Two imported relative doses still require
you to confirm that their scales match. Two explicitly normalised grids
can use different reference doses. This compares the distributions as
fractions of their respective references and can hide a difference in
absolute dose. Use a common physical reference to preserve that difference.

For example, 35 Gy divided by 70 Gy and 3500 cGy divided by 7000 cGy both
give 0.5. Gamma accepts these fractions because each reference is in the
source grid's own units. It recognises DICOM ``GY`` and the UCUM codes
``Gy``, ``cGy``, ``mGy``, and ``uGy`` as scales of the same quantity after
normalisation. Other source unit codes must match. Dose type and modifier
checks still apply. Gamma does no unit conversion for absolute inputs.

Dividing 70 Gy by 140 Gy also gives 0.5. That fraction matches 35 Gy
divided by 70 Gy despite a twofold difference in absolute dose.

The ``normalisation_dose`` argument to gamma is in the units of the values
being compared. For a grid already divided by 70 Gy, pass
``normalisation_dose=1.0`` to use 70 Gy as the global reference. Omitting
it uses the maximum of the reference grid as usual.

Selecting a plane with ``reference.isel(z=0)`` keeps its z coordinate.
Equal-dose planes 10 mm apart give gamma 5 at 2 mm. Only call
``plane.drop_fixed("z")`` on both planes for an in-plane comparison.
``result.isel(z=0).counts`` reports that plane's counts while
``result.settings.eligible`` describes the original calculation.

The lower dose cutoff includes equality. For example, 7% of 100 includes
a reference value of 7. The test uses the exact percentage of the supplied
binary values, rounded upwards only when the threshold falls between two
representable values. A reported gamma of exactly one passes. The next
representable value above one fails. Neither decision uses a tolerance.

With ``skip_once_passed=True`` the search can finish before finding the
minimum at a passing point. A finite ``gamma_cap`` limits the reported
values. For an unrestricted distribution, leave both options at their
defaults and omit ``random_subset``. Extremely fine searches can fail if
the next shell cannot advance or its coordinates exceed the available
memory budget. Check the physical units and search settings first.

Statistics such as ``result.mean(skipna=True)`` summarise the reported
values on the current selection. A random subset only represents its
sampled points. A warning indicates when early stopping or capping could
affect the statistic. Use ``result.counts`` for passing and analysed counts.
An interpolated or projected field cannot supply those counts.

A list for either criterion gives a tuple with one result for each
combination, with the dose criterion varying slowest. A list of one still
gives a tuple of one. Each pair gives the same values as a separate call
on the same sampled points. One call shares a sample across all pairs.
Use the same integer seed to repeat it in separate calls. A generator
advances between calls.

.. code-block:: python

    results = pymedphys.gamma(
        reference,
        evaluation,
        [3, 2],
        [3, 2, 1],
    )

    for result in results:
        counts = result.counts
        dose = result.settings.dose_criterion_percent
        distance = result.settings.distance_criterion_mm
        if not counts.analysed:
            print(f"{dose:g}%/{distance:g} mm has no analysed points")
            continue
        print(
            f"{dose:g}%/{distance:g} mm: {counts.percent_passed:.1f}% "
            f"({counts.passed} of {counts.analysed})"
        )

The how-to guides :doc:`from DICOM files </users/howto/gamma/from-dicom>`,
:doc:`from 1D data </users/howto/gamma/1D-from-csv>` and
:doc:`speeding up a calculation </users/howto/gamma/speed-up>` are worked
examples.


MetersetMap reports
===================

Each report uses one pair of criteria. For example, this table compares
maps in MU with a 2% local criterion and a distance criterion of 0.5 mm.

.. code-block:: toml

    [gamma]
    dose_criterion_percent = 2
    distance_criterion_mm = 0.5
    normalisation = "local"
    gamma_cap = 5
    lower_dose_cutoff_percent = 20

Use scalar values in the table. Omit ``gamma_cap`` for an uncapped search.
With a cap, the reported mean and maximum describe the clipped values.
With ``skip_once_passed = true``, passing values can be upper bounds and
the report omits both statistics. For a repeatable sample, set
``random_subset`` to the number requested and ``random_state`` to a
non-negative integer seed. The percentage uses only analysed points.
Use the Python API for lists of criteria.


***
API
***

.. autofunction:: pymedphys.gamma

Results
=======

.. autoclass:: pymedphys.GammaGrid()
    :members: counts, passed, analysed, percent_passed, settings, provenance

.. autoclass:: pymedphys.GammaSettings()

.. autoclass:: pymedphys.GammaProvenance()

Counting the points of a gamma array
====================================

A result carries its own counts. These functions count the points of any
other gamma array, such as the part of ``result.values`` within a region of
interest, by the same rules. Raising the lower dose cutoff, for example,
does not need a new calculation: keep the points already analysed whose
reference dose is at or above the new cutoff. Compare the reference dose
with the cutoff in float64, as :func:`pymedphys.gamma` does, since a float32
reference compared with a Python float is compared in float32 and can keep
points just below the cutoff. With ``random_subset``, the points kept come
from the subset already drawn, which a new calculation could draw
differently.

.. code-block:: python

    reference_dose = np.asarray(reference.values, dtype=np.float64)
    keep = reference_dose >= 0.5 * result.settings.normalisation_dose
    counts = pymedphys.gamma_pass_counts(np.where(keep, result.values, np.nan))

.. autofunction:: pymedphys.gamma_pass_counts

.. autofunction:: pymedphys.gamma_percent_passed

.. autoclass:: pymedphys.GammaPassCounts
    :members: percent_passed


.. _gamma-search-accuracy:

**********************
Accuracy of the search
**********************

Gamma at a reference point is a minimum over the whole evaluation dose.
:func:`pymedphys.gamma` looks for it on shells of increasing radius around
the point, ``search_step_fraction`` of the distance criterion apart, with the
evaluation dose interpolated linearly at points no farther apart on each
shell. Both interpolators, ``"pymedphys"`` and ``"scipy"``, interpolate
linearly using float64 coordinates. Grid construction converts coordinates
to float64, which can round wider floating-point coordinates and integers
beyond ``2**53`` in magnitude. Recenter both grids before construction when
the offsets are small relative to the coordinates.

- In exact arithmetic, the search can only overestimate gamma, because
  every point it samples is a candidate for the minimum, although values
  above ``gamma_cap`` are reported as the cap. Too coarse a step therefore
  reports passing points as failing, never the reverse.
- In floating point, the interpolated doses and the values found from them
  are also rounded, in either direction, by an amount that grows with the
  magnitude of the doses relative to the dose criterion. So a gamma within
  that amount of 1 can be reported on either side of 1. Both interpolators preserve a
  constant cell exactly. For example, an evaluation dose of 103 at every
  corner and a reference dose of 100 inside the cell give gamma exactly
  one at 3% global normalisation to 100. The next larger representable
  evaluation dose fails. No tolerance is added to the pass threshold.
- Adding a shell offset to a large reference coordinate can round the
  sampled position even when every input coordinate is exactly representable.
  The search interpolates the dose at the rounded position and uses the
  shell radius in the distance term. For example, take evaluation doses of
  96, 100, and 100 Gy at 0, 1, and 2 mm, and a 100 Gy reference dose at
  0 mm. With global 1%/0.75 mm, a normalisation dose of 100 Gy, and the
  default step, gamma is about 1.264911, a fail. After adding :math:`2^{52}`
  mm to all coordinates, the next float64 value above the reference
  coordinate is 1 mm away.
  The 0.525 mm shell then samples the node 1 mm away, and the search reports
  gamma of 0.7, a pass. If the gap between representable coordinates
  approaches or exceeds the search step, subtract a nearby common origin
  from both grids before precision is lost. For integer coordinates,
  use arithmetic that can represent every difference exactly before
  converting to float64. In each unsigned dimension, choose a
  representable origin at or below both grids' minimum coordinate to avoid
  wraparound.
- Where the minimum lies well inside the evaluation grid, the overestimate
  has a bound, given :ref:`below <gamma-search-bound>`. At the default step,
  where the evaluation dose changes by one dose criterion across one distance
  criterion, the bound is about 0.07, 0.11, and 0.15 for evaluation grids
  with one, two, or three axes of more than one value. A tight dose
  criterion with a large distance criterion, such as 0.2%/4 mm, or a steep
  dose gradient raises the bound, and needs a smaller step.
- Nearer the edge of the evaluation grid, and on a grid narrower than the
  search step, the overestimate can exceed the bound, enough to report a
  passing point as failing, as the :ref:`examples <gamma-search-near-the-edge>`
  show.
- The default step has been measured against the exact minimum of the same
  interpolated dose. On the published test images of Agnew and McGarry, a
  head and neck VMAT case and a prostate IMRT case at 1 mm and 0.25 mm
  pixels, the percentage passed was at most 0.1 of a percentage point below
  the exact one at 3%/3 mm, 3%/2 mm, and 2%/2 mm, with global or local
  normalisation. With a 1 mm distance criterion it was up to 0.6 of a
  percentage point below with global normalisation, and up to 1.2 with local
  normalisation. For a 3D dose shifted by 2 mm and scaled by 2% against its
  reference, it was 0.5 of a percentage point below at global 2%/2 mm and
  2.0 percentage points below at local 2%/2 mm.
  `Issue 2664 <https://github.com/pymedphys/pymedphys/issues/2664>`_ has the
  measurements.
- Half the default step took 1.5 to 2.8 times as long in those 2D
  comparisons and about five times as long in the 3D one, and still failed
  about half of the points that the default step failed wrongly.
- To check a result, compare the percentage passed at several smaller
  steps, and look at points with gamma near 1. The points sampled change
  with the step, so gamma at a point can rise as the step falls, and the same
  percentage passed at two steps does not show that it is right. For
  example, compare a reference dose of 100 at the origin with the evaluation
  dose :math:`95 + 10x` on a 1 mm grid from :math:`-2` to 2 mm, at
  1%/1 mm. The exact gamma is 0.498. Steps of 0.4 and 0.2 both report 1.077,
  a fail, while 0.5, 0.25, and 0.1 report 0.500. Where the bound
  :ref:`below <gamma-search-bound>` applies, a step fraction of at most
  :math:`\varepsilon / (c_n \sqrt{1 + G^2})` keeps the overestimate to at
  most :math:`\varepsilon`.
- ``skip_once_passed=True`` stops the search for a point once its gamma is
  below 1. Which points pass is unchanged from the same search with early
  stopping disabled, but the gamma values of passing points are then upper
  bounds on what that search would return, not its minima. Values of 1 or
  more come from a complete search.

For a result near gamma 1, repeat the search at progressively smaller
step fractions with early stopping disabled. Keep the criteria, grids,
normalisation, and sampled points fixed. A continuous minimum just below
one can fall between search points and appear to fail at the default
step. Check whether both the values and the pass decisions converge.
See the `search accuracy discussion <https://github.com/pymedphys/pymedphys/issues/2664>`_.

.. _gamma-search-bound:

The bound on the overestimate
=============================

Write :math:`f` for ``search_step_fraction``, :math:`\Delta d` for the
distance criterion, :math:`\Delta D` for the dose criterion as a dose, and
:math:`h = f\,\Delta d` for the search step. Neighbouring shells are at most
:math:`h` apart, and so are neighbouring points on a shell, measured along the
shell. Every point between the first and last shells lies within :math:`c_n h`
of a point the search samples, where :math:`n` is the number of evaluation
axes with more than one value and

.. math::

    c_1 = \tfrac{1}{2}, \qquad
    c_2 = \tfrac{\sqrt{10}}{4} \approx 0.791, \qquad
    c_3 = \tfrac{\sqrt{19}}{4} \approx 1.090.

For a single evaluation point, the search gives the exact gamma in exact
arithmetic, subject to ``gamma_cap``.

Moving a distance :math:`\rho` changes the distance term of gamma by at most
:math:`\rho / \Delta d`, and the dose term by at most
:math:`L \rho / \lvert \Delta D \rvert`, where the evaluation dose changes
with position at a rate of at most :math:`L`. Points the search samples
outside the evaluation grid are not used. In exact arithmetic, where a
point of the exact minimum lies at least :math:`c_n h` inside every edge of
the evaluation grid along each dimension with more than one value,

.. math::

    0 \le \gamma_{\mathrm{reported}} - \gamma \le c_n f \sqrt{1 + G^2},
    \qquad G = \frac{L\,\Delta d}{\lvert \Delta D \rvert},

where :math:`L` is the largest rate of change of the interpolated evaluation
dose, in any direction, within :math:`c_n h` of that point. :math:`G` is the
largest change in the evaluation dose across one
distance criterion, in multiples of :math:`\lvert \Delta D \rvert`. With
local normalisation, :math:`\Delta D`, and so :math:`G`, belong to each
reference point. The bound does not apply to values below 1 with
``skip_once_passed=True``, whose search may have stopped early, or to values
reported as ``gamma_cap``, which can be below the exact minimum.

Here :math:`\gamma` is the exact minimum at the supplied reference position
for the evaluation dose interpolated linearly on the float64 evaluation grid.

The points of the exact minimum lie within :math:`\gamma\,\Delta d` of the
reference point. So the condition holds for every reference point that lies
at least :math:`\gamma_{\mathrm{reported}}\,\Delta d + c_n h` inside every
edge of the evaluation grid along those axes.

The bound is a worst case. Under the same conditions, where the
interpolated evaluation dose is also affine in position throughout the
region within :math:`c_n h` of the point of the exact minimum, gamma squared
rises quadratically away from that point across the region, and the reported
value is at most :math:`\sqrt{\gamma^2 + b^2}`, where
:math:`b = c_n f \sqrt{1 + G^2}` is the bound. Near :math:`\gamma = 1`, the
overestimate is then at most about :math:`b^2 / 2`. Linearity in the cell of
the evaluation grid that holds the minimum is not enough: where the dose
bends within :math:`c_n h` of the minimum, the nearest sample can lie beyond
the bend, and the overestimate can exceed this, though not the bound.

.. _gamma-search-near-the-edge:

Near the edge of the evaluation grid
====================================

Within :math:`c_n h` of the grid's edge, the nearest sample that is used can
be farther from the minimum than :math:`c_n h`, and the overestimate can
then exceed the bound. On a grid narrower than the search step, every point
is that close to an edge. The warning about reference points outside the
evaluation grid does not cover this: it counts only points more than one
search step outside. In the examples below, the overestimate is 1.2 times
the bound near a corner of a two-dimensional grid, about twice the bound
near the end of a one-dimensional grid, and up to nearly three times the
bound on a grid narrower than the search step. These are examples, not
limits.

For example, take an evaluation grid at 1 mm spacing over
:math:`0 \le x, y \le 5` mm, with the dose :math:`99.5 - 5\sqrt{2}\,(x + y)`
at each grid point, and a single reference point of dose 100 at
:math:`(0.0705, 0.0705)` mm. At 1%/1 mm with the default step, :math:`G = 10`
and the bound is 0.795. The exact minimum is 0.510, at the grid's corner.
The reference point is 0.0997 mm from the corner, less than one search step,
so every sample on the corner's side of the reference point lies outside the
grid, and the best sample is the reference point itself. Gamma is reported
as 1.497, so the point, which passes, is reported as failing.

Along a single axis, the same happens near the end of the grid. Take the
dose :math:`99.5 - 20x` on a grid at 1 mm spacing over
:math:`0 \le x \le 5` mm, and a reference point of dose 100 at 0.099 mm. At
1%/1 mm with the default step, :math:`G = 20` and the bound is 1.001. The
exact minimum is 0.510, at the end of the grid. Gamma is reported as 2.480,
so the point, which passes, is reported as failing.

On a grid narrower than the search step, the direction of the first
sample on each shell can affect the result. The named-grid API uses a
common search order regardless of how either grid is stored.
Compare a single reference point of dose 100 at the origin with an evaluation
grid that is 0.02 mm wide along :math:`x`, at :math:`x = \pm 0.01` mm, and
spans :math:`-2 \le y \le 2` mm at 1 mm spacing, with the dose
:math:`102.3375 - 4y` at each grid point. At 1%/1 mm with the default step,
:math:`G = 4` and the bound is 0.326. The exact minimum is 0.567, at
:math:`(0, 0.55)` mm, inside the grid but 0.01 mm from two of its edges.

Both storage orders give 0.603. The first sample on each shell points
in the positive :math:`y` direction, towards the minimum. Reversing the
gradient to :math:`102.3375 + 4y` puts the minimum at :math:`(0, -0.55)` mm.
Both layouts then give 1.176, exceeding the exact minimum by 0.609.
For the steeper dose :math:`122.01375 + 40y`, the exact minimum is 0.550
and the bound is 3.163. Gamma is reported as 10.018, an overestimate of
nearly three times the bound.

**************
What is stable
**************

Stable from version 0.42.0:

- the definition of gamma, and that a point passes when its gamma is at most
  1;
- NaN in ``result.values`` meaning that a point was not analysed;
- a list of criteria giving the same results as separate calls on the same
  sampled points;
- the documented attributes of the result classes and the options of
  :func:`pymedphys.gamma`.

Not promised:

- bit-identical gamma values between versions or platforms. Gamma is found
  by a search, and a better search can lower values.

Any change to the numbers that a default call returns is announced by a
warning in the changelog, and a new calculation method starts as an explicit
choice.

A result is a snapshot. Its arrays are read-only copies that share no memory
with the inputs, and they stay read-only when a result is copied or
unpickled; ``result.values.copy()`` gives an array that can be edited. Results
compare by identity. A pickled result is for use with the version of
PyMedPhys that made it.


.. _grid-migration:

**********************************
Moving from versions before 0.42.0
**********************************

For RT Dose, pass two :func:`pymedphys.dicom.dose_grid` results directly.
Use :doc:`the DICOM reference <dicom>` to check the difference between
patient coordinates and stored pixel order. For delivery comparisons, use
:doc:`MetersetMap grids <metersetmap>`. From existing arrays, keep each
coordinate vector beside its own dimension as shown below.

The tuple dose reader and the array MetersetMap functions remain available.
The :doc:`interpolation functions <interp>` accept both their original
coordinate keywords and the new spellings. Supply each argument once.
The gamma call itself requires the new interface.

Before version 0.42.0, ``pymedphys.gamma`` returned a NumPy array, or a
dictionary of arrays keyed by ``(dose, distance)`` for multiple distinct
pairs. A single distinct pair gave an array, even in a list. Several
options had other names.

.. list-table::
    :header-rows: 1
    :widths: 30 30 40

    * - Before
      - From 0.42.0
      - Notes
    * - ``dose_percent_threshold``
      - ``dose_criterion_percent``
      - The third positional argument.
    * - ``distance_mm_threshold``
      - ``distance_criterion_mm``
      - The fourth positional argument.
    * - ``lower_percent_dose_cutoff``
      - ``lower_dose_cutoff_percent``
      -
    * - ``local_gamma=False`` or ``True``
      - ``normalisation="global"`` or ``"local"``
      -
    * - ``global_normalisation``
      - ``normalisation_dose``
      -
    * - ``interp_fraction=10``
      - ``search_step_fraction=0.1``
      - The number inverts: one divided by the old value.
    * - ``interp_algo``
      - ``interpolator``
      -
    * - ``max_gamma``
      - ``gamma_cap``
      -
    * - ``ram_available``
      - ``memory_budget_bytes``
      -
    * - ``quiet``
      - removed
      - It had no effect. Configure :mod:`logging` to see progress messages.

Before 0.42.0, callers passed the two sets of coordinates and values
separately, then calculated the percentage from the returned array.

.. code-block:: python

    arrays = (axes_reference, dose_reference, axes_evaluation, dose_evaluation)

    gamma = pymedphys.gamma(
        *arrays, 3, 2, lower_percent_dose_cutoff=10, local_gamma=True, max_gamma=2
    )
    valid = gamma[~np.isnan(gamma)]
    percent_passed = 100 * np.count_nonzero(valid <= 1) / valid.size if valid.size else None

From 0.42.0, for arrays indexed ``[z, y, x]``, use the same array inputs
to build two grids.

.. code-block:: python

    dims = ("z", "y", "x")
    reference = pymedphys.Grid(dose_reference, dict(zip(dims, axes_reference, strict=True)))
    evaluation = pymedphys.Grid(dose_evaluation, dict(zip(dims, axes_evaluation, strict=True)))
    result = pymedphys.gamma(
        reference, evaluation, 3, 2,
        lower_dose_cutoff_percent=10, normalisation="local", gamma_cap=2
    )
    gamma = result.values
    counts = result.counts
    percent_passed = counts.percent_passed if counts.analysed else None
    print(f"{counts.passed} of {counts.analysed} analysed points passed")

Before 0.42.0, lists with several distinct pairs gave a dictionary.

.. code-block:: python

    gammas = pymedphys.gamma(*arrays, [3, 2], [2, 1])
    gamma = gammas[(3, 1)]

From 0.42.0, the tuple has dose criteria varying slowest.

.. code-block:: python

    results = pymedphys.gamma(reference, evaluation, [3, 2], [2, 1])
    by_criteria = {
        (
            result.settings.dose_criterion_percent,
            result.settings.distance_criterion_mm,
        ): result
        for result in results
    }
    gamma = by_criteria[(3, 1)].values

Use ``result.values`` for NumPy operations or numeric indexing. A
``GammaGrid`` raises ``TypeError`` if passed directly to NumPy, including
``np.asarray`` and ``np.array``. Use a tuple or list to hold several results.

A list of criteria now gives, for each pair, exactly what a separate call
with that pair gives for the same sampled points. Before version 0.42.0 the pairs of a list were searched
together, at steps finer than a pair with a larger distance criterion gets on
its own, so those pairs could report lower gamma values and higher pass rates
from a list than from a separate call.
