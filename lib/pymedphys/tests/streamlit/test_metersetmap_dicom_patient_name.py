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
import logging
import re
import traceback
import unicodedata
import warnings
from unittest.mock import Mock

import pytest

from pymedphys._imports import PILImage, font_manager, matplotlib, plt, pypdfium2
from pymedphys._imports import numpy as np
from pymedphys._imports import streamlit as st

from pymedphys._streamlit.apps.metersetmap import _config, _dicom
from pymedphys._streamlit.apps.metersetmap._report_text import (
    drawn_text,
    fonts_draw,
    places_accents,
)
from pymedphys._streamlit.apps.metersetmap.main import run_calculation
from pymedphys._streamlit.utilities import misc as st_misc

from .test_metersetmap import open_field_plan


@pytest.fixture(autouse=True)
def _report_widgets(monkeypatch):
    for widget in ("write", "pyplot", "download_button"):
        monkeypatch.setattr(st, widget, Mock())


def _import_plan(tmp_path, monkeypatch, patient_name, method, *, charset="ISO_IR 192"):
    ui = Mock()
    ui.radio.return_value = method
    monkeypatch.setattr(_dicom, "st", ui)
    plan = open_field_plan(patient_name, charset=charset)
    if method == "File upload":
        ui.file_uploader.return_value = io.BytesIO(plan)
    else:
        (tmp_path / "SYNTHETIC_plan.dcm").write_bytes(plan)
        ui.text_input.return_value = "SYNTHETIC"
        monkeypatch.setattr(st_misc, "site_picker", lambda *a, **kw: "test")
        monkeypatch.setattr(st_misc, "keep_choice", lambda _, options, **__: options[0])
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
        ("=山田^太郎", "山田, 太郎"),
        ("==やまだ^たろう", "やまだ, たろう"),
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


@pytest.mark.usefixtures("pydicom_behaviour")
def test_japanese_name_with_code_extension(tmp_path, monkeypatch):
    plan = _import_plan(
        tmp_path,
        monkeypatch,
        "=山田^太郎=やまだ^たろう",
        "File upload",
        charset=["ISO 2022 IR 6", "ISO 2022 IR 87"],
    )
    assert plan["patient_name"] == "山田, 太郎"


def _type3_text_can_be_read():
    # Matplotlib before 3.11 draws Type 3 letters outside Latin-1 as shapes.
    # They are visible, but a reader can't extract them as text.
    return tuple(map(int, matplotlib.__version__.split(".")[:2])) >= (3, 11)


def _save_report(directory, plan, expected, *, evaluation=None, readable=True):
    settings = {
        "dose_criterion_percent": 3,
        "distance_criterion_mm": 2,
        "interpolator": "scipy",
    }
    other_patient = evaluation is not None
    if evaluation is None:
        # A label that differs shows that each side has its own.
        evaluation = dict(plan, identifier="EVALUATED")
    run_calculation(plan, evaluation, settings, directory, directory)
    (pdf_path,) = directory.glob("comparison-*.pdf")
    assert re.fullmatch(r"comparison-[0-9a-f]{32}", pdf_path.stem)
    images = pdf_path.with_suffix("")
    with PILImage.open(images / "report.png") as png:
        png_pixels = np.asarray(png.convert("L"))
    with pypdfium2.PdfDocument(pdf_path) as pdf:
        page = pdf[0]
        text = " ".join(page.get_textpage().get_text_bounded().split())
        labels = (
            f"Reference: {plan['identifier']} Evaluation: {evaluation['identifier']}"
        )
        # An accent can be extracted separately or with its letter.
        text, labels = (unicodedata.normalize("NFC", item) for item in (text, labels))
        assert "Patient ID: SYNTHETIC Patient Name:" in text
        can_be_read = (
            matplotlib.rcParams["pdf.fonttype"] == 42 or _type3_text_can_be_read()
        ) and readable
        if labels.isascii() or can_be_read:
            assert labels in text
            if expected.isascii() or can_be_read:
                assert f"Patient Name: {expected} {labels}" in text
        if other_patient:
            assert evaluation["patient_name"] not in text
            assert evaluation["patient_id"] not in text
        pdf_pixels = np.asarray(page.render().to_pil().convert("L"))

    # Only the header has the name. Exclude the unique comparison ID in the footer.
    headers = [pixels[: len(pixels) // 8] for pixels in (png_pixels, pdf_pixels)]
    results = [
        (images / f"{name}.png").read_bytes()
        for name in ("reference", "evaluation", "diff", "gamma")
    ]
    return headers, results


@pytest.mark.filterwarnings("error:Glyph .* missing from font")
@pytest.mark.parametrize(
    "family, names",
    [
        (
            "DejaVu Sans",
            [("Yamada=山田^太郎", "YAMADA"), ("Takahashi=高橋^次郎", "TAKAHASHI")],
        ),
        # Matplotlib ships STIXGeneral with the hiragana character の.
        # These synthetic phonetic forms work without a system CJK font.
        ("STIXGeneral", [("==の", "の"), ("==のの", "のの")]),
        (
            "Noto Sans CJK JP",
            [("=山田^太郎", "山田, 太郎"), ("=高橋^次郎", "高橋, 次郎")],
        ),
    ],
)
def test_readable_surnames_in_saved_reports(tmp_path, monkeypatch, family, names):
    if (
        family == "Noto Sans CJK JP"
        and family not in font_manager.fontManager.get_font_names()
    ):
        pytest.skip("Install Noto Sans CJK JP to test ideographic report headers")

    # Older Matplotlib versions can draw CJK as paths with no extractable
    # text in Type 3 PDFs. Exercise both text and pixels with Type 42.
    options: dict[str, object] = {"font.family": family}
    if family != "DejaVu Sans":
        options["pdf.fonttype"] = 42
    reports = []
    methods = ["File upload", "Search Monaco file export location"]
    with matplotlib.rc_context(options):
        for index, (name, expected) in enumerate(names):
            method = methods[index]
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


@pytest.mark.usefixtures("pydicom_behaviour")
@pytest.mark.parametrize(
    "method", ["File upload", "Search Monaco file export location"]
)
def test_adjacent_dollar_signs_are_literal_in_both_reports(
    tmp_path, monkeypatch, method
):
    with matplotlib.rc_context({"font.family": "DejaVu Sans"}):
        plan = _import_plan(tmp_path, monkeypatch, "^^Middle==Example$$Label", method)
        label = "EXAMPLE$$LABEL"
        assert plan["patient_name"] == label
        headers, results = _save_report(tmp_path / "plan", plan, label)
        control = dict(plan, patient_name="EXAMPLELABEL")
        other, baseline = _save_report(tmp_path / "control", control, "EXAMPLELABEL")
    for actual, without_dollars in zip(headers, other):
        assert not np.array_equal(actual, without_dollars)
    assert results == baseline


@pytest.mark.parametrize(
    "family, dpi, prefix",
    [
        ("DejaVu Sans", 100, "W" * 47),
        # At 72 dpi this string can fit the screen but overflow a 100 dpi PNG.
        ("STIXGeneral", 72, "A" * 59),
    ],
)
def test_wide_names_keep_their_last_letter_in_both_reports(
    tmp_path, monkeypatch, family, dpi, prefix
):
    reports = []
    with matplotlib.rc_context({"font.family": family, "figure.dpi": dpi}):
        for method, suffix in (
            ("File upload", "A"),
            ("Search Monaco file export location", "B"),
        ):
            label = prefix + suffix
            plan = _import_plan(tmp_path, monkeypatch, "^^Middle==" + label, method)
            reports.append(_save_report(tmp_path / suffix, plan, label))

    (first, results), (second, baseline) = reports
    # Reading the PDF text alone cannot show that the suffix was on the page.
    for a, b in zip(first, second):
        assert not np.array_equal(a, b)
        assert np.all(a[:, -2:] == 255)
        assert np.all(b[:, -2:] == 255)
    assert results == baseline


@pytest.mark.parametrize("font_type", [3, 42])
def test_pdf_core_fonts_cannot_substitute_the_same_character_for_two_names(
    tmp_path, monkeypatch, font_type
):
    options = {
        "font.family": "DejaVu Sans",
        "pdf.use14corefonts": True,
        "pdf.fonttype": font_type,
    }
    reports = []
    with matplotlib.rc_context(options):
        for index, name in enumerate(("Ω", "Δ")):
            plan = _import_plan(
                tmp_path, monkeypatch, "^^Middle==" + name, "File upload"
            )
            reports.append(_save_report(tmp_path / str(index), plan, name))
            assert matplotlib.rcParams["pdf.use14corefonts"] is True
            assert matplotlib.rcParams["pdf.fonttype"] == font_type

    (first, results), (second, baseline) = reports
    for a, b in zip(first, second):
        assert not np.array_equal(a, b)
    assert results == baseline


def test_report_withholds_a_header_that_cannot_fit_even_without_a_name(
    tmp_path, monkeypatch
):
    plan = _import_plan(tmp_path, monkeypatch, "==Example", "File upload")
    plan["patient_id"] = "W" * 64
    directory = tmp_path / "reports"
    before = plt.get_fignums()
    with (
        matplotlib.rc_context({"font.family": "DejaVu Sans"}),
        pytest.raises(RuntimeError, match="render the comparison report") as exc,
    ):
        _save_report(directory, plan, plan["patient_name"])
    assert exc.value.__context__ is None
    assert not list(directory.iterdir())
    assert plt.get_fignums() == before
    st.download_button.assert_not_called()


@pytest.mark.parametrize("field", ["patient_id", "identifier", "evaluation"])
def test_report_withholds_an_id_or_label_that_its_fonts_lack(
    tmp_path, monkeypatch, field
):
    # Another session can switch off Matplotlib's warning during a report.
    monkeypatch.setattr(
        warnings, "filterwarnings", lambda *_, **__: warnings.simplefilter("ignore")
    )
    plan = _import_plan(tmp_path, monkeypatch, "==Example", "File upload")
    evaluation = None
    if field == "evaluation":
        evaluation = dict(plan, identifier="山田")
    else:
        plan[field] = "山田"
    directory = tmp_path / "reports"
    with (
        matplotlib.rc_context({"font.family": "DejaVu Sans"}),
        pytest.raises(RuntimeError, match="its fonts can't draw") as exc,
    ):
        _save_report(directory, plan, plan["patient_name"], evaluation=evaluation)
    assert "山田" not in "".join(traceback.format_exception(exc.value))
    assert not list(directory.iterdir())


def test_a_letter_and_its_accent_need_one_font():
    both = ["DejaVu Sans", "STIXGeneral"]
    accent = "\N{COMBINING EQUALS SIGN BELOW}"
    fonts = [
        font_manager.get_font(font_manager.findfont(family, fallback_to_default=False))
        for family in both
    ]
    # Only the first font has the accent, and only the second has this letter.
    assert [bool(font.get_char_index(ord(accent))) for font in fonts] == [True, False]
    with matplotlib.rc_context({"font.family": both}):
        assert drawn_text(f"a{accent}の", fallback=True) == f"a{accent}の"
        assert drawn_text(f"の{accent}", fallback=True) is None
        # An accent that starts a line has no letter to join.
        assert drawn_text(f"の\n{accent}", fallback=True) == f"の\n{accent}"


@pytest.mark.filterwarnings("error:Glyph .* missing from font")
@pytest.mark.parametrize("fonttype", [3, 42])
def test_report_label_can_hold_its_accent_separately(tmp_path, monkeypatch, fonttype):
    """Accept an accent that the font has only as part of a letter.

    Many common fonts are like this for "ó", or for the Vietnamese "ậ". Of the
    fonts that Matplotlib ships, DejaVu Serif is, for these Greek accents.
    """
    plan = _import_plan(tmp_path, monkeypatch, "==Example", "File upload")
    composed = "Plan \N{GREEK SMALL LETTER ALPHA WITH PERISPOMENI AND YPOGEGRAMMENI}"
    separate = unicodedata.normalize("NFD", composed)
    # Equal text, but not in the standard order.
    reordered = separate[:-2] + separate[:-3:-1]
    font = font_manager.get_font(font_manager.findfont("DejaVu Serif"))
    assert font.get_char_index(ord(composed[-1]))
    assert not any(font.get_char_index(ord(accent)) for accent in separate[-2:])

    def save(name, label):
        labelled = dict(plan, identifier=label)
        return _save_report(tmp_path / name, labelled, plan["patient_name"])[0]

    options = {"font.family": "DejaVu Serif", "pdf.fonttype": fonttype}
    with matplotlib.rc_context(options):
        # No single letter has this accent.
        with pytest.raises(RuntimeError, match="its fonts can't draw"):
            save("unsupported", f"Plan x{separate[-1]}")
        reports = [
            save("composed", composed),
            save("separate", separate),
            save("reordered", reordered),
            save("plain", separate[:-2]),
        ]

    # Each holds the header of the PNG and of the PDF.
    for first, second, third, plain in zip(*reports):
        np.testing.assert_array_equal(first, second)
        np.testing.assert_array_equal(first, third)
        assert not np.array_equal(first, plain)


@pytest.mark.parametrize("code", [0x0D, 0xAD, 0x200B, 0x202E, 0x2028, 0x34F, 0xFE0F])
def test_characters_that_matplotlib_hides_are_refused(code):
    """A reader of the report couldn't see them, or that they reorder others."""
    with matplotlib.rc_context({"font.family": "DejaVu Sans"}):
        assert drawn_text("12\n34", fallback=True) == "12\n34"
        assert drawn_text(f"12{chr(code)}34", fallback=True) is None


@pytest.mark.parametrize(
    "group, drawn",
    [
        ("\u1fb7", True),
        # The same letter, as Matplotlib 3.11 and later can draw it.
        ("\u03b1\u0342\u0345", None),
        ("\u03b1\u0345\u0342", None),
        ("\u1fb6\u0345", None),
        # It can't draw this spelling, or an accent on another letter.
        ("\u1fb3\u0342", False),
        ("x\u0342", False),
        # These characters stand for one other, which can look different.
        ("\uf900", False),
        ("e\u0341", False),
    ],
)
def test_which_accents_a_font_draws(group, drawn):
    if drawn is None:
        drawn = places_accents()
    assert fonts_draw([font_manager.findfont("DejaVu Serif")], group) == drawn


@pytest.mark.filterwarnings("error:Glyph .* missing from font")
@pytest.mark.parametrize("fonttype", [3, 42])
@pytest.mark.parametrize(
    "family, separated",
    [
        (["DejaVu Sans"], True),
        # STIXGeneral has neither a whole "ẫ" nor a place for its second accent.
        # Only an older Matplotlib takes the letter from the second font.
        (["STIXGeneral"], False),
        (["STIXGeneral", "DejaVu Sans"], not places_accents()),
    ],
)
def test_accents_of_a_letter_are_not_drawn_over_each_other(
    tmp_path, monkeypatch, family, separated, fonttype
):
    plan = _import_plan(tmp_path, monkeypatch, "==Example", "File upload")
    composed = "Phẫu thuật"
    labels = [unicodedata.normalize(form, composed) for form in ("NFC", "NFD")]
    assert labels[0] != labels[1]

    def save(name, label):
        labelled = dict(plan, identifier=label)
        return _save_report(tmp_path / name, labelled, plan["patient_name"])[0]

    with matplotlib.rc_context({"font.family": family, "pdf.fonttype": fonttype}):
        # No font here has a place for both accents of this letter.
        with pytest.raises(RuntimeError, match="its fonts can't draw"):
            save("stacked", "x\N{COMBINING CIRCUMFLEX ACCENT}\N{COMBINING TILDE}")
        if not separated:
            for label in labels:
                with pytest.raises(RuntimeError, match="its fonts can't draw"):
                    save("refused", label)
            return
        reports = [save(str(index), label) for index, label in enumerate(labels)]
        others = [save("one", "Phâu thuật"), save("another", "Phãu thuật")]

    for first, second, *without in zip(*reports, *others):
        np.testing.assert_array_equal(first, second)
        for other in without:
            assert not np.array_equal(first, other)


@pytest.mark.filterwarnings("error:Glyph .* missing from font")
@pytest.mark.parametrize("fonttype", [3, 42])
@pytest.mark.parametrize("label", ["Bụng", "Thuật", "THẬN"])
def test_a_label_is_drawn_in_a_spelling_that_the_font_has(
    tmp_path, monkeypatch, label, fonttype
):
    """STIXGeneral lacks these whole letters, but can draw their accents apart."""
    plan = _import_plan(tmp_path, monkeypatch, "==Example", "File upload")
    composed, separate = (unicodedata.normalize(form, label) for form in ("NFC", "NFD"))
    font = font_manager.get_font(font_manager.findfont("STIXGeneral"))
    assert not all(font.get_char_index(ord(character)) for character in composed)

    def save(name, text):
        labelled = dict(plan, identifier=text)
        # PDFium repeats a letter that has several glyphs, as from Matplotlib 3.11,
        # when it extracts the text. The page itself is right.
        return _save_report(
            tmp_path / name, labelled, plan["patient_name"], readable=False
        )[0]

    with matplotlib.rc_context(
        {"font.family": "STIXGeneral", "pdf.fonttype": fonttype}
    ):
        reports = [save("composed", composed), save("separate", separate)]
        # The same label without one of its accents.
        others = [
            save(f"without-{index}", separate.replace(accent, ""))
            for index, accent in enumerate(separate)
            if unicodedata.combining(accent)
        ]
    assert others
    for first, second, *without in zip(*reports, *others):
        np.testing.assert_array_equal(first, second)
        for other in without:
            assert not np.array_equal(first, other)


@pytest.mark.parametrize("label", ["Gối", "Cổ tay"])
def test_an_accent_beside_its_letter_is_refused(label):
    """DejaVu Sans Mono has no place for a second accent.

    Matplotlib 3.10 would draw it in a space of its own, and 3.11 over the next
    letter.
    """
    with matplotlib.rc_context({"font.family": "DejaVu Sans Mono"}):
        for form in ("NFC", "NFD"):
            written = unicodedata.normalize(form, label)
            assert drawn_text(written, fallback=True) is None
        assert drawn_text("Gôi Cô tay Gói", fallback=True) == "Gôi Cô tay Gói"


@pytest.mark.parametrize("label", ["XƯƠNG ỨC", "Ứ", "q\u0328"])
def test_a_horn_or_tail_needs_to_come_with_its_letter(label):
    """STIXGeneral would draw the horn of "Ứ" on the letter that follows."""
    with matplotlib.rc_context({"font.family": "STIXGeneral"}):
        for form in ("NFC", "NFD"):
            written = unicodedata.normalize(form, label)
            assert drawn_text(written, fallback=True) is None
        # These have a single character with the horn or the tail.
        assert drawn_text("XƯƠNG ưa ą Ķ", fallback=True) == "XƯƠNG ưa ą Ķ"
        drawn = drawn_text("ứ", fallback=True)
        assert unicodedata.normalize("NFC", drawn) == "ứ"


@pytest.mark.parametrize("letter", ["\u1ead", "\u1eac", "\u01d8", "\u1fb7", "e\u0341"])
def test_equal_spellings_are_drawn_alike(letter):
    spellings = {unicodedata.normalize(form, letter) for form in ("NFC", "NFD")}
    with matplotlib.rc_context({"font.family": "DejaVu Sans"}):
        drawn = {drawn_text(each, fallback=True) for each in {letter, *spellings}}
    assert drawn == {unicodedata.normalize("NFC", letter)}


@pytest.mark.parametrize(
    "letter, separated",
    [
        ("\u1ead", True),
        ("x\u0302\u0323", True),
        ("x\u0302\u0303", False),
        # An older version draws the tail on its own, and not "ǫ".
        ("o\u0328", None),
        ("\u01eb\u0304", True),
        # Without a place for it, the accent falls on a tall letter.
        ("X\u0302", None),
        ("b\u0303", None),
    ],
)
def test_which_accents_stay_apart(letter, separated):
    if separated is None:
        separated = places_accents()
    assert fonts_draw([font_manager.findfont("DejaVu Sans")], letter) == separated


@pytest.mark.filterwarnings("error:Glyph .* missing from font")
@pytest.mark.parametrize("fonttype", [3, 42])
def test_report_labels_can_use_a_fallback_font(tmp_path, monkeypatch, fonttype):
    plan = _import_plan(tmp_path, monkeypatch, "==Example", "File upload")
    options = {"font.family": ["DejaVu Sans", "STIXGeneral"], "pdf.fonttype": fonttype}
    reports = []
    with matplotlib.rc_context(options):
        for index, labels in enumerate((("の", "ののの"), ("ののの", "の"))):
            reference, evaluation = (
                dict(plan, identifier=f"Plan {label}") for label in labels
            )
            evaluation.update(patient_name="OTHER", patient_id="OTHER-ID")
            directory = tmp_path / f"report-{index}"
            # This asserts that the PNG and the PDF exist, and reads both.
            headers, _ = _save_report(
                directory, reference, plan["patient_name"], evaluation=evaluation
            )
            reports.append(headers)
    for first, second in zip(*reports):
        assert not np.array_equal(first, second)


@pytest.mark.parametrize("failure", ["png", "pdf", "display", "glyph"])
def test_report_error_keeps_identifiers_private(
    tmp_path, monkeypatch, failure, caplog, capsys, recwarn
):
    plan = _import_plan(
        tmp_path, monkeypatch, "^^Middle==Private$$Label", "File upload"
    )
    directory = tmp_path / "reports"
    before = plt.get_fignums()
    save = plt.Figure.savefig
    pdf_core_fonts = []

    def fail(figure):
        header = next(
            t.get_text()
            for axis in figure.axes
            for t in axis.texts
            if "Patient Name" in t.get_text()
        )
        if failure == "glyph":
            warnings.warn(f"Glyph 1 missing from font {header}", stacklevel=2)
        else:
            raise ValueError(header)

    def save_or_fail(figure, filename, **kwargs):
        if filename.suffix == ".pdf":
            pdf_core_fonts.append(matplotlib.rcParams["pdf.use14corefonts"])
        if filename.suffix == f".{failure}":
            fail(figure)
        save(figure, filename, **kwargs)

    monkeypatch.setattr(plt.Figure, "savefig", save_or_fail)
    if failure in ("display", "glyph"):
        monkeypatch.setattr(st, "pyplot", fail)

    with matplotlib.rc_context({"pdf.use14corefonts": True}):
        with pytest.raises(RuntimeError, match="render the comparison report") as exc:
            _save_report(directory, plan, plan["patient_name"])
        assert matplotlib.rcParams["pdf.use14corefonts"] is True
    assert pdf_core_fonts == ([] if failure == "png" else [False])
    assert exc.value.__context__ is None
    captured = capsys.readouterr()
    diagnostics = [caplog.text, captured.out, captured.err]
    diagnostics.extend(traceback.format_exception(exc.value))
    diagnostics.extend(str(warning.message) for warning in recwarn)
    for key in ("patient_name", "patient_id", "identifier"):
        assert plan[key] not in "".join(diagnostics)
    assert not list(directory.iterdir())
    assert plt.get_fignums() == before
    st.download_button.assert_not_called()


@pytest.mark.filterwarnings("error:Glyph .* missing from font")
@pytest.mark.parametrize(
    "raw, label, expected",
    [
        ("=\U00020000^Test", "\U00020000, Test", "(name unavailable in report font)"),
        ("=山田^太郎", "山田, 太郎", "(name unavailable in report font)"),
        ("^^Middle=^^ミドル", "(no patient name)", "(no patient name)"),
        ("==Part, Two^Test", "PART, TWO, Test", "PART, TWO, Test"),
        ("Test$X$=Other^Example", "TEST$X$", "TEST$X$"),
        ("^^Middle==" + "W" * 64, "W" * 64, "(name too long for report)"),
    ],
)
def test_report_shows_the_whole_name_or_a_notice(
    tmp_path, monkeypatch, raw, label, expected
):
    # U+20000 is a CJK ideograph outside DejaVu Sans. The app can still
    # show it using the browser's fonts. The report must be unambiguous.
    with matplotlib.rc_context({"font.family": "DejaVu Sans"}):
        plan = _import_plan(tmp_path, monkeypatch, raw, "File upload")
        assert plan["patient_name"] == label
        headers, results = _save_report(tmp_path / "plan", plan, expected)
        control = dict(plan, patient_name=expected)
        reference, baseline = _save_report(tmp_path / "control", control, expected)
        for actual, wanted in zip(headers, reference):
            np.testing.assert_array_equal(actual, wanted)
        assert results == baseline


@pytest.mark.parametrize("source", ["Monaco", "MOSAIQ"])
def test_unavailable_font_notice_for_a_native_reference(tmp_path, monkeypatch, source):
    # The reference uses the same synthetic delivery but a native name
    # already supplied by the input method, without DICOM component groups.
    plan = _import_plan(tmp_path, monkeypatch, "Example", "File upload")
    native = {
        "deliveries": plan["deliveries"],
        "identifier": source,
        "patient_id": plan["patient_id"],
        "patient_name": "山田, 太郎",
    }
    notice = "(name unavailable in report font)"
    with matplotlib.rc_context({"font.family": "DejaVu Sans"}):
        headers, results = _save_report(tmp_path / "native", native, notice)
        control = dict(native, patient_name=notice)
        expected, baseline = _save_report(tmp_path / "control", control, notice)
    for actual, wanted in zip(headers, expected):
        np.testing.assert_array_equal(actual, wanted)
    assert results == baseline


@pytest.mark.filterwarnings("error:Glyph .* missing from font")
def test_only_reference_demographics_in_reports(
    tmp_path, monkeypatch, caplog, capsys, recwarn
):
    caplog.set_level(logging.INFO)
    raw = "==Kawase^Hana^Hiddenpart"
    plan = _import_plan(tmp_path, monkeypatch, raw, "File upload")
    evaluation = dict(
        plan,
        identifier="EVALUATED",
        patient_name="OtherSurname",
        patient_id="OtherID",
    )
    directory = tmp_path / "reports"
    with matplotlib.rc_context({"font.family": "DejaVu Sans"}):
        headers, results = _save_report(
            directory, plan, "KAWASE, Hana", evaluation=evaluation
        )
        download = st.download_button.call_args.kwargs["file_name"]
        control, baseline = _save_report(tmp_path / "control", plan, "KAWASE, Hana")
    for actual, wanted in zip(headers, control):
        np.testing.assert_array_equal(actual, wanted)
    assert results == baseline

    # Keep both sets of demographics out of filenames and diagnostics.
    output = capsys.readouterr()
    diagnostics = [caplog.text, output.out, output.err, download]
    diagnostics.extend(str(warning.message) for warning in recwarn)
    diagnostics.extend(path.name for path in directory.rglob("*"))
    captured = "\n".join(diagnostics).casefold()
    names = raw.lstrip("=").split("^")
    for value in (*names, plan["patient_id"], "OtherSurname", "OtherID"):
        assert value.casefold() not in captured
