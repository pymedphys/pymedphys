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

"""Protect secrets supplied to experimental MOSAIQ chat by a browser session."""

import ast
import importlib
import os
from unittest import mock
from pathlib import Path

from pymedphys._imports import pytest

from . import apptest_utilities as utl


SOURCE = (
    Path(__file__).resolve().parents[2]
    / "_experimental/streamlit/apps/mosaiq_claude_chat/app.py"
)


def test_chat_never_writes_session_api_keys_into_process_environment():
    tree = ast.parse(SOURCE.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                assert not (
                    isinstance(target, ast.Subscript)
                    and isinstance(target.value, ast.Attribute)
                    and isinstance(target.value.value, ast.Name)
                    and target.value.value.id == "os"
                    and target.value.attr == "environ"
                ), "A session credential must not be stored in os.environ"


def test_anthropic_client_receives_explicit_key_and_uses_session_cache():
    tree = ast.parse(SOURCE.read_text(encoding="utf-8"))
    target = next(
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "_async_anthropic"
    )
    assert any(
        isinstance(call, ast.Call)
        and isinstance(call.func, ast.Name)
        and call.func.id == "AsyncAnthropic"
        and any(key.arg == "api_key" for key in call.keywords)
        for call in ast.walk(target)
    )
    assert any(
        isinstance(decorator, ast.Call)
        and isinstance(decorator.func, ast.Attribute)
        and decorator.func.attr == "cache_resource"
        and any(
            keyword.arg == "scope"
            and isinstance(keyword.value, ast.Constant)
            and keyword.value.value == "session"
            for keyword in decorator.keywords
        )
        for decorator in target.decorator_list
    )


def test_connection_limit_is_positive_and_per_session(monkeypatch):
    for module in ("streamlit", "anthropic", "trio", "httpx2"):
        pytest.importorskip(module)

    testing = importlib.import_module("streamlit.testing.v1")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "synthetic-server")
    script = """
from pymedphys._experimental.streamlit.apps.mosaiq_claude_chat import app
app.main()
"""

    def limit(runner):
        utl.assert_no_exception(runner)
        return utl.widget(runner.number_input, "Anthropic connections per session")

    first = limit(testing.AppTest.from_string(script, default_timeout=45).run())
    assert first.min == 1
    assert first.value == 2
    assert limit(first.set_value(3).run()).value == 3
    assert (
        limit(testing.AppTest.from_string(script, default_timeout=45).run()).value == 2
    )


def test_chat_routes_keys_without_sharing_clients(monkeypatch):
    for module in ("streamlit", "anthropic", "trio", "httpx2"):
        pytest.importorskip(module)

    testing = importlib.import_module("streamlit.testing.v1")
    app = importlib.import_module(
        "pymedphys._experimental.streamlit.apps.mosaiq_claude_chat.app"
    )
    created = []

    def fake_client(*, api_key, **_):
        created.append(api_key)
        return object()

    monkeypatch.setattr(app, "AsyncAnthropic", fake_client)
    monkeypatch.setattr(app.httpx2, "AsyncClient", lambda **_: object())
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    script = """
import streamlit as st
from streamlit.runtime.scriptrunner import get_script_run_ctx
from pymedphys._experimental.streamlit.apps.mosaiq_claude_chat import app
get_script_run_ctx().session_id = st.session_state["test_session"]
app._async_anthropic(2, app._key_handling())
"""

    def start(session):
        runner = testing.AppTest.from_string(script, default_timeout=45)
        runner.session_state["test_session"] = session
        runner.run()
        utl.assert_no_exception(runner)
        return runner

    first = start("chat-a")
    assert not created
    utl.widget(first.text_input, "Anthropic API key").input("synthetic-a").run()
    first.run()
    utl.assert_no_exception(first)
    assert created == ["synthetic-a"]

    second = start("chat-b")
    field = utl.widget(second.text_input, "Anthropic API key")
    assert not field.value
    field.input("synthetic-a").run()
    utl.widget(second.text_input, "Anthropic API key").input("synthetic-b").run()
    utl.assert_no_exception(second)
    assert created == ["synthetic-a", "synthetic-a", "synthetic-b"]
    assert "ANTHROPIC_API_KEY" not in os.environ

    # A copied key can end with a space or a line break.
    monkeypatch.setenv("ANTHROPIC_API_KEY", "synthetic-server \n")
    assert not start("chat-c").text_input
    assert created[-1] == "synthetic-server"

    count = len(created)
    for broken in ("synthetic server", "synthetic\u00adserver", "synthetic\nserver"):
        monkeypatch.setenv("ANTHROPIC_API_KEY", broken)
        (message,) = start("chat-d").error.values
        assert "Copy the whole key again" in message and broken not in message
    assert len(created) == count


def test_each_chat_names_its_own_transcripts(monkeypatch):
    for module in ("streamlit", "anthropic", "trio", "httpx2"):
        pytest.importorskip(module)
    app = importlib.import_module(
        "pymedphys._experimental.streamlit.apps.mosaiq_claude_chat.app"
    )

    class State(dict):
        messages = [{"role": "user", "content": "synthetic"}]

    def names(state):
        page = mock.Mock(session_state=state)
        monkeypatch.setattr(app, "st", page)
        app._transcript_downloads()  # pylint: disable = protected-access
        return [
            call.kwargs["file_name"] for call in page.download_button.call_args_list
        ]

    first, second = State(), State()
    assert names(first) == names(first)
    assert not set(names(first)) & set(names(second))
