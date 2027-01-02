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

import json
import os
import zipfile

from pymedphys._imports import pytest
from pymedphys._trf.manage.diagnostics_zips import (
    extract_diagnostic_zips_and_archive,
)
from pymedphys._trf.manage.index import index_logfiles
from pymedphys._utilities.filehash import hash_file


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


def test_extracted_logfiles_are_indexed_from_a_bracketed_folder(tmp_path):
    # As a pattern, site[1] would match the sibling folder site1 instead.
    site = tmp_path / "site[1]"
    _archive(site, "machine/good.trf")
    extract_diagnostic_zips_and_archive(site)
    extracted = site / "to_be_indexed" / "machine" / "good.trf"
    sibling = tmp_path / "site1" / "to_be_indexed" / "machine" / "good.trf"
    original = site / "indexed" / "good.trf"
    for path in (sibling, original):
        path.parent.mkdir(parents=True)
        path.write_bytes(extracted.read_bytes())
    catalogue = {hash_file(original): {"filepath": original.name}}
    (site / "index.json").write_text(json.dumps(catalogue), encoding="utf-8")

    index_logfiles({}, {}, site)
    assert not extracted.exists()
    assert sibling.exists()
    assert original.exists()


@pytest.mark.parametrize(
    "names",
    [
        ("good.trf", "A.trf", "a.trf"),
        ("good.trf", "one/a.trf", "ONE/A.trf"),
        ("good.trf", "a.trf", "a.trf/b.trf"),
        ("good.trf", "A.trf/one/b.trf", "a.trf"),
    ],
)
def test_diagnostic_zip_rejects_members_that_share_a_path(tmp_path, names):
    archive = _archive(tmp_path, names[0])
    with zipfile.ZipFile(archive, "a") as handle:
        for name in names[1:]:
            handle.writestr(name, b"synthetic")
    with pytest.raises(ValueError, match="Conflicting diagnostic ZIP member"):
        extract_diagnostic_zips_and_archive(tmp_path)
    assert archive.exists()
    assert not (tmp_path / "to_be_indexed").exists()


def test_diagnostic_zip_accepts_the_same_name_in_different_folders(tmp_path):
    archive = _archive(tmp_path, "one/a.trf")
    with zipfile.ZipFile(archive, "a") as handle:
        handle.writestr("two/a.trf", b"second")
    extract_diagnostic_zips_and_archive(tmp_path)
    root = tmp_path / "to_be_indexed"
    assert (root / "one" / "a.trf").read_bytes() == b"synthetic log bytes"
    assert (root / "two" / "a.trf").read_bytes() == b"second"


def test_diagnostic_zip_rejects_members_that_differ_only_in_unicode_form(tmp_path):
    # macOS can treat the composed and decomposed forms as one file.
    archive = _archive(tmp_path, "caf\u00e9.trf")
    with zipfile.ZipFile(archive, "a") as handle:
        handle.writestr("cafe\u0301.trf", b"synthetic")
    with pytest.raises(ValueError, match="Conflicting diagnostic ZIP member"):
        extract_diagnostic_zips_and_archive(tmp_path)
    assert not (tmp_path / "to_be_indexed").exists()


def test_diagnostic_zip_keeps_an_earlier_archive(tmp_path):
    archive = _archive(tmp_path, "good.trf")
    earlier = tmp_path / "diagnostics" / "already_indexed" / "linac-1" / archive.name
    earlier.parent.mkdir(parents=True)
    earlier.write_bytes(b"earlier archive")
    with pytest.raises(FileExistsError, match="already archived"):
        extract_diagnostic_zips_and_archive(tmp_path)
    assert earlier.read_bytes() == b"earlier archive"
    assert archive.exists()
    assert not (tmp_path / "to_be_indexed").exists()


def test_diagnostic_zip_keeps_a_different_waiting_logfile(tmp_path):
    archive = _archive(tmp_path, "first.trf")
    with zipfile.ZipFile(archive, "a") as handle:
        handle.writestr("waiting.trf", b"new")
    root = tmp_path / "to_be_indexed"
    root.mkdir()
    (root / "waiting.trf").write_bytes(b"old")
    with pytest.raises(FileExistsError, match="already waiting"):
        extract_diagnostic_zips_and_archive(tmp_path)
    assert (root / "waiting.trf").read_bytes() == b"old"
    assert not (root / "first.trf").exists()
    assert archive.exists()


def test_diagnostic_zip_can_repeat_an_extraction(tmp_path):
    archive = _archive(tmp_path, "good.trf")
    with zipfile.ZipFile(archive, "a") as handle:
        handle.writestr("new.trf", b"new")
    root = tmp_path / "to_be_indexed"
    root.mkdir()
    waiting = root / "good.trf"
    waiting.write_bytes(b"synthetic log bytes")
    # A matching file isn't written again, which an interruption could damage.
    os.utime(waiting, (0, 0))
    extract_diagnostic_zips_and_archive(tmp_path)
    assert waiting.read_bytes() == b"synthetic log bytes"
    assert waiting.stat().st_mtime == 0
    assert (root / "new.trf").read_bytes() == b"new"
    assert not archive.exists()
