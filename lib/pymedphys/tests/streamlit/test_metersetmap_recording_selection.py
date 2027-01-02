# Copyright (C) 2027 Matthew Jennings

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""A MetersetMap selection must never change without a message."""

import importlib
import lzma
import sys
from types import SimpleNamespace

from pymedphys._imports import pytest

from pymedphys._streamlit.apps.metersetmap import _utilities
from pymedphys.tests.icom.test_patients import _delivery_point

from .test_metersetmap import open_field_plan

SELECTION_APP = """
import streamlit as st
from pymedphys._streamlit.apps.metersetmap import _utilities

for side in ("reference", "evaluation"):
    recordings = st.session_state[side]
    selected = _utilities.select_recordings(
        side,
        recordings,
        patient_id=st.session_state["patient"],
        key=f"{side}_widget",
    )
    st.write(",".join(recordings[item] for item in selected) or "none")
"""

ICOM_APP = """
import streamlit as st
from pymedphys._streamlit.apps.metersetmap import _icom

config = {"icom": {"patient_directories": st.session_state["roots"]}}
results = _icom.icom_input_method(
    config, patient_id=st.session_state["patient"], key_namespace="reference"
)
if st.button("Run Calculation"):
    total = sum(delivery.mu[-1] for delivery in results.get("deliveries", []))
    st.success(f"Compared {total:g} MU")
"""

TRF_APP = """
import pandas as pd
import streamlit as st
from pymedphys._streamlit.apps.metersetmap import _deliveries, _trf

# Each synthetic logfile holds its monitor units as text.
_trf._read_trf = lambda path: (pd.DataFrame([{}]), path.read_text(), bytes(32))
_trf._attempt_patient_name_from_mosaiq = lambda *_: "SYNTHETIC"
_deliveries.delivery_from_trf = float
_trf._config.get_indexed_trf_directory = lambda _: st.session_state["root"]
results = _trf.trf_input_method({}, patient_id="PATA", key_namespace="reference")
st.session_state["result"] = results
if st.button("Run Calculation"):
    st.success(f"Compared {sum(results.get('deliveries', [])):g} MU")
"""

MORNING = "2026-12-19 09:00:00"
LATER = "2026-12-19 09:10:00"
EVENING = "2026-12-19 18:00:00"


@pytest.fixture(name="load")
def fixture_load(monkeypatch):
    testing = pytest.importorskip("streamlit.testing.v1")
    # Streamlit replaces __main__ with its app script. Restore the test
    # runner afterwards so a later multiprocessing forkserver starts it.
    monkeypatch.setitem(sys.modules, "__main__", sys.modules["__main__"])

    def load(script, **state):
        app = testing.AppTest.from_string(script, default_timeout=60)
        for key, value in state.items():
            app.session_state[key] = value
        return app.run()

    return load


def _choose(app, side, *labels):
    app.multiselect(key=f"{side}_widget").set_value(list(labels)).run()


@pytest.mark.parametrize(
    "remaining",
    (
        {EVENING: "c", MORNING: "a"},
        {MORNING: "a"},
        {},
        # The same date and time, in another folder.
        {LATER: "other", MORNING: "a"},
    ),
)
def test_losing_one_recording_clears_only_that_side(load, remaining):
    everything = {EVENING: "c", LATER: "b", MORNING: "a"}
    app = load(SELECTION_APP, reference=everything, evaluation={"x": "y"}, patient="A")
    _choose(app, "reference", MORNING, LATER)
    assert app.markdown.values == ["a,b", "y"]

    app.session_state["reference"] = remaining
    app.run()
    # Restoring the recording isn't enough. The user must choose again.
    for available in (remaining, everything, everything):
        app.session_state["reference"] = available
        app.run()
        assert app.markdown.values == ["none", "y"]
        (message,) = app.error.values
        assert "no longer matches the current list" in message
        assert not app.warning and not app.exception

    _choose(app, "reference", MORNING)
    assert not app.error
    assert app.markdown.values == ["a", "y"]


def test_each_patient_keeps_their_own_selection(load):
    first = {EVENING: "a3", LATER: "a2", MORNING: "a1"}
    second = {EVENING: "b2", MORNING: "b1"}
    app = load(SELECTION_APP, reference=first, evaluation={}, patient="A")
    _choose(app, "reference", MORNING, LATER)

    # Streamlit would carry the shared label over to the next patient.
    app.session_state["patient"], app.session_state["reference"] = "B", second
    app.run()
    assert app.markdown.values[0] == "none"
    _choose(app, "reference", EVENING)

    app.session_state["patient"], app.session_state["reference"] = "A", first
    app.run()
    assert app.markdown.values[0] == "a1,a2"
    assert not app.error

    # A part that goes while another patient is shown still counts as lost.
    app.session_state["patient"], app.session_state["reference"] = "B", second
    app.run()
    assert app.markdown.values[0] == "b2"
    app.session_state["patient"] = "A"
    app.session_state["reference"] = {MORNING: "a1"}
    app.run()
    assert app.markdown.values[0] == "none"
    assert app.error


def test_new_recordings_keep_the_selection(load):
    app = load(SELECTION_APP, reference={}, evaluation={}, patient="A")
    app.session_state["reference"] = {MORNING: "a"}
    app.run()
    assert app.markdown.values[0] == "a"

    # The label changes when a second recording shares the same second.
    relabelled = {EVENING: "c", f"{MORNING} (a)": "a", f"{MORNING} (b)": "b"}
    app.session_state["reference"] = relabelled
    app.run()
    assert app.markdown.values[0] == "a"
    assert not app.error


@pytest.fixture(name="restore_trf_app")
def fixture_restore_trf_app(monkeypatch):
    """Restore the functions that TRF_APP replaces."""
    pytest.importorskip("streamlit")
    from pymedphys._streamlit.apps.metersetmap import _config, _deliveries, _trf

    for module, name in (
        (_trf, "_read_trf"),
        (_trf, "_attempt_patient_name_from_mosaiq"),
        (_deliveries, "delivery_from_trf"),
        (_config, "get_indexed_trf_directory"),
    ):
        monkeypatch.setattr(module, name, getattr(module, name))


def test_a_patient_first_listed_with_several_recordings_starts_empty(load):
    app = load(
        SELECTION_APP, reference={LATER: "b", MORNING: "a"}, evaluation={}, patient="A"
    )
    assert app.markdown.values[0] == "none"
    # Nobody chose the recording that remains.
    app.session_state["reference"] = {MORNING: "a"}
    app.run()
    assert app.markdown.values[0] == "none"
    assert not app.error
    _choose(app, "reference", MORNING)
    assert app.markdown.values[0] == "a"


@pytest.mark.usefixtures("restore_trf_app")
def test_run_calculation_never_selects_an_indexed_trf_by_itself(tmp_path, load):
    paths = []
    for time, total in (("110000", "10"), ("110500", "5")):
        folder = tmp_path / "linac" / "PATA_TEST" / "field" / "beam"
        path = folder / f"2026-12-19_{time}_log" / "recording.trf"
        path.parent.mkdir(parents=True)
        path.write_text(total, encoding="utf-8")
        paths.append(path)

    app = load(TRF_APP, root=tmp_path)
    app.radio[0].set_value("Search indexed TRF directory").run()
    assert len(app.multiselect[0].options) == 2

    # One recording goes while the selector is still empty.
    paths[1].unlink()
    app.button[0].click().run()
    assert app.success.values == ["Compared 0 MU"]

    app.multiselect[0].set_value(app.multiselect[0].options).run()
    app.button[0].click().run()
    assert app.success.values == ["Compared 10 MU"]


@pytest.mark.usefixtures("restore_trf_app")
def test_an_empty_trf_selection_keeps_its_patient(tmp_path, load):
    """The evaluation follows the reference's ID, so the ID must not vanish."""
    for time in ("100000", "110000"):
        folder = tmp_path / "linac" / "PATA_TEST" / "field" / "beam"
        path = folder / f"2026-12-19_{time}_log" / "recording.trf"
        path.parent.mkdir(parents=True)
        path.write_text("5", encoding="utf-8")

    app = load(TRF_APP, root=tmp_path)
    app.radio[0].set_value("Search indexed TRF directory").run()
    assert not app.multiselect[0].value
    assert app.session_state["result"] == {"patient_id": "PATA"}


CALCULATION_APP = """
import streamlit as st
from pymedphys._streamlit.apps.metersetmap import _utilities
from pymedphys._streamlit.utilities import misc
from pymedphys._streamlit.apps.metersetmap.main import stop_unless_deliveries_loaded

recordings = st.session_state["reference"]
selected = _utilities.select_recordings(
    "reference", recordings, patient_id="A", key="reference_widget"
)
results = {"deliveries": [recordings[item] for item in selected]}
new_default = misc.take_new_default()
if st.button("Run Calculation"):
    stop_unless_deliveries_loaded(results, results, new_default=new_default)
    st.success("Compared " + ",".join(results["deliveries"]))
"""


def test_run_calculation_waits_for_the_user_to_see_a_default_selection(load):
    app = load(CALCULATION_APP, reference={})
    # The first recording arrives together with the click.
    app.session_state["reference"] = {MORNING: "a"}
    app.button[0].click().run()
    assert app.multiselect[0].value == [MORNING]
    assert not app.success
    (message,) = app.warning.values
    assert "click Run Calculation again" in message

    app.button[0].click().run()
    assert app.success.values == ["Compared a"]
    assert not app.warning


def test_labels_are_unique_and_keep_midnight_times():
    # MetersetMap is private and depends on pandas and Streamlit.
    pytest.importorskip("streamlit")
    pytest.importorskip("pandas")

    stamps = ["20261219_000000", "20261219_120000", "20261219_120000"]
    assert _utilities.label_recordings(stamps[:1], ["a"], "%Y%m%d_%H%M%S") == {
        "2026-12-19 00:00:00": "a"
    }
    assert list(
        _utilities.label_recordings(stamps, ["a", "b", "c"], "%Y%m%d_%H%M%S").items()
    ) == [
        ("2026-12-19 12:00:00 (c)", "c"),
        ("2026-12-19 12:00:00 (b)", "b"),
        ("2026-12-19 00:00:00", "a"),
    ]


def _write_recording(path, total):
    path.parent.mkdir(parents=True, exist_ok=True)
    points = [
        _delivery_point(i, b"SYNTHETIC", mu) for i, mu in enumerate((b"0.0", total))
    ]
    path.write_bytes(lzma.compress(b"".join(points)))


@pytest.mark.parametrize("event", ("removed", "replaced elsewhere", "patient changed"))
def test_run_calculation_never_uses_a_different_selection(tmp_path, load, event):
    roots = [tmp_path / "one", tmp_path / "two"]
    times = ("20261219_110000", "20261219_110500")
    paths = [roots[0] / "PATA_TEST" / f"{time}.xz" for time in times]
    for path, total in zip(paths, (b"10.0", b"5.0")):
        _write_recording(path, total)
    _write_recording(roots[0] / "PATB_TEST" / f"{times[0]}.xz", b"7.0")
    _write_recording(roots[0] / "PATB_TEST" / "20261219_120000.xz", b"8.0")

    app = load(ICOM_APP, roots=[str(root) for root in roots], patient="PATA")
    app.multiselect[0].set_value(app.multiselect[0].options).run()
    app.button[0].click().run()
    assert app.success.values == ["Compared 15 MU"]

    if event == "patient changed":
        app.session_state["patient"] = "PATB"
        app.run()
        app.session_state["patient"] = "PATA"
        app.run()
        app.button[0].click().run()
        assert app.success.values == ["Compared 15 MU"]
        return

    # Change a part after it was selected, then ask for the calculation.
    paths[1].unlink()
    if event == "replaced elsewhere":
        _write_recording(roots[1] / "PATA_TEST" / f"{times[1]}.xz", b"2.0")
    app.button[0].click().run()
    assert not app.success
    (message,) = app.error.values
    assert "no longer matches the current list" in message
    assert str(tmp_path) not in message


MOSAIQ_APP = """
import pandas as pd
import streamlit as st
from pymedphys._streamlit.apps.metersetmap import _deliveries, _mosaiq

fields = st.session_state["fields"]
_mosaiq.get_patient_name = lambda *_: "SYNTHETIC"
_mosaiq.get_patient_fields = lambda *_: pd.DataFrame(
    {"field_id": list(fields), "monitor_units": list(fields.values())}
)
_deliveries.cached_deliveries_loading = lambda items, _: [
    fields[field_id] for _, field_id in items
]
results = _mosaiq._select_fields(None, "site", "SYNTHETIC", "reference")
st.success(f"{sum(results['deliveries'])} MU")
"""


def test_mosaiq_field_that_disappears_clears_the_selection(load, monkeypatch):
    from pymedphys._streamlit.apps.metersetmap import _deliveries, _mosaiq

    # The app script replaces these for the synthetic database.
    for name in ("get_patient_name", "get_patient_fields"):
        monkeypatch.setattr(_mosaiq, name, getattr(_mosaiq, name))
    monkeypatch.setattr(
        _deliveries,
        "cached_deliveries_loading",
        _deliveries.cached_deliveries_loading,
    )
    app = load(MOSAIQ_APP, fields={101: 10})
    assert app.success.values == ["0 MU"]
    app.session_state["fields"] = {101: 10, 102: 5}
    app.run()
    app.multiselect[0].set_value([101, 102]).run()
    assert app.success.values == ["15 MU"]

    # Mosaiq now reports no monitor units for one selected field.
    app.session_state["fields"] = {101: 10, 102: 0}
    app.run()
    assert app.success.values == ["0 MU"]
    assert (
        "The field selection no longer matches the current list" in app.error.values[0]
    )

    # Listing the field again doesn't bring the selection back by itself.
    app.session_state["fields"] = {101: 10, 102: 5}
    app.run()
    assert app.success.values == ["0 MU"]
    assert app.error


def test_choosing_a_label_that_has_changed_clears_the_selection(monkeypatch):
    shown = {}
    streamlit = SimpleNamespace(
        session_state={},
        multiselect=lambda *_, on_change, key, **__: (
            shown.update(choose=on_change) or streamlit.session_state[key]
        ),
        error=lambda message: shown.update(error=message),
    )
    monkeypatch.setattr(_utilities, "st", streamlit)

    def select():
        recordings = {f"{MORNING} (b)": "a", LATER: "b"}
        return _utilities.select_recordings("", recordings, patient_id="PATA", key="k")

    assert not select()
    # A browser that hasn't been redrawn can still send the earlier label.
    streamlit.session_state["k"] = [MORNING, LATER]
    shown["choose"]()
    assert not select()
    assert "the whole selection was cleared" in shown["error"]


@pytest.mark.parametrize(
    "reference, evaluation, warned",
    [
        ("PATB", "PATA", True),
        ("PATB", "PATB", False),
        ("PATB", " PATB ", False),
        ("007", 7, True),
        ("PATB", "", False),
        ("PATB", None, False),
        (None, "PATA", False),
    ],
)
def test_different_patients_are_shown_before_the_calculation(
    monkeypatch, reference, evaluation, warned
):
    messages = []
    monkeypatch.setattr(_utilities, "st", SimpleNamespace(warning=messages.append))

    _utilities.warn_of_different_patients(
        {"patient_id": reference} if reference else {}, {"patient_id": evaluation}
    )

    assert bool(messages) is warned
    if warned:
        assert f"`{reference}`" in messages[0] and f"`{evaluation}`" in messages[0]


PATIENT_BOX_APP = """
import pathlib
import streamlit as st
from pymedphys._streamlit.apps.metersetmap import _dicom, _icom, _mosaiq, _trf
from pymedphys._streamlit.utilities import monaco

method = st.session_state["method"]
root = pathlib.Path(st.session_state["root"])
config = {
    "icom": {"patient_directories": [str(root)]},
    "site": [
        {
            "name": name,
            "monaco": {"focaldata": str(root), "clinic": name},
            "mosaiq": {"timezone": "UTC", "hostname": "synthetic", "port": 1433},
        }
        for name in ("one", "two")
    ],
}

kwargs = {"patient_id": st.session_state["patient"], "key_namespace": "evaluation"}
if method == "monaco":
    monaco.monaco_patient_directory_picker(config, site=st.session_state["site"], **kwargs)
elif method == "icom":
    _icom.icom_input_method(config, advanced_mode=True, **kwargs)
elif method == "trf":
    _trf.trf_input_method(config, **kwargs)
else:
    importer = {
        "dicom": _dicom.dicom_input_method, "mosaiq": _mosaiq.mosaiq_input_method
    }[method]
    importer(config, site=st.session_state["site"], **kwargs)
"""


@pytest.mark.parametrize("method", ("dicom", "icom", "monaco", "mosaiq", "trf"))
def test_the_evaluation_follows_a_change_of_reference(
    tmp_path, load, monkeypatch, method
):
    streamlit = importlib.import_module("streamlit")
    app_modules = "pymedphys._streamlit.apps.metersetmap"
    mosaiq = importlib.import_module(f"{app_modules}._mosaiq")
    config = importlib.import_module(f"{app_modules}._config")
    monkeypatch.setattr(
        mosaiq._pp_msq_credentials,  # pylint: disable = protected-access
        "get_username",
        lambda **_: "test",
    )
    monkeypatch.setattr(
        mosaiq.st_mosaiq,
        "get_uncached_mosaiq_connection",
        lambda **_: streamlit.stop(),
    )
    monkeypatch.setattr(config, "get_indexed_trf_directory", lambda _: tmp_path)
    state = {"root": str(tmp_path), "method": method, "patient": "PATA", "site": "one"}
    if method in ("dicom", "trf"):
        state[f"evaluation_{method}_file_import_method"] = {
            "dicom": "Search Monaco file export location",
            "trf": "Search indexed TRF directory",
        }[method]
    app = load(PATIENT_BOX_APP, **state)

    def box():
        return app.text_input(key="evaluation_patient_id").value

    assert box() == "PATA"

    # An ID that the user types stays while the reference is the same.
    app.text_input(key="evaluation_patient_id").set_value("QA-1").run()
    app.run()
    assert box() == "QA-1"

    app.session_state["patient"] = "PATB"
    app.session_state["site"] = "two"
    app.run()
    assert box() == "PATB"
    sites = [radio.value for radio in app.radio if "site" in radio.key]
    assert sites == ([] if method in ("icom", "trf") else ["two"])


FOLLOWING_APP = """
import streamlit as st
from pymedphys._streamlit.utilities import misc

reference = st.text_input("Reference", key="reference")
misc.follow_default("evaluation", reference)
evaluation = st.text_input("Evaluation", key="evaluation")
new_default = misc.take_new_default()
if st.button("Run Calculation"):
    st.success("Check again" if new_default else f"{reference} {evaluation}")
"""


def test_a_click_with_a_replaced_patient_id_asks_the_user_to_check(load):
    app = load(FOLLOWING_APP)
    app.text_input(key="reference").set_value("PATA").run()
    app.button[0].click().run()
    assert app.success.values == ["PATA PATA"]

    # All three reach the app in one run, and the typed ID can't be kept.
    app.text_input(key="reference").set_value("PATB")
    app.text_input(key="evaluation").set_value("PATC")
    app.button[0].click().run()
    assert app.text_input(key="evaluation").value == "PATB"
    assert app.success.values == ["Check again"]

    app.text_input(key="evaluation").set_value("PATC").run()
    app.button[0].click().run()
    assert app.success.values == ["PATB PATC"]


CHOICE_APP = """
import streamlit as st
from pymedphys._streamlit.utilities import misc

options = st.session_state["options"]
choice = None
if options:
    choice = misc.keep_choice(
        "Plan", options, key="plan", basis=st.session_state["patient"], noun="plan"
    )
new_default = misc.take_new_default()
if st.button("Run Calculation"):
    st.success("Check again" if new_default else f"Compared {choice}")
"""


def test_a_choice_is_kept_for_one_patient_only(load):
    app = load(CHOICE_APP, options=["old", "older"], patient="PATA")
    app.radio[0].set_value("older").run()

    # A new plan is listed first. The choice that the user made stays.
    app.session_state["options"] = ["new", "old", "older"]
    app.run()
    assert app.radio[0].value == "older"

    # A patient that arrives with a click starts with a plan not yet seen.
    app.session_state["patient"] = "PATB"
    app.button[0].click().run()
    assert app.radio[0].value == "new"
    assert app.success.values == ["Check again"]
    app.button[0].click().run()
    assert app.success.values == ["Compared new"]


def test_a_choice_that_goes_is_not_replaced(load):
    app = load(CHOICE_APP, options=["a", "b"], patient="PATA")
    app.radio[0].set_value("b").run()

    # A network folder can list nothing for a moment.
    app.session_state["options"] = []
    app.run()
    app.session_state["options"] = ["a", "b"]
    app.button[0].click().run()
    assert app.success.values == ["Compared b"]

    app.session_state["options"] = ["a"]
    app.button[0].click().run()
    assert app.success.values == ["Compared None"]
    (message,) = app.error.values
    assert "no longer available" in message

    # Its return doesn't choose it again. Only the user does.
    app.session_state["options"] = ["a", "b"]
    app.run()
    assert app.radio[0].value is None and app.error
    app.radio[0].set_value("a").run()
    app.button[0].click().run()
    assert app.success.values == ["Compared a"]
    assert not app.error


DICOM_APP = """
import pathlib
import streamlit as st
from pymedphys._streamlit.apps.metersetmap import _dicom

root = pathlib.Path(st.session_state["root"])
site = {"name": "one", "monaco": {"focaldata": str(root), "clinic": "one"}}
st.session_state["result"] = _dicom.dicom_input_method(
    {"site": [site]}, patient_id="SYNTHETIC", key_namespace="reference", site="one"
)
"""


def test_a_dicom_plan_that_goes_is_not_replaced(load, monkeypatch, tmp_path):
    config = importlib.import_module("pymedphys._streamlit.apps.metersetmap._config")
    monkeypatch.setattr(
        config, "get_dicom_export_locations", lambda _: {"one": tmp_path}
    )
    paths = [tmp_path / f"SYNTHETIC_{name}.dcm" for name in "ab"]
    for path in paths:
        path.write_bytes(open_field_plan())
    app = load(
        DICOM_APP,
        root=str(tmp_path),
        reference_dicom_file_import_method="Search Monaco file export location",
    )
    assert app.session_state["result"]["data_paths"] == [paths[0]]
    plans = app.radio(key="reference_select_monaco_export_plan")
    plans.set_value(paths[1].name).run()
    assert app.session_state["result"]["data_paths"] == [paths[1]]

    paths[1].unlink()
    app.run()
    assert not app.exception
    assert app.session_state["result"] == {"patient_id": "SYNTHETIC"}
    (message,) = app.error.values
    assert "DICOM plan that was selected is no longer available" in message


SITE_APP = """
import streamlit as st
from pymedphys._streamlit.utilities import misc

st.session_state["site"] = misc.site_picker(
    {}, "Site", default=st.session_state["default"], key="picker"
)
"""


def test_a_site_is_kept_while_there_is_no_reference_site(load, monkeypatch):
    """A missing reference plan must not move the evaluation to the first site."""
    monkeypatch.setattr(
        "pymedphys._streamlit.utilities.misc._config.get_site_directories",
        lambda _: {"red": {}, "blue": {}},
    )
    app = load(SITE_APP, default="blue")
    assert app.session_state["site"] == "blue"

    for chosen in ("blue", "red"):
        app.radio[0].set_value(chosen).run()
        for default in (None, "blue"):
            app.session_state["default"] = default
            app.run()
            assert app.session_state["site"] == chosen

    # Another reference site is still followed.
    app.session_state["default"] = "red"
    app.run()
    app.session_state["default"] = "blue"
    app.run()
    assert app.session_state["site"] == "blue"
