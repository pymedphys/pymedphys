"""Do not allow imported Pinnacle UIDs or symlinks to redirect DICOM writes."""

import pytest

from pymedphys._pinnacle import image


@pytest.mark.parametrize(
    "name",
    [
        "../outside.dcm",
        "CT.1/../../outside.dcm",
        r"CT.1\..\outside.dcm",
        "CT:other.dcm",
        "CT.1\x00.dcm",
    ],
)
def test_pinnacle_export_rejects_unsafe_metadata_filename(tmp_path, name):
    folder = tmp_path / "reports"
    folder.mkdir()
    with pytest.raises(ValueError, match="Unsafe Pinnacle DICOM export filename"):
        image._safe_dicom_export_path(folder, name)


def test_pinnacle_export_refuses_preexisting_symlink_to_patient_file(tmp_path):
    output = tmp_path / "reports"
    output.mkdir()
    outside = tmp_path / "unrelated-clinical-record"
    outside.write_bytes(b"must remain untouched")
    link = output / "CT.1.2.dcm"
    try:
        link.symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip("Symlinks are unavailable")

    with pytest.raises(ValueError, match="Unsafe Pinnacle DICOM output path"):
        image._safe_dicom_export_path(output, link.name)

    assert outside.read_bytes() == b"must remain untouched"


def test_pinnacle_export_keeps_valid_uid_filename(tmp_path):
    folder = tmp_path / "reports"
    folder.mkdir()
    assert image._safe_dicom_export_path(folder, "CT.1.2.840.dcm") == str(
        folder / "CT.1.2.840.dcm"
    )
