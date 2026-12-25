"""Reject oversized institutional nomenclature inputs before parser allocation."""

from pymedphys._imports import pytest
from pymedphys._nomenclature import roi_list


def test_institutional_csv_is_bounded_before_decoding(tmp_path, monkeypatch):
    monkeypatch.setattr(roi_list, "MAX_ROI_LIST_BYTES", 64)
    path = tmp_path / "synthetic.csv"
    path.write_bytes(b"Name\n" + b"A" * 100)

    with pytest.raises(roi_list.RoiListError, match="size limit"):
        roi_list.read_csv(path, version="synthetic-version")


def test_institutional_json_is_bounded_before_parsing(tmp_path, monkeypatch):
    monkeypatch.setattr(roi_list, "MAX_ROI_LIST_BYTES", 64)
    path = tmp_path / "synthetic.json"
    path.write_bytes(b"{" + b" " * 100 + b"}")

    with pytest.raises(roi_list.RoiListError, match="size limit"):
        roi_list.load_json(path)


def test_csv_at_size_boundary_remains_readable(tmp_path, monkeypatch):
    payload = b"Name\nBladder\n"
    monkeypatch.setattr(roi_list, "MAX_ROI_LIST_BYTES", len(payload))
    path = tmp_path / "synthetic.csv"
    path.write_bytes(payload)

    parsed = roi_list.read_csv(path, version="2026-11-29")
    assert [entry.name for entry in parsed.entries] == ["Bladder"]
