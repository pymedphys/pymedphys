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


"""Hash verification for large local TG-263 spreadsheets is memory-bounded."""

import hashlib
import io
import pathlib

from pymedphys._nomenclature import tg263_published


def test_tg263_sha256_does_not_use_unbounded_read_bytes(tmp_path, monkeypatch):
    path = tmp_path / "oversized-untrusted.xls"
    contents = b"synthetic-data" * 300_000
    path.write_bytes(contents)
    expected = hashlib.sha256(contents).hexdigest()

    def reject_read_bytes(_self):
        raise AssertionError("whole-file reads are not allowed for hash checks")

    requests = []

    class Workbook(io.BytesIO):
        def read(self, size: int | None = -1) -> bytes:
            assert size is not None and 0 < size <= 1024 * 1024
            requests.append(size)
            return super().read(size)

    def open_workbook(self, mode):
        assert self == path and mode == "rb"
        return Workbook(contents)

    monkeypatch.setattr(pathlib.Path, "open", open_workbook)
    monkeypatch.setattr(pathlib.Path, "read_bytes", reject_read_bytes)
    assert tg263_published.sha256(path) == expected
    assert len(requests) > 1


def test_tg263_sha256_of_empty_file(tmp_path):
    path = tmp_path / "empty.xls"
    path.write_bytes(b"")
    assert tg263_published.sha256(path) == hashlib.sha256(b"").hexdigest()
