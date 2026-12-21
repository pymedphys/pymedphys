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


"""Gamma compares physical locations independently of either grid's layout."""

import sys
import itertools

from pymedphys._imports import numpy as np
from pymedphys._imports import pytest

import pymedphys
from pymedphys._gamma.calculate import _working_arrays
from pymedphys._gamma.implementation import shell


def _case():
    coords = {"z": [1.0, 3.0], "y": [-4.0, -1.0, 2.0], "x": [0.0, 1.0, 2.0, 3.0]}
    z, y, x = np.meshgrid(*coords.values(), indexing="ij")
    ref = 100 + 2 * x + y + z * x
    evaluation = ref + 2 * y + x
    return pymedphys.Grid(ref, coords), pymedphys.Grid(evaluation, coords)


def _rearrange(grid, order, reversed_dims):
    coords = grid.coords
    index = tuple(
        slice(None, None, -1) if name in reversed_dims else slice(None)
        for name in grid.dims
    )
    changed = pymedphys.Grid(
        grid.values[index],
        {
            name: coords[name][selection]
            for name, selection in zip(grid.dims, index, strict=True)
        },
    )
    return changed.transpose(*order)


@pytest.mark.parametrize("order", tuple(itertools.permutations(("z", "y", "x"))))
@pytest.mark.parametrize("flips", tuple(itertools.product((False, True), repeat=3)))
def test_working_arrays_are_independent_of_physical_grid_layout(order, flips):
    reference, evaluation = _case()
    reversed_dims = {
        name for name, flip in zip(reference.dims, flips, strict=True) if flip
    }

    for original in (reference, evaluation):
        rearranged = _rearrange(original, order, reversed_dims)
        coords, values, _ = _working_arrays(rearranged, original.dims)
        for actual, expected in zip(coords, original.coords.values(), strict=True):
            np.testing.assert_array_equal(actual, expected)
        np.testing.assert_array_equal(values, original.values)


@pytest.mark.parametrize("interpolator", ["pymedphys", "scipy"])
def test_pass_threshold_does_not_depend_on_either_grid_layout(interpolator):
    x = np.arange(-2.0, 3.0)
    y = x.copy()
    values = np.broadcast_to(102.235 - 2 * x[:, None], (5, 5))
    reference = pymedphys.Grid([[100.0]], {"x": [0.0], "y": [0.0]})
    evaluation = pymedphys.Grid(values, {"x": x, "y": y})

    for ref, eval_ in itertools.product(
        (reference, reference.transpose("y", "x")),
        (evaluation, _rearrange(evaluation, ("y", "x"), {"x", "y"})),
    ):
        result = pymedphys.gamma(ref, eval_, 1, 1, interpolator=interpolator)

        assert result.dims == ref.dims
        assert result.values[0, 0] == pytest.approx(1.000764, abs=5e-7)
        assert result.passed == 0


@pytest.mark.parametrize("interpolator", ["pymedphys", "scipy"])
def test_seed_selects_the_same_physical_points_for_both_layouts(interpolator):
    reference, evaluation = _case()
    expected = np.zeros(reference.values.size, dtype=bool)
    expected[np.random.default_rng(7).permutation(expected.size)[:9]] = True
    kwargs = {"random_subset": 9, "random_state": 7, "interpolator": interpolator}

    baseline = pymedphys.gamma(reference, evaluation, [3, 2], 2, **kwargs)
    rearranged_ref = _rearrange(reference, ("x", "z", "y"), {"z", "y"})
    rearranged_eval = _rearrange(evaluation, ("y", "x", "z"), {"x"})
    results = pymedphys.gamma(rearranged_ref, rearranged_eval, [3, 2], 2, **kwargs)

    for source, result in zip(baseline, results, strict=True):
        assert result.dims == rearranged_ref.dims
        assert result.settings.eligible == reference.values.size
        assert result.analysed == 9
        np.testing.assert_array_equal(
            np.isfinite(source.values), expected.reshape(reference.values.shape)
        )
        reordered = result.transpose(*reference.dims).values[::-1, ::-1, :]
        np.testing.assert_array_equal(reordered, source.values)


def test_gamma_checks_dimension_names_and_coordinate_systems():
    reference = pymedphys.Grid([1.0, 2.0], {"x": [0.0, 1.0]})
    same_system = reference.with_coordinate_system("DICOM patient")
    another_system = reference.with_coordinate_system("IEC fixed")
    wrong_dimension = pymedphys.Grid([1.0, 2.0], {"y": [0.0, 1.0]})

    with pytest.raises(ValueError, match="same dimension names"):
        pymedphys.gamma(reference, wrong_dimension, 3, 2)
    for evaluation in (reference, another_system):
        with pytest.raises(ValueError, match="same coordinate system"):
            pymedphys.gamma(same_system, evaluation, 3, 2)
    result = pymedphys.gamma(same_system, same_system, 3, 2)
    assert result.coordinate_system == "DICOM patient"


def test_a_selected_point_without_gamma_is_an_error(monkeypatch):
    grid = pymedphys.Grid([1.0, 2.0], {"x": [0.0, 1.0]})
    monkeypatch.setattr(
        shell, "gamma_loop", lambda options: np.array([[[0.0]], [[np.inf]]])
    )

    with pytest.raises(RuntimeError, match="every selected reference point"):
        pymedphys.gamma(grid, grid, 3, 2)


@pytest.mark.parametrize("interpolator", ["pymedphys", "scipy"])
def test_gamma_keeps_the_separation_of_selected_planes(interpolator):
    volume = pymedphys.Grid(
        np.full((2, 3, 4), 100.0), {"z": [300, 310], "y": [2, 4, 6], "x": [5, 6, 7, 8]}
    )
    first = volume.isel(z=0).transpose("x", "y").isel(x=slice(None, None, -1))
    second = volume.isel(z=1)
    with pytest.warns(UserWarning, match="outside the evaluation grid"):
        result = pymedphys.gamma(first, second, 3, 2, interpolator=interpolator)
    # Identical dose everywhere. The only contribution is 10 mm / 2 mm.
    np.testing.assert_allclose(result.values, 5.0)
    assert result.dims == first.dims
    assert result.fixed_coords == {"z": 300}
    assert result.counts.analysed == result.settings.eligible == 12
    line = result.isel(y=1)
    assert line.counts.analysed == 4
    assert line.counts.passed == 0
    assert line.settings == result.settings
    assert line.with_values(line.values).__class__ is pymedphys.Grid
    coincident = pymedphys.gamma(
        first.drop_fixed("z"), second.drop_fixed("z"), 3, 2, interpolator=interpolator
    )
    np.testing.assert_array_equal(coincident.values, 0)
    point = first.isel(x=2, y=1)
    on_volume = pymedphys.gamma(point, volume, 3, 2, interpolator=interpolator)
    assert on_volume.values.shape == ()
    assert on_volume.values.item() == 0
    assert on_volume.fixed_coords == point.fixed_coords


def test_numpy_boolean_options_become_python_booleans():
    ref, evaluation = _case()
    result = pymedphys.gamma(
        ref,
        evaluation,
        3,
        2,
        skip_once_passed=np.bool_(False),
        exclude_nan_reference=np.bool_(True),
    )
    assert result.settings.skip_once_passed is False
    assert result.settings.exclude_nan_reference is True


@pytest.mark.parametrize("interpolator", [None, "scipy"])
def test_scipy_pass_counts_are_layout_independent_at_threshold(interpolator):
    points = np.r_[np.arange(-20.0, 20.0), 20.5]
    samples = np.arange(-20.0, 20.0) + 0.1
    reference = pymedphys.Grid(np.full((40, 40), 100.0), {"y": samples, "x": samples})
    results = []
    for names in ("yx", "xy"):
        # Independent C arrays exercise both a contiguous input and a copy.
        field = np.full((41, 41), 103.0)
        evaluation = pymedphys.Grid(field, {name: points for name in names})
        options = {} if interpolator is None else {"interpolator": interpolator}
        result = pymedphys.gamma(reference, evaluation, 3, 2, **options)
        assert field.flags.writeable
        assert result.settings.interpolator == "scipy"
        np.testing.assert_allclose(result.values, 1, rtol=0, atol=3e-14)
        results.append(result)
    np.testing.assert_array_equal(results[0].values, results[1].values)
    assert results[0].counts == results[1].counts


@pytest.mark.parametrize("slope,expected", [(-4, 0.60324643), (4, 1.176)])
def test_narrow_field_example_uses_physical_search_order(slope, expected):
    reference = pymedphys.Grid([[100.0]], {"y": [0.0], "x": [0.0]})
    y = np.arange(-2.0, 3.0)
    field = np.broadcast_to(102.3375 + slope * y[:, None], (5, 2))
    grid = pymedphys.Grid(field, {"y": y, "x": [-0.01, 0.01]})
    for evaluation in (grid, grid.transpose("x", "y")):
        result = pymedphys.gamma(reference, evaluation, 1, 1)
        assert result.values.item() == pytest.approx(expected, abs=0.0005)


def test_gamma_statistics_count_only_the_current_samples_and_discard_result_state():
    grid = pymedphys.Grid(
        [[0.0, 9.0, 8.0], [7.0, 6.0, 5.0]], {"y": [1, 2], "x": [1, 2, 3]}
    )
    # The evaluation field is constant, so the optimum is at zero distance.
    evaluation = grid.with_values(np.full(grid.shape, 10.0))
    result = pymedphys.gamma(grid, evaluation, 10, 2, normalisation_dose=10)
    np.testing.assert_allclose(result.values, [[np.nan, 1, 2], [3, 4, 5]])
    with pytest.warns(UserWarning, match="1 of 6"):
        assert result.mean() == pytest.approx(3)
    assert result.sel(y=1).counts.analysed == 2
    assert result.max_point(skipna=True).settings == result.settings
    assert result.mean(dim="y", skipna=True).__class__ is pymedphys.Grid
    early = pymedphys.gamma(grid, grid, 3, 2, skip_once_passed=True)
    with pytest.warns(UserWarning, match="skip_once_passed") as caught:
        early.mean()
    assert len(caught) == 1
    capped = pymedphys.gamma(
        grid, grid.with_values(grid.values + 20), 3, 2, gamma_cap=2
    )
    with pytest.warns(UserWarning, match="gamma_cap"):
        assert capped.max(skipna=True) == 2


def test_interpolation_does_not_invent_gamma_counts():
    reference, evaluation = _case()
    result = pymedphys.gamma(reference, evaluation, 3, 2, interpolator="scipy")
    assert result.interp(z=2).__class__ is pymedphys.Grid
    assert result.resample_like(reference).__class__ is pymedphys.Grid


@pytest.mark.parametrize(
    "uneven, backend", [(False, "pymedphys"), (False, "scipy"), (True, "scipy")]
)
@pytest.mark.parametrize(
    "value", [np.nextafter(103.0, 0), 103.0, np.nextafter(103.0, np.inf)]
)
def test_constant_cell_threshold(uneven, backend, value):
    # Every zero-radius sample is inside the plateau. The only differing
    # row has even higher dose, so a search cannot improve on that sample.
    coords = np.r_[
        np.arange(-20.0, 20.0), 20.5 if uneven else 20.0, 22.0 if uneven else 21.0
    ]
    ref_points = np.arange(-20.0, 20.0) + 0.1
    reference = pymedphys.Grid(
        np.full((40, 40), 100.0), {"y": ref_points, "x": ref_points}
    )
    values = np.full((42, 42), value, order="F")
    values[-1] = 110.0
    grid = pymedphys.Grid(values, {"y": coords, "x": coords})
    for evaluation in (grid, grid.transpose("x", "y").isel(x=slice(None, None, -1))):
        result = pymedphys.gamma(reference, evaluation, 3, 2, interpolator=backend)
        assert result.analysed == 1600
        assert result.passed == (1600 if value <= 103 else 0)
        if value == 103:
            np.testing.assert_array_equal(result.values, 1.0)


@pytest.mark.parametrize("dtype", [np.float16, np.float32, np.float64])
def test_seven_percent_is_inclusive(dtype):
    doses = np.array(
        [np.nextafter(dtype(7), dtype(0)), 7, np.nextafter(dtype(7), dtype(8)), 100],
        dtype=dtype,
    )
    reference = pymedphys.Grid(doses, {"x": np.arange(4.0)})
    result = pymedphys.gamma(reference, reference, 3, 1, lower_dose_cutoff_percent=7)
    assert result.settings.lower_dose_cutoff == 7
    assert result.settings.eligible == result.analysed == 3
    np.testing.assert_equal(result.values, [np.nan, 0, 0, 0])


@pytest.mark.parametrize("dose", [sys.float_info.max, np.nextafter(0.0, 1.0)])
def test_full_scale_cutoff_at_limits(dose):
    grid = pymedphys.Grid([dose], {"x": [0]})
    result = pymedphys.gamma(grid, grid, 3, 1, lower_dose_cutoff_percent=100)
    assert result.settings.lower_dose_cutoff == dose
    assert result.passed == 1


def test_search_step_must_advance():
    grid = pymedphys.Grid([100.0, 100.0], {"x": [0, 2]})
    with pytest.raises(ValueError, match="search_step_fraction"):
        pymedphys.gamma(grid, grid, 3, 1, search_step_fraction=1e-17)
