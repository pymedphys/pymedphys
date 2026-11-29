"""Monaco demographic reads must never cross patient directory boundaries."""

import pytest

from pymedphys._monaco import patient


def test_monaco_patient_name_reads_its_own_demographic_file(tmp_path):
    folder = tmp_path / "patient~synthetic"
    folder.mkdir()
    (folder / "demographic.synthetic").write_text(
        "first line\\nsecond line\\nSURNAME^GIVEN\\n", encoding="utf-8"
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
    unrelated.write_text("first\\nsecond\\nOTHER^PATIENT\\n", encoding="utf-8")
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
