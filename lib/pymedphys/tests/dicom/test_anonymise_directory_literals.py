# Copyright (C) 2026 Matthew Jennings
# Copyright (C) 2026 Jeffrey D. Cooney
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""DICOM anonymisation auditing must inspect the requested literal directory."""

import os
from pathlib import Path

from pymedphys._imports import pydicom, pytest

from pymedphys._dicom.anonymise import core


def test_anonymity_audit_scans_bracketed_directory_name(tmp_path, monkeypatch):
    patient = tmp_path / "patient[1]"
    nested = patient / "series"
    nested.mkdir(parents=True)
    sensitive = nested / "plan.dcm"
    sensitive.write_bytes(b"synthetic non-anonymised contents")

    visited = []

    def fake_is_anonymised_file(path, ignore_private_tags=False):
        assert not ignore_private_tags
        visited.append(Path(path))
        return False

    monkeypatch.setattr(core, "is_anonymised_file", fake_is_anonymised_file)

    assert core.is_anonymised_directory(patient) is False
    assert visited == [sensitive]


def test_anonymity_audit_never_scans_matching_sibling(tmp_path, monkeypatch):
    patient = tmp_path / "patient[1]"
    neighbour = tmp_path / "patient1"
    patient.mkdir()
    neighbour.mkdir()
    intended = patient / "intended.dcm"
    unrelated = neighbour / "unrelated.dcm"
    intended.write_bytes(b"synthetic")
    unrelated.write_bytes(b"synthetic")

    visited = []

    def fake_is_anonymised_file(path, ignore_private_tags=False):
        assert ignore_private_tags
        visited.append(Path(path))
        return True

    monkeypatch.setattr(core, "is_anonymised_file", fake_is_anonymised_file)

    assert core.is_anonymised_directory(patient, ignore_private_tags=True) is True
    assert visited == [intended]


def test_anonymity_audit_rejects_linked_subtree(tmp_path):
    root = tmp_path / "requested"
    outside = tmp_path / "other_patient"
    root.mkdir()
    outside.mkdir()
    (outside / "plan.dcm").write_bytes(b"synthetic sensitive record")
    try:
        (root / "linked").symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Directory symlinks are unavailable")

    assert core.is_anonymised_directory(root) is False


def test_anonymity_audit_rejects_linked_dicom_file(tmp_path):
    root = tmp_path / "requested"
    root.mkdir()
    outside = tmp_path / "other_patient.dcm"
    outside.write_bytes(b"synthetic sensitive record")
    try:
        (root / "linked.dcm").symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip("File symlinks are unavailable")

    assert core.is_anonymised_directory(root) is False


def test_audit_checks_dot_files_and_uses_platform_suffix_matching(
    tmp_path, monkeypatch
):
    hidden = tmp_path / ".hidden"
    hidden.mkdir()
    (hidden / ".instance.dcm").touch()
    (hidden / "other.DCM").touch()
    visited = []

    def record(path, **_kwargs):
        visited.append(path.name)
        return True

    monkeypatch.setattr(core, "is_anonymised_file", record)
    assert core.is_anonymised_directory(tmp_path)
    expected = [".instance.dcm"]
    if os.name == "nt":
        expected.append("other.DCM")
    assert sorted(visited) == expected


def test_empty_audit_requires_an_accessible_tree(tmp_path, monkeypatch):
    child = tmp_path / "empty"
    assert not core.is_anonymised_directory(child)
    child.mkdir()
    assert core.is_anonymised_directory(tmp_path)
    scan = os.scandir

    def inaccessible(path):
        if path == str(child):
            raise PermissionError
        return scan(path)

    monkeypatch.setattr(os, "scandir", inaccessible)
    assert not core.is_anonymised_directory(tmp_path)


def test_audit_refuses_an_unreadable_dicom_file(tmp_path, monkeypatch):
    (tmp_path / "instance.dcm").touch()

    def refuse(*_args, **_kwargs):
        raise PermissionError

    monkeypatch.setattr(core, "is_anonymised_file", refuse)
    assert not core.is_anonymised_directory(tmp_path)


@pytest.mark.pydicom
@pytest.mark.usefixtures("pydicom_behaviour")
def test_audit_refuses_a_file_without_a_dicom_header(tmp_path, caplog):
    (tmp_path / "synthetic-private.dcm").write_bytes(b"incomplete")
    assert core.is_anonymised_directory(tmp_path) is False
    assert "synthetic-private" not in caplog.text


@pytest.mark.parametrize(
    "error", [EOFError, ValueError, pydicom.errors.BytesLengthException]
)
def test_audit_refuses_decoding_errors(tmp_path, monkeypatch, caplog, error):
    (tmp_path / "instance.dcm").touch()

    def fail(*_args, **_kwargs):
        raise error("synthetic-private")

    monkeypatch.setattr(core, "is_anonymised_file", fail)
    assert core.is_anonymised_directory(tmp_path) is False
    assert "synthetic-private" not in caplog.text


def test_audit_rejects_a_junction_before_descent(tmp_path, monkeypatch):
    linked = tmp_path / "junction"
    linked.mkdir()
    monkeypatch.setattr(Path, "is_junction", lambda path: path == linked)
    assert not core.is_anonymised_directory(tmp_path)
