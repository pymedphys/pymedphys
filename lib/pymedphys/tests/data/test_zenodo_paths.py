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

"""Zenodo metadata must not direct cache writes outside the data directory."""

import zipfile

from pymedphys._imports import pytest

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
        "file\t.bin",
        "bad\ud800.bin",
        "nested/.. /file.bin",
        "nested/alias.",
        "nested/tail ",
        "nested/a:b",
        "nested/aux.bin",
        "nested/con .bin",
        "nested/LPT¹",
        "nested/bad?.bin",
        "nested/data .zip",
        "nested/data..zip",
        None,
    ],
)
@pytest.mark.parametrize("filenames", [None, ["safe.bin"]])
def test_untrusted_zenodo_file_names_do_not_write(
    tmp_path, monkeypatch, filename, filenames
):
    root = tmp_path / "cache"
    monkeypatch.setenv(download.DATA_DIR_ENVIRONMENT_VARIABLE, str(root))
    monkeypatch.setattr(
        download.zenodo,
        "get_zenodo_file_urls",
        lambda _record: {
            "safe.bin": "https://example.invalid/safe.bin",
            filename: "https://example.invalid/unsafe.bin",
        },
    )

    monkeypatch.setattr(
        download, "data_path", lambda *_a, **_k: pytest.fail("download started")
    )
    with pytest.raises(ValueError, match="Unsafe Zenodo file path"):
        download.zenodo_data_paths("record", check_hash=False, filenames=filenames)

    assert not root.exists()


@pytest.mark.parametrize(
    "record_name",
    ["../escape", "/absolute", "sub/../escape", "C:/escape", "sub\\escape"],
)
def test_untrusted_zenodo_record_names_do_not_write(tmp_path, monkeypatch, record_name):
    monkeypatch.setenv(download.DATA_DIR_ENVIRONMENT_VARIABLE, str(tmp_path / "cache"))
    with pytest.raises(ValueError, match="Unsafe Zenodo record path"):
        download.zenodo_data_paths(record_name, check_hash=False)
    assert not list(tmp_path.iterdir())


def test_valid_nested_zenodo_names_remain_supported(tmp_path, monkeypatch):
    root = tmp_path / "cache"
    monkeypatch.setenv(download.DATA_DIR_ENVIRONMENT_VARIABLE, str(root))
    source = tmp_path / "example.bin"
    source.write_bytes(b"synthetic")
    archive = tmp_path / "archive.zip"
    with zipfile.ZipFile(archive, "w") as zipped:
        zipped.writestr("entry", b"zipped")
    files = {"nested/safe.bin": source.as_uri(), "series/data.zip": archive.as_uri()}
    monkeypatch.setattr(download.zenodo, "get_zenodo_file_urls", lambda _name: files)
    first = (root / "record/nested/safe.bin").resolve()
    second = (root / "record/series/data/entry").resolve()
    assert download.zenodo_data_paths(
        "record", check_hash=False, filenames=["nested/safe.bin"]
    ) == [first]
    assert first.read_bytes() == b"synthetic"
    assert not second.parent.exists()
    assert download.zenodo_data_paths("record", check_hash=False) == [first, second]
    assert second.read_bytes() == b"zipped"


@pytest.mark.parametrize("key", [None, ["invalid"]])
def test_non_text_metadata_is_rejected_before_mapping(monkeypatch, key):
    monkeypatch.setattr(download, "get_data_dir", lambda: pytest.fail("cache access"))
    files = [{"key": key, "links": {"self": "https://example.invalid"}}]
    monkeypatch.setattr(download.zenodo, "get_all_zenodo_file_data", lambda _: files)
    download.zenodo.get_zenodo_file_urls.cache_clear()
    with pytest.raises(ValueError, match="Unsafe Zenodo file path"):
        download.zenodo_data_paths("invalid-key", check_hash=False)


@pytest.mark.parametrize(
    "first, second",
    [
        ("Private.bin", "private.BIN"),
        ("nested/É", "NESTED/E\u0301"),
        ("x", "x/y"),
        ("nested/a/b", "NESTED/A"),
        ("file", ".FILE.pymedphys-download-lock"),
        ("a.zip", "a"),
        ("series/data.zip", "series/data/entry"),
        ("a.zip", ".a.pymedphys-extraction-lock"),
        ("series/.a.pymedphys-extracted-archive-sha1", "series/a.zip"),
    ],
)
def test_unselected_destinations_must_be_distinct(monkeypatch, first, second):
    names = ["safe.bin", first, second]
    monkeypatch.setattr(
        download.zenodo, "get_zenodo_file_urls", lambda _: dict.fromkeys(names)
    )
    monkeypatch.setattr(download, "get_data_dir", lambda: pytest.fail("cache access"))
    with pytest.raises(ValueError, match="^Unsafe Zenodo file path$"):
        download.zenodo_data_paths("record", filenames=["safe.bin"])


def test_duplicate_file_keys_are_rejected_before_mapping(monkeypatch):
    files = [
        {"key": "repeated", "links": {"self": f"https://example.invalid/{i}"}}
        for i in range(2)
    ]
    monkeypatch.setattr(download.zenodo, "get_all_zenodo_file_data", lambda _: files)
    monkeypatch.setattr(download, "get_data_dir", lambda: pytest.fail("cache access"))
    download.zenodo.get_zenodo_file_urls.cache_clear()
    with pytest.raises(ValueError, match="^Unsafe Zenodo file path$"):
        download.zenodo_data_paths("duplicate-keys")


def test_similar_names_keep_the_original_selection_and_order(tmp_path, monkeypatch):
    names = ["x", "xy/a", "xy/b", "y"]
    monkeypatch.setattr(
        download.zenodo, "get_zenodo_file_urls", lambda _: dict.fromkeys(names)
    )
    monkeypatch.setattr(download, "get_data_dir", lambda: tmp_path)
    monkeypatch.setattr(download, "data_path", lambda path, **_: path.as_posix())
    selected = download.zenodo_data_paths("record", filenames=["xy/b", "x", "XY/A"])
    assert selected == ["record/x", "record/xy/b"]
