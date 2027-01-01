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

"""Bound untrusted Zenodo evaluation metadata before JSON decoding."""

import http.client
import io
import json
import urllib.request
from unittest import mock

from pymedphys._imports import pytest

from pymedphys._dicom.deidentify import text_evaluation_archives as archives
from pymedphys._dicom.deidentify.text_evaluation_archives import _record_files
from pymedphys._dicom.deidentify.text_evaluation_frames import EvaluationRefused


@pytest.fixture(name="archive")
def fixture_archive():
    # A synthetic reply for a vetted ID must not remain in the process cache.
    _record_files.cache_clear()
    try:
        yield archives.ZenodoArchive(15697196, 123, "a" * 32, "b" * 64)
    finally:
        _record_files.cache_clear()


def _reply(headers, data):
    socket = mock.Mock()
    socket.makefile.return_value = io.BytesIO(
        b"HTTP/1.1 " + headers + b"\r\n\r\n" + data
    )
    response = http.client.HTTPResponse(socket)
    response.begin()
    response.msg = response.reason
    return response


@pytest.mark.parametrize("excess", [0, 1])
def test_zenodo_record_index_bound_across_redirect(monkeypatch, archive, excess):
    limit = archives.MAX_ZENODO_RECORD_INDEX_BYTES
    entry = {
        "key": "synthetic.zip",
        "size": archive.size,
        "checksum": "md5:" + archive.md5,
    }
    data = json.dumps({"files": [entry]}).encode().ljust(limit + excess)
    redirect = _reply(b"302 Found\r\nLocation: /next", b"redirect body")
    final = _reply(b"200 OK", data)
    replies = iter([redirect, final])
    visited = []

    def serve(_handler, request):
        visited.append(request.full_url)
        return next(replies)

    monkeypatch.setattr(urllib.request.HTTPSHandler, "https_open", serve)
    with (
        mock.patch.object(redirect, "read", wraps=redirect.read) as discarded,
        mock.patch.object(final, "read", wraps=final.read) as downloaded,
    ):
        if excess:
            with pytest.raises(EvaluationRefused, match="size limit"):
                archive.url()
        else:
            assert archive.url().endswith("/files/synthetic.zip?download=1")
        discarded.assert_not_called()
        downloaded.assert_called_once_with(limit + 1)
    assert visited == [
        f"https://zenodo.org/api/records/{archive.record}",
        "https://zenodo.org/next",
    ]
    assert redirect.closed and final.closed


def test_short_http_body_does_not_fill_a_range_cache(monkeypatch):
    incomplete = _reply(b"206 Partial Content\r\nContent-Length: 9", b"12345678")
    complete = _reply(b"206 Partial Content\r\nContent-Length: 8", b"abcdefgh")
    replies = iter([incomplete, complete])
    monkeypatch.setattr(
        urllib.request.HTTPSHandler, "https_open", lambda *_: next(replies)
    )
    reader = archives.RangeReader("https://example.invalid/x", 8)
    with pytest.raises(EvaluationRefused):
        reader.read(8)
    assert reader.read(8) == b"abcdefgh"


def test_short_catalogue_is_refused_before_decoding(monkeypatch, archive):
    response = _reply(b"200 OK\r\nContent-Length: 14", b'{"files": []}')
    monkeypatch.setattr(urllib.request.HTTPSHandler, "https_open", lambda *_: response)
    with pytest.raises(EvaluationRefused, match="incomplete"):
        archive.url()
