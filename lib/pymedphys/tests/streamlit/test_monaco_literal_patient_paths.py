# Copyright (C) 2026 Matthew Jennings
# Copyright (C) 2026 Jeffrey D. Cooney
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Monaco patient IDs are literal directory suffixes, never glob patterns."""

import os
from unittest.mock import Mock

from pymedphys._imports import pytest

pytest.importorskip("streamlit")

from pymedphys._streamlit.utilities import monaco  # noqa: E402


def test_patient_id_glob_characters_do_not_select_unrelated_patient(tmp_path):
    (tmp_path / "clinic~PAT123" / "plan").mkdir(parents=True)
    (tmp_path / "clinic~PAT456" / "plan").mkdir(parents=True)

    assert monaco.find_monaco_patient_plans(tmp_path, "PAT*") == []
    assert monaco.find_monaco_patient_plans(tmp_path, "PAT[123]") == []
    assert monaco.find_monaco_patient_plans(tmp_path, "../PAT123") == []
    assert monaco.find_monaco_patient_plans(tmp_path, "PAT123") == [
        tmp_path / "clinic~PAT123" / "plan"
    ]


def test_literal_bracketed_id_matches_only_its_own_plan_folder(tmp_path):
    literal_plan = tmp_path / "clinic~PAT[1]" / "plan"
    decoy_plan = tmp_path / "clinic~PAT1" / "plan"
    literal_plan.mkdir(parents=True)
    decoy_plan.mkdir(parents=True)

    assert monaco.find_monaco_patient_plans(tmp_path, "PAT[1]") == [literal_plan]


def test_patient_id_uses_platform_case_rules(tmp_path):
    plan = tmp_path / "site~RECORD" / "plan"
    plan.mkdir(parents=True)
    expected = [plan] if os.name == "nt" else []
    assert monaco.find_monaco_patient_plans(tmp_path, "record") == expected


class PickerStopped(Exception):
    """Stand in for Streamlit stopping this script run."""


def _picker(monkeypatch, root):
    ui = Mock()
    ui.session_state = {}
    ui.text_input.return_value = "SYN[1]"
    ui.stop.side_effect = PickerStopped
    monkeypatch.setattr(monaco, "st", ui)
    monkeypatch.setattr(monaco.misc, "st", ui)
    monkeypatch.setattr(
        monaco.misc, "get_site_and_directory", lambda *_a, **_k: ("test", root)
    )
    monkeypatch.setattr(monaco, "read_monaco_patient_name", lambda _path: "Synthetic")
    return ui


def test_picker_checks_and_returns_the_literal_plan(tmp_path, monkeypatch):
    plan = tmp_path / "clinic~SYN[1]" / "plan"
    plan.mkdir(parents=True)
    target = plan / "field[2]tel.1"
    target.touch()
    (plan / "field2tel.1").touch()
    ui = _picker(monkeypatch, tmp_path)
    ui.radio.return_value = target.name
    assert monaco.monaco_tel_files_picker({})["tel_paths"] == [target.resolve()]


def test_monaco_name_is_rechecked_after_demographic_changes(tmp_path):
    folder = tmp_path / "clinic~record"
    folder.mkdir()
    record = folder / "demographic.record"
    record.write_text("a\nb\nFIRST^SYNTHETIC", encoding="utf-8")
    assert monaco.read_monaco_patient_name(str(folder)) == "FIRST, Synthetic"
    record.write_text("a\nb\nSECOND^SYNTHETIC", encoding="utf-8")
    assert monaco.read_monaco_patient_name(str(folder)) == "SECOND, Synthetic"
    record.unlink()
    with pytest.raises(ValueError, match="missing or unsafe"):
        monaco.read_monaco_patient_name(str(folder))


def test_a_selected_plan_that_disappears_is_not_replaced(tmp_path):
    testing = pytest.importorskip("streamlit.testing.v1")
    folder = tmp_path / "site~SYNTHETIC"
    folder.mkdir()
    (folder / "demographic.SYNTHETIC").write_text("a\nb\nSYNTHETIC^One")
    plans = [folder / "plan" / name / "tel.1" for name in ("older", "newest")]
    for age, plan in zip((2, 1), plans):
        plan.parent.mkdir(parents=True)
        plan.touch()
        os.utime(plan, (1e9 - age, 1e9 - age))
    app = testing.AppTest.from_string(
        """
import streamlit as st
from pymedphys._streamlit.utilities import monaco

site = {"name": "test", "monaco": {"focaldata": st.session_state["root"], "clinic": "."}}
selection = monaco.monaco_tel_files_picker({"site": [site]}, patient_id="SYNTHETIC")
st.text(",".join(path.parent.name for path in selection["tel_paths"]))
""",
        default_timeout=45,
    )
    app.session_state["root"] = str(tmp_path)
    app.run()
    assert app.text.values == ["newest"]
    choice = app.radio(key="_monaco_plans")
    choice.set_value(next(item for item in choice.options if "older" in item)).run()
    assert app.text.values == ["older"]

    plans[0].unlink()
    for _ in range(2):
        app.run()
        assert not app.exception
        assert app.text.values == [""]
        (message,) = app.error.values
        assert "Monaco plan that was selected is no longer available" in message

    choice = app.radio(key="_monaco_plans")
    choice.set_value(choice.options[0]).run()
    assert app.text.values == ["newest"]
    assert not app.error


def test_picker_refreshes_name_in_the_same_and_another_session(tmp_path):
    testing = pytest.importorskip("streamlit.testing.v1")
    folder = tmp_path / "site~SYNTHETIC"
    plan = folder / "plan" / "field[2]tel.1"
    plan.parent.mkdir(parents=True)
    record = folder / "demographic.SYNTHETIC"
    script = """
import streamlit as st
from streamlit.runtime.scriptrunner import get_script_run_ctx
from pymedphys._streamlit.utilities import monaco

get_script_run_ctx().session_id = st.session_state["test_session"]
site = {"name": "test", "monaco": {"focaldata": st.session_state["root"], "clinic": "."}}
selection = monaco.monaco_tel_files_picker({"site": [site]}, patient_id="SYNTHETIC")
st.text(selection["tel_paths"][0].read_text(encoding="ascii"))
"""

    def start(session):
        app = testing.AppTest.from_string(script, default_timeout=45)
        app.session_state["test_session"] = session
        app.session_state["root"] = str(tmp_path)
        return app

    def check(app, name, revision):
        app.run()
        assert not app.exception
        assert app.text.values == [revision]
        assert f"Patient Name: `SYNTHETIC, {name}`" in app.markdown.values

    record.write_text("a\nb\nSYNTHETIC^One", encoding="ascii")
    plan.write_text("first", encoding="ascii")
    first = start("picker-a")
    check(first, "One", "first")

    record.write_text("a\nb\nSYNTHETIC^Two", encoding="ascii")
    plan.write_text("second", encoding="ascii")
    check(start("picker-b"), "Two", "second")
    check(first, "Two", "second")


def test_picker_refuses_link_to_another_plan_tree(tmp_path, monkeypatch):
    plan = tmp_path / "clinic~SYN[1]" / "plan"
    plan.mkdir(parents=True)
    target = tmp_path / "outsidetel.1"
    target.touch()
    link = plan / "testtel.1"
    try:
        link.symlink_to(target)
    except (OSError, NotImplementedError):
        pytest.skip("Cannot make links on this filesystem")
    ui = _picker(monkeypatch, tmp_path)
    ui.radio.return_value = link.name
    with pytest.raises(PickerStopped):
        monaco.monaco_tel_files_picker({})
    ui.error.assert_called_once_with(
        "Select a regular file inside the Monaco plan folder."
    )


@pytest.mark.parametrize("inside", [False, True])
def test_picker_refuses_a_plan_with_another_hard_link(tmp_path, monkeypatch, inside):
    plan = tmp_path / "clinic~SYN[1]" / "plan"
    plan.mkdir(parents=True)
    source = (plan if inside else tmp_path) / "other"
    source.touch()
    selected = plan / "selectedtel.1"
    try:
        selected.hardlink_to(source)
    except (OSError, NotImplementedError):
        pytest.skip("Cannot make hard links on this filesystem")
    ui = _picker(monkeypatch, tmp_path)
    ui.radio.return_value = selected.name
    with pytest.raises(PickerStopped):
        monaco.monaco_tel_files_picker({})
    ui.error.assert_called_once_with(
        "Select a regular file inside the Monaco plan folder."
    )


@pytest.mark.parametrize("linked_parent", [True, False])
def test_picker_rejects_redirected_folders(tmp_path, linked_parent):
    folder = tmp_path / "site~SYN"
    other = tmp_path / "other"
    (other / "plan").mkdir(parents=True)
    if not linked_parent:
        folder.mkdir()
    try:
        if linked_parent:
            folder.symlink_to(other, target_is_directory=True)
        else:
            (folder / "plan").symlink_to(other / "plan", target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Cannot make links on this filesystem")
    assert not monaco.find_monaco_patient_plans(tmp_path, "SYN")


def test_picker_distinguishes_unreachable_site_from_no_match(tmp_path, monkeypatch):
    missing = tmp_path / "unavailable"
    ui = _picker(monkeypatch, missing)
    with pytest.raises(PickerStopped):
        monaco.monaco_patient_directory_picker({})
    ui.error.assert_called_once_with(
        "Unable to read the Monaco location. Check the selected site and access."
    )
    missing.mkdir()
    ui.reset_mock()
    with pytest.raises(PickerStopped):
        monaco.monaco_patient_directory_picker({})
    ui.error.assert_not_called()
    assert "No Monaco plan directories" in str(ui.write.call_args.args[0])
