"""Limit arbitrary TG-263 spreadsheet inputs before the workbook parser runs."""

import pathlib

from pymedphys._imports import pytest
from pymedphys._nomenclature import tg263


@pytest.mark.parametrize("overrun", [1, 1000])
def test_untrusted_workbook_exceeding_cap_is_refused(tmp_path, monkeypatch, overrun):
    monkeypatch.setattr(tg263, "MAX_TG263_WORKBOOK_BYTES", 128)
    path = tmp_path / "untrusted.xls"
    path.write_bytes(b"X" * (128 + overrun))

    with pytest.raises(tg263.TG263Error, match="size limit"):
        tg263.read_spreadsheet(path)


def test_invented_workbook_remains_valid_at_exact_size_cap(monkeypatch):
    sheet = pathlib.Path(__file__).parent / "data" / "tg263_invented.xls"
    monkeypatch.setattr(tg263, "MAX_TG263_WORKBOOK_BYTES", sheet.stat().st_size)

    nomenclature = tg263.read_spreadsheet(sheet)
    assert nomenclature.source.file == sheet.name
    assert nomenclature.structures
