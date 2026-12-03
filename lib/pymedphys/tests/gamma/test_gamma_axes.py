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

"""Gamma must register the two grids correctly, whatever their axis order."""

from pymedphys._imports import numpy as np
from pymedphys._imports import pytest, scipy

import pymedphys
from pymedphys._gamma.api import gamma_dicom
from pymedphys._gamma.implementation import shell
from pymedphys.tests.dicom._synthetic_rtdose import DOSE_GRID_SCALING, rtdose

# Voxel spacing and gamma criteria are chosen so that a one-voxel (2 mm)
# misregistration fails on the dose gradients: 1 mm / 1 % is well under it.
PIXEL_SPACING = (2.0, 2.0)
SHAPE = (3, 9, 11)


def _gaussian_pixels(shape, position, orientation_sign_x):
    slices, rows, columns = shape
    x = position[0] + orientation_sign_x * PIXEL_SPACING[1] * np.arange(columns)
    y = position[1] - PIXEL_SPACING[0] * np.arange(rows)  # prone: rows run to -y
    xx, yy = np.meshgrid(x, y)
    peak = np.exp(-((xx - 90.0) ** 2 + (yy + 208.0) ** 2) / (2 * 4.0**2))
    plane = np.round(peak / DOSE_GRID_SCALING * 0.01)
    return np.broadcast_to(plane, (slices, rows, columns))


@pytest.mark.pydicom
@pytest.mark.filterwarnings("ignore:.*outside the evaluation grid:UserWarning")
@pytest.mark.parametrize("cropped_column", ["first", "last"])
def test_head_first_prone_dose_matches_a_one_column_crop_of_itself(cropped_column):
    position = (100.0, -200.0, 300.0)
    full_pixels = _gaussian_pixels(SHAPE, position, orientation_sign_x=-1)
    reference = rtdose(
        "HFP",
        position=position,
        shape=SHAPE,
        pixel_spacing=PIXEL_SPACING,
        pixel_values=full_pixels,
    )

    if cropped_column == "first":
        # HFP columns run towards -x, so dropping column 0 moves IPP x.
        cropped_position = (position[0] - PIXEL_SPACING[1], *position[1:])
        cropped_pixels = full_pixels[..., 1:]
        cropped_index = 0
    else:
        cropped_position = position
        cropped_pixels = full_pixels[..., :-1]
        cropped_index = SHAPE[2] - 1
    evaluation = rtdose(
        "HFP",
        position=cropped_position,
        shape=(SHAPE[0], SHAPE[1], SHAPE[2] - 1),
        pixel_spacing=PIXEL_SPACING,
        pixel_values=cropped_pixels,
    )

    gamma = gamma_dicom(reference, evaluation, 1, 1, lower_dose_cutoff_percent=10).gamma

    (_, _, x), _ = pymedphys.dicom.zyx_and_dose_from_dataset(reference)
    cropped_x = position[0] - PIXEL_SPACING[1] * cropped_index
    outside_crop = ~np.isclose(x, cropped_x)
    compared = gamma[:, :, outside_crop]
    assert np.any(np.isfinite(compared))
    assert np.all(compared[~np.isnan(compared)] <= 1)


def _grid():
    x = np.linspace(-10.0, 10.0, 21)
    y = np.linspace(-6.0, 6.0, 13)
    xx, yy = np.meshgrid(x, y, indexing="ij")
    dose = 100 * np.exp(-(xx**2 + yy**2) / (2 * 3.0**2))
    return (x, y), dose


def test_descending_evaluation_axes_give_the_same_gamma():
    axes, dose = _grid()
    shifted = np.roll(dose, 1, axis=0)
    expected = pymedphys.gamma(axes, dose, axes, shifted, 2, 2).gamma

    descending_axes = (axes[0][::-1], axes[1][::-1])
    result = pymedphys.gamma(
        axes, dose, descending_axes, shifted[::-1, ::-1], 2, 2
    ).gamma

    np.testing.assert_allclose(result, expected, equal_nan=True)


def _read_only(array):
    read_only = np.array(array)
    read_only.flags.writeable = False
    return read_only


def _asymmetric_case(dimensions):
    """Axes, a reference dose and an evaluation dose without any symmetry.

    Each dimension has its own length, spacing and range, and the doses peak
    away from the centre of the grid with a width of their own along each
    dimension, so no flip or transpose of a grid leaves gamma unchanged.
    """
    axes = (
        np.linspace(-7.0, 9.0, 17),
        np.linspace(2.0, 14.0, 9),
        np.linspace(-11.0, -3.0, 5),
    )[:dimensions]
    peak = (2.5, 6.0, -8.0)
    widths = (3.0, 2.0, 2.5)
    mesh = np.meshgrid(*axes, indexing="ij")

    def dose(maximum, shift):
        exponent = sum(
            (coordinates - centre - shift) ** 2 / (2 * width**2)
            for coordinates, centre, width in zip(mesh, peak, widths)
        )
        return maximum * np.exp(-exponent)

    return axes, dose(100.0, 0.0), dose(105.0, 0.8)


def _gamma_with_passes_and_failures(axes, reference, evaluation):
    gamma = pymedphys.gamma(axes, reference, axes, evaluation, 2, 1).gamma
    # A comparison in which every point passes, or none is analysed, would
    # not show that the evaluation dose was interpolated correctly.
    assert np.nanmin(gamma) < 1 < np.nanmax(gamma)
    return gamma


def _read_only_id(read_only):
    return "-".join("readonly" if flag else "writable" for flag in read_only)


@pytest.mark.parametrize(
    "read_only",
    [(True, False), (False, True), (True, False, True), (False, True, False)],
    ids=_read_only_id,
)
def test_evaluation_axes_may_mix_read_only_and_writable_arrays(read_only):
    axes, reference, evaluation = _asymmetric_case(len(read_only))
    expected = _gamma_with_passes_and_failures(axes, reference, evaluation)

    evaluation_axes = tuple(
        _read_only(axis) if flag else axis.copy() for axis, flag in zip(axes, read_only)
    )
    result = pymedphys.gamma(axes, reference, evaluation_axes, evaluation, 2, 1).gamma

    # Whether an array can be written to says nothing about the doses or
    # where they are, so gamma must not change. Numba compiles the kernel
    # separately for each mixture of array types. Without fast-math those
    # versions should agree exactly, but a tolerance keeps this test about
    # the axes, not code generation. It is far below the change that a wrong
    # axis makes.
    np.testing.assert_allclose(result, expected, rtol=1e-12, atol=1e-12)


@pytest.mark.parametrize("dimensions, descending", [(2, 0), (2, 1), (3, 1)])
def test_read_only_evaluation_grid_with_a_descending_axis(dimensions, descending):
    # Putting the descending axis in ascending order makes a new, writable
    # array of it, which then sits beside the read-only arrays of the others.
    axes, reference, evaluation = _asymmetric_case(dimensions)
    expected = _gamma_with_passes_and_failures(axes, reference, evaluation)

    evaluation_axes = tuple(
        _read_only(axis[::-1] if dimension == descending else axis)
        for dimension, axis in enumerate(axes)
    )
    stored_evaluation = _read_only(np.flip(evaluation, axis=descending))
    result = pymedphys.gamma(
        axes, reference, evaluation_axes, stored_evaluation, 2, 1
    ).gamma

    np.testing.assert_allclose(result, expected, rtol=1e-12, atol=1e-12)


@pytest.mark.filterwarnings("error::UserWarning")
def test_uneven_evaluation_axis_is_interpolated_with_scipy():
    axes, dose = _grid()
    uneven_x = axes[0].copy()
    uneven_x[10:] += 0.5
    evaluation_axes = (uneven_x, axes[1])
    expected = pymedphys.gamma(
        axes, dose, evaluation_axes, dose, 2, 2, interpolator="scipy"
    )

    # Left to choose, the calculation uses the interpolator that can take
    # these axes, and records it.
    result = pymedphys.gamma(axes, dose, evaluation_axes, dose, 2, 2)

    assert result.settings.interpolator == "scipy"
    np.testing.assert_allclose(result.gamma, expected.gamma, equal_nan=True)


def test_pymedphys_interpolator_rejects_an_uneven_evaluation_axis():
    axes, dose = _grid()
    uneven_x = axes[0].copy()
    uneven_x[10:] += 0.5

    with pytest.raises(ValueError, match="evenly spaced"):
        pymedphys.gamma(
            axes, dose, (uneven_x, axes[1]), dose, 2, 2, interpolator="pymedphys"
        )


@pytest.mark.filterwarnings("ignore:.*outside the evaluation grid:UserWarning")
def test_singleton_evaluation_axis_works_with_either_interpolator():
    axes, dose = _grid()
    evaluation = ((axes[0], np.array([0.0])), dose[:, 6:7])

    expected = pymedphys.gamma(
        axes, dose, *evaluation, 2, 2, interpolator="scipy"
    ).gamma
    result = pymedphys.gamma(axes, dose, *evaluation, 2, 2).gamma

    np.testing.assert_allclose(result, expected, rtol=0, atol=1e-12)


@pytest.mark.filterwarnings("ignore:.*outside the evaluation grid:UserWarning")
@pytest.mark.parametrize("interpolator", ["pymedphys", "scipy"])
@pytest.mark.parametrize("gamma_cap", [None, 2])
def test_non_overlapping_grids_can_pass_gamma(interpolator, gamma_cap):
    # The nearest equal dose is 1.5 mm or 0.5 mm away, respectively, with a
    # 3 mm distance criterion. Overlapping grid extents are not required.
    result = pymedphys.gamma(
        np.array([0.0, 1.0]),
        np.ones(2),
        np.array([1.5, 2.5]),
        np.ones(2),
        3,
        3,
        search_step_fraction=1 / 30,
        interpolator=interpolator,
        gamma_cap=gamma_cap,
    ).gamma
    np.testing.assert_allclose(result, [0.5, 1 / 6])


def test_scipy_preserves_singleton_spatial_dimensions():
    axes = (np.array([0.0, 1.0]), np.array([2.0]))
    dose = np.ones((2, 1))
    result = pymedphys.gamma(axes, dose, axes, dose, 3, 3, interpolator="scipy").gamma
    np.testing.assert_array_equal(result, np.zeros_like(dose))


@pytest.mark.parametrize("interpolator", ["pymedphys", "scipy"])
def test_planar_gamma_is_translation_invariant(interpolator):
    axis = np.arange(-2.0, 3.0)
    y, _ = np.meshgrid(axis, axis, indexing="ij")
    results = []
    for origin in (0.0, 300.0):
        results.append(
            pymedphys.gamma(
                (np.array([origin]), np.array([0.0]), np.array([0.0])),
                np.ones((1, 1, 1)),
                (np.array([origin]), axis, axis),
                (1 + 0.1 * (y - 0.9))[None, :, :],
                3,
                3,
                interpolator=interpolator,
            ).gamma.item()
        )
    # Independently minimise (y - 0.9)^2 / 0.3^2 + y^2 / 3^2.
    # The sampled point y=0.9 is within 0.002 of the analytical minimum.
    expected = 0.9 / np.hypot(3, 0.3)
    np.testing.assert_allclose(results, expected, rtol=0, atol=0.002)


@pytest.mark.filterwarnings("ignore:.*outside the evaluation grid:UserWarning")
def test_scipy_planar_gamma_retains_perpendicular_distance():
    axis = np.arange(-2.0, 3.0)
    result = pymedphys.gamma(
        (np.array([-1.0, 0.0]), np.array([0.0]), np.array([0.0])),
        np.array([0.9, 1.0]).reshape(2, 1, 1),
        (np.array([0.0]), axis, axis),
        np.ones((1, 5, 5)),
        3,
        3,
        interpolator="scipy",
    ).gamma
    # Uniform evaluation dose: the nearest point directly above each
    # reference point minimises gamma, including the 1 mm plane separation.
    expected = [np.hypot(0.1 / 0.03, 1 / 3), 0.0]
    np.testing.assert_allclose(result.ravel(), expected)


@pytest.mark.timeout(10)
@pytest.mark.parametrize("interpolator", ["pymedphys", "scipy"])
def test_search_stops_at_grid_extent_with_large_dose_difference(interpolator):
    # No need to search thousands of mm beyond a 1 mm evaluation grid just
    # because the dose difference keeps gamma large.
    axes = np.array([0.0, 1.0])
    result = pymedphys.gamma(
        axes, np.ones(2), axes, np.full(2, 100.0), 3, 3, interpolator=interpolator
    ).gamma
    np.testing.assert_allclose(result, [3300, 3300])


def _exact_1d_gamma(reference_x, evaluation_x, dta):
    """Gamma for equal uniform doses: the distance to the nearest point."""
    evaluation_x = np.asarray(evaluation_x)
    distances = np.abs(np.asarray(reference_x)[:, None] - evaluation_x[None, :])
    return distances.min(axis=1) / dta


def _assert_within_search_resolution(result, expected, search_step_fraction=0.1):
    # Sampling a subset of the candidates can only overestimate gamma, by at
    # most one search step in distance, which is search_step_fraction in
    # gamma.
    assert np.all(result >= expected - 1e-12), (result, expected)
    assert np.all(result <= expected + search_step_fraction), (result, expected)


@pytest.mark.filterwarnings("ignore:.*outside the evaluation grid:UserWarning")
def test_search_samples_the_spatial_endpoint():
    # The ordinary 0.3 mm shells miss this narrow grid. The spatial endpoint
    # reaches the last evaluation point from x=-1, despite not being a step
    # multiple. Binary fractions keep the endpoint exactly representable.
    reference_x = np.array([-1.0, 1.0])
    evaluation_x = np.array([0.0625, 0.09375])
    result = pymedphys.gamma(
        reference_x,
        np.ones(2),
        evaluation_x,
        np.ones(2),
        3,
        3,
        interpolator="scipy",
    ).gamma

    expected = _exact_1d_gamma(reference_x, evaluation_x, 3)
    _assert_within_search_resolution(result, expected)


@pytest.mark.timeout(10)
@pytest.mark.filterwarnings("ignore:.*outside the evaluation grid:UserWarning")
@pytest.mark.parametrize("interpolator", ["pymedphys", "scipy"])
def test_every_point_finds_an_evaluation_grid_narrower_than_a_step(interpolator):
    # The grids' bounding intervals overlap, but the 0.3 mm shells miss the
    # narrow evaluation interval. This used to search forever, and then
    # excluded the points it could not reach as NaN.
    reference_x = np.array([-1.0, 0.0, 1.0])
    evaluation_x = np.array([0.04, 0.05])
    result = pymedphys.gamma(
        reference_x,
        np.ones(3),
        evaluation_x,
        np.ones(2),
        3,
        3,
        interpolator=interpolator,
    ).gamma

    _assert_within_search_resolution(
        result, _exact_1d_gamma(reference_x, evaluation_x, 3)
    )


@pytest.mark.timeout(10)
@pytest.mark.filterwarnings("ignore:.*outside the evaluation grid:UserWarning")
def test_far_disjoint_grids_skip_empty_search_shells():
    # A 0.01 mm step from zero would require 100 million empty iterations.
    result = pymedphys.gamma(
        np.array([0.0]),
        np.ones(1),
        np.array([1_000_000.0]),
        np.ones(1),
        3,
        0.1,
        interpolator="scipy",
    ).gamma
    np.testing.assert_allclose(result, [10_000_000])


@pytest.mark.parametrize("axis", [np.array([0, np.nan]), np.array([0, np.inf])])
def test_nonfinite_evaluation_axis_is_rejected(axis):
    with pytest.raises(ValueError, match="finite"):
        pymedphys.gamma(np.array([0.0, 1.0]), np.ones(2), axis, np.ones(2), 3, 3)


@pytest.mark.parametrize("interpolator", ["pymedphys", "scipy"])
@pytest.mark.parametrize(
    "coord", [np.array([-1e308, 1e308]), np.array([1e308, -1e308])]
)
def test_evaluation_coords_whose_spacing_overflows_are_rejected(coord, interpolator):
    # The spacing of these finite coordinates overflows float64 to infinity,
    # which passes the test for even spacing and gives a weight of 0, or NaN
    # near the top of the cell: gamma at 0 mm came out as 0 against a
    # reference dose of 20, where the evaluation dose is 60.
    with pytest.raises(ValueError, match="too large for float64"):
        pymedphys.gamma(
            np.array([0.0]),
            np.array([20.0]),
            coord,
            np.array([20.0, 100.0]),
            1,
            1,
            normalisation_dose=100,
            gamma_cap=2,
            interpolator=interpolator,
        )


def test_nonfinite_reference_axis_is_rejected():
    with pytest.raises(ValueError, match="Reference axis.*finite"):
        pymedphys.gamma(
            np.array([0.0, np.nan]), np.ones(2), np.array([0.0, 1.0]), np.ones(2), 3, 3
        )


def test_scipy_interpolator_is_reused_within_each_calculation(monkeypatch):
    original = scipy.interpolate.RegularGridInterpolator
    instances = []

    class TrackingInterpolator:
        def __init__(self, *args, **kwargs):
            self.interpolate = original(*args, **kwargs)
            self.calls = 0
            instances.append(self)

        def __call__(self, points):
            self.calls += 1
            return self.interpolate(points)

    monkeypatch.setattr(
        scipy.interpolate, "RegularGridInterpolator", TrackingInterpolator
    )
    # Uneven, descending axes exercise the reordering of the grid and the
    # automatic choice of the SciPy interpolator.
    axis = np.array([2.0, 0.8, 0.0])
    for evaluation_dose in (0.9, 0.94):
        result = pymedphys.gamma(
            axis, np.ones(3), axis, np.full(3, evaluation_dose), 3, 3
        )
        assert result.settings.interpolator == "scipy"
        np.testing.assert_allclose(result.gamma, (1 - evaluation_dose) / 0.03)

    assert len(instances) == 2
    assert all(instance.calls > 1 for instance in instances)


@pytest.mark.parametrize("dimensions", [1, 2, 3])
def test_custom_interpolator_reuses_query_coordinates(dimensions, monkeypatch):
    # pylint: disable=protected-access
    # Preserve the analytical value and coordinate order while checking that
    # a potentially large shell/chunk query array is not copied.
    axis = np.array([0.0, 1.0, 2.0])
    axes = (axis,) * dimensions
    values = sum(np.meshgrid(*axes, indexing="ij"))
    options = shell.GammaInternalFixedOptions.from_user_inputs(
        axes, values, axes, values, 3, 3
    )
    references = np.tile([0.5, 1.0], (dimensions, 1))
    shifts = np.tile([-0.25, 0.0, 0.25], (dimensions, 1))
    points = shell.add_shells_to_ref_coords(references, shifts)
    original = shell._interp_validated

    def check_view(*args, **kwargs):
        assert np.shares_memory(kwargs["points_interp"], points)
        return original(*args, **kwargs)

    monkeypatch.setattr(shell, "_interp_validated", check_view)
    result = shell._run_custom_interp(options, points)
    np.testing.assert_allclose(result, points.sum(axis=-1))
