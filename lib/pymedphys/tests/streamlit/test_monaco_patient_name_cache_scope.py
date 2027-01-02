# Copyright (C) 2026 Matthew Jennings
# Copyright (C) 2026 Jeffrey D. Cooney

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.


"""Ensure a Monaco name cannot be reused after its source changes."""

import ast
from pathlib import Path


from pymedphys._imports import pytest

SOURCE = Path(__file__).resolve().parents[2] / "_streamlit/utilities/monaco.py"


def test_monaco_patient_name_reader_has_no_streamlit_cache():
    syntax = ast.parse(SOURCE.read_text(encoding="utf-8"))
    function = next(
        node
        for node in syntax.body
        if isinstance(node, ast.FunctionDef) and node.name == "read_monaco_patient_name"
    )
    assert not any(
        isinstance(decorator, ast.Call)
        and isinstance(decorator.func, ast.Attribute)
        and decorator.func.attr in {"cache_data", "cache_resource"}
        for decorator in function.decorator_list
    )


def test_both_sessions_recheck_the_monaco_record_on_every_rerun(tmp_path):
    testing = pytest.importorskip("streamlit.testing.v1")
    folder = tmp_path / "site~SYNTHETIC"
    folder.mkdir()
    record = folder / "demographic.SYNTHETIC"
    script = """
import streamlit as st
from streamlit.runtime.scriptrunner import get_script_run_ctx
from pymedphys._streamlit.utilities import monaco

get_script_run_ctx().session_id = st.session_state["synthetic_session"]
try:
    name = monaco.read_monaco_patient_name(st.session_state["folder"])
except ValueError:
    st.error("Record unavailable")
else:
    st.text(name)
"""

    def start(session):
        app = testing.AppTest.from_string(script, default_timeout=45)
        app.session_state["synthetic_session"] = session
        app.session_state["folder"] = str(folder)
        app.run()
        assert not app.exception
        return app

    record.write_text("header\nrow\nSYNTHETIC^One\n", encoding="ascii")
    first = start("monaco-one")
    assert first.text.values == ["SYNTHETIC, One"]
    record.write_text("header\nrow\nSYNTHETIC^Two\n", encoding="ascii")
    second = start("monaco-two")
    assert second.text.values == ["SYNTHETIC, Two"]
    first.run()
    assert not first.exception
    assert first.text.values == ["SYNTHETIC, Two"]

    record.unlink()
    for app in (first, second):
        app.run()
        assert not app.exception
        assert app.error.values == ["Record unavailable"]
        assert not app.text
