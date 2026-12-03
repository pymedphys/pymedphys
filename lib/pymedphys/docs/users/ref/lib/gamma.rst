#####
Gamma
#####

*******
Summary
*******

:func:`pymedphys.gamma` compares two dose grids with the gamma index. It
returns a :class:`pymedphys.GammaResult`, which holds the gamma values
together with the numbers of analysed and passing points and every setting
that was used, so that a percentage is never separated from its counts or
from the criteria behind it.

.. code-block:: python

    result = pymedphys.gamma(
        axes_reference, dose_reference, axes_evaluation, dose_evaluation, 3, 2
    )

    result.gamma  # gamma on the reference grid; NaN where a point was not analysed
    result.passed, result.analysed  # the counts behind the percentage
    result.percent_passed  # the percentage of analysed points with gamma <= 1
    result.settings  # every setting the calculation used

A list for either criterion gives a tuple with one result for each
combination. Each is exactly what a call with that pair alone returns.

.. code-block:: python

    results = pymedphys.gamma(
        axes_reference,
        dose_reference,
        axes_evaluation,
        dose_evaluation,
        [3, 2],
        [3, 2, 1],
    )

    for result in results:
        dose = result.settings.dose_criterion_percent
        distance = result.settings.distance_criterion_mm
        print(
            f"{dose:g}%/{distance:g} mm: {result.percent_passed:.1f}% "
            f"({result.passed} of {result.analysed})"
        )

The how-to guides :doc:`from DICOM files </users/howto/gamma/from-dicom>`,
:doc:`from 1D data </users/howto/gamma/1D-from-csv>` and
:doc:`speeding up a calculation </users/howto/gamma/speed-up>` are worked
examples.


***
API
***

.. autofunction:: pymedphys.gamma

Results
=======

.. autoclass:: pymedphys.GammaResult()
    :members: percent_passed

.. autoclass:: pymedphys.GammaSettings()

.. autoclass:: pymedphys.GammaProvenance()

Counting the points of a gamma array
====================================

A result carries its own counts. These functions count the points of any
other gamma array, such as the part of ``result.gamma`` within a region of
interest, by the same rules. Raising the lower dose cutoff, for example,
does not need a new calculation: keep the points already analysed whose
reference dose is at or above the new cutoff. Compare the reference dose
with the cutoff in float64, as :func:`pymedphys.gamma` does, since a float32
reference compared with a Python float is compared in float32 and can keep
points just below the cutoff. With ``random_subset``, the points kept come
from the subset already drawn, which a new calculation could draw
differently.

.. code-block:: python

    reference = np.asarray(dose_reference, dtype=np.float64)
    keep = reference >= 0.5 * result.settings.normalisation_dose
    counts = pymedphys.gamma_pass_counts(np.where(keep, result.gamma, np.nan))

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
shell.

- In exact arithmetic, the search can only overestimate gamma, because
  every point it samples is a candidate for the minimum, although values
  above ``gamma_cap`` are reported as the cap. Too coarse a step therefore
  reports passing points as failing, never the reverse. This holds where the
  evaluation dose is interpolated linearly between the coordinates given, as
  it always is with ``interpolator="scipy"``. With the default interpolator,
  it can fail on axes that are only nearly evenly spaced, as described
  :ref:`below <gamma-search-nearly-even-axes>`.
- In floating point, the interpolated doses and the values found from them
  are also rounded, in either direction, by an amount that grows with the
  magnitude of the doses relative to the dose criterion. So a gamma within
  that amount of 1 can be reported on either side of 1. For example, with
  an evaluation dose of 4.3 at 0, 1, 2, and 3 mm, ``interpolator="scipy"``
  gives 4.300000000000001 at 0.41 mm. Against a reference dose of
  5.300000000000001 there, at 1%/1 mm with a normalisation dose of 100 and
  ``lower_dose_cutoff_percent=0``, gamma is reported as 1.0, a pass, though
  its exact value for these float64 inputs is 1.0000000000000009, a fail.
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

Where no evaluation axis has more than one value, gamma is exact, except
that values above ``gamma_cap`` are reported as the cap.

Moving a distance :math:`\rho` changes the distance term of gamma by at most
:math:`\rho / \Delta d`, and the dose term by at most
:math:`L \rho / \lvert \Delta D \rvert`, where the evaluation dose changes
with position at a rate of at most :math:`L`. Points the search samples
outside the evaluation grid are not used. So where a point of the exact
minimum lies at least :math:`c_n h` inside every edge of the evaluation grid,
along each of its axes with more than one value,

.. math::

    0 \le \gamma_{\mathrm{reported}} - \gamma \le c_n f \sqrt{1 + G^2},
    \qquad G = \frac{L\,\Delta d}{\lvert \Delta D \rvert},

to within rounding, where :math:`L` is the largest rate of change of the
interpolated evaluation dose, in any direction, within :math:`c_n h` of that
point. :math:`G` is the largest change in the evaluation dose across one
distance criterion, in multiples of :math:`\lvert \Delta D \rvert`. With
local normalisation, :math:`\Delta D`, and so :math:`G`, belong to each
reference point. The bound does not apply to values below 1 with
``skip_once_passed=True``, whose search may have stopped early, or to values
reported as ``gamma_cap``, which can be below the exact minimum.

Here :math:`\gamma` is the exact minimum for the evaluation dose
interpolated linearly between the coordinates given. The default
interpolator can depart from that on axes that are only nearly evenly
spaced, as described :ref:`below <gamma-search-nearly-even-axes>`.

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

On a grid narrower than the search step, the order of the evaluation axes
decides what is found, and neither order avoids the excess in every case.
Compare a single reference point of dose 100 at the origin with an evaluation
grid that is 0.02 mm wide along :math:`x`, at :math:`x = \pm 0.01` mm, and
spans :math:`-2 \le y \le 2` mm at 1 mm spacing, with the dose
:math:`102.3375 - 4y` at each grid point. At 1%/1 mm with the default step,
:math:`G = 4` and the bound is 0.326. The exact minimum is 0.567, at
:math:`(0, 0.55)` mm, inside the grid but 0.01 mm from two of its edges.

- With :math:`x` as the first axis of the evaluation grid, gamma is reported
  as 1.176, an overestimate of 0.609, nearly twice the bound.
- With :math:`y` as the first axis, gamma is reported as 0.603, within the
  bound. In two dimensions, the first sample of each shell lies in the
  positive direction of the first axis with more than one value, here
  towards the minimum.
- With the dose :math:`102.3375 + 4y` instead, the minimum is at
  :math:`(0, -0.55)` mm, and both orders report 1.176.
- With the steeper dose :math:`122.01375 - 40y` and :math:`x` first, the
  exact minimum is 0.550 and the bound is 3.163. Gamma is reported as 10.018,
  an overestimate of nearly three times the bound.

.. _gamma-search-nearly-even-axes:

Nearly evenly spaced evaluation axes
====================================

The statement that the search can only overestimate gamma, and the bound
above, are for the evaluation dose interpolated linearly between the
coordinates given. That is what ``interpolator="scipy"`` does, and what the
default interpolator does on evenly spaced axes. The default interpolator
also accepts an axis whose spacings match the spacing between its two lowest
coordinates only to within the default tolerances of ``numpy.allclose``,
relative 1e-5 and absolute 1e-8. It finds each point's cell from the
coordinates given, but weights the dose within the cell by that spacing, so
the weight at the far side of a cell is the ratio of the cell's width to
that spacing instead of 1. A point on a boundary between cells, a grid point
included, takes the cell below it. Write :math:`s_k` for the spacing between
the two lowest coordinates of axis :math:`k`,
:math:`r_k = \lvert w_k - s_k \rvert / s_k` for a cell of width :math:`w_k`
along that axis, and :math:`R` for the largest minus the smallest dose at
the cell's corners. Within the cell, the default interpolator's dose departs
from linear interpolation between the coordinates given by at most

.. math::

    \tfrac{R}{2} \left[ \prod_k \left( 1 + 2 r_k \right) - 1 \right],

to within rounding, and the dose jumps across the cell's upper boundaries
by at most as much.

Where only one axis has cells of another width, the limit is :math:`r_k R`,
and the dose jumps only across cell boundaries along that axis. Where
several axes do, their weights multiply. To first order in the
:math:`r_k`, the limit is the sum of the single-axis limits :math:`r_k R`.
Where a cell is wider than :math:`s_k` along two or more axes, the departure
can exceed that sum, by up to :math:`2 r_j r_k R` for two axes, which
matters where the :math:`r_k` are large. The limit is reached at the far
corner of a cell whose corner doses alternate between two values, as on a
chequerboard, where the cell is wider than :math:`s_k` along each axis with
:math:`r_k > 0`, or where only one axis has :math:`r_k > 0`.

:math:`r_k` can reach 1e-5 plus 1e-8 divided by :math:`s_k`, in the units of
the coordinates. So it depends on the spacing: it is at most about 1e-5 on an
axis with a spacing of 1 mm given in mm, about 1.4e-5 for 2.5 mm given in
metres, and about 1e-2 for a spacing of 1e-6 in any unit.

Gamma at each sample then differs from its value under linear interpolation
by at most the departure there divided by :math:`\lvert \Delta D \rvert`.
Write :math:`E` for the largest departure anywhere within the evaluation
grid's extent, not only at its points, divided by
:math:`\lvert \Delta D \rvert`. The largest of the cells' limits above serves
for that departure. With local normalisation, :math:`E`, like :math:`G`,
belongs to each reference point, and is largest where the reference dose is
smallest in magnitude. Both interpolators sample the same points, and
without ``skip_once_passed=True`` the search stops only where no farther
shell can give a lower value. So the reported value then lies within
:math:`E` of the value that ``interpolator="scipy"`` reports, wherever the
reference point lies. A value not reported as ``gamma_cap`` is at least
:math:`\gamma - E`, with ``skip_once_passed=True`` as well, and, where the
bound :math:`b` for linear interpolation applies, at most
:math:`\gamma + b + E`. These hold to within rounding.

The two directions differ. Below :math:`\gamma`, the error in a value not
reported as ``gamma_cap`` is limited by the departure at the sample that
gives the value: the value is at least :math:`\gamma` minus that departure
divided by :math:`\lvert \Delta D \rvert`. So a failing point is reported as
passing only where the dose departs from linear interpolation at that
sample. In the example below, that sample is the reference point, and the
error is the departure there divided by :math:`\lvert \Delta D \rvert`.
Above :math:`\gamma`, there is no such limit. The default interpolator can
move the dose at some samples near the point of the exact minimum away from
the reference dose, so that another sample, where the dose is exact, gives
the reported value. So a passing point can be reported as failing even where
the default interpolator gives the exact dose at the sample that sets the
reported value.

For example, take evaluation coordinates of 0, 1, 2.000009, and 3.000009 mm
with doses of 98, 99, 100, and 100, and a reference dose of 101.000005 at
2.000009 mm. At 1%/1 mm with a normalisation dose of 100, the exact gamma is
1.000005, a fail, and ``interpolator="scipy"`` reports it. The default
interpolator gives a dose of 100.000009 at the reference point and reports
0.999996, a pass. Pass ``interpolator="scipy"`` where the evaluation
coordinates are not evenly spaced to within rounding.


**************
What is stable
**************

Stable from version 0.42.0:

- the definition of gamma, and that a point passes when its gamma is at most
  1;
- NaN in ``result.gamma`` meaning that a point was not analysed;
- a call with lists of criteria returning what separate calls return;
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
unpickled; ``result.gamma.copy()`` gives an array that can be edited. Results
compare by identity. A pickled result is for use with the version of
PyMedPhys that made it.


**********************************
Moving from versions before 0.42.0
**********************************

Before version 0.42.0, ``pymedphys.gamma`` returned a NumPy array, or a
dictionary of arrays keyed by ``(dose, distance)`` when either criterion was
a list, and several options had other names.

.. list-table::
    :header-rows: 1
    :widths: 30 30 40

    * - Before
      - From 0.42.0
      - Notes
    * - ``dose_percent_threshold``
      - ``dose_criterion_percent``
      - Still the fifth positional argument.
    * - ``distance_mm_threshold``
      - ``distance_criterion_mm``
      - Still the sixth positional argument.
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

Options after the two criteria must now be passed by keyword, under their
new names. The old names are not accepted.

.. code-block:: python

    grids = (axes_reference, dose_reference, axes_evaluation, dose_evaluation)

    # Before
    gamma = pymedphys.gamma(
        *grids, 3, 2, lower_percent_dose_cutoff=10, local_gamma=True, max_gamma=2
    )
    valid = gamma[~np.isnan(gamma)]
    percent_passed = 100 * np.count_nonzero(valid <= 1) / valid.size

    # From 0.42.0
    result = pymedphys.gamma(
        *grids, 3, 2, lower_dose_cutoff_percent=10, normalisation="local", gamma_cap=2
    )
    gamma = result.gamma
    percent_passed = result.percent_passed
    print(f"{result.passed} of {result.analysed} analysed points passed")

    # Before, with lists of criteria
    gammas = pymedphys.gamma(*grids, [3, 2], [2, 1])
    gamma = gammas[(3, 1)]

    # From 0.42.0: a tuple, dose criteria varying slowest
    results = pymedphys.gamma(*grids, [3, 2], [2, 1])
    by_criteria = {
        (
            result.settings.dose_criterion_percent,
            result.settings.distance_criterion_mm,
        ): result
        for result in results
    }
    gamma = by_criteria[(3, 1)].gamma

A result is not an array. Code that passes it to most NumPy functions, such
as ``np.nanmax``, or does arithmetic or comparisons between it and a NumPy
array raises a ``TypeError`` that says to use ``result.gamma``. Converting it
with ``np.asarray`` or ``np.array`` instead gives an object array holding the
result, so that results can be collected in an array. Indexing a result, and
arithmetic or order comparisons with a Python number, such as ``result > 1``,
raise Python's own ``TypeError``, which does not mention ``result.gamma``.

A list of criteria now gives, for each pair, exactly what a separate call
with that pair gives. Before version 0.42.0 the pairs of a list were searched
together, at steps finer than a pair with a larger distance criterion gets on
its own, so those pairs could report lower gamma values and higher pass rates
from a list than from a separate call.
