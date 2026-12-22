"""Bound untrusted Zenodo evaluation metadata before JSON decoding."""

import json

from pymedphys._imports import pytest
from pymedphys._dicom.deidentify import text_evaluation_archives as archives
from pymedphys._dicom.deidentify.text_evaluation_frames import EvaluationRefused


class _Response:
    def __init__(self, payload):
        self.payload = payload
        self.read_limits = []

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self, limit):
        self.read_limits.append(limit)
        return self.payload[:limit]


def test_zenodo_record_index_has_hard_download_bound(monkeypatch):
    payload = b"x" * (archives.MAX_ZENODO_RECORD_INDEX_BYTES + 50)
    response = _Response(payload)
    monkeypatch.setattr(archives.urllib.request, "urlopen", lambda *_a, **_k: response)
    archives._record_files.cache_clear()
    try:
        with pytest.raises(EvaluationRefused, match="size limit"):
            archives._record_files(999999)
        assert response.read_limits == [archives.MAX_ZENODO_RECORD_INDEX_BYTES + 1]
    finally:
        archives._record_files.cache_clear()


def test_normal_zenodo_record_index_is_still_parsed(monkeypatch):
    payload = json.dumps(
        {"files": [{"key": "synthetic.zip", "size": 123, "checksum": "md5:abcd"}]}
    ).encode("utf-8")
    response = _Response(payload)
    monkeypatch.setattr(archives.urllib.request, "urlopen", lambda *_a, **_k: response)
    archives._record_files.cache_clear()
    try:
        assert dict(archives._record_files(999998)) == {"abcd": ("synthetic.zip", 123)}
        assert response.read_limits == [archives.MAX_ZENODO_RECORD_INDEX_BYTES + 1]
    finally:
        archives._record_files.cache_clear()
