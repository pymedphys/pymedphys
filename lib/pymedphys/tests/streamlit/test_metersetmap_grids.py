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
    assert "Search step 0.1 × distance criterion" in summary
    assert "Reported gamma maximum 5.00" in summary
    assert "Random subset requested 3 (seed 17)" in summary

    # The PNG and PDF share this figure with the on-screen report.
    figure = main.plot_and_save_results(reference, evaluation, result, tmp_path)
    try:
        assert summary in [ax.get_title() for ax in figure.axes]
    finally:
        main.plt.close(figure)


@pytest.mark.parametrize(
    "criterion, passed",
    [
        ("1.999999", 0),
        ("1.9999999999999998", 0),
        ("2", 6),
        ("2.0000000000000004", 6),
        ("2.5", 6),
    ],
)
def test_report_pass_boundary(criterion, passed):
    pytest.importorskip("streamlit")
    main = importlib.import_module("pymedphys._streamlit.apps.metersetmap.main")
    reference = pymedphys.Grid(
        np.full((2, 3), 100.0), {"jaw": [1, 2], "mlc": [-2, -1, 0]}
    )
    evaluation = reference.with_values(reference.values + 2)
    # Everywhere the closest evaluation point is coincident, so gamma is
    # 2 MU divided by the criterion in MU. Equality passes.
    result = pymedphys.gamma(reference, evaluation, float(criterion), 1)
    assert result.counts.passed == passed
    summary = main.gamma_summary(result)
    assert f"Global Gamma ({criterion}% MU / 1 mm, 20% MU cutoff)" in summary
    assert f"{passed} of 6 analysed points" in summary


@pytest.mark.parametrize(
    "normalisation, percent, cutoff, eligible",
    [
        ("100", "20", "20", 6),
        ("100.00001", "20", "20.000002000000002", 2),
        ("100", "19.999999999999996", "19.999999999999996", 6),
        ("100", "20.000000000000004", "20.000000000000004", 2),
    ],
)
def test_report_eligibility_boundary(normalisation, percent, cutoff, eligible):
    pytest.importorskip("streamlit")
    main = importlib.import_module("pymedphys._streamlit.apps.metersetmap.main")
    grid = pymedphys.Grid([[20, 20, 100]] * 2, {"jaw": [1, 2], "mlc": [-2, -1, 0]})
    result = pymedphys.gamma(
        grid,
        grid,
        2,
        1,
        lower_dose_cutoff_percent=float(percent),
        normalisation_dose=float(normalisation),
    )
    # Only the two 100 MU points remain above a cutoff just over 20 MU.
    # The absolute threshold rounds upwards to the next float if necessary.
    expected = np.zeros((2, 3))
    if eligible == 2:
        expected[:, :2] = np.nan
    np.testing.assert_array_equal(result.values, expected)
    summary = main.gamma_summary(result)
    assert f"{percent}% MU cutoff" in summary
    assert f"Cutoff {cutoff} MU ({percent}% of {normalisation} MU)" in summary
    assert f"{eligible} of {eligible} analysed points" in summary
    assert f"{eligible} eligible points" in summary


def _run_report(tmp_path, monkeypatch, reference, evaluation, settings):
    pytest.importorskip("streamlit")
    main = importlib.import_module("pymedphys._streamlit.apps.metersetmap.main")
    maps = iter((reference, evaluation))
    messages, figures, downloads = [], [], []
    monkeypatch.setattr(
        main, "calculate_batch_metersetmap", lambda deliveries: next(maps)
    )
    monkeypatch.setattr(main.st, "write", messages.append)
    monkeypatch.setattr(main.st, "pyplot", figures.append)
    monkeypatch.setattr(
        main.st, "download_button", lambda label, data, **kw: downloads.append(data)
    )
    field = dict(
        deliveries=[], patient_id="synthetic", patient_name="Test", identifier="field"
    )
    main.run_calculation(field, field, settings, tmp_path / "pdf", tmp_path / "png")
    pdf = next(tmp_path.glob("pdf/*.pdf")).read_bytes()
    assert pdf.startswith(b"%PDF") and downloads == [pdf]
    assert next(tmp_path.glob("png/*/report.png")).stat().st_size

    (figure,) = figures
    (summary,) = [m for m in messages if "Global Gamma" in m]
    assert summary.replace("  \n", "\n") in [ax.get_title() for ax in figure.axes]
    return summary, figure


@pytest.mark.parametrize("step, passed", [(0.1, 4), (0.01, 6)])
def test_report_search_step(tmp_path, monkeypatch, step, passed):
    # The outer rows keep the six eligible points away from the jaw edges.
    # At x=0, gamma² = x² + (1.504 - 1.125x)² along the evaluation row.
    # It exceeds 1 at 0.7 and 0.8 mm, but falls below 1 at 0.75 mm.
    reference = pymedphys.Grid(
        [[0] * 3, [100] * 3, [100] * 3, [0] * 3],
        {"jaw": [0, 1, 2, 3], "mlc": [0, 1, 2]},
    )
    evaluation = reference.with_values(np.array([[101.504, 100.379, 99.254]] * 4))
    settings = dict(
        dose_criterion_percent=1,
        distance_criterion_mm=1,
        interpolator="scipy",
        search_step_fraction=step,
    )
    summary, _ = _run_report(tmp_path, monkeypatch, reference, evaluation, settings)
    assert f"{passed} of 6 analysed points" in summary
    assert f"Search step {step} × distance criterion" in summary


def test_precise_settings_on_screen_and_in_saved_figure(tmp_path, monkeypatch):
    grid = pymedphys.Grid([[20, 20, 100]] * 2, {"jaw": [1, 2], "mlc": [-2, -1, 0]})
    settings = dict(
        dose_criterion_percent=1.9999999999999998,
        distance_criterion_mm=1.0000000000000002,
        lower_dose_cutoff_percent=20.000000000000004,
        normalisation_dose=100.00000000000001,
        gamma_cap=1.0000000000000002,
        search_step_fraction=0.10000000000000002,
        random_subset=2,
        random_state=17,
        skip_once_passed=True,
    )
    summary, figure = _run_report(tmp_path, monkeypatch, grid, grid, settings)
    figure.canvas.draw()
    titles = {ax.get_title(): ax.title for ax in figure.axes if ax.get_title()}
    histogram = titles[summary.replace("  \n", "\n")]
    (panel,) = [
        title
        for text, title in titles.items()
        if text.startswith("Global Gamma") and title is not histogram
    ]
    description = (
        "Global Gamma (1.9999999999999998% MU / 1.0000000000000002 mm, "
        "20.000000000000004% MU cutoff)"
    )
    assert description in " ".join(summary.split())
    assert description == " ".join(panel.get_text().split())
    assert (
        "Cutoff 20.000000000000007 MU (20.000000000000004% of 100.00000000000001 MU)"
        in summary
    )
    assert "Gamma capped at 1.0000000000000002" in summary
    assert "Search step 0.10000000000000002 × distance criterion" in summary
    assert "Random subset requested 2 (seed 17)" in summary
    assert "upper bounds" in summary
    for title in (histogram, panel):
        bounds = title.get_window_extent()
        assert 0 <= bounds.xmin < bounds.xmax <= figure.bbox.width
        assert 0 <= bounds.ymin < bounds.ymax <= figure.bbox.height
    assert panel.get_window_extent().xmin > figure.bbox.width / 2
    (header,) = [
        text
        for ax in figure.axes
        for text in ax.texts
        if "Patient Name" in text.get_text()
    ]
    assert histogram.get_window_extent().ymax < header.get_window_extent().ymin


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


def test_histogram_and_labels_around_rounding_boundaries(tmp_path):
    pytest.importorskip("streamlit")
    main = importlib.import_module("pymedphys._streamlit.apps.metersetmap.main")
    reference = pymedphys.Grid(
        np.full((2, 3), 100.0), {"jaw": [1, 2], "mlc": [-2, -1, 0]}
    )
    evaluation = reference.with_values(reference.values + 3)
    cap = float(np.nextafter(1.0, 2.0))
    result = pymedphys.gamma(reference, evaluation, 2, 1, gamma_cap=cap)
    assert result.counts.passed == 0
    summary = main.gamma_summary(result)
    assert f"Gamma capped at {cap}" in summary
    assert f"Reported gamma maximum {cap}" in summary
    figure = main.plot_and_save_results(reference, evaluation, result, tmp_path)
    try:
        assert summary in [ax.get_title() for ax in figure.axes]
    finally:
        main.plt.close(figure)


def test_failed_report_cannot_mix_two_results(tmp_path, monkeypatch):
    pytest.importorskip("streamlit")
    app = importlib.import_module("pymedphys._streamlit.apps.metersetmap.main")
    messages = []
    monkeypatch.setattr(app.st, "write", messages.append)
    monkeypatch.setattr(app.st, "pyplot", lambda fig: None)
    monkeypatch.setattr(app.st, "download_button", lambda *a, **kw: None)
    png, pdf = tmp_path / "png", tmp_path / "pdf"
    pdf.mkdir()

    def results(mu):
        delivery = pymedphys.Delivery(
            (0.0, mu),
            (0.0, 0.0),
            (0.0, 0.0),
            [[(10.8, 8.0)] * 80] * 2,
            [(3.0, 4.0)] * 2,
        )
        return {
            "deliveries": [delivery],
            "patient_id": "synthetic",
            "identifier": "field",
            "data_paths": [],
        }

    def run(total):
        app.run_calculation(
            results(100),
            results(total),
            dict(
                dose_criterion_percent=2,
                distance_criterion_mm=0.5,
                normalisation="local",
                lower_dose_cutoff_percent=20,
                gamma_cap=5,
            ),
            pdf,
            png,
        )

    def outputs():
        return {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}

    run(104)
    first = outputs()
    assert any("60 of 140" in str(message) for message in messages)
    run(100.03)
    assert any("140 of 140" in str(message) for message in messages)
    complete = outputs()
    assert all(complete[path] == content for path, content in first.items())
    assert len(list(png.iterdir())) == 2
    for directory in png.iterdir():
        assert {p.name for p in directory.iterdir()} == {
            "reference.png",
            "evaluation.png",
            "diff.png",
            "gamma.png",
            "report.png",
        }
        assert (pdf / f"{directory.name}.pdf").read_bytes().startswith(b"%PDF-")

    def fail(*args, **kwargs):
        raise RuntimeError("plot failed")

    monkeypatch.setattr(app, "plot_gamma_hist", fail)
    with pytest.raises(RuntimeError, match="plot failed"):
        run(101)
    assert outputs() == complete
    assert len(list(png.iterdir())) == 2


def test_comparing_report_images_uses_selected_records(tmp_path, monkeypatch):
    pytest.importorskip("streamlit")
    app = importlib.import_module("pymedphys._streamlit.apps.metersetmap.main")
    root = tmp_path / "png"
    for name in ("legacy", "comparison-test"):
        directory = root / name
        directory.mkdir(parents=True)
        (directory / "report.png").touch()
        for component in ("reference", "evaluation", "diff", "gamma"):
            data = np.zeros((3, 4), dtype=np.uint8)
            if name == "legacy" and component == "gamma":
                data[1, 2] = 1
            app.imageio.imwrite(directory / f"{component}.png", data)
    messages = []
    monkeypatch.setattr(app.st, "write", messages.append)
    monkeypatch.setattr(app.st.sidebar, "markdown", lambda *a: None)
    monkeypatch.setattr(
        app.st.sidebar, "selectbox", lambda label, items, **kw: items[-1]
    )
    monkeypatch.setattr(app.st.sidebar, "button", lambda label, disabled: not disabled)
    app.advanced_debugging(
        {"debug": {"baseline_directory": tmp_path}, "output": {"png_directory": root}}
    )
    assert len(messages) == 4
    assert messages[-1] == "gamma.png images agree: `False`"


def test_identical_fields_have_a_neutral_difference_image(tmp_path):
    pytest.importorskip("streamlit")
    app = importlib.import_module("pymedphys._streamlit.apps.metersetmap.main")
    grid = pymedphys.Grid(np.full((2, 3), 100.0), {"jaw": [1, 2], "mlc": [-2, -1, 0]})
    result = pymedphys.gamma(grid, grid, 2, 1)
    with np.errstate(divide="raise", invalid="raise"):
        figure = app.plot_and_save_results(grid, grid, result, tmp_path)
    try:
        # The greyscale conversion rounds down halfway between 0 and 255.
        assert (app.imageio.imread(tmp_path / "diff.png") == 127).all()
    finally:
        app.plt.close(figure)
