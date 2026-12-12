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

import pymedphys
from pymedphys._gamma.implementation import shell
from pymedphys.tests.gamma._fixtures import gamma_from_arrays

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

    found = gamma_from_arrays(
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
    ).values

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
    found = gamma_from_arrays(
        np.array([0.0]),
        np.array([100.0]),
        axis,
        dose,
        1,
        1,
        normalisation_dose=100,
        interpolator="scipy",
    ).values[0]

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
    found = gamma_from_arrays(
        np.array([0.0]),
        np.array([100.0]),
        x,
        100.9 + 2 * x,
        1,
        1,
        skip_once_passed=True,
    ).values[0]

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
    found = gamma_from_arrays(
        np.array([0.099]), np.array([100.0]), x, 99.5 - 20 * x, 1, 1
    ).values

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
    found = gamma_from_arrays(
        reference_axes, np.array([[100.0]]), (axis, axis), dose, 1, 1
    ).values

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
    return gamma_from_arrays(origin, reference, axes, dose, 1, 1).values[0, 0]


def test_the_same_result_at_two_steps_can_be_wrong():
    # The points sampled change with the step, so gamma at a point can rise
    # as the step falls. Here the exact gamma is 5 / sqrt(101), and two steps
    # agree on a fail.
    x = np.linspace(-2.0, 2.0, 5)
    found = {
        step: gamma_from_arrays(
            np.array([0.0]),
            np.array([100.0]),
            x,
            95 + 10 * x,
            1,
            1,
            search_step_fraction=step,
        ).values[0]
        for step in (0.5, 0.4, 0.25, 0.2, 0.1)
    }

    np.testing.assert_allclose(5 / np.sqrt(101), 0.497519, atol=5e-7)
    np.testing.assert_allclose(
        [found[step] for step in (0.5, 0.4, 0.25, 0.2, 0.1)],
        [0.5, 1.077033, 0.5, 1.077033, 0.5],
        atol=5e-7,
    )


# Evaluation grids on which the default interpolator once gave the wrong gamma,
# because each dimension's spacings match its first spacing only within the
# tolerances that count its coords as evenly spaced, relative 1e-5 and absolute
# 1e-8. The second cell along each dimension is wider than the first by 9e-6,
# 9e-3, 0.9, and 0.9 of the first spacing. In each, the reference point lies on
# a grid point with an evaluation dose of 100, the highest anywhere on the
# grid, and its dose is above that, so the exact gamma is the dose difference
# there, in dose criteria. Weighted by the first spacing, the evaluation dose
# at the reference point came out as 100.000009, 100.9, 103.42, and 109, and
# gamma as 0.999996, a pass, 0.35, 0.58, and hypot(0.1, 1), a fail. In the
# last, the dose there overshot the reference dose, so the reported value came
# from a sample 0.1 distance criteria away, where the dose was right, and
# exceeded the exact 0.5 by more than the bound on the search's overestimate.
NEARLY_EVEN_GRIDS = {
    "9e-6 at a spacing of 1 mm": (
        (np.array([0.0, 1.0, 2.000009, 3.000009]),),
        np.array([98.0, 99.0, 100.0, 100.0]),
        (2,),
        101.000005,
        1.0,
    ),
    "9e-3 at a spacing of 1e-6 mm": (
        (np.array([0.0, 1e-6, 2.009e-6, 3.009e-6]),),
        np.array([0.0, 0.0, 100.0, 100.0]),
        (2,),
        101.25,
        1e-6,
    ),
    "0.9 at a spacing of 1e-8 mm, along two axes": (
        (np.array([0.0, 1e-8, 2.9e-8, 3.9e-8]),) * 2,
        np.where(np.add.outer(np.arange(4), np.arange(4)) == 3, 99.0, 100.0),
        (2, 2),
        104.0,
        1e-8,
    ),
    "0.9 at a spacing of 1e-8 mm, where gamma was overestimated": (
        (np.array([0.0, 1.0, 2.9, 3.9, 4.9]) * 1e-8,),
        np.array([90.0, 90.0, 100.0, 90.0, 90.0]),
        (2,),
        100.5,
        5e-9,
    ),
}


@pytest.mark.parametrize("grid", NEARLY_EVEN_GRIDS.values(), ids=NEARLY_EVEN_GRIDS)
def test_the_default_interpolator_is_exact_on_nearly_even_coords(grid):
    coords, dose, node, reference_dose, distance_criterion_mm = grid
    for coord in coords:
        assert np.allclose(np.diff(coord), coord[1] - coord[0])
    reference_coords = tuple(coord[i : i + 1] for coord, i in zip(coords, node))
    # The dose criterion is 1% of the normalisation dose of 100, a dose of 1.
    exact = reference_dose - dose[node]

    default = gamma_from_arrays(
        reference_coords,
        np.full((1,) * len(coords), reference_dose),
        coords,
        dose,
        1,
        distance_criterion_mm,
        normalisation_dose=100,
        lower_dose_cutoff_percent=0,
    )

    assert default.settings.interpolator == "pymedphys"
    np.testing.assert_allclose(default.values.ravel(), [exact], atol=5e-10)


def test_rounding_can_report_a_gamma_just_above_1_as_passing():
    # The example in the gamma reference. In exact arithmetic the search can
    # only overestimate gamma, but the dose interpolated from a constant 4.3
    # rounds up to 4.300000000000001 at 0.41 mm, so gamma there is reported
    # as 1.0, though its exact value for these float64 inputs is 1 + 2**-50.
    axis = np.array([0.0, 1.0, 2.0, 3.0])
    dose = np.full(4, 4.3)
    reference_dose = 5.300000000000001
    exact = float(fractions.Fraction(reference_dose) - fractions.Fraction(4.3))
    assert exact == 1 + 2.0**-50

    interpolated = pymedphys.interpolate.interp(
        (axis,), dose, points_interp=np.array([[0.41]])
    )
    result = gamma_from_arrays(
        np.array([0.41]),
        np.array([reference_dose]),
        axis,
        dose,
        1,
        1,
        normalisation_dose=100,
        lower_dose_cutoff_percent=0,
    )

    np.testing.assert_array_equal(interpolated, [4.300000000000001])
    np.testing.assert_array_equal(result.values, [1.0])


def test_a_large_dose_keeps_its_share_near_the_other_end_of_its_cell():
    # On [-1e150, 1] mm with doses [1e150, 20], the dose is 21 - x to float64
    # precision near 0 mm, so within 0.1 mm of a reference dose of 20 there
    # it is at least 0.9 above it, 9 dose criteria at 1% of 10. Gamma is
    # therefore above the cap of 2. Had the lower end's weight been formed as
    # 1 - w, it would have been 0 near 0 mm, the dose there 20, and gamma 0.
    result = gamma_from_arrays(
        np.array([0.0]),
        np.array([20.0]),
        np.array([-1e150, 1.0]),
        np.array([1e150, 20.0]),
        1,
        0.1,
        normalisation_dose=10,
        gamma_cap=2,
    )

    assert result.settings.interpolator == "pymedphys"
    np.testing.assert_array_equal(result.values, [2.0])


def test_a_dose_whose_weight_would_underflow_keeps_its_share():
    # On [0, 2**500] mm with doses [0, 2**1023], the dose is 2**523 * x, so
    # 2**-53 at x = 2**-576 mm, though the upper end's weight there, 2**-1076,
    # is below the smallest positive float64, 2**-1074. The dose criterion is
    # 2**-56, 1% of 100 * 2**-56, and within two distance criteria, x / 64,
    # of x the dose is at least 63 / 64 * 2**-53, 7.875 dose criteria, above
    # a reference dose of 0. Farther points are more than two distance
    # criteria away, so gamma is above the cap of 2. Had the weight been
    # rounded to 0, the dose would have been 0 near x, and gamma 0.
    x = 2.0**-576
    result = gamma_from_arrays(
        np.array([x]),
        np.array([0.0]),
        np.array([0.0, 2.0**500]),
        np.array([0.0, 2.0**1023]),
        1,
        x / 128,
        normalisation_dose=100 * 2.0**-56,
        lower_dose_cutoff_percent=0,
        gamma_cap=2,
    )

    assert result.settings.interpolator == "pymedphys"
    np.testing.assert_array_equal(result.values, [2.0])


def test_a_tiny_dose_that_fails_is_not_reported_as_passing():
    # In units of the smallest positive float64, 2**-1074, the evaluation
    # dose on [0, 1] mm is 1 + 4 * x, and the dose criterion is 1, 0.78125%
    # of 128. Within the distance criterion of 0.1 mm of 0.5 mm, the dose is
    # 2.6 to 3.4, at least 1.6 dose criteria above the reference dose of 1,
    # and float64 rounds it to 3. Farther points fail on distance alone, so
    # gamma is above 1. Rounding the shares 0.5 and 2.5 each on its own gave
    # 2 at 0.5 mm, and gamma 1, a pass.
    unit = 2.0**-1074
    result = gamma_from_arrays(
        np.array([0.5]),
        np.array([unit]),
        np.array([0.0, 1.0]),
        unit * np.array([1.0, 5.0]),
        0.78125,
        0.1,
        normalisation_dose=128 * unit,
        lower_dose_cutoff_percent=0,
        gamma_cap=2,
    )

    assert result.settings.interpolator == "pymedphys"
    assert result.analysed == 1
    assert result.values[0] > 1


@pytest.mark.parametrize(
    "dose_scale, width",
    [(2.0**-500, 2.0**500), (2.0**-978, 2.0**62)],
    ids=["ordinary shares", "tiny shares"],
)
def test_a_tiny_dose_from_shares_that_cancel_is_not_reported_as_passing(
    dose_scale, width
):
    # The evaluation doses are s, -3 * s, -s, and s, with s the dose scale,
    # on a cell `width` mm wide in each direction, and g = s / width. At the
    # reference point, (0, 1) mm, the blend along x of s and -s is 0, and of
    # -3 * s and s is -s, at the ends of the cell in y, so the dose is -g.
    # Nearby it is about -(2 * x + y) * g, and the dose criterion is g, so the
    # dose at the reference point is 1.5 dose criteria below the reference
    # dose of g / 2 and rises by sqrt(5) dose criteria per mm, which gives an
    # exact gamma of 1.46, a fail. Adding the four shares in the order of the
    # corners lost the share of -3 * s and gave a dose of g / 2 there, and
    # gamma 0, a pass. The shares are of ordinary size in the first case and
    # below 2**-969 in the second.
    g = dose_scale / width
    result = gamma_from_arrays(
        (np.array([0.0]), np.array([1.0])),
        np.array([[g / 2]]),
        (np.array([-width / 2, width / 2]), np.array([0.0, width])),
        dose_scale * np.array([[1.0, -3.0], [-1.0, 1.0]]),
        50,
        0.1,
        normalisation_dose=2 * g,
        lower_dose_cutoff_percent=0,
        gamma_cap=5,
    )

    assert result.settings.interpolator == "pymedphys"
    assert result.analysed == 1
    assert result.values[0, 0] > 1


def _shell_with_masked_evaluation(position, coords, evaluation):
    # Public grids require masks to be resolved before construction.
    options = shell.GammaInternalFixedOptions.from_user_inputs(
        (np.array([position]),),
        np.array([10.0]),
        (coords,),
        evaluation,
        [1.0],
        [0.5],
        lower_dose_cutoff_percent=0,
    )
    return shell.calculate_gamma_arrays(options, (1,), 0)[(1.0, 0.5)]


@pytest.mark.parametrize("bad", [np.nan, np.inf, -np.inf], ids=str)
def test_a_masked_non_finite_dose_does_not_reach_a_grid_point_beside_it(bad):
    # The evaluation dose is 10 at 0 to 4 mm apart from a masked NaN or
    # infinite value at 2 mm, whose weight at 1 and 3 mm is 0. The evaluation
    # dose there is 10, equal to the reference dose, so gamma is 0. v0.41.0
    # multiplied the masked value by its weight of 0, which gave NaN at 3 mm.
    coord = np.arange(5.0)
    evaluation = np.ma.masked_array(
        [10.0, 10.0, bad, 10.0, 10.0], mask=[False, False, True, False, False]
    )

    for position in (1.0, 3.0):
        values = _shell_with_masked_evaluation(position, coord, evaluation)
        np.testing.assert_array_equal(values, [0.0])


def test_a_masked_nan_that_the_search_meets_still_stops_gamma():
    # At 1.5 mm, the masked NaN at 2 mm has a weight of 0.5, so the dose
    # there is NaN, and gamma cannot be found.
    coord = np.arange(5.0)
    evaluation = np.ma.masked_array(
        [10.0, 10.0, np.nan, 10.0, 10.0], mask=[False, False, True, False, False]
    )

    with pytest.raises(RuntimeError, match="Gamma was not found"):
        _shell_with_masked_evaluation(1.5, coord, evaluation)


def test_the_default_interpolator_keeps_the_bound_on_nearly_even_coords():
    # The cell from 1e-8 to 2.9e-8 mm is 0.9 of the first spacing wider than
    # it. With linear interpolation the slope there is 10 / 1.9 dose criteria
    # per distance criterion, and the exact gamma, a pass, is
    # 5 / sqrt(1 + (10 / 1.9)**2). Weighted by the first spacing, the dose
    # reached 105 only 1.4 distance criteria from the reference point, and
    # gamma came out as 1.4, a fail, beyond the bound on the search's
    # overestimate.
    coord = np.array([0.0, 1e-8, 2.9e-8, 3.9e-8, 4.9e-8])
    dose = np.array([100.0, 100.0, 110.0, 110.0, 110.0])
    assert np.allclose(np.diff(coord), coord[1] - coord[0])

    def gamma_at_the_third_grid_point(**options):
        return gamma_from_arrays(
            coord[2:3],
            np.array([105.0]),
            coord,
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
    np.testing.assert_allclose(default.values, with_scipy.values, atol=1e-12)
    assert exact <= default.values[0] <= exact + bound
