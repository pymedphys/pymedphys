"""Zenodo metadata must not direct cache writes outside the data directory."""

import pathlib

import pytest

from pymedphys._data import download


@pytest.mark.parametrize(
    "filename",
    [
        "",
        "../escape.bin",
        "nested/../../escape.bin",
        "/absolute.bin",
        "nested//file.bin",
        "nested/./file.bin",
        "nested\\..\\file.bin",
        "C:/escape.bin",
        "file" + chr(0) + ".bin",
    ],
)
def test_untrusted_zenodo_file_names_do_not_write(tmp_path, monkeypatch, filename):
    monkeypatch.setattr(download, "get_data_dir", lambda: tmp_path)
    monkeypatch.setattr(
        download.zenodo,
        "get_zenodo_file_urls",
        lambda _record: {
            "safe.bin": "https://example.invalid/safe.bin",
            filename: "https://example.invalid/unsafe.bin",
        },
    )

    with pytest.raises(ValueError, match="Unsafe Zenodo file path"):
        download.zenodo_data_paths("record", check_hash=False)

    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(
    "record_name",
    ["../escape", "/absolute", "sub/../escape", "C:/escape", "sub\\escape"],
)
def test_untrusted_zenodo_record_names_do_not_write(tmp_path, monkeypatch, record_name):
    monkeypatch.setattr(download, "get_data_dir", lambda: tmp_path)
    with pytest.raises(ValueError, match="Unsafe Zenodo record path"):
        download.zenodo_data_paths(record_name, check_hash=False)
    assert list(tmp_path.iterdir()) == []


def test_valid_nested_zenodo_names_remain_supported(tmp_path, monkeypatch):
    saved = []
    monkeypatch.setattr(download, "get_data_dir", lambda: tmp_path)
    monkeypatch.setattr(
        download.zenodo,
        "get_zenodo_file_urls",
        lambda _record: {"nested/safe.bin": "https://example.invalid/safe.bin"},
    )

    def fake_data_path(filename, **_kwargs):
        saved.append(filename)
        return tmp_path / filename

    monkeypatch.setattr(download, "data_path", fake_data_path)
    paths = download.zenodo_data_paths("record", check_hash=False)

    expected = pathlib.Path("record/nested/safe.bin")
    assert saved == [expected]
    assert paths == [tmp_path / expected]
    assert (tmp_path / "record").is_dir()
