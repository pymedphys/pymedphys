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


"""Require a session-scoped cache for the Monaco patient-name reader."""

import ast
from pathlib import Path


from pymedphys._imports import pytest

SOURCE = Path(__file__).resolve().parents[2] / "_streamlit/utilities/monaco.py"


def test_monaco_patient_name_cache_is_session_scoped():
    syntax = ast.parse(SOURCE.read_text(encoding="utf-8"))
    function = next(
        node
        for node in syntax.body
        if isinstance(node, ast.FunctionDef) and node.name == "read_monaco_patient_name"
    )
    assert any(
        isinstance(decorator, ast.Call)
        and isinstance(decorator.func, ast.Attribute)
        and decorator.func.attr == "cache_data"
        and any(
            argument.arg == "scope"
            and isinstance(argument.value, ast.Constant)
            and argument.value.value == "session"
            for argument in decorator.keywords
        )
        for decorator in function.decorator_list
    )


def test_two_sessions_use_separate_values_for_the_same_monaco_directory(tmp_path):
    # The Monaco picker uses Streamlit's per-session cache and rerun behaviour.
    testing = pytest.importorskip("streamlit.testing.v1")
    folder = tmp_path / "site~SYNTHETIC"
    folder.mkdir()
    record = folder / "demographic.SYNTHETIC"
    script = """
import streamlit as st
from streamlit.runtime.scriptrunner import get_script_run_ctx
from pymedphys._streamlit.utilities import monaco

get_script_run_ctx().session_id = st.session_state["synthetic_session"]
st.text(monaco.read_monaco_patient_name(st.session_state["folder"]))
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
    assert first.text.values == ["SYNTHETIC, One"]
