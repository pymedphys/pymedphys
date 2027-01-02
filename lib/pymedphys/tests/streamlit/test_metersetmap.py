# Copyright (C) 2026 Marchant Van der Walt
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

"""The MetersetMap Comparison app driven through ``AppTest``.

The demo scenarios reproduce the retired Cypress specification against the
demo configuration: the status indicators, then a Monaco reference paired with
an iCOM evaluation for two demo patients. One of them goes on to run the
comparison, which is where the app calls ``pymedphys.gamma``. The remaining
scenarios use the bundled file upload configuration and synthetic data, so they
need no download.
"""

import io
import re
import tomllib

from pymedphys._imports import pydicom, pytest

from pymedphys._dicom import create

from . import apptest_utilities as utl

pytest.importorskip("streamlit")

needs_demo_data = pytest.mark.usefixtures("demo_working_directory")

ICOM_TIMESTAMPS_LABEL = "Select iCOM delivery timestamp(s)"
GAMMA_SUMMARY = re.compile(
    r"Local Gamma \(2% MU / 0\.5 mm, 20% MU cutoff\)\s+Passed (?P<percent>[\d.]+)% "
    r"\((?P<passed>\d+) of (?P<analysed>\d+) analysed points\)"
)


def test_downloaded_demo_has_current_gamma_settings(demo_directory):
    """Check the archive before the app can translate a legacy configuration."""
    with (demo_directory / "config.toml").open("rb") as config:
        assert tomllib.load(config)["gamma"] == {
            "dose_criterion_percent": 2,
            "distance_criterion_mm": 0.5,
            "normalisation": "local",
            "gamma_cap": 5,
            "lower_dose_cutoff_percent": 20,
        }


def _load_demo_metersetmap():
    app_test = utl.load_app("metersetmap", timeout=utl.DEMO_TIMEOUT_SECONDS)
    utl.widget(app_test.sidebar.radio, "Config Mode").set_value("Demo Data").run()
    utl.assert_no_exception(app_test)

    return app_test


def _assert_overview(app_test, total_mu: str, patient_name: str) -> None:
    """The reference panel, evaluation panel, and sidebar overview agree."""
    totals = utl.code_values(app_test, "Total MU")
    names = utl.code_values(app_test, "Patient Name")

    assert len(totals) >= 2, totals
    assert set(totals) == {total_mu}, totals
    assert len(names) >= 2, names
    assert set(names) == {patient_name}, names


@needs_demo_data
def test_status_indicators_report_each_linac():
    app_test = _load_demo_metersetmap()
    utl.widget(
        app_test.sidebar.button, "Check status of iCOM and backups"
    ).click().run()
    utl.assert_no_exception(app_test)

    # One line under "Last recorded iCOM stream", one under "Last indexed backup".
    for linac in ("George", "MacDonald"):
        assert utl.count_containing(app_test, linac) == 2


@needs_demo_data
def test_patient_979797_from_blue_with_one_icom_record():
    app_test = _load_demo_metersetmap()

    location = utl.widget(app_test.radio, "Monaco Plan Location")
    location.set_value(utl.option_containing(location.options, "BLUE")).run()
    utl.widget(app_test.text_input, "Patient ID").input("979797").run()
    utl.widget(app_test.multiselect, ICOM_TIMESTAMPS_LABEL).set_value(
        ["2020-04-29 07:50:43"]
    ).run()
    utl.assert_no_exception(app_test)

    _assert_overview(app_test, "426.7", "PHYSICS, Test")


@needs_demo_data
def test_patient_989898_plan_3abut_with_one_icom_record():
    app_test = _load_demo_metersetmap()

    utl.widget(app_test.text_input, "Patient ID").input("989898").run()
    plan = utl.widget(app_test.radio, "Select a Monaco plan")
    plan.set_value(utl.option_containing(plan.options, "3ABUT")).run()
    utl.widget(app_test.multiselect, ICOM_TIMESTAMPS_LABEL).set_value(
        ["2020-04-29 07:47:29"]
    ).run()
    utl.assert_no_exception(app_test)

    _assert_overview(app_test, "150.0", "PHYSICS, Mock")


@needs_demo_data
def test_patient_989898_plan_3abut_with_two_icom_records():
    app_test = _load_demo_metersetmap()

    utl.widget(app_test.text_input, "Patient ID").input("989898").run()
    plan = utl.widget(app_test.radio, "Select a Monaco plan")
    plan.set_value(utl.option_containing(plan.options, "3ABUT")).run()
    utl.widget(app_test.multiselect, ICOM_TIMESTAMPS_LABEL).set_value(
        ["2020-04-29 07:45:59", "2020-04-29 07:44:44"]
    ).run()
    utl.assert_no_exception(app_test)

    _assert_overview(app_test, "150.0", "PHYSICS, Mock")


@needs_demo_data
def test_advanced_mode_offers_the_configured_gamma_options():
    app_test = _load_demo_metersetmap()
    utl.widget(app_test.sidebar.checkbox, "Run in Advanced Mode").check().run()
    utl.assert_no_exception(app_test)

    # A remote session cannot choose a path on the Streamlit host.
    assert "png output directory" not in [
        widget.label for widget in app_test.text_input
    ]

    # The demo comparison's 2%, 0.5 mm, local gamma, capped at 5.
    number_inputs = app_test.sidebar.number_input
    assert utl.widget(number_inputs, "MU criterion (%)").value == 2
    assert utl.widget(number_inputs, "Distance criterion (mm)").value == 0.5
    assert utl.widget(app_test.sidebar.checkbox, "Local normalisation").value is True
    assert utl.widget(number_inputs, "Gamma cap").value == 5


@needs_demo_data
def test_running_the_comparison_reports_gamma_with_its_counts():
    app_test = _load_demo_metersetmap()

    utl.widget(app_test.text_input, "Patient ID").input("989898").run()
    plan = utl.widget(app_test.radio, "Select a Monaco plan")
    plan.set_value(utl.option_containing(plan.options, "3ABUT")).run()
    utl.widget(app_test.multiselect, ICOM_TIMESTAMPS_LABEL).set_value(
        ["2020-04-29 07:47:29"]
    ).run()
    utl.widget(app_test.button, "Run Calculation").click().run()
    utl.assert_no_exception(app_test)
    assert any(
        button.label == "Download PDF" for button in app_test.get("download_button")
    )

    # The demo comparison: 2%, 0.5 mm, local normalisation, a 20% MU cutoff.
    summaries = [
        match
        for text in utl.markdown_values(app_test)
        if (match := GAMMA_SUMMARY.search(text))
    ]
    assert len(summaries) == 1, utl.markdown_values(app_test)
    passed, analysed = int(summaries[0]["passed"]), int(summaries[0]["analysed"])
    assert 0 < passed <= analysed
    assert float(summaries[0]["percent"]) == pytest.approx(
        100 * passed / analysed, abs=0.005
    )
    assert utl.count_containing(app_test, "Gamma capped at 5") == 1
    assert utl.count_containing(app_test, f"{analysed} eligible points") == 1
    assert utl.count_containing(app_test, "Saved:") == 1


def test_recording_label_covers_order_repeats_and_later_recordings():
    from pymedphys._streamlit.apps.metersetmap import _deliveries

    def label(*streams):
        digests = [_deliveries.recording_digest(stream) for stream in streams]
        return _deliveries.recording_label("TRF", digests)

    assert label(b"a", b"b") == label(b"a", b"b")
    assert len({label(b"a", second) for second in (b"a", b"b", b"c")}) == 3
    assert label(b"a", b"b") != label(b"b", b"a")
    assert label(b"a") != label(b"a", b"a")


def test_split_recording_report_identifies_all_inputs(demo_working_directory):
    pdfium = pytest.importorskip("pypdfium2")
    times = ["2020-04-29 07:45:59", "2020-04-29 07:44:44"]
    fingerprints = set()
    for count, passed in [(1, 14400), (2, 43090)]:
        existing = set(demo_working_directory.rglob("comparison-*.pdf"))
        app = _load_demo_metersetmap()
        utl.widget(app.text_input, "Patient ID").input("989898").run()
        plan = utl.widget(app.radio, "Select a Monaco plan")
        plan.set_value(utl.option_containing(plan.options, "3ABUT")).run()
        utl.widget(app.multiselect, ICOM_TIMESTAMPS_LABEL).set_value(
            times[:count]
        ).run()
        utl.widget(app.button, "Run Calculation").click().run()
        utl.assert_no_exception(app)
        (path,) = set(demo_working_directory.rglob("comparison-*.pdf")) - existing
        with pdfium.PdfDocument(path) as pdf:
            report = " ".join(pdf[0].get_textpage().get_text_bounded().split())
        assert f"({passed} of 43440 analysed points)" in report
        noun = "recording" if count == 1 else "recordings"
        match = re.search(
            rf"Evaluation: iCOM \({count} {noun}, ([0-9a-f]{{16}})\)", report
        )
        assert match, report
        assert str(demo_working_directory) not in report
        fingerprints.add(match[1])
    assert len(fingerprints) == 2


def _load_file_upload_metersetmap():
    app_test = utl.load_app("metersetmap")
    utl.widget(app_test.sidebar.radio, "Config Mode").set_value(
        "File Upload/Download Only"
    ).run()
    utl.assert_no_exception(app_test)

    return app_test


def open_field_plan(patient_name="SYNTHETIC^PLAN", *, charset="ISO_IR 192") -> bytes:
    """A synthetic RT Plan file: one beam of 100 MU through a 100 mm x 100 mm field.

    It holds what ``Delivery.from_dicom`` reads, with the 80 leaf pair MLCX
    and ASYMY jaws that it supports.
    """
    leaf_pairs = 80
    leaf_boundaries = [float(mm) for mm in (-200, *range(-195, 200, 5), 200)]
    jaw_positions = {"RTBeamLimitingDeviceType": "ASYMY", "LeafJawPositions": [-50, 50]}
    mlc_positions = {
        "RTBeamLimitingDeviceType": "MLCX",
        "LeafJawPositions": [-50] * leaf_pairs + [50] * leaf_pairs,
    }
    plan = create.dicom_dataset_from_dict(
        {
            "SOPClassUID": pydicom.uid.RTPlanStorage,
            "SOPInstanceUID": pydicom.uid.generate_uid(),
            "PatientID": "SYNTHETIC",
            "SpecificCharacterSet": charset,
            "PatientName": patient_name,
            "RTPlanName": "OPEN FIELD",
            "FractionGroupSequence": [
                {
                    "FractionGroupNumber": 1,
                    "ReferencedBeamSequence": [
                        {"ReferencedBeamNumber": 1, "BeamMeterset": 100}
                    ],
                }
            ],
            "BeamSequence": [
                {
                    "BeamNumber": 1,
                    "FinalCumulativeMetersetWeight": 1,
                    "BeamLimitingDeviceSequence": [
                        {
                            "RTBeamLimitingDeviceType": "ASYMY",
                            "NumberOfLeafJawPairs": 1,
                        },
                        {
                            "RTBeamLimitingDeviceType": "MLCX",
                            "NumberOfLeafJawPairs": leaf_pairs,
                            "LeafPositionBoundaries": leaf_boundaries,
                        },
                    ],
                    "NumberOfControlPoints": 2,
                    "ControlPointSequence": [
                        {
                            "ControlPointIndex": 0,
                            "CumulativeMetersetWeight": 0,
                            "GantryAngle": 0,
                            "BeamLimitingDeviceAngle": 0,
                            "BeamLimitingDevicePositionSequence": [
                                jaw_positions,
                                mlc_positions,
                            ],
                        },
                        {"ControlPointIndex": 1, "CumulativeMetersetWeight": 1},
                    ],
                }
            ],
        }
    )
    buffer = io.BytesIO()
    pydicom.dcmwrite(buffer, plan, enforce_file_format=True)

    return buffer.getvalue()


def _assert_calculation_asks_for(app_test, missing: str) -> None:
    """The calculation stopped before it began, asking for the missing deliveries."""
    shown = [(element.proto.type, element.value) for element in app_test.exception]

    assert [exception_type for exception_type, _ in shown] == ["InputRequired"], shown
    assert shown[0][1].startswith(f"There are no {missing} deliveries to compare.")
    assert utl.count_containing(app_test, "Calculating") == 0


def test_run_calculation_without_deliveries_asks_for_both():
    app_test = _load_file_upload_metersetmap()

    utl.widget(app_test.button, "Run Calculation").click().run()

    _assert_calculation_asks_for(app_test, "reference or evaluation")


def test_run_calculation_waits_after_a_run_that_the_click_interrupted():
    app_test = _load_file_upload_metersetmap()
    # The interrupted run selected a recording but never reached the button.
    app_test.session_state["metersetmap_selected_by_default"] = True

    utl.widget(app_test.button, "Run Calculation").click().run()
    assert any(
        "click Run Calculation again" in item for item in app_test.warning.values
    )
    assert not app_test.exception

    utl.widget(app_test.button, "Run Calculation").click().run()
    _assert_calculation_asks_for(app_test, "reference or evaluation")


@pytest.mark.usefixtures("pydicom_behaviour")
def test_run_calculation_without_evaluation_deliveries_asks_for_them():
    app_test = _load_file_upload_metersetmap()
    utl.widget(app_test.file_uploader, "Upload DICOM RT Plan File").set_value(
        ("plan.dcm", open_field_plan(), "application/dicom")
    ).run()
    utl.assert_no_exception(app_test)
    assert "100.0" in utl.code_values(app_test, "Total MU")

    utl.widget(app_test.button, "Run Calculation").click().run()

    _assert_calculation_asks_for(app_test, "evaluation")


def test_empty_monaco_search_does_not_select_a_nonexistent_plan(tmp_path, monkeypatch):
    from pymedphys._streamlit.apps.metersetmap import _config, _dicom

    monkeypatch.setattr(_dicom.st, "radio", lambda *a, **kw: a[1][1])
    monkeypatch.setattr(_dicom.st, "text_input", lambda *a, **kw: "")
    monkeypatch.setattr(_dicom.st, "write", lambda *a, **kw: None)
    monkeypatch.setattr(_dicom.st_misc, "site_picker", lambda *a, **kw: "site")
    monkeypatch.setattr(
        _config, "get_dicom_export_locations", lambda config: {"site": tmp_path}
    )
    result = _dicom.dicom_input_method({})
    assert isinstance(result, dict) and not result


def test_invalid_plan_upload_leaves_no_delivery():
    app_test = _load_file_upload_metersetmap()
    utl.widget(app_test.file_uploader, "Upload DICOM RT Plan File").set_value(
        ("invalid.dcm", b"not a plan", "application/dicom")
    ).run()
    assert [item.proto.type for item in app_test.exception] == ["WrongFileType"]
    assert utl.code_values(app_test, "Total MU") == ["0", "0"]
    assert utl.count_containing(app_test, "Calculating") == 0
