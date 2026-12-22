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

"""Downloads do not interpolate filenames into unsafe HTML."""

from types import SimpleNamespace
from unittest.mock import Mock
from uuid import UUID

from pymedphys._imports import pytest

from pymedphys._streamlit.apps import pseudonymise


def test_zip_download_uses_native_api_and_sanitizes_filename(monkeypatch):
    calls = []

    def download_button(*args, **kwargs):
        calls.append((args, kwargs))

    def unexpected_html(*_args, **_kwargs):
        raise AssertionError("unsafe HTML must not be used for downloads")

    monkeypatch.setattr(pseudonymise.st.sidebar, "download_button", download_button)
    monkeypatch.setattr(pseudonymise.st.sidebar, "markdown", unexpected_html)
    payload = b"synthetic ZIP data"
    pseudonymise.link_to_zipbuffer_download(r"C:\patient\example.zip", payload)
    assert len(calls) == 1
    args, kwargs = calls[0]
    assert args == ("Download pseudonymised ZIP",)
    assert kwargs["data"] == payload
    assert kwargs["file_name"] == "example.zip"
    assert kwargs["mime"] == "application/zip"
    assert kwargs["on_click"] == "ignore"


def test_separate_preparations_keep_distinct_downloads(monkeypatch):
    media = pytest.importorskip("streamlit.runtime.memory_media_file_storage")
    storage = media.MemoryMediaFileStorage("/media")
    ui = Mock()
    monkeypatch.setattr(pseudonymise, "st", ui)
    preparations = [UUID(int=1), UUID(int=2)]
    uuid4 = Mock(side_effect=preparations)
    monkeypatch.setattr(pseudonymise, "uuid", SimpleNamespace(uuid4=uuid4))
    payloads = [bytes([n]) * (1024 * 1024 + 1) for n in range(4)]
    parts = iter(payloads)

    def prepare(_files, buffer, first_file_number):
        assert first_file_number in (1, 3)
        buffer.write(next(parts))
        return False

    monkeypatch.setattr(pseudonymise, "_zip_pseudo_fifty_mbytes", prepare)
    for _ in range(2):
        pseudonymise.pseudonymise_buffer_list(
            [SimpleNamespace(size=n) for n in (50000000, 1, 1)]
        )
    calls = ui.sidebar.download_button.call_args_list
    assert len(calls) == 4
    assert uuid4.call_count == 2
    assert [call.kwargs["file_name"] for call in calls] == [
        f"Pseudonymised_{preparation.hex}.{part}.zip"
        for preparation in preparations
        for part in (1, 2)
    ]
    identifiers = []
    for call, number in zip(calls, [1, 2, 1, 2], strict=True):
        assert call.args == (f"Download pseudonymised ZIP part {number}",)
        assert call.kwargs["on_click"] == "ignore"
        identifiers.append(
            storage.load_and_get_id(
                call.kwargs["data"],
                call.kwargs["mime"],
                media.MediaFileKind.DOWNLOADABLE,
                call.kwargs["file_name"],
            )
        )
    assert [storage.get_file(key).content for key in identifiers] == payloads
