# Copyright (C) 2026 Matthew Jennings

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""The accuracy of the search, as the documentation of ``pymedphys.gamma`` states it.

Where the point of the exact minimum lies at least ``c * h`` inside the
evaluation grid, with ``h`` the search step, the search overestimates gamma
by at most ``c * search_step_fraction * sqrt(1 + G**2)``. ``G`` is the
steepest slope of the evaluation dose near the minimum, in dose criteria per
distance criterion, and ``c`` depends on the number of axes searched. Nearer
the edge the overestimate can be larger. The "Accuracy of the search" section
of the gamma reference page quotes the numbers of the examples below; change
both together.
"""

import fractions

from pymedphys._imports import numpy as np
from pymedphys._imports import pytest
from pymedphys._imports import scipy

import pymedphys

# How far, at most, a point between the first and last shells lies from a
# point the search samples, in search steps, by the number of evaluation axes
# with more than one value.
COVERING_RADIUS = {1: 0.5, 2: np.sqrt(10) / 4, 3: np.sqrt(19) / 4}

DISTANCE_CRITERION_MM = 2.0
DOSE_CRITERION_PERCENT = 2.0
NORMALISATION_DOSE = 100.0
EVALUATION_HALF_WIDTH_MM = 12.0

# The number of searched axes and, for a plane, the position of its
# single-value axis. The reference grid then has one axis more than the
# searched ones, with points on and off the plane.
GEOMETRIES = {
    "1D": (1, None),
    "2D": (2, None),
    "3D": (3, None),
    "3D against a plane": (2, 0.4),
}


def _bound(dimensions, search_step_fraction, slope_in_criteria):
    return (
        COVERING_RADIUS[dimensions]
        * search_step_fraction
        * np.sqrt(1 + slope_in_criteria**2)
    )


@pytest.mark.filterwarnings("ignore:.*outside the evaluation grid:UserWarning")
@pytest.mark.parametrize("search_step_fraction", [0.1, 0.25])
@pytest.mark.parametrize("normalisation", ["global", "local"])
@pytest.mark.parametrize("slope_in_criteria", [0.5, 4.0])
@pytest.mark.parametrize("geometry", GEOMETRIES)
def test_the_bound_holds_inside_the_grid(
    geometry, slope_in_criteria, normalisation, search_step_fraction
):
    # Linear interpolation reproduces a linear evaluation dose a + b.x
    # exactly, so gamma squared is a convex quadratic in x and its minimum
    # has a closed form. The slope is |b| everywhere.
    dimensions, plane_position = GEOMETRIES[geometry]
    rng = np.random.default_rng([2811, list(GEOMETRIES).index(geometry)])

    direction = rng.normal(size=dimensions)
    direction /= np.linalg.norm(direction)
    nominal_dose_criterion = DOSE_CRITERION_PERCENT / 100 * NORMALISATION_DOSE
    slope = slope_in_criteria * nominal_dose_criterion / DISTANCE_CRITERION_MM
    gradient = slope * direction

    evaluation_axis = np.linspace(
        -EVALUATION_HALF_WIDTH_MM, EVALUATION_HALF_WIDTH_MM, 25
    )
    searched_axes = (evaluation_axis,) * dimensions
    evaluation = 100.0 + sum(
        g * m for g, m in zip(gradient, np.meshgrid(*searched_axes, indexing="ij"))
    )

    reference_axes = tuple(
        np.sort(rng.uniform(-6.0, 6.0, size=6 if dimensions < 3 else 4))
        for _ in range(dimensions)
    )
    reference_points = np.stack(np.meshgrid(*reference_axes, indexing="ij"), axis=-1)
    # The dose difference at each reference point's own position. Values
    # of gamma comparable with the bound, near the lower end, are where the
    # overestimate comes closest to it.
    dose_difference = (
        rng.choice([-1.0, 1.0], size=reference_points.shape[:-1])
        * rng.uniform(0.0, 1.6, size=reference_points.shape[:-1])
        * nominal_dose_criterion
        * np.sqrt(1 + slope_in_criteria**2)
    )
    reference = 100.0 + reference_points @ gradient - dose_difference

    dose_criterion = (
        DOSE_CRITERION_PERCENT / 100 * reference
        if normalisation == "local"
        else nominal_dose_criterion
    )
    denominator = dose_criterion**2 + (slope * DISTANCE_CRITERION_MM) ** 2
    in_plane_squared = dose_difference**2 / denominator
    minimiser = (
        reference_points
        - (dose_difference * DISTANCE_CRITERION_MM**2 / denominator)[..., None]
        * gradient
    )
    margin = COVERING_RADIUS[dimensions] * search_step_fraction * DISTANCE_CRITERION_MM
    assert np.all(np.abs(minimiser) <= EVALUATION_HALF_WIDTH_MM - margin)

    if plane_position is None:
        axes_reference, axes_evaluation = reference_axes, searched_axes
        dose_reference, dose_evaluation = reference, evaluation
        exact = np.sqrt(in_plane_squared)
    else:
        across = np.array([-1.3, plane_position, 2.1])
        axes_reference = (across, *reference_axes)
        axes_evaluation = (np.array([plane_position]), *searched_axes)
        dose_reference = np.stack([reference] * across.size)
        dose_evaluation = evaluation[None, ...]
        exact = np.sqrt(
            in_plane_squared[None, ...]
            + ((across - plane_position) ** 2 / DISTANCE_CRITERION_MM**2)[:, None, None]
        )

    if dimensions == 1:
        axes_reference, axes_evaluation = axes_reference[0], axes_evaluation[0]

    found = pymedphys.gamma(
        axes_reference,
        dose_reference,
        axes_evaluation,
        dose_evaluation,
        DOSE_CRITERION_PERCENT,
        DISTANCE_CRITERION_MM,
        lower_dose_cutoff_percent=0,
        normalisation=normalisation,
        normalisation_dose=NORMALISATION_DOSE,
        search_step_fraction=search_step_fraction,
    ).gamma

    bound = _bound(
        dimensions,
        search_step_fraction,
        slope * DISTANCE_CRITERION_MM / dose_criterion,
    )
    excess = found - exact
    assert np.all(excess >= -1e-12), excess.min()
    assert np.all(excess <= bound + 1e-12), np.max(excess / bound)
    # The dose is affine everywhere, so within c * h of the minimum gamma
    # squared rises quadratically from it, and the reported value is also at
    # most sqrt(gamma**2 + bound**2).
    assert np.all(found <= np.sqrt(exact**2 + bound**2) + 1e-12)


def test_a_bend_near_the_minimum_can_exceed_the_quadratic_ceiling():
    # The dose is linear in the cell from 0.04 to 0.06 mm, which holds the
    # minimum, but bends at both ends of it, within c * h = 0.05 mm of the
    # minimum. The best sample is the reference point itself, in the cell
    # to the left, so the reported value exceeds sqrt(gamma**2 + bound**2),
    # though not the bound.
    axis = np.array([-1.0, 0.04, 0.06, 1.0])
    dose = np.array([102.0305, 100.9905, 100.9895, 101.9295])
    found = pymedphys.gamma(
        np.array([0.0]),
        np.array([100.0]),
        axis,
        dose,
        1,
        1,
        normalisation_dose=100,
        interpolator="scipy",
    ).gamma[0]

    # In the central cell the dose difference is 0.9925 - 0.05 x, in dose
    # criteria, so gamma squared is x**2 + (0.9925 - 0.05 x)**2. Its minimum
    # lies inside the cell, and the nearer ends of the outer cells are
    # farther from the reference point in gamma.
    minimiser = 0.9925 * 0.05 / (1 + 0.05**2)
    assert 0.04 < minimiser < 0.06
    exact = 0.9925 / np.sqrt(1 + 0.05**2)
    # The steepest slope within 0.05 mm of the minimum is that of the outer
    # cells, 1 dose criterion per distance criterion.
    bound = _bound(1, 0.1, 1.0)

    np.testing.assert_allclose([exact, bound], [0.991262, 0.070711], atol=5e-7)
    np.testing.assert_allclose(found, 1.0305, atol=5e-10)
    assert found - exact <= bound
    assert found > np.sqrt(exact**2 + bound**2) + 0.03


def test_an_early_stop_can_exceed_the_bound():
    # The reference point itself, the first sample at any step, gives 0.9,
    # a pass, so the search stops there. The exact minimum is
    # 0.9 / sqrt(5), well inside the grid.
    x = np.linspace(-2.0, 2.0, 5)
    found = pymedphys.gamma(
        np.array([0.0]),
        np.array([100.0]),
        x,
        100.9 + 2 * x,
        1,
        1,
        skip_once_passed=True,
    ).gamma[0]

    exact = 0.9 / np.sqrt(5)
    np.testing.assert_allclose(
        [exact, _bound(1, 0.1, 2.0)], [0.402492, 0.111803], atol=5e-7
    )
    np.testing.assert_allclose(found, 0.9, atol=5e-10)


def test_the_bound_can_fail_at_the_end_of_a_line():
    # The reference point is 0.099 mm from the end of the grid, less than
    # the 0.1 mm search step, so the only samples on the grid lie on the
    # reference point's side of it. The best of them is the reference point
    # itself, and the exact minimum, at the end, is missed.
    x = np.linspace(0.0, 5.0, 6)
    found = pymedphys.gamma(
        np.array([0.099]), np.array([100.0]), x, 99.5 - 20 * x, 1, 1
    ).gamma

    exact = np.hypot(0.099, 0.5)
    bound = _bound(1, 0.1, 20.0)
    np.testing.assert_allclose([exact, bound], [0.509707, 1.001249], atol=5e-7)
    np.testing.assert_allclose(found, [0.5 + 20 * 0.099], rtol=1e-12)
    assert (found[0] - exact) / bound > 1.96


def test_the_bound_can_fail_at_a_corner():
    # The reference point is 0.0997 mm from the corner of an ordinary grid,
    # less than one 0.1 mm search step, so every sample on the corner's side
    # of it lies outside the grid and the best sample is the reference point
    # itself. The point passes, but is reported as failing.
    axis = np.linspace(0.0, 5.0, 6)
    dose = 99.5 - 5 * np.sqrt(2) * np.add.outer(axis, axis)
    reference_axes = (np.array([0.0705]), np.array([0.0705]))
    found = pymedphys.gamma(
        reference_axes, np.array([[100.0]]), (axis, axis), dose, 1, 1
    ).gamma

    exact = np.hypot(0.0705 * np.sqrt(2), 0.5)
    bound = _bound(2, 0.1, 10.0)
    np.testing.assert_allclose([exact, bound], [0.509844, 0.794512], atol=5e-7)
    np.testing.assert_allclose(found, [[1.497021]], atol=5e-7)
    assert exact < 1 < found[0, 0]
    assert found[0, 0] - exact > bound


def test_the_bound_can_fail_on_a_grid_narrower_than_the_search_step():
    # The evaluation grid is 0.02 mm wide along x, a fifth of the 0.1 mm
    # search step, and its dose falls by 4% of the reference dose per mm
    # along y, so G = 4 at 1%/1 mm. The exact minimum, 2.3375 / sqrt(17), is
    # at (0, 0.55) mm, inside the grid but 0.01 mm from two of its edges.
    # Few samples land on so narrow a grid, and which ones do depends on
    # which axis comes first, because in two dimensions the first sample of
    # each shell lies in the positive direction of the first axis.
    x = np.array([-0.01, 0.01])
    y = np.linspace(-2.0, 2.0, 5)
    dose_xy = np.tile(102.3375 - 4 * y, (x.size, 1))

    exact = 2.3375 / np.sqrt(17)
    bound = _bound(2, 0.1, 4.0)
    np.testing.assert_allclose([exact, bound], [0.566927, 0.325960], atol=5e-7)

    # With x first, the overestimate, 0.609, is nearly twice the bound.
    x_first = _narrow_grid_gamma(x, y, dose_xy, first_axis="x")
    np.testing.assert_allclose(x_first, 1.176395, atol=5e-7)
    assert x_first - exact > 1.8 * bound

    # With y first, the first sample of every shell lies along +y, towards
    # the minimum and on the grid, and the overestimate is within the bound.
    y_first = _narrow_grid_gamma(x, y, dose_xy, first_axis="y")
    np.testing.assert_allclose(y_first, 0.603246, atol=5e-7)
    assert 0 <= y_first - exact <= bound


def test_a_steeper_dose_on_a_narrow_grid_exceeds_the_bound_threefold():
    # The narrow grid again, with the dose falling by 40% per mm, so G = 40.
    # The exact minimum is again at y = 0.55 mm.
    x = np.array([-0.01, 0.01])
    y = np.linspace(-2.0, 2.0, 5)
    dose_xy = np.tile(122.01375 - 40 * y, (x.size, 1))

    exact = 22.01375 / np.sqrt(1 + 40**2)
    bound = _bound(2, 0.1, 40.0)
    np.testing.assert_allclose([exact, bound], [0.550172, 3.163266], atol=5e-7)

    x_first = _narrow_grid_gamma(x, y, dose_xy, first_axis="x")
    np.testing.assert_allclose(x_first, 10.018243, atol=5e-7)
    assert x_first - exact > 2.99 * bound


@pytest.mark.parametrize("first_axis", ["x", "y"])
def test_no_axis_order_avoids_the_failure_on_a_narrow_grid(first_axis):
    # The same grid with the dose rising along y puts the minimum at
    # (0, -0.55) mm, in the negative direction of either axis, where few
    # shells have a sample.
    x = np.array([-0.01, 0.01])
    y = np.linspace(-2.0, 2.0, 5)
    dose_xy = np.tile(102.3375 + 4 * y, (x.size, 1))

    found = _narrow_grid_gamma(x, y, dose_xy, first_axis=first_axis)
    np.testing.assert_allclose(found, 1.176395, atol=5e-7)


def _narrow_grid_gamma(x, y, dose_xy, first_axis):
    origin = (np.array([0.0]), np.array([0.0]))
    reference = np.array([[100.0]])
    if first_axis == "x":
        axes, dose = (x, y), dose_xy
    else:
        axes, dose = (y, x), dose_xy.T
    return pymedphys.gamma(origin, reference, axes, dose, 1, 1).gamma[0, 0]


def test_the_same_result_at_two_steps_can_be_wrong():
    # The points sampled change with the step, so gamma at a point can rise
    # as the step falls. Here the exact gamma is 5 / sqrt(101), and two steps
    # agree on a fail.
    x = np.linspace(-2.0, 2.0, 5)
    found = {
        step: pymedphys.gamma(
            np.array([0.0]),
            np.array([100.0]),
            x,
            95 + 10 * x,
            1,
            1,
            search_step_fraction=step,
        ).gamma[0]
        for step in (0.5, 0.4, 0.25, 0.2, 0.1)
    }

    np.testing.assert_allclose(5 / np.sqrt(101), 0.497519, atol=5e-7)
    np.testing.assert_allclose(
        [found[step] for step in (0.5, 0.4, 0.25, 0.2, 0.1)],
        [0.5, 1.077033, 0.5, 1.077033, 0.5],
        atol=5e-7,
    )


def test_nearly_even_axes_can_pass_a_failing_point_with_the_default_interpolator():
    # The second spacing is 9e-6 wider than the first, within the tolerance
    # that counts the axis as evenly spaced. The default interpolator finds
    # the cell from the coordinates but weights within it by the lowest
    # spacing, so it gives 100.000009 at the third grid point, where linear
    # interpolation between the coordinates gives 100.
    axis = np.array([0.0, 1.0, 2.000009, 3.000009])
    dose = np.array([98.0, 99.0, 100.0, 100.0])

    def gamma_at_the_third_grid_point(**options):
        return pymedphys.gamma(
            axis[2:3],
            np.array([101.000005]),
            axis,
            dose,
            1,
            1,
            normalisation_dose=100,
            **options,
        )

    default = gamma_at_the_third_grid_point()
    with_scipy = gamma_at_the_third_grid_point(interpolator="scipy")

    assert default.settings.interpolator == "pymedphys"
    np.testing.assert_allclose(default.gamma, [0.999996], atol=5e-10)
    np.testing.assert_allclose(with_scipy.gamma, [1.000005], atol=5e-10)
    # The reference point is the sample that gives the default's value, so
    # the error there is the departure, 9e-6, over the dose criterion of 1.
    np.testing.assert_allclose(with_scipy.gamma - default.gamma, [9e-6], atol=1e-12)


def test_e_is_largest_where_the_local_reference_dose_is_smallest_in_magnitude():
    # The second spacing is 9e-6 wider than the first, so the default
    # interpolator departs from linear interpolation by up to 9e-6 times the
    # cell's dose range of 0.1. A negative cutoff analyses the reference dose
    # of -1 as well. Under local normalisation at 1%, the dose criterion is
    # then 0.01 there and 0.0025 at 0.25 in magnitude, so E is four times as
    # large at 0.25: it is largest where the reference dose is smallest in
    # magnitude, not where it is lowest.
    axis = np.array([0.0, 1.0, 2.000009, 3.000009])
    dose = np.array([0.14749955, 0.14749955, 0.24749955, 0.24749955])
    reference_axis = np.array([0.0, 2.000009])
    reference_dose = np.array([-1.0, 0.25])

    def gamma_at_both_reference_points(**options):
        return pymedphys.gamma(
            reference_axis,
            reference_dose,
            axis,
            dose,
            1,
            1,
            normalisation="local",
            normalisation_dose=1,
            lower_dose_cutoff_percent=-100,
            **options,
        )

    default = gamma_at_both_reference_points()
    with_scipy = gamma_at_both_reference_points(interpolator="scipy")

    largest_departure = 9e-6 * 0.1
    departure_in_criteria = largest_departure / (0.01 * np.abs(reference_dose))
    np.testing.assert_allclose(departure_in_criteria, [9e-5, 3.6e-4])

    assert default.settings.interpolator == "pymedphys"
    np.testing.assert_allclose(with_scipy.gamma[1], 1.00018, atol=5e-10)
    np.testing.assert_allclose(default.gamma[1], 0.99982, atol=5e-10)
    # A fail is reported as a pass, by the whole of E at 0.25, which is more
    # than E at -1.
    shift = with_scipy.gamma - default.gamma
    np.testing.assert_allclose(shift[1], departure_in_criteria[1], rtol=1e-9)
    assert shift[1] > departure_in_criteria[0]
    assert np.all(np.abs(shift) <= departure_in_criteria * (1 + 1e-9))


def test_rounding_can_report_a_gamma_just_above_1_as_passing():
    # The example in the gamma reference. In exact arithmetic the search can
    # only overestimate gamma, but the SciPy interpolator rounds a constant
    # 4.3 up to 4.300000000000001 at 0.41 mm, so gamma there is reported as
    # 1.0, though its exact value for these float64 inputs is 1 + 2**-50.
    axis = np.array([0.0, 1.0, 2.0, 3.0])
    dose = np.full(4, 4.3)
    reference_dose = 5.300000000000001
    exact = float(fractions.Fraction(reference_dose) - fractions.Fraction(4.3))
    assert exact == 1 + 2.0**-50

    interpolated = scipy.interpolate.RegularGridInterpolator((axis,), dose)(
        np.array([[0.41]])
    )
    result = pymedphys.gamma(
        np.array([0.41]),
        np.array([reference_dose]),
        axis,
        dose,
        1,
        1,
        normalisation_dose=100,
        lower_dose_cutoff_percent=0,
        interpolator="scipy",
    )

    np.testing.assert_array_equal(interpolated, [4.300000000000001])
    np.testing.assert_array_equal(result.gamma, [1.0])


def test_the_absolute_tolerance_dominates_on_a_fine_axis():
    # The spacings are 1e-6 and 1.009e-6 mm, which differ by 9e-9 mm, within
    # the absolute tolerance of 1e-8 that counts the axis as evenly spaced,
    # though they differ by 0.9 per cent. Weighted by the lowest spacing,
    # the dose at the third grid point is 100.9, not 100.
    axis = np.array([0.0, 1e-6, 2.009e-6, 3.009e-6])
    dose = np.array([0.0, 0.0, 100.0, 100.0])

    def gamma_at_the_third_grid_point(**options):
        return pymedphys.gamma(
            axis[2:3],
            np.array([101.25]),
            axis,
            dose,
            1,
            1e-6,
            normalisation_dose=100,
            lower_dose_cutoff_percent=0,
            **options,
        )

    default = gamma_at_the_third_grid_point()
    with_scipy = gamma_at_the_third_grid_point(interpolator="scipy")

    assert default.settings.interpolator == "pymedphys"
    np.testing.assert_allclose(default.gamma, [0.35], atol=5e-10)
    np.testing.assert_allclose(with_scipy.gamma, [1.25], atol=5e-10)


def test_nearly_even_axes_compound_in_two_dimensions():
    # Both axes have spacings of 1e-8, 1.9e-8, and 1e-8 mm. The middle cell
    # is 9e-9 mm wider than the first, within the absolute tolerance, so
    # r = 0.9 along both axes, and the doses at its corners form a
    # chequerboard of 100 and 99. At its far corner, a grid point whose dose
    # is 100, both weights are 1.9 instead of 1, and the default interpolator
    # gives 103.42: a departure of 3.42, the stated limit, and more than the
    # 0.9 + 0.9 that each axis gives alone.
    axis = np.array([0.0, 1e-8, 2.9e-8, 3.9e-8])
    dose = np.full((4, 4), 100.0)
    dose[1, 2] = dose[2, 1] = 99.0

    def gamma_at_the_far_corner(**options):
        return pymedphys.gamma(
            (axis[2:3], axis[2:3]),
            np.array([[104.0]]),
            (axis, axis),
            dose,
            1,
            1e-8,
            normalisation_dose=100,
            lower_dose_cutoff_percent=0,
            **options,
        )

    default = gamma_at_the_far_corner()
    with_scipy = gamma_at_the_far_corner(interpolator="scipy")

    assert default.settings.interpolator == "pymedphys"
    np.testing.assert_allclose(default.gamma, [[0.58]], atol=5e-10)
    np.testing.assert_allclose(with_scipy.gamma, [[4.0]], atol=5e-10)


@pytest.mark.parametrize("dimensions", [1, 2, 3])
def test_the_stated_limit_on_the_default_interpolators_departure(dimensions):
    # The reference page limits the departure from linear interpolation to
    # half the range of dose at a cell's corners times
    # ((1 + 2 r_1)(1 + 2 r_2)... - 1), where r_k is the size of the
    # difference between the cell's width along axis k and the spacing
    # between that axis's two lowest coordinates, as a fraction of that
    # spacing. Fine axes test it hardest: at a spacing of 1e-8 the absolute
    # tolerance admits r up to about 1, and these axes draw r up to 0.9,
    # with cells both wider and narrower than the first.
    rng = np.random.default_rng(2849 + dimensions)
    first_spacing = 1e-8
    axes = tuple(
        np.concatenate(
            [
                [0.0, first_spacing],
                first_spacing + np.cumsum(first_spacing + rng.uniform(-9e-9, 9e-9, 5)),
            ]
        )
        for _ in range(dimensions)
    )
    for axis in axes:
        assert np.allclose(np.diff(axis), axis[1] - axis[0])
    shape = tuple(axis.size for axis in axes)

    def departure_and_limit(dose, points):
        default = pymedphys.interpolate.interp(axes, dose, points_interp=points)
        linear = scipy.interpolate.RegularGridInterpolator(axes, dose)(points)
        # The kernel's cell: a point on a boundary takes the cell below it.
        cells = [
            np.clip(np.searchsorted(axis, points[:, k]) - 1, 0, axis.size - 2)
            for k, axis in enumerate(axes)
        ]
        relative = [
            np.abs(np.diff(axis)[cell] / (axis[1] - axis[0]) - 1)
            for axis, cell in zip(axes, cells)
        ]
        corners = np.stack(
            [
                dose[tuple(cell + offset for cell, offset in zip(cells, corner))]
                for corner in np.ndindex(*(2,) * dimensions)
            ]
        )
        dose_range = corners.max(axis=0) - corners.min(axis=0)
        limit = dose_range / 2 * (np.prod([1 + 2 * r for r in relative], axis=0) - 1)
        return np.abs(default - linear), limit

    # Random doses at random points stay within the limit.
    departure, limit = departure_and_limit(
        rng.uniform(90.0, 110.0, size=shape),
        np.column_stack([rng.uniform(axis[0], axis[-1], 20000) for axis in axes]),
    )
    assert np.all(departure <= limit + 1e-9)

    # A chequerboard of doses reaches it at the far corner of every cell
    # that is wider than the first spacing along every axis, where all the
    # cross terms of the product add.
    chequerboard = 100.0 + np.where(np.indices(shape).sum(axis=0) % 2 == 0, 1, -1)
    nodes = np.stack(
        np.meshgrid(*(axis[1:] for axis in axes), indexing="ij"), axis=-1
    ).reshape(-1, dimensions)
    departure, limit = departure_and_limit(chequerboard, nodes)
    assert np.all(departure <= limit + 1e-9)
    wider = np.all(
        [
            np.diff(axis)[np.searchsorted(axis, nodes[:, k]) - 1] > axis[1] - axis[0]
            for k, axis in enumerate(axes)
        ],
        axis=0,
    )
    assert np.count_nonzero(wider) >= 3
    np.testing.assert_allclose(departure[wider], limit[wider], rtol=1e-9)


def test_nearly_even_axes_can_fail_a_passing_point_beyond_the_bound():
    # The cell from 1e-8 to 2.9e-8 mm is 0.9 of the first spacing wider than
    # it. Weighted by the first spacing, the default interpolator's dose
    # reaches 105 only at 1.5e-8 mm, 1.4 distance criteria from the
    # reference point, and gives 119 at the reference point itself. With
    # linear interpolation the slope is 10 / 1.9 dose criteria per distance
    # criterion, and the exact gamma, a pass, is 5 / sqrt(1 + (10 / 1.9)**2).
    axis = np.array([0.0, 1e-8, 2.9e-8, 3.9e-8, 4.9e-8])
    dose = np.array([100.0, 100.0, 110.0, 110.0, 110.0])

    def gamma_at_the_third_grid_point(**options):
        return pymedphys.gamma(
            axis[2:3],
            np.array([105.0]),
            axis,
            dose,
            1,
            1e-8,
            normalisation_dose=100,
            lower_dose_cutoff_percent=0,
            **options,
        )

    default = gamma_at_the_third_grid_point()
    with_scipy = gamma_at_the_third_grid_point(interpolator="scipy")

    slope = 10 / 1.9
    exact = 5 / np.sqrt(1 + slope**2)
    bound = _bound(1, 0.1, slope)
    np.testing.assert_allclose([exact, bound], [0.933303, 0.267866], atol=5e-7)
    assert default.settings.interpolator == "pymedphys"
    np.testing.assert_allclose(with_scipy.gamma, [0.937684], atol=5e-7)
    assert exact <= with_scipy.gamma[0] <= exact + bound
    np.testing.assert_allclose(default.gamma, [1.4], atol=5e-10)
    assert default.gamma[0] - exact > bound


def test_the_departure_at_the_reported_sample_does_not_limit_the_overestimate():
    # The cell from 1e-8 to 2.9e-8 mm is 0.9 of the first spacing wider than
    # it, so the default interpolator gives 109 at the grid point of dose
    # 100, where the reference point is. The best sample is then 0.1
    # distance criteria away, in the next cell, where both interpolators give
    # 99.5. The reported value overshoots the exact gamma, 0.5, by more than
    # the search's bound, though the departure at that sample is 0.
    axis = np.array([0.0, 1.0, 2.9, 3.9, 4.9]) * 1e-8
    dose = np.array([90.0, 90.0, 100.0, 90.0, 90.0])
    distance_criterion = 5e-9
    best_sample = axis[2] + 0.1 * distance_criterion

    points = np.array([[axis[2]], [best_sample], [axis[3]]])
    np.testing.assert_allclose(
        pymedphys.interpolate.interp((axis,), dose, points_interp=points),
        [109.0, 99.5, 90.0],
        atol=1e-9,
    )
    np.testing.assert_allclose(
        scipy.interpolate.RegularGridInterpolator((axis,), dose)(points),
        [100.0, 99.5, 90.0],
        atol=1e-9,
    )

    def gamma_at_the_third_grid_point(**options):
        return pymedphys.gamma(
            axis[2:3],
            np.array([100.5]),
            axis,
            dose,
            1,
            distance_criterion,
            normalisation_dose=100,
            lower_dose_cutoff_percent=0,
            **options,
        )

    default = gamma_at_the_third_grid_point()
    with_scipy = gamma_at_the_third_grid_point(interpolator="scipy")

    # The slope next to the minimum is 5 dose criteria per distance criterion.
    bound = _bound(1, 0.1, 5.0)
    np.testing.assert_allclose(bound, 0.254951, atol=5e-7)
    assert default.settings.interpolator == "pymedphys"
    np.testing.assert_allclose(with_scipy.gamma, [0.5], atol=5e-10)
    np.testing.assert_allclose(default.gamma, [np.hypot(0.1, 1.0)], atol=5e-10)
    assert default.gamma[0] - 0.5 > bound

    # The documented limits still hold. E is the largest departure, r R,
    # over the dose criterion as a dose: 0.9 times the cell's dose range of
    # 10, over 1.
    departure_in_criteria = 0.9 * 10 / 1
    assert abs(default.gamma[0] - with_scipy.gamma[0]) <= departure_in_criteria
    assert 0.5 - departure_in_criteria <= default.gamma[0]
    assert default.gamma[0] <= 0.5 + bound + departure_in_criteria
