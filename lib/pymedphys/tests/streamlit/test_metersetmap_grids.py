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


"""The MetersetMap app caches named grids and their gamma results."""

import importlib

from pymedphys._imports import numpy as np
from pymedphys._imports import pytest

import pymedphys


def _fixed_field(mu):
    return pymedphys.Delivery(
        (0.0, mu),
        (0.0, 0.0),
        (0.0, 0.0),
        [[(5.0, 5.0)] * 80] * 2,
        [(5.0, 5.0)] * 2,
    )


def test_named_grid_batch_arithmetic_and_gamma_cache(monkeypatch):
    pytest.importorskip("streamlit")
    from pymedphys._streamlit.apps.metersetmap.main import (
        _cached_metersetmap,
        calculate_batch_metersetmap,
        calculate_gamma,
        calculate_metersetmap,
    )

    first, second = _fixed_field(10.0), _fixed_field(20.0)
    _cached_metersetmap.clear()
    calculate_gamma.clear()
    try:
        reference = calculate_batch_metersetmap([first, second])
        first_map = calculate_metersetmap(first)
        second_map = calculate_metersetmap(second)
        np.testing.assert_array_equal(
            reference.values, first_map.values + second_map.values
        )
        assert reference.dims == ("jaw", "mlc")

        calls = []
        gamma = pymedphys.gamma

        def record_call(*args, **kwargs):
            calls.append(args)
            return gamma(*args, **kwargs)

        monkeypatch.setattr(pymedphys, "gamma", record_call)
        config = {
            "dose_criterion_percent": 3,
            "distance_criterion_mm": 2,
            "interpolator": "scipy",
        }
        result = calculate_gamma(reference, reference, config)
        repeated = calculate_gamma(
            calculate_batch_metersetmap([first, second]), reference, config
        )
        assert isinstance(repeated, pymedphys.GammaGrid)
        assert len(calls) == 1
        assert result.percent_passed == 100
        np.testing.assert_array_equal(result.values, repeated.values)
        assert result.settings == repeated.settings

        changed = pymedphys.Grid(reference.values * 1.1, reference.coords)
        calculate_gamma(reference, changed, config)
        assert len(calls) == 2
    finally:
        calculate_gamma.clear()
        _cached_metersetmap.clear()


def test_batch_aligns_reversed_grids_and_refuses_shifted_grids(monkeypatch):
    pytest.importorskip("streamlit")
    main = importlib.import_module("pymedphys._streamlit.apps.metersetmap.main")

    first = pymedphys.Grid(
        np.arange(6).reshape(2, 3), {"jaw": [-1, 1], "mlc": [2, 4, 6]}
    )
    other = first.transpose("mlc", "jaw").isel(mlc=slice(None, None, -1))
    monkeypatch.setattr(main, "calculate_metersetmap", lambda grid: grid)
    total = main.calculate_batch_metersetmap([first, other])
    np.testing.assert_array_equal(total.values, 2 * first.values)
    shifted = pymedphys.Grid(first.values, {**first.coords, "jaw": [0, 2]})
    with pytest.raises(ValueError, match="jaw"):
        main.calculate_batch_metersetmap([first, shifted])


def test_no_points_analysed_has_no_pass_rate_or_histogram(monkeypatch):
    pytest.importorskip("streamlit")
    main = importlib.import_module("pymedphys._streamlit.apps.metersetmap.main")

    grid = pymedphys.Grid([5.0, 4.0], {"x": [1, 2]})
    with pytest.warns(UserWarning, match="No reference point"):
        result = pymedphys.gamma(grid, grid, 3, 2, random_subset=0)
    assert main.gamma_statistics(result) == "No points analysed"
    monkeypatch.setattr(
        main.plt, "hist", lambda *a, **kw: pytest.fail("empty histogram")
    )
    assert "No points analysed" in main.gamma_summary(result)
    assert "Passed" not in main.gamma_summary(result)
    assert "Random subset requested 0" in main.gamma_summary(result)
    monkeypatch.setattr(main.plt, "title", lambda *a, **kw: None)
    main.plot_gamma_hist(result)


def test_report_identifies_sample_and_clipped_gamma_values(tmp_path):
    pytest.importorskip("streamlit")
    main = importlib.import_module("pymedphys._streamlit.apps.metersetmap.main")

    reference = pymedphys.Grid(
        np.full((2, 3), 100.0), {"jaw": [1, 2], "mlc": [-2, -1, 0]}
    )
    evaluation = reference.with_values(np.full(reference.shape, 120.0))
    # At each sampled point the minimum is 20 MU / (2% of 100 MU) = 10.
    result = pymedphys.gamma(
        reference, evaluation, 2, 1, gamma_cap=5, random_subset=3, random_state=17
    )

    summary = main.gamma_summary(result)
    assert "0 of 3 analysed points" in summary
    assert "6 eligible points" in summary
    assert "Cutoff 20 MU (20% of 100 MU)" in summary
    assert "Gamma capped at 5" in summary
    assert "Reported gamma maximum 5.00" in summary
    assert "Random subset requested 3 (seed 17)" in summary

    # The PNG and PDF share this figure with the on-screen report.
    figure = main.plot_and_save_results(reference, evaluation, result, tmp_path)
    try:
        assert summary in [ax.get_title() for ax in figure.axes]
    finally:
        main.plt.close(figure)


def test_early_stopping_reports_counts_without_mean_or_maximum():
    pytest.importorskip("streamlit")
    main = importlib.import_module("pymedphys._streamlit.apps.metersetmap.main")

    grid = pymedphys.Grid([5.0, 4.0], {"x": [1, 2]})
    result = pymedphys.gamma(grid, grid, 3, 2, skip_once_passed=True)
    summary = main.gamma_summary(result)
    assert "2 of 2 analysed points" in summary
    assert "No gamma cap" in summary
    assert "upper bounds" in summary
    assert "mean" not in summary
    assert "maximum" not in summary


@pytest.mark.parametrize("reverse", [False, True])
def test_equal_python_hashes_do_not_substitute_an_aperture(reverse):
    pytest.importorskip("streamlit")
    app = importlib.import_module("pymedphys._streamlit.apps.metersetmap.main")
    # A 10 mm jaw by 4 or 3 mm opening, exposed to 10 MU.
    fields = [
        pymedphys.Delivery(
            (0.0, 10.0), (0.0, 0.0), (0.0, 0.0), [[(a, 5.0)] * 80] * 2, [(5.0, 5.0)] * 2
        )
        for a in (-1.0, -2.0)
    ]
    assert hash(fields[0]) == hash(fields[1])
    if reverse:
        fields.reverse()
    from pymedphys._streamlit.apps.metersetmap.main import _cached_metersetmap

    _cached_metersetmap.clear()
    direct = [
        d.metersetmap_grid(
            max_leaf_gap=410, spacing=1, leaf_pair_widths=app.LEAF_PAIR_WIDTHS
        )
        for d in fields
    ]
    expected = [300, 400] if reverse else [400, 300]
    assert [g.values.sum() for g in direct] == expected
    for _ in range(2):
        cached = [app.calculate_metersetmap(d) for d in fields]
        for grid, original in zip(cached, direct, strict=True):
            np.testing.assert_array_equal(grid.values, original.values)
        result = pymedphys.gamma(*cached, 3, 0.5, gamma_cap=2)
        assert (result.passed, result.analysed) == ((32, 40) if reverse else (30, 50))


def test_cache_includes_geometry_and_every_grid_value(monkeypatch):
    pytest.importorskip("streamlit")
    app = importlib.import_module("pymedphys._streamlit.apps.metersetmap.main")
    field = _fixed_field(5.0)
    first = app.calculate_metersetmap(field)
    monkeypatch.setattr(app, "MAX_LEAF_GAP", 400)
    assert app.calculate_metersetmap(field).shape != first.shape

    from pymedphys._streamlit.apps.metersetmap.main import _grid_key

    coords = {"x": np.arange(200_000.0)}
    a = pymedphys.Grid(np.ones(200_000), coords)
    b = a.with_values(a.values.copy())
    changed = a.values.copy()
    changed[427] = 0
    c = a.with_values(changed)
    assert _grid_key(a) == _grid_key(b)
    assert _grid_key(a) != _grid_key(c)
