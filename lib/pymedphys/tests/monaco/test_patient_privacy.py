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

"""Monaco demographic reads must never cross patient directory boundaries."""

import traceback

from pymedphys._imports import pytest

from pymedphys._monaco import patient


def test_monaco_patient_name_reads_its_own_demographic_file(tmp_path):
    folder = tmp_path / "patient~synthetic"
    folder.mkdir()
    (folder / "demographic.synthetic").write_text(
        "first line\nsecond line\nSURNAME^GIVEN\n", encoding="utf-8"
    )

    assert patient.read_patient_name(folder) == "SURNAME, Given"


def test_missing_monaco_demographics_do_not_disclose_patient_paths(tmp_path):
    private = tmp_path / "patient~synthetic-private-id"
    private.mkdir()

    with pytest.raises(ValueError, match="missing or unsafe") as error:
        patient.read_patient_name(private)

    assert "synthetic-private-id" not in str(error.value)
    assert str(tmp_path) not in str(error.value)


def test_symlinked_monaco_demographic_file_is_rejected(tmp_path):
    folder = tmp_path / "patient~synthetic"
    folder.mkdir()
    unrelated = tmp_path / "other-patient-demographics"
    unrelated.write_text("first\nsecond\nOTHER^PATIENT\n", encoding="utf-8")
    link = folder / "demographic.synthetic"
    try:
        link.symlink_to(unrelated)
    except (OSError, NotImplementedError):
        pytest.skip("Symlinks are not available in this environment")

    with pytest.raises(ValueError, match="missing or unsafe"):
        patient.read_patient_name(folder)


def test_monaco_patient_directory_without_identifier_fails_cleanly(tmp_path):
    directory = tmp_path / "anonymous"
    directory.mkdir()
    with pytest.raises(ValueError, match="Invalid Monaco patient directory"):
        patient.read_patient_name(directory)


def test_second_field_retains_the_original_demographic_mapping(tmp_path):
    folder = tmp_path / "label~marker~suffix"
    folder.mkdir()
    (folder / "demographic.marker").write_text("a\nb\nCORRECT^TEST", encoding="utf-8")
    (folder / "demographic.marker~suffix").write_text(
        "a\nb\nOTHER^TEST", encoding="utf-8"
    )
    assert patient.read_patient_name(folder) == "CORRECT, Test"


@pytest.mark.parametrize("file_link", [True, False])
def test_reject_linked_demographics_and_redirected_patient_folder(tmp_path, file_link):
    actual = tmp_path / "original"
    actual.mkdir()
    source = actual / "demographic.marker"
    source.write_text("a\nb\nOTHER^TEST", encoding="utf-8")
    folder = tmp_path / "label~marker"
    try:
        if file_link:
            folder.mkdir()
            (folder / source.name).hardlink_to(source)
        else:
            folder.symlink_to(actual, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Link type unavailable on this filesystem")
    with pytest.raises(ValueError, match="missing or unsafe"):
        patient.read_patient_name(folder)


def test_native_reader_errors_do_not_disclose_source_paths(tmp_path, monkeypatch):
    folder = tmp_path / "site~synthetic-marker"
    folder.mkdir()
    (folder / "demographic.synthetic-marker").touch()

    def fail(path):
        raise PermissionError(str(path))

    monkeypatch.setattr(patient.utility, "create_read_monaco_file", lambda: fail)
    with pytest.raises(ValueError, match="missing or unsafe") as error:
        patient.read_patient_name(folder)
    formatted = "".join(traceback.format_exception(error.value))
    assert str(tmp_path) not in formatted
    assert "synthetic-marker" not in formatted


def test_refuse_a_patient_directory_junction(tmp_path, monkeypatch):
    folder = tmp_path / "site~marker"
    folder.mkdir()
    (folder / "demographic.marker").write_text("a\nb\nOTHER^TEST", encoding="utf-8")
    monkeypatch.setattr(type(folder), "is_junction", lambda path: path == folder)
    with pytest.raises(ValueError, match="missing or unsafe"):
        patient.read_patient_name(folder)
