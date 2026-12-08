# Copyright (C) 2026 Marchant Van der Walt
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

import logging
import lzma

from pymedphys._data import download
from pymedphys._icom import patients

IP = "192.168.100.200"
START = "2026-09-28T10:00:00"


def _icom_item(index, patient_id=None, patient_name=None):
    """Return a minimal iCOM data item.

    It holds a timestamp, the item's index in the stream, and optionally the
    Patient ID and Patient Name fields. It is not a delivery that pymedphys
    can read, so the archiver keeps it under ``unknown_error_in_record``, in a
    folder named after the patient.
    """
    item = b"\x00" * 8 + b"2026-09-2810:00:00" + bytes([index])
    if patient_id is not None:
        item += _icom_field(b"0 \x00LO\x00P", patient_id)
    if patient_name is not None:
        item += _icom_field(b"0\x10\x00PN\x00P", patient_name)
    return item


def _icom_field(key, text):
    """Return an iCOM field: its key, the 32-bit little-endian length of its
    value, and the value, which ends in a NUL."""
    value = text.encode() + b"\x00"
    return key + len(value).to_bytes(4, "little") + value


def test_patient_folder_name_is_valid_on_windows(tmp_path):
    """A double quote in a patient's name, which Windows does not allow in
    folder names, is encoded in the name of the patient's archive folder."""
    item = _icom_item(0, patient_id="123456", patient_name='SMITH, JOHN "JACK"')

    patients.save_patient_data(START, [item], tmp_path)

    (archive,) = tmp_path.rglob("*.xz")
    assert archive.parent.name == "123456_SMITH, JOHN %22JACK%22"
    with lzma.open(archive) as f:
        assert f.read() == item


def test_a_delivery_is_archived_when_its_patient_fields_are_ten_bytes_long(tmp_path):
    """With its terminating NUL, a 9-character Patient ID or Patient Name is
    10 bytes long, and the byte for that length is a newline."""
    delivery = _icom_item(0, patient_id="123456789", patient_name="DOE, JANE")
    patient_icom_data = patients.PatientIcomData(tmp_path)

    patient_icom_data.update_data(IP, delivery)
    patient_icom_data.update_data(IP, _icom_item(1))

    archives = list(tmp_path.rglob("*.xz"))
    assert [archive.parent.name for archive in archives] == ["123456789_DOE, JANE"]
    with lzma.open(archives[0]) as f:
        assert f.read() == delivery


def test_a_delivery_that_cannot_be_archived_does_not_stop_recording(tmp_path, caplog):
    # A file where the archive folder should be makes archiving fail.
    patients_dir = tmp_path / "patients"
    patients_dir.write_text("")
    patient_icom_data = patients.PatientIcomData(patients_dir)

    patient_icom_data.update_data(
        IP, _icom_item(0, patient_id="123456", patient_name="SMITH")
    )
    with caplog.at_level(logging.ERROR):
        patient_icom_data.update_data(IP, _icom_item(1))

    assert f"Could not archive the delivery that started at {START}." in caplog.text

    # The next delivery is recorded and archived on its own.
    patients_dir.unlink()
    patients_dir.mkdir()
    next_delivery = _icom_item(2, patient_id="654321", patient_name="JONES")
    patient_icom_data.update_data(IP, next_delivery)
    patient_icom_data.update_data(IP, _icom_item(3))

    (archive,) = patients_dir.rglob("*.xz")
    assert archive.parent.name == "654321_JONES"
    with lzma.open(archive) as f:
        assert f.read() == next_delivery


def _two_recorded_deliveries_of_one_patient():
    """Return two different recorded deliveries of one patient from the iCOM
    demonstration records, which pymedphys can read."""
    paths = [
        path
        for path in download.zip_data_paths("metersetmap-gui-e2e-data.zip")
        if path.suffix == ".xz" and path.parent.name.startswith("979797_")
    ]
    records = []
    for path in sorted(paths)[1:3]:
        with lzma.open(path) as f:
            records.append(f.read())

    assert records[0] != records[1]
    return records


def _decompressed(path):
    with lzma.open(path) as f:
        return f.read()


def test_deliveries_that_share_an_archive_path_are_both_kept(tmp_path, caplog):
    """Two sources can record deliveries of one patient that start in the
    same second, and then the archive path is the same. The second delivery
    must not replace the first."""
    first, second = _two_recorded_deliveries_of_one_patient()

    with caplog.at_level(logging.WARNING):
        patients.save_patient_data(START, [first], tmp_path)
        patients.save_patient_data(START, [second], tmp_path)

    normal_path = tmp_path / "979797_PHYSICS, TEST" / "20260928_100000.xz"
    assert _decompressed(normal_path) == first

    (collision,) = (path for path in tmp_path.rglob("*.xz") if path != normal_path)
    assert collision.parent.parent.name == "archive_path_collision"
    assert _decompressed(collision) == second
    assert f"{normal_path} already holds a different record" in caplog.text
    assert str(collision) in caplog.text


def test_a_record_already_archived_at_its_path_is_not_archived_again(tmp_path):
    (first,) = _two_recorded_deliveries_of_one_patient()[:1]

    patients.save_patient_data(START, [first], tmp_path)
    archives = sorted(tmp_path.rglob("*.xz"))
    patients.save_patient_data(START, [first], tmp_path)

    assert len(archives) == 1
    assert sorted(tmp_path.rglob("*.xz")) == archives
