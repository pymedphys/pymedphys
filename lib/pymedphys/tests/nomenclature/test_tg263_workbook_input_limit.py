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


"""Limit arbitrary TG-263 spreadsheet inputs before the workbook parser runs."""

import io
import pathlib

from pymedphys._imports import pytest
from pymedphys._nomenclature import cli, tg263, tg263_published


@pytest.mark.parametrize("entry", ["direct", "pinned", "converter"])
def test_untrusted_workbook_exceeding_cap_is_refused(
    tmp_path, monkeypatch, capsys, entry
):
    monkeypatch.setattr(tg263, "MAX_TG263_WORKBOOK_BYTES", 128)
    path = tmp_path / "untrusted.xls"
    path.touch()
    requests = []

    class Workbook(io.BytesIO):
        def read(self, size: int | None = -1) -> bytes:
            requests.append(size)
            assert size == 129
            return super().read(size)

    original = pathlib.Path.open

    def open_workbook(self, *args, **kwargs):
        if self == path:
            return Workbook(b"X" * 129)
        return original(self, *args, **kwargs)

    def unexpected_parse(**_kwargs):
        pytest.fail("An oversized workbook reached the parser")

    monkeypatch.setattr(pathlib.Path, "open", open_workbook)
    monkeypatch.setattr(tg263.xlrd, "open_workbook", unexpected_parse)
    if entry == "converter":
        output = tmp_path / "new.json"
        with pytest.raises(SystemExit) as error:
            cli.main(["tg263", str(output), "--spreadsheet", str(path)])
        assert error.value.code == 1
        assert "size limit" in capsys.readouterr().err
        assert not output.exists()
    else:
        with pytest.raises(tg263.TG263Error, match="size limit"):
            if entry == "direct":
                tg263.read_spreadsheet(path)
            else:
                tg263_published.load(spreadsheet=path)
    assert requests == [129]


def test_pin_mismatch_precedes_workbook_parsing(tmp_path, monkeypatch):
    path = tmp_path / "wrong.xls"
    path.write_bytes(b"unrecognised edition")

    def unexpected_parse(**_kwargs):
        pytest.fail("The pinned reader parsed an unchecked workbook")

    monkeypatch.setattr(tg263.xlrd, "open_workbook", unexpected_parse)
    with pytest.raises(tg263.TG263Error, match="pinned SHA-256"):
        tg263_published.load(spreadsheet=path)


def test_invented_workbook_remains_valid_at_exact_size_cap(monkeypatch):
    sheet = pathlib.Path(__file__).parent / "data" / "tg263_invented.xls"
    monkeypatch.setattr(tg263, "MAX_TG263_WORKBOOK_BYTES", sheet.stat().st_size)

    nomenclature = tg263.read_spreadsheet(sheet)
    assert nomenclature.source.file == sheet.name
    assert nomenclature.structures
