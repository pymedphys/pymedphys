# Copyright (C) 2026 Jeffrey D. Cooney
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

"""Bound untrusted Zenodo record metadata before JSON decoding."""

import io
import json

from pymedphys._imports import pytest, requests
from pymedphys._data import zenodo


class _Response:
    def __init__(self, chunks, *, reject=False):
        self.chunks = chunks
        self.status_code = 403 if reject else 200
        self.closed = False

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.closed = True

    def iter_content(self, chunk_size):
        assert chunk_size == 65536
        yield from self.chunks


def test_zenodo_metadata_reads_successful_stream(monkeypatch):
    key = "synthétique.dcm"
    payload = json.dumps({"files": [{"key": key}]}, ensure_ascii=False).encode()
    boundary = payload.index("é".encode()) + 1
    payload = payload.ljust(zenodo.MAX_RECORD_METADATA_BYTES)
    response = _Response([payload[:boundary], payload[boundary:]])
    monkeypatch.setattr(zenodo.requests, "get", lambda *a, **k: response)
    zenodo.get_all_zenodo_file_data_by_id.cache_clear()
    assert zenodo.get_all_zenodo_file_data_by_id("test-record-ok") == [{"key": key}]
    assert response.closed


def test_zenodo_metadata_rejects_oversized_body(monkeypatch):
    oversized = b'{"files": []}'.ljust(zenodo.MAX_RECORD_METADATA_BYTES)
    response = _Response([oversized, b" "])
    monkeypatch.setattr(zenodo.requests, "get", lambda *a, **k: response)
    zenodo.get_all_zenodo_file_data_by_id.cache_clear()
    with pytest.raises(ValueError, match="metadata response exceeds"):
        zenodo.get_all_zenodo_file_data_by_id("test-record-large")
    assert response.closed


def test_zenodo_metadata_rejects_http_error(monkeypatch):
    monkeypatch.setattr(
        zenodo.requests, "get", lambda *a, **k: _Response([], reject=True)
    )
    zenodo.get_all_zenodo_file_data_by_id.cache_clear()
    with pytest.raises(ValueError, match="HTTP error"):
        zenodo.get_all_zenodo_file_data_by_id("test-record-http")


def test_zenodo_metadata_uses_bounded_streaming(monkeypatch):
    arguments = {}

    def get(*_args, **k):
        arguments.update(k)
        return _Response([b'{"files": []}'])

    monkeypatch.setattr(zenodo.requests, "get", get)
    zenodo.get_all_zenodo_file_data_by_id.cache_clear()
    assert zenodo.get_all_zenodo_file_data_by_id("test-record-stream") == []
    assert arguments["stream"] is True
    assert arguments["timeout"] == 30


def test_redirect_body_is_closed_without_reading(monkeypatch):
    class Redirect(io.BytesIO):
        def read(self, *_args, **_kwargs):
            pytest.fail("Requests read the redirect body")

    body = Redirect()
    visited = []

    def send(_adapter, request, **kwargs):
        assert kwargs["stream"]
        visited.append(request.url)
        response = requests.Response()
        response.request = request
        response.url = request.url
        if len(visited) == 1:
            response.status_code = 302
            response.headers["Location"] = "/next"
            response.raw = body
        else:
            response.status_code = 200
            response.raw = io.BytesIO(b'{"files": []}')
        return response

    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", send)
    zenodo.get_all_zenodo_file_data_by_id.cache_clear()
    assert zenodo.get_all_zenodo_file_data_by_id("redirect") == []
    assert visited == [zenodo.BASE_URL + "redirect", "https://zenodo.org/next"]
    assert body.closed
