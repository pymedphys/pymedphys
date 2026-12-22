"""Hash verification for large local TG-263 spreadsheets is memory-bounded."""

import hashlib
import pathlib

from pymedphys._nomenclature import tg263_published


def test_tg263_sha256_does_not_use_unbounded_read_bytes(tmp_path, monkeypatch):
    path = tmp_path / "oversized-untrusted.xls"
    contents = b"synthetic-data" * 300_000
    path.write_bytes(contents)
    expected = hashlib.sha256(contents).hexdigest()

    def reject_read_bytes(_self):
        raise AssertionError("whole-file reads are not allowed for hash checks")

    monkeypatch.setattr(pathlib.Path, "read_bytes", reject_read_bytes)
    assert tg263_published.sha256(path) == expected


def test_tg263_sha256_of_empty_file(tmp_path):
    path = tmp_path / "empty.xls"
    path.write_bytes(b"")
    assert tg263_published.sha256(path) == hashlib.sha256(b"").hexdigest()
