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


"""An untrusted diagnostic ZIP must never write outside the TRF intake."""

import zipfile

from pymedphys._imports import pytest
from pymedphys._trf.manage.diagnostics_zips import (
    extract_diagnostic_zips_and_archive,
)


def _archive(root, name):
    incoming = root / "diagnostics" / "to_be_indexed" / "linac-1"
    incoming.mkdir(parents=True)
    archive = incoming / "SDD+fixture.zip"
    with zipfile.ZipFile(archive, "w") as handle:
        handle.writestr(name, b"synthetic log bytes")
    return archive


@pytest.mark.parametrize(
    "name",
    [
        "../outside.trf",
        "/absolute.trf",
        "C:/outside.trf",
        "nested\\outside.trf",
        "odd /name.trf",
        "odd./name.trf",
        "x//name.trf",
        "./name.trf",
        "a:b/name.trf",
        "re?write/name.trf",
        "NUL.trf",
        "com1 .trf",
        "line\nbreak.trf",
        "nul.trf\0tail.trf",
    ],
)
def test_diagnostic_zip_rejects_unsafe_member_names(tmp_path, name):
    archive = _archive(tmp_path, "first.trf")
    # zipfile rewrites certain names on *creation* depending on the platform.
    # Insert the original bytes in both the local and central headers.
    placeholder = "X" * len(name)
    with zipfile.ZipFile(archive, "a") as handle:
        handle.writestr(placeholder, b"synthetic")
    contents = archive.read_bytes()
    assert contents.count(placeholder.encode()) == 2
    archive.write_bytes(contents.replace(placeholder.encode(), name.encode()))
    with pytest.raises(ValueError, match="Unsafe diagnostic ZIP member"):
        extract_diagnostic_zips_and_archive(tmp_path)
    assert archive.exists()
    assert not (tmp_path / "to_be_indexed" / "first.trf").exists()
    assert not (tmp_path / "outside.trf").exists()


def test_diagnostic_zip_rejects_preexisting_symlink_escape(tmp_path):
    _archive(tmp_path, "link/escape.trf")
    extraction = tmp_path / "to_be_indexed"
    extraction.mkdir()
    target = tmp_path / "external"
    target.mkdir()
    try:
        (extraction / "link").symlink_to(target, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Directory symlinks are unavailable")
    with pytest.raises(ValueError, match="Unsafe diagnostic ZIP member"):
        extract_diagnostic_zips_and_archive(tmp_path)
    assert not (target / "escape.trf").exists()


def test_diagnostic_zip_extracts_safe_trf_and_archives_source(tmp_path):
    tmp_path = tmp_path / "site[1]"
    _archive(tmp_path, "machine/good.trf")
    extract_diagnostic_zips_and_archive(tmp_path)
    assert (
        tmp_path / "to_be_indexed" / "machine" / "good.trf"
    ).read_bytes() == b"synthetic log bytes"
    assert (
        tmp_path / "diagnostics" / "already_indexed" / "linac-1" / "SDD+fixture.zip"
    ).exists()


@pytest.mark.parametrize("linked", [False, True])
def test_reject_archive_directory_before_extracting(tmp_path, linked):
    archive = _archive(tmp_path, "good.trf")
    output = tmp_path / "diagnostics" / "already_indexed" / "linac-1" / archive.name
    output.parent.mkdir(parents=True)
    if linked:
        target = output.parent / "folder"
        target.mkdir()
        try:
            output.symlink_to(target, target_is_directory=True)
        except (OSError, NotImplementedError):
            pytest.skip("Directory symlinks are unavailable")
    else:
        output.mkdir()
    with pytest.raises(ValueError, match="destination must be a file"):
        extract_diagnostic_zips_and_archive(tmp_path)
    assert archive.is_file()
    assert not (tmp_path / "to_be_indexed" / "good.trf").exists()
    assert not list(output.iterdir())


def test_reject_hard_link_before_writing_member(tmp_path):
    archive = _archive(tmp_path, "linked.trf")
    outside = tmp_path / "outside"
    outside.write_bytes(b"unchanged")
    root = tmp_path / "to_be_indexed"
    root.mkdir()
    try:
        (root / "linked.trf").hardlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip("Hard links are unavailable")
    with pytest.raises(ValueError, match="Unsafe diagnostic ZIP member"):
        extract_diagnostic_zips_and_archive(tmp_path)
    assert archive.exists()
    assert outside.read_bytes() == b"unchanged"


def test_reject_archive_link_before_moving_it(tmp_path):
    archive = _archive(tmp_path, "good.trf")
    target = archive.rename(archive.with_suffix(".source"))
    try:
        archive.symlink_to(target)
    except (OSError, NotImplementedError):
        pytest.skip("File symlinks are unavailable")
    with pytest.raises(ValueError, match="must not be a symbolic link"):
        extract_diagnostic_zips_and_archive(tmp_path)
    assert archive.is_symlink()
    assert not (tmp_path / "to_be_indexed").exists()
