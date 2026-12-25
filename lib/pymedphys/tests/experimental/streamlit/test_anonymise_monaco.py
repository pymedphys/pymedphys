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

"""Where the Monaco anonymisation app creates and deletes files."""

import os
import pathlib
from types import SimpleNamespace
import stat
import zipfile

from pymedphys._imports import pytest

pytest.importorskip("streamlit")

# The app imports the Streamlit utilities at import time, so this import must
# come after the skip guard.
from pymedphys._experimental.streamlit.apps import anonymise_monaco as app  # noqa: E402
from pymedphys._experimental.streamlit.apps.anonymise_monaco import (  # noqa: E402
    _ignore_patient_data_files,
    _path_within,
    _reject_source_links,
    _reserve_private_export,
)


def test_file_name_resolves_inside_directory(tmp_path):
    path = _path_within(tmp_path, "012345.zip")

    assert path == pathlib.Path(os.path.realpath(tmp_path), "012345.zip")


@pytest.mark.parametrize(
    "name",
    [
        "../012345.zip",
        "../export-other/synthetic.zip",
        "archive/../../012345.zip",
        "..",
        ".",
    ],
)
def test_file_name_leaving_directory_is_refused(tmp_path, name):
    directory = tmp_path / "export"
    directory.mkdir()

    with pytest.raises(ValueError):
        _path_within(directory, name)


def test_absolute_file_name_is_refused(tmp_path):
    directory = tmp_path / "export"
    directory.mkdir()

    with pytest.raises(ValueError):
        _path_within(directory, str(tmp_path / "012345.zip"))


def test_symbolic_link_out_of_directory_is_refused(tmp_path):
    directory = tmp_path / "export"
    directory.mkdir()
    outside = tmp_path / "export-other"
    outside.mkdir()
    try:
        (directory / "link").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("Creating symbolic links is not permitted here")

    with pytest.raises(ValueError):
        _path_within(directory, "link/012345.zip")


def test_chained_links_cannot_lead_into_a_sibling_directory(tmp_path):
    export = tmp_path / "export"
    export.mkdir()
    sibling = tmp_path / "export-other"
    sibling.mkdir()
    try:
        (export / "outside").symlink_to(sibling, target_is_directory=True)
        (export / "alias").symlink_to(export / "outside", target_is_directory=True)
    except OSError:
        pytest.skip("Creating symbolic links is not permitted here")

    with pytest.raises(ValueError):
        _path_within(export, "alias/synthetic.zip")


def test_root_alias_and_normalised_internal_path_remain_usable(tmp_path):
    export = tmp_path / "export"
    export.mkdir()
    alias = tmp_path / "export-alias"
    try:
        alias.symlink_to(export, target_is_directory=True)
    except OSError:
        pytest.skip("Creating symbolic links is not permitted here")

    result = _path_within(alias, "nested/../synthetic.zip")
    assert result == pathlib.Path(export.resolve(), "synthetic.zip")


def test_symbolic_link_inside_directory_is_the_entry_itself(tmp_path):
    """Deleting a patient's zip file that is a link to another export removes
    the link, not the other export."""
    directory = tmp_path / "export"
    directory.mkdir()
    other_export = directory / "654321.zip"
    other_export.write_bytes(b"another patient's export")
    link = directory / "012345.zip"
    try:
        link.symlink_to(other_export)
    except OSError:
        pytest.skip("Creating symbolic links is not permitted here")

    path = _path_within(directory, "012345.zip")
    path.unlink()

    assert not os.path.lexists(link)
    assert other_export.read_bytes() == b"another patient's export"


def test_symbolic_link_to_a_file_outside_directory_is_refused(tmp_path):
    directory = tmp_path / "export"
    directory.mkdir()
    try:
        (directory / "012345.zip").symlink_to(tmp_path / "012345.zip")
    except OSError:
        pytest.skip("Creating symbolic links is not permitted here")

    with pytest.raises(ValueError):
        _path_within(directory, "012345.zip")


@pytest.mark.parametrize(
    ("name", "excluded"),
    [
        ("RTDOSE.DCM", True),
        ("rtplan.dcm", True),
        ("series.DcM", True),
        ("instance.dicom", True),
        ("DEMOGRAPHIC.012345", True),
        ("demographic.000000", True),
        ("safe-readme.txt", False),
    ],
)
def test_patient_data_exclusion_is_case_insensitive(name, excluded):
    assert (name in _ignore_patient_data_files("unused", [name])) is excluded


def test_monaco_source_without_links_is_accepted(tmp_path):
    patient = tmp_path / "patient"
    patient.mkdir()
    (patient / "nested").mkdir()
    (patient / "nested" / "safe.txt").write_text("synthetic", encoding="utf-8")

    _reject_source_links(patient)


@pytest.mark.parametrize("kind", ["file", "directory", "root"])
def test_monaco_source_refuses_linked_external_content(tmp_path, kind):
    patient = tmp_path / "patient"
    outside = tmp_path / "outside"
    outside.mkdir()
    target = outside / "private.txt" if kind == "file" else outside
    if kind == "file":
        target.write_text("synthetic-private", encoding="utf-8")
    link = patient if kind == "root" else patient / "plan" / "linked"
    link.parent.mkdir(parents=True, exist_ok=True)
    try:
        link.symlink_to(target, target_is_directory=kind != "file")
    except (OSError, NotImplementedError):
        pytest.skip("Creating symbolic links is not permitted here")

    with pytest.raises(ValueError, match="symbolic link") as error:
        _reject_source_links(patient)
    assert str(tmp_path) not in str(error.value)


def test_monaco_source_scan_must_finish(tmp_path, monkeypatch):
    def refuse(_path):
        raise PermissionError("synthetic-source")

    with monkeypatch.context() as patch:
        patch.setattr(os, "scandir", refuse)
        with pytest.raises(ValueError, match="Could not check") as error:
            _reject_source_links(tmp_path)
    assert "synthetic-source" not in str(error.value)


@pytest.fixture(name="monaco_export")
def fixture_monaco_export(tmp_path, monkeypatch):
    patient = tmp_path / "source" / "synthetic~012345"
    (patient / "plan").mkdir(parents=True)
    output = tmp_path / "new" / "exports"
    monkeypatch.setattr(
        app, "st", SimpleNamespace(write=lambda *_: None, button=lambda *_: True)
    )
    monkeypatch.setattr(app, "_config", SimpleNamespace(get_config=dict))
    monkeypatch.setattr(
        app.st_monaco,
        "monaco_patient_directory_picker",
        lambda *_a, **_kw: (
            "site",
            patient.parent,
            "012345",
            patient / "plan",
            patient,
        ),
    )
    monkeypatch.setattr(
        app.st_misc, "get_site_and_directory", lambda *_a, **_kw: ("site", output)
    )
    return patient, output


def test_link_rejection_precedes_copy(monaco_export, monkeypatch):
    patient, output = monaco_export
    target = patient.parent / "outside"
    target.write_text("synthetic", encoding="utf-8")
    try:
        (patient / "plan" / "alias").symlink_to(target)
    except (OSError, NotImplementedError):
        pytest.skip("Creating symbolic links is not permitted here")
    monkeypatch.setattr(
        app.shutil, "copytree", lambda *_a, **_kw: pytest.fail("copied")
    )
    with pytest.raises(ValueError, match="symbolic link"):
        app.main()
    assert not output.exists()


@pytest.mark.skipif(
    os.name == "nt", reason="POSIX permissions are not portable to Windows"
)
def test_export_archive_is_reserved_with_private_permissions(tmp_path):
    export = tmp_path / "anonymised.zip"
    with _reserve_private_export(export) as stream:
        stream.write(b"synthetic")

    assert export.is_file()
    assert stat.S_IMODE(export.stat().st_mode) & 0o077 == 0

    with pytest.raises(FileExistsError), _reserve_private_export(export):
        pytest.fail("reopened an existing export")
    assert export.read_bytes() == b"synthetic"


def test_export_archive_reservation_refuses_symlink(tmp_path):
    destination = tmp_path / "destination.zip"
    destination.write_bytes(b"existing private contents")
    link = tmp_path / "anonymised.zip"
    try:
        link.symlink_to(destination)
    except OSError:
        pytest.skip("Creating symbolic links is not permitted here")

    with pytest.raises(FileExistsError), _reserve_private_export(link):
        pytest.fail("followed an existing link")
    assert destination.read_bytes() == b"existing private contents"


def test_private_first_export_preserves_files_and_replaces_demographics(monaco_export):
    patient, output = monaco_export
    (patient / "plan" / "ordinary.txt").write_bytes(b"ordinary data")
    (patient / "plan" / "excluded.dCm").write_bytes(b"excluded")
    (patient / "excluded.DiCoM").write_bytes(b"excluded")
    (patient / "DEMOGRAPHIC.012345").write_bytes(b"source demographics")
    (patient / "empty").mkdir()
    assert not output.exists()
    old_mask = os.umask(0)
    try:
        app.main()
    finally:
        os.umask(old_mask)
    result = output / "012345.zip"
    if os.name == "posix":
        assert stat.S_IMODE(output.stat().st_mode) == 0o700
        assert stat.S_IMODE(result.stat().st_mode) == 0o600
    with zipfile.ZipFile(result) as archive:
        root = patient.name + "/"
        assert sorted(archive.namelist()) == sorted(
            [
                root,
                root + "plan/",
                root + "empty/",
                root + "plan/ordinary.txt",
                root + "demographic.012345",
            ]
        )
        assert archive.testzip() is None
        assert archive.read(root + "plan/ordinary.txt") == b"ordinary data"
        replacement = archive.read(root + "demographic.012345")
        assert b"012345" in replacement.splitlines()[3]
        assert b"source demographics" not in replacement


def test_zip_failure_removes_only_the_new_archive(monaco_export, monkeypatch):
    _, output = monaco_export
    output.mkdir(parents=True)
    existing = output / "other.zip"
    existing.write_bytes(b"earlier")

    def fail_write(*_args, **_kwargs):
        raise OSError("synthetic-source")

    monkeypatch.setattr(zipfile.ZipFile, "write", fail_write)
    with pytest.raises(OSError, match="Could not write") as error:
        app.main()
    assert "synthetic-source" not in str(error.value)
    assert list(output.iterdir()) == [existing]
    assert existing.read_bytes() == b"earlier"


@pytest.mark.skipif(os.name == "nt", reason="Requires renaming an open file")
def test_reservation_does_not_reopen_or_remove_a_replacement(tmp_path):
    path = tmp_path / "archive.zip"
    renamed = tmp_path / "renamed.zip"
    with (
        pytest.raises(RuntimeError, match="interrupted"),
        _reserve_private_export(path) as stream,
    ):
        path.rename(renamed)
        path.write_bytes(b"replacement")
        stream.write(b"synthetic")
        raise RuntimeError("interrupted")
    assert path.read_bytes() == b"replacement"
    assert renamed.read_bytes() == b"synthetic"
