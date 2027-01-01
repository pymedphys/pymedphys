# Copyright (C) 2026 Jeffrey D. Cooney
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
import os
import stat
import struct

from pymedphys._imports import pytest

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


def _delivery_point(index, identifier, mu, *, first_leaf=b"1.0"):
    """Build a readable point with a bare or NUL-terminated Patient ID."""

    def field(group, element, kind, value):
        key = struct.pack("<HH", group, element) + kind
        return key + len(value).to_bytes(4, "little") + value

    def position(element, value):
        return field(0x300A, element, b"DS\x00R", value)

    return (
        _icom_item(index)
        + field(0x0010, 0x0020, b"LO\x00P", identifier)
        + field(0x0010, 0x0010, b"PN\x00P", b"TEST, QA")
        + field(0x3008, 0x0032, b"DS\x00R", mu)
        + position(0x011E, b"180.000000")
        + position(0x0120, b"17.5")
        + position(0x00B8, b"MLCX")
        + position(0x011C, first_leaf)
        + position(0x011C, b"1.0") * 159
        + position(0x00B8, b"ASYMY")
        + position(0x011C, b"-2.0")
        + position(0x011C, b"3.5")
    )


@pytest.mark.parametrize("identifier", [b"1234+5678\x00", b"1234+56789"])
def test_invalid_id_cannot_archive_a_readable_delivery_under_its_prefix(
    tmp_path, caplog, identifier
):
    listener = patients.PatientIcomData(tmp_path)
    points = [
        _delivery_point(i, identifier, mu) for i, mu in enumerate((b"0.0", b"1.5"))
    ]
    raw = b"".join(points)
    assert patients.validate_data(raw).mu[-1] == 1.5
    for point in points:
        listener.update_data(IP, point)
    listener.update_data(IP, _icom_item(2))

    # MetersetMap searches for this shorter ID using the same glob.
    assert not list(tmp_path.glob("1234_*/*.xz"))
    (archive,) = tmp_path.rglob("*.xz")
    assert archive.parent.name == "invalid_patient_id"
    assert _decompressed(archive) == raw
    assert "Patient ID" in caplog.text


def test_invalid_ids_in_the_same_second_do_not_overwrite_each_other(tmp_path):
    first = _icom_item(0, patient_id="1234+5678")
    second = _icom_item(0, patient_id="1234/5678")
    for item in (first, second, second):
        patients.save_patient_data(START, [item], tmp_path)

    archives = sorted(tmp_path.rglob("*.xz"))
    assert len(archives) == 2
    assert {_decompressed(path) for path in archives} == {first, second}
    assert not list(tmp_path.glob("1234_*/*.xz"))


@pytest.mark.parametrize("reading", [b"0.0", b"5.0"])
def test_listener_keeps_a_single_readable_sample(tmp_path, reading):
    # A single reading gives no interval over which to measure an increase.
    point = _delivery_point(0, b"1234567890", reading)
    listener = patients.PatientIcomData(tmp_path)
    listener.update_data(IP, point)
    listener.update_data(IP, _icom_item(1))

    (archive,) = tmp_path.rglob("*.xz")
    assert archive.parent == tmp_path / "1234567890_TEST, QA"
    assert _decompressed(archive) == point


@pytest.mark.parametrize(
    "identifiers, keep",
    [
        ((b"123456", b"123456"), False),
        ((b"1234+56", b"1234+56"), True),
        ((b"123456", b"654321"), True),
    ],
)
def test_two_zero_mu_samples_are_kept_for_review_only_when_id_is_ambiguous(
    tmp_path, identifiers, keep
):
    points = [_delivery_point(i, value, b"0.0") for i, value in enumerate(identifiers)]
    raw = b"".join(points)
    with pytest.raises(patients.NoMUDelivered):
        patients.validate_data(raw)

    listener = patients.PatientIcomData(tmp_path)
    for point in points:
        listener.update_data(IP, point)
    listener.update_data(IP, _icom_item(2))

    archives = list(tmp_path.rglob("*.xz"))
    if keep:
        (archive,) = archives
        assert (
            archive.parent
            == tmp_path / "unknown_error_in_record" / "invalid_patient_id"
        )
        assert _decompressed(archive) == raw
    else:
        assert not archives


@pytest.mark.parametrize("middle_id", [b"1234+56789", b"9876543210"])
def test_ambiguous_delivery_stays_together_until_the_next_delimiter(
    tmp_path, middle_id
):
    listener = patients.PatientIcomData(tmp_path)
    valid = b"1234567890"
    points = [
        _delivery_point(0, valid, b"0.0"),
        _delivery_point(1, middle_id, b"1.5"),
        _delivery_point(2, valid, b"3.0"),
    ]
    for point in points:
        listener.update_data(IP, point)
    listener.update_data(IP, _icom_item(3))
    (quarantined,) = tmp_path.rglob("*.xz")
    assert quarantined.parent.name == "invalid_patient_id"
    assert _decompressed(quarantined) == b"".join(points)

    following = [_delivery_point(4, valid, b"0.0"), _delivery_point(5, valid, b"2.0")]
    for point in following:
        listener.update_data(IP, point)
    listener.update_data(IP, _icom_item(6))
    (archive,) = tmp_path.glob("1234567890_*/*.xz")
    assert _decompressed(archive) == b"".join(following)


class _Recorder(patients.PatientIcomData):
    """Expose the sequence history independently of active delivery data."""

    def history(self, ip):
        return self._data[ip]


def test_sequence_validation_keeps_only_the_latest_item(tmp_path):
    recorder = _Recorder(tmp_path)
    for sequence in range(1024):
        recorder.update_data(IP, _icom_item(sequence % 256))
    last = _icom_item(255)

    # The full active delivery has a separate buffer. Idle sequence checking
    # must not retain every message ever received by this long-lived service.
    assert recorder.history(IP) == [last]

    recorder.update_data(IP, last)
    assert recorder.history(IP) == [last]
    with pytest.raises(ValueError, match="Duplicate ID, but not duplicate data"):
        recorder.update_data(IP, last + b"changed")
    assert recorder.history(IP) == [last]
    with pytest.raises(ValueError, match="out of order"):
        recorder.update_data(IP, _icom_item(1))

    other_ip = "192.0.2.2"
    recorder.update_data(other_ip, _icom_item(42))
    assert recorder.history(IP) == [last]
    assert recorder.history(other_ip) == [_icom_item(42)]


def test_active_delivery_survives_a_counter_wrap_and_repeat(tmp_path):
    recorder = _Recorder(tmp_path)
    points = [
        _delivery_point(index, b"SYNTHETIC", mu)
        for index, mu in [(254, b"0.0"), (255, b"10.0"), (0, b"15.0")]
    ]
    recorder.update_data(IP, points[0])
    recorder.update_data(IP, points[1])
    other_ip = "192.0.2.2"
    recorder.update_data(other_ip, _icom_item(42))
    recorder.update_data(IP, points[1])
    assert recorder.history(IP) == [points[1]]

    recorder.update_data(IP, points[2])
    assert recorder.history(IP) == [points[2]]
    idle = _icom_item(1)
    recorder.update_data(IP, idle)

    (archive,) = tmp_path.rglob("*.xz")
    saved = _decompressed(archive)
    assert saved == b"".join(points)
    assert tuple(patients.validate_data(saved).mu) == (0, 10, 15)
    assert recorder.history(IP) == [idle]
    assert recorder.history(other_ip) == [_icom_item(42)]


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


def test_unreadable_archive_does_not_prevent_saving_a_second_delivery(
    tmp_path, monkeypatch, caplog
):
    first = [_delivery_point(i, b"123456", mu) for i, mu in enumerate((b"0.0", b"1.5"))]
    second = [
        _delivery_point(0, b"123456", b"0.0"),
        _delivery_point(1, b"123456", b"3.0", first_leaf=b"1.00000000"),
    ]
    assert patients.validate_data(b"".join(second)).mu[-1] == 3.0
    patients.save_patient_data(START, first, tmp_path)
    original = tmp_path / "123456_TEST, QA" / "20260928_100000.xz"
    open_archive = lzma.open

    # Two listeners can create files in a shared directory without having
    # permission to read each other's files.
    def deny_read(path, mode="rb"):
        if path == original and mode.startswith("r"):
            raise PermissionError
        return open_archive(path, mode)

    with monkeypatch.context() as patch:
        patch.setattr(lzma, "open", deny_read)
        patients.save_patient_data(START, second, tmp_path)

    assert _decompressed(original) == b"".join(first)
    (collision,) = (tmp_path / "archive_path_collision").rglob("*.xz")
    assert _decompressed(collision) == b"".join(second)
    assert str(original) in caplog.text
    assert str(collision) in caplog.text
    assert "could not be read for comparison" in caplog.text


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


@pytest.mark.skipif(os.name != "posix", reason="POSIX file modes only")
def test_icom_patient_archive_files_and_directories_are_private(tmp_path):
    item = _icom_item(0, patient_id="123456", patient_name="TEST")
    patients.save_patient_data(START, [item], tmp_path)

    (archive,) = tmp_path.rglob("*.xz")
    assert stat.S_IMODE(archive.stat().st_mode) == 0o600
    assert stat.S_IMODE(archive.parent.stat().st_mode) == 0o700

    # An identical record is skipped. It is never reopened for writing,
    # so existing ownership and access are left to the operator.
    archive.chmod(0o644)
    patients.save_patient_data(START, [item], tmp_path)
    assert stat.S_IMODE(archive.stat().st_mode) == 0o644
    with lzma.open(archive) as compressed:
        assert compressed.read() == item


@pytest.mark.skipif(os.name != "posix", reason="POSIX file modes only")
def test_archive_modes_include_collisions_and_both_error_paths(tmp_path):
    root = tmp_path / "patients"
    first = [
        _delivery_point(0, b"SYNTHETIC", b"0.0"),
        _delivery_point(1, b"SYNTHETIC", b"10.0"),
    ]
    second = [first[0], _delivery_point(1, b"SYNTHETIC", b"15.0")]
    invalid = [_icom_item(0, "TEST+ID")]
    unreadable = [_icom_item(0, "SYNTHETIC", "TEST")]

    old = os.umask(0)
    try:
        for recording in (first, second, invalid, unreadable):
            patients.save_patient_data(START, recording, root)
    finally:
        os.umask(old)

    error = root / "unknown_error_in_record"
    assert (error / "invalid_patient_id").is_dir()
    assert (root / "archive_path_collision").is_dir()
    for directory in [root, *root.rglob("*")]:
        if directory.is_dir():
            assert stat.S_IMODE(directory.stat().st_mode) == 0o700
    archives = list(root.rglob("*.xz"))
    assert len(archives) == 4
    assert all(stat.S_IMODE(file.stat().st_mode) == 0o600 for file in archives)
    assert {_decompressed(file) for file in archives} == {
        b"".join(recording) for recording in (first, second, invalid, unreadable)
    }


def test_an_archive_link_cannot_substitute_for_a_local_record(tmp_path):
    root = tmp_path / "patients"
    points = [
        _delivery_point(0, b"SYNTHETIC", b"0.0"),
        _delivery_point(1, b"SYNTHETIC", b"10.0"),
    ]
    patients.save_patient_data(START, points, root)
    (path,) = root.rglob("*.xz")
    external = tmp_path / "outside.xz"
    path.rename(external)
    original = external.read_bytes()
    try:
        path.symlink_to(external)
    except (OSError, NotImplementedError):
        pytest.skip("File symlinks are unavailable")

    patients.save_patient_data(START, points, root)
    assert path.is_symlink()
    assert external.read_bytes() == original
    (saved,) = (root / "archive_path_collision").rglob("*.xz")
    assert _decompressed(saved) == b"".join(points)
