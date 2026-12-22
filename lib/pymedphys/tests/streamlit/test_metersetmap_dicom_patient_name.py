# Copyright (C) 2026 Matthew Jennings
# Copyright (C) 2026 Marchant Van der Walt

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""A DICOM RT Plan loads in MetersetMap whatever its Person Name groups are.

DICOM PS3.5 Section 6.2.1.2 and Table 6.2-1 allow any component group of a
Person Name, including the alphabetic one, to be absent, and any component to be
empty. The plans here are synthetic.
"""

import io
from unittest.mock import Mock

import pytest

from pymedphys._imports import PILImage, matplotlib, pypdfium2
from pymedphys._imports import numpy as np

from pymedphys._streamlit.apps.metersetmap import _config, _dicom
from pymedphys._streamlit.apps.metersetmap.main import run_calculation
from pymedphys._streamlit.utilities import misc as st_misc

from .test_metersetmap import open_field_plan


def _import_plan(tmp_path, monkeypatch, patient_name, method):
    ui = Mock()
    ui.radio.return_value = method
    monkeypatch.setattr(_dicom, "st", ui)
    plan = open_field_plan(patient_name)
    if method == "File upload":
        ui.file_uploader.return_value = io.BytesIO(plan)
    else:
        (tmp_path / "SYNTHETIC_plan.dcm").write_bytes(plan)
        ui.text_input.return_value = "SYNTHETIC"
        monkeypatch.setattr(st_misc, "site_picker", lambda *a, **kw: "test")
        monkeypatch.setattr(
            _config, "get_dicom_export_locations", lambda _: {"test": tmp_path}
        )
    result = _dicom.dicom_input_method({})
    ui.write.assert_any_call(f"Patient Name: `{result['patient_name']}`")
    assert result["patient_id"] == "SYNTHETIC"
    (delivery,) = result["deliveries"]
    assert list(delivery.mu) == [0, 100]
    return result


@pytest.mark.usefixtures("pydicom_behaviour")
@pytest.mark.parametrize(
    "method", ["File upload", "Search Monaco file export location"]
)
@pytest.mark.parametrize(
    "patient_name, expected_label",
    [
        ("Yamada^Tarou=山田^太郎=やまだ^たろう", "YAMADA, Tarou"),
        ("=山田^太郎=やまだ^たろう", "山田, 太郎"),
        ("=山田=^^ミドル", "山田"),
        ("^^Middle=^^ミドル", "(no patient name)"),
        ("Part, Two=Alias^Test", "PART, TWO"),
        ("Sample=山田^太郎", "SAMPLE"),
        ("Sample^^Middle=山田^太郎", "SAMPLE, "),
        ("", "(no patient name)"),
    ],
)
def test_plan_reaches_delivery_extraction(
    tmp_path, monkeypatch, method, patient_name, expected_label
):
    result = _import_plan(tmp_path, monkeypatch, patient_name, method)
    assert result["patient_name"] == expected_label


def _save_report(directory, plan, expected):
    settings = {
        "dose_criterion_percent": 3,
        "distance_criterion_mm": 2,
        "interpolator": "scipy",
    }
    run_calculation(plan, plan, settings, directory, directory)
    (pdf_path,) = directory.glob("comparison-*.pdf")
    images = pdf_path.with_suffix("")
    with PILImage.open(images / "report.png") as png:
        png_pixels = np.asarray(png.convert("L"))
    with pypdfium2.PdfDocument(pdf_path) as pdf:
        page = pdf[0]
        text = " ".join(page.get_textpage().get_text_bounded().split())
        assert f"Patient ID: SYNTHETIC Patient Name: {expected} Reference:" in text
        pdf_pixels = np.asarray(page.render().to_pil().convert("L"))

    # Only the header has the name. Exclude the unique comparison ID in the footer.
    headers = [pixels[: len(pixels) // 8] for pixels in (png_pixels, pdf_pixels)]
    results = [
        (images / f"{name}.png").read_bytes()
        for name in ("reference", "evaluation", "diff", "gamma")
    ]
    return headers, results


@pytest.mark.filterwarnings("error:Glyph .* missing from font")
def test_readable_surnames_in_saved_reports(tmp_path, monkeypatch):
    # Use the default Matplotlib font. Distinct strings can produce identical
    # missing-glyph boxes. Compare both rendered headers with ASCII controls.
    for widget in ("write", "pyplot", "download_button"):
        monkeypatch.setattr(_dicom.st, widget, Mock())
    reports = []
    with matplotlib.rc_context({"font.family": "DejaVu Sans"}):
        for index, (name, expected, method) in enumerate(
            [
                ("Yamada=山田^太郎", "YAMADA", "File upload"),
                (
                    "Takahashi=高橋^次郎",
                    "TAKAHASHI",
                    "Search Monaco file export location",
                ),
            ]
        ):
            plan = _import_plan(tmp_path, monkeypatch, name, method)
            report = _save_report(tmp_path / f"plan-{index}", plan, expected)
            control = dict(plan, patient_name=expected)
            headers, _ = _save_report(tmp_path / f"control-{index}", control, expected)
            for actual, reference in zip(report[0], headers):
                np.testing.assert_array_equal(actual, reference)
            reports.append(report)

    (first_headers, first_results), (second_headers, second_results) = reports
    for first, second in zip(first_headers, second_headers):
        assert not np.array_equal(first, second)
    assert first_results == second_results


@pytest.mark.filterwarnings("error:Glyph .* missing from font")
@pytest.mark.parametrize(
    "raw, label, expected",
    [
        ("=\U00020000^Test", "\U00020000, Test", "(name unavailable in report font)"),
        ("==Part, Two^Test", "PART, TWO, Test", "PART, TWO, Test"),
        ("Test$X$=Other^Example", "TEST$X$", "TEST$X$"),
    ],
)
def test_report_shows_the_whole_name_or_a_notice(
    tmp_path, monkeypatch, raw, label, expected
):
    # U+20000 is a CJK ideograph outside DejaVu Sans. The app can still
    # show it using the browser's fonts. The report must be unambiguous.
    for widget in ("write", "pyplot", "download_button"):
        monkeypatch.setattr(_dicom.st, widget, Mock())
    with matplotlib.rc_context({"font.family": "DejaVu Sans"}):
        plan = _import_plan(tmp_path, monkeypatch, raw, "File upload")
        assert plan["patient_name"] == label
        headers, results = _save_report(tmp_path / "plan", plan, expected)
        control = dict(plan, patient_name=expected, patient_name_from_dicom=False)
        reference, baseline = _save_report(tmp_path / "control", control, expected)
        for actual, wanted in zip(headers, reference):
            np.testing.assert_array_equal(actual, wanted)
        assert results == baseline
