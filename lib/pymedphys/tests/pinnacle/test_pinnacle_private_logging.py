"""Routine Pinnacle logging must not expose private patient paths or records."""

import logging
from types import SimpleNamespace

import pytest

from pymedphys._pinnacle import pinnacle, pinnacle_image


def test_pinnacle_patient_read_does_not_log_the_patient_folder(
    tmp_path, monkeypatch, caplog
):
    private_path = tmp_path / "patient-synthetic-private-id"
    private_path.mkdir()
    monkeypatch.setattr(
        pinnacle,
        "pinn_to_dict",
        lambda _path: {
            "LastName": "PRIVATE",
            "FirstName": "SYNTHETIC",
            "MiddleName": "X",
            "DateOfBirth": "01/02/2000",
        },
    )
    logger = logging.getLogger("pinnacle.synthetic-privacy")
    with pytest.warns(UserWarning, match="research purposes only"):
        exporter = pinnacle.PinnacleExport(str(private_path), logger=logger)

    with caplog.at_level(logging.DEBUG, logger=logger.name):
        assert exporter.patient_info["FullName"] == "PRIVATE^SYNTHETIC^X^"

    assert "patient-synthetic-private-id" not in caplog.text
    assert "demographic" in caplog.text.lower()


def test_pinnacle_missing_image_info_error_omits_patient_identifier(
    tmp_path, caplog
):
    private_path = tmp_path / "patient-synthetic-private-id"
    logger = logging.getLogger("pinnacle.synthetic-image-privacy")
    image = pinnacle_image.PinnacleImage(
        SimpleNamespace(logger=logger),
        str(private_path),
        {"ImageSetID": "secret-synthetic-image-id"},
    )

    with caplog.at_level(logging.WARNING, logger=logger.name):
        assert image.image_info is None

    assert "ImageInfo" in caplog.text
    assert "patient-synthetic-private-id" not in caplog.text
    assert "secret-synthetic-image-id" not in caplog.text
