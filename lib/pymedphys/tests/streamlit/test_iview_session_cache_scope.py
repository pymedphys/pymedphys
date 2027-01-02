# Copyright (C) 2026-2027 Matthew Jennings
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

"""Ensure iView patient and image metadata are not globally cached."""

import ast
from pathlib import Path
from types import SimpleNamespace

from pymedphys._imports import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize(
    "path, function",
    [
        (
            "_experimental/streamlit/utilities/iview/_dbf.py",
            "_dbf_to_pandas_with_cache",
        ),
        (
            "_experimental/streamlit/apps/iviewdb.py",
            "get_files_for_extension",
        ),
        *[
            ("_experimental/streamlit/utilities/iview/_frames.py", name)
            for name in (
                "_calc_filepath_from_frames_dbid",
                "_load_xml",
                "_data_from_doc",
                "_calc_xml_filepaths",
                "_calc_xml_based_jpg_filepaths",
            )
        ],
    ],
)
def test_iview_patient_cache_is_session_scoped(path, function):
    tree = ast.parse((ROOT / path).read_text(encoding="utf-8"))
    item = next(
        node
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name == function
    )
    assert any(
        isinstance(dec, ast.Call)
        and isinstance(dec.func, ast.Attribute)
        and dec.func.attr == "cache_data"
        and any(
            arg.arg == "scope"
            and isinstance(arg.value, ast.Constant)
            and arg.value.value == "session"
            for arg in dec.keywords
        )
        for dec in item.decorator_list
    )


def test_iview_listing_is_reused_only_in_its_own_session(tmp_path):
    testing = pytest.importorskip("streamlit.testing.v1")
    script = """
import streamlit as st
from streamlit.runtime.scriptrunner import get_script_run_ctx
from pymedphys._experimental.streamlit.apps import iviewdb
get_script_run_ctx().session_id = st.session_state["synthetic_session"]
for name in iviewdb.get_files_for_extension(st.session_state["root"], ".xml"):
    st.text(name)
"""

    def start(marker):
        runner = testing.AppTest.from_string(script, default_timeout=45)
        runner.session_state["root"] = tmp_path
        runner.session_state["synthetic_session"] = marker
        runner.run()
        assert not runner.exception
        return runner

    original = tmp_path / "first.xml"
    original.touch()
    first = start("iview-a")
    assert first.text.values == ["first.xml"]
    original.rename(tmp_path / "second.xml")
    second = start("iview-b")
    assert second.text.values == ["second.xml"]
    first.run()
    assert first.text.values == ["first.xml"]


def test_database_tables_are_opened_for_each_call(tmp_path, monkeypatch):
    # An open table can't be pickled, so a Streamlit data cache refuses it.
    pytest.importorskip("streamlit")
    from pymedphys._experimental.streamlit.utilities import dbf

    opened = []

    def open_table(path):
        opened.append(path)
        return SimpleNamespace(path=path, read=lambda: None)

    monkeypatch.setattr(dbf, "dbfread", SimpleNamespace(DBF=open_table))
    first = dbf.get_dbf_table(tmp_path)
    second = dbf.get_dbf_table(tmp_path)
    assert first is not second
    assert opened == [tmp_path, tmp_path]
