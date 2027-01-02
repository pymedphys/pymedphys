# Copyright (C) 2026-2027 Matthew Jennings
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


"""DICOM diagnostics must not disclose patient-bearing filenames or UIDs."""

import contextlib
import io
import logging
import threading
import warnings
from types import SimpleNamespace
from unittest.mock import Mock

from pymedphys._imports import pydicom, pynetdicom, pytest
from pymedphys._dicom.connect import send
from pymedphys._dicom.connect.base import _storage_connection_handler
from pymedphys._dicom.connect.diagnostics import transfer_command_diagnostics
from pymedphys._dicom.connect.listen import DicomListener
from pymedphys._dicom.connect.send import DicomSender
from pymedphys.cli import define_parser


def _synthetic_dataset():
    ds = pydicom.Dataset()
    ds.PatientID = "SYNTHETIC_PRIVATE_PATIENT"
    ds.StudyInstanceUID = pydicom.uid.generate_uid()
    ds.SeriesInstanceUID = pydicom.uid.generate_uid()
    ds.SOPClassUID = pydicom.uid.RTPlanStorage
    ds.SOPInstanceUID = pydicom.uid.generate_uid()
    ds.file_meta = pydicom.dataset.FileMetaDataset()
    ds.file_meta.TransferSyntaxUID = pydicom.uid.ImplicitVRLittleEndian
    return ds


@pytest.mark.pydicom
@pytest.mark.usefixtures("pydicom_behaviour")
def test_received_dicom_paths_are_not_logged(tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    ds = _synthetic_dataset()
    event = SimpleNamespace(
        dataset=ds,
        context=SimpleNamespace(transfer_syntax=pydicom.uid.ImplicitVRLittleEndian),
    )
    listener = DicomListener(storage_directory=tmp_path / "SYNTHETIC_PRIVATE_STORAGE")

    with caplog.at_level(logging.DEBUG):
        status = listener.on_c_store(event)

    assert status.Status == 0x0000
    assert "SYNTHETIC_PRIVATE" not in caplog.text
    assert str(ds.SOPInstanceUID) not in caplog.text


@pytest.mark.pydicom
def test_sent_dicom_uid_is_not_logged(monkeypatch, caplog):
    association = Mock()
    association.is_established = True
    ae = Mock()
    ae.associate.return_value = association
    monkeypatch.setattr(pynetdicom, "AE", lambda: ae)
    ds = pydicom.Dataset()
    ds.SOPInstanceUID = pydicom.uid.generate_uid()

    with caplog.at_level(logging.DEBUG):
        DicomSender().send([ds])

    assert str(ds.SOPInstanceUID) not in caplog.text


@pytest.mark.pydicom
def test_invalid_input_filename_is_not_logged(monkeypatch, caplog):

    class FakeSender:
        def __init__(self, **_kwargs):
            pass

        def verify(self):
            return True

    def invalid_dicom(path):
        if path.name == "valid.dcm":
            return pydicom.Dataset()
        raise pydicom.errors.InvalidDicomError("synthetic invalid DICOM")

    monkeypatch.setattr(send, "DicomSender", FakeSender)
    monkeypatch.setattr(pydicom, "dcmread", invalid_dicom)
    args = SimpleNamespace(
        host="127.0.0.1",
        port=11112,
        aetitle="TEST",
        dcmfiles=["valid.dcm", "SYNTHETIC_PRIVATE_PATIENT.dcm"],
    )

    with caplog.at_level(logging.ERROR), pytest.raises(SystemExit) as caught:
        send.send_cli(args)

    assert caught.value.code == 1
    assert "Invalid DICOM file provided at position 2" in caplog.text
    assert "SYNTHETIC_PRIVATE" not in caplog.text


@pytest.mark.pydicom
@pytest.mark.usefixtures("pydicom_behaviour")
@pytest.mark.parametrize("blocked", [False, True])
def test_loopback_omits_identifiers_but_reports_storage_status(
    tmp_path, caplog, capsys, blocked
):
    dataset = _synthetic_dataset()
    source = tmp_path / "SYNTHETIC_PRIVATE_SOURCE.dcm"
    dataset.save_as(source, enforce_file_format=True)
    storage = tmp_path / "SYNTHETIC_PRIVATE_STORAGE"
    if blocked:
        storage.touch()  # Directory creation must fail even when running as root.
    caplog.set_level(logging.DEBUG)
    caplog.set_level(logging.DEBUG, logger="pynetdicom")
    listener = DicomListener(storage_directory=storage, port=0)
    listener.start()
    try:
        sender = DicomSender(port=listener.port)
        (response,) = sender.send([source])
    finally:
        listener.stop()

    expected = 0xA700 if blocked else 0x0000
    assert response.Status == expected
    captured = capsys.readouterr()
    output = caplog.text + captured.err + captured.out
    for marker in (
        "SYNTHETIC_PRIVATE",
        dataset.StudyInstanceUID,
        dataset.SeriesInstanceUID,
        dataset.SOPInstanceUID,
    ):
        assert marker not in output
    assert f"DICOM object 1 C-STORE status 0x{expected:04X}" in caplog.text
    if blocked:
        assert "Could not store DICOM object" in caplog.text
    else:
        assert "DICOM object received" in caplog.text
        (received,) = storage.rglob("*.dcm")
        assert pydicom.dcmread(received).SOPInstanceUID == dataset.SOPInstanceUID


@pytest.mark.pydicom
def test_only_this_associations_default_dimse_handlers_are_removed():
    ae = pynetdicom.AE()
    local = pynetdicom.association.Association(ae, mode="requestor")
    unrelated = pynetdicom.association.Association(ae, mode="requestor")
    notifications = [pynetdicom.evt.EVT_DIMSE_RECV, pynetdicom.evt.EVT_DIMSE_SENT]
    original = [list(unrelated.get_handlers(evt)) for evt in notifications]
    observer = Mock()
    for evt in notifications:
        local.bind(evt, observer)

    opened, callback = _storage_connection_handler()
    assert opened == pynetdicom.evt.EVT_CONN_OPEN
    callback(SimpleNamespace(assoc=local))

    for evt, defaults in zip(notifications, original):
        assert local.get_handlers(evt) == [(observer, None)]
        assert unrelated.get_handlers(evt) == defaults


@pytest.mark.pydicom
def test_send_cli_reports_a_missing_input_by_type(
    tmp_path, monkeypatch, capsys, caplog
):
    monkeypatch.setattr(DicomSender, "verify", lambda _: True)
    missing = tmp_path / "SYNTHETIC_PRIVATE_MISSING.dcm"
    args = SimpleNamespace(
        host="127.0.0.1", port=11112, aetitle="TEST", dcmfiles=[str(missing)]
    )
    caplog.set_level(logging.DEBUG)

    with pytest.raises(SystemExit) as caught:
        send.send_cli(args)

    assert caught.value.code == 1
    captured = capsys.readouterr()
    assert "FileNotFoundError" in captured.err
    assert "SYNTHETIC_PRIVATE" not in captured.err + captured.out + caplog.text


class _UndecodableEvent:
    """Raise what pydicom does for a value of the wrong length."""

    @property
    def dataset(self):
        raise pydicom.errors.BytesLengthException("b'SYNTHETIC_PRIVATE'")


@pytest.mark.pydicom
def test_an_object_that_cannot_be_decoded_is_refused_without_its_values(
    tmp_path, caplog
):
    caplog.set_level(logging.DEBUG)
    listener = DicomListener(storage_directory=tmp_path)

    status = listener.on_c_store(_UndecodableEvent())

    assert status.Status == 0xC211
    assert "its data could not be used (byteslengthexception)" in caplog.text.lower()
    assert "SYNTHETIC_PRIVATE" not in caplog.text + status.ErrorComment


@pytest.mark.pydicom
def test_an_object_without_an_identifier_is_refused(tmp_path, caplog):
    dataset = _synthetic_dataset()
    del dataset.StudyInstanceUID
    listener = DicomListener(storage_directory=tmp_path)

    context = SimpleNamespace(transfer_syntax=pydicom.uid.ExplicitVRLittleEndian)

    status = listener.on_c_store(SimpleNamespace(dataset=dataset, context=context))

    assert status.Status == 0xC211
    assert "(AttributeError)" in caplog.text
    assert not list(tmp_path.rglob("*.dcm"))


@contextlib.contextmanager
def _root_log():
    """What a command's log shows, which the root logger's handlers write."""
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    root = logging.getLogger()
    level = root.level
    root.addHandler(handler)
    root.setLevel(logging.DEBUG)
    try:
        yield stream
    finally:
        root.setLevel(level)
        root.removeHandler(handler)


@pytest.mark.pydicom
@pytest.mark.parametrize("command", [True, False])
def test_commands_hide_identifiers_logged_in_pynetdicoms_threads(tmp_path, command):
    dataset = _synthetic_dataset()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        # pynetdicom quotes a UID that doesn't conform, on both sides.
        dataset.SOPInstanceUID = "1.2.SYNTHETIC_PRIVATE"
    with _root_log() as log:
        listener = DicomListener(storage_directory=tmp_path, port=0)
        with transfer_command_diagnostics() if command else contextlib.nullcontext():
            listener.start()
            try:
                (response,) = DicomSender(port=listener.port).send([dataset])
            finally:
                listener.stop()

    assert response.Status == 0x0000
    # Without the command's filter, this transfer does show the identifier.
    assert ("SYNTHETIC_PRIVATE" in log.getvalue()) is not command
    assert ("pynetdicom reported a problem" in log.getvalue()) is command


@pytest.mark.pydicom
@pytest.mark.parametrize(
    "blocked, status, message",
    [(False, None, "pynetdicom reported a problem"), (True, 1, "1 of 2 files")],
)
def test_the_send_command_hides_identifiers_and_reports_failures(
    tmp_path, blocked, status, message
):
    paths = []
    for number in range(2):
        dataset = _synthetic_dataset()
        if number == 0:
            dataset.Modality = "CT"
            dataset.StudyInstanceUID = "1.2.5"
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            dataset.SOPInstanceUID = f"1.2.SYNTHETIC_PRIVATE.{number}"
            dataset.file_meta.MediaStorageSOPInstanceUID = dataset.SOPInstanceUID
            paths.append(tmp_path / f"SYNTHETIC_PRIVATE_{number}.dcm")
            dataset.save_as(paths[-1], enforce_file_format=True)

    storage = tmp_path / "storage"
    listener = DicomListener(storage_directory=storage, port=0)
    if blocked:
        store = listener.on_c_store
        refused = pydicom.Dataset()
        refused.Status = 0xA700
        listener.on_c_store = lambda event: (
            refused if event.dataset.StudyInstanceUID == "1.2.5" else store(event)
        )
    listener.start()
    args = SimpleNamespace(
        host="127.0.0.1", port=listener.port, aetitle="TEST", dcmfiles=paths
    )
    try:
        with _root_log() as log:
            with (
                pytest.raises(SystemExit) if blocked else contextlib.nullcontext() as e
            ):
                send.send_cli(args)
    finally:
        listener.stop()

    assert (e.value.code if blocked else None) == status
    assert message in log.getvalue()
    assert "SYNTHETIC_PRIVATE" not in log.getvalue()


def test_commands_hide_values_in_any_threads_warnings_and_records(capsys):
    pydicom_log = logging.getLogger("pydicom.valuerep")
    pynetdicom_log = logging.getLogger("pynetdicom.association")
    original = warnings.showwarning

    def report():
        pydicom_log.warning("read %s", "SYNTHETIC_PRIVATE")
        pydicom_log.warning("Invalid value for VR UI: '%s'", "SYNTHETIC_PRIVATE")
        # A record that cannot be formatted.
        pynetdicom_log.warning(  # pylint: disable=logging-too-many-args
            "SYNTHETIC_PRIVATE %s", "too", "many"
        )
        pynetdicom_log.info("SYNTHETIC_PRIVATE")
        try:
            raise ValueError("SYNTHETIC_PRIVATE")
        except ValueError as error:
            pynetdicom_log.exception(error)
        pynetdicom_log.error("Association request failed: unable to connect to remote")
        pynetdicom_log.error("TCP Initialisation Error: timed out")
        logging.getLogger("pymedphys").warning("ours %s", "kept")
        warnings.warn("SYNTHETIC_PRIVATE", UserWarning)

    with _root_log() as log, warnings.catch_warnings():
        warnings.simplefilter("always")
        with transfer_command_diagnostics():
            thread = threading.Thread(target=report)
            thread.start()
            thread.join()
        pynetdicom_log.warning("restored")

    assert "SYNTHETIC_PRIVATE" not in log.getvalue()
    lines = log.getvalue().splitlines()
    assert lines[1] == "Invalid value for VR UI: <value not shown>."
    assert lines[-4:] == [
        "Association request failed: unable to connect to remote",
        "TCP Initialisation Error: timed out",
        "ours kept",
        "restored",
    ]
    shown = capsys.readouterr().err
    assert "UserWarning: A warning was issued while reading DICOM data" in shown
    assert "SYNTHETIC_PRIVATE" not in shown
    assert warnings.showwarning is original


@pytest.mark.pydicom
@pytest.mark.parametrize(
    "status, level, outcome",
    [
        (0x0000, "INFO", "stored"),
        (0xB000, "WARNING", "stored with a warning"),
        (0xA700, "WARNING", "not stored"),
        # DICOM doesn't define these two for C-STORE.
        (0xFF00, "WARNING", "storage not confirmed"),
        (0x1234, "WARNING", "storage not confirmed"),
    ],
)
def test_an_unsuccessful_status_is_a_warning(
    monkeypatch, caplog, status, level, outcome
):
    association = Mock(is_established=True)
    association.send_c_store.return_value = SimpleNamespace(Status=status)
    ae = Mock()
    ae.associate.return_value = association
    monkeypatch.setattr(pynetdicom, "AE", lambda: ae)
    caplog.set_level(logging.DEBUG)

    DicomSender().send([pydicom.Dataset()])

    (record,) = [each for each in caplog.records if "C-STORE status" in each.message]
    assert record.levelname == level
    assert record.message.endswith(f"0x{status:04X}: {outcome}")


@pytest.mark.parametrize(
    "statuses, expected",
    [
        ([0x0000, 0xB000], []),
        # An empty response means that no final response arrived.
        ([0x0000, None], ["Storage was not confirmed for 1 of 2 files."]),
        ([0xA700, 0x0000], ["1 of 2 files were not stored."]),
        (
            [0xA700, None],
            [
                "1 of 2 files were not stored.",
                "Storage was not confirmed for 1 of 2 files.",
            ],
        ),
    ],
)
def test_the_send_command_says_what_is_known_about_storage(
    tmp_path, monkeypatch, caplog, statuses, expected
):
    path = tmp_path / "synthetic.dcm"
    _synthetic_dataset().save_as(path, enforce_file_format=True)
    responses = [pydicom.Dataset() for _ in statuses]
    for response, status in zip(responses, statuses):
        if status is not None:
            response.Status = status
    association = Mock(is_established=True)
    association.send_c_store.side_effect = responses
    ae = Mock()
    ae.associate.return_value = association
    monkeypatch.setattr(pynetdicom, "AE", lambda: ae)
    monkeypatch.setattr(DicomSender, "verify", lambda _: True)
    args = SimpleNamespace(
        host="127.0.0.1", port=11112, aetitle="TEST", dcmfiles=[path] * len(statuses)
    )

    with pytest.raises(SystemExit) if expected else contextlib.nullcontext() as caught:
        send.send_cli(args)

    errors = [each.message for each in caplog.records if each.levelname == "ERROR"]
    if expected:
        assert caught.value.code == 1
        expected = [*expected, "Check the receiver before you send a file again."]
    assert len(errors) == len(expected)
    for error, start in zip(errors, expected):
        assert error.startswith(start)
    # Only a refused object is called "not stored".
    refusals = sum("were not stored" in error for error in errors)
    assert refusals == (0xA700 in statuses)


@pytest.mark.parametrize(
    "still_established, status, outcome",
    [
        # The association can still seem established after an empty response.
        (True, None, "No C-STORE status for DICOM object 1: storage not confirmed"),
        (False, None, "No C-STORE status for DICOM object 1: storage not confirmed"),
        # It can also end after an object is stored.
        (False, 0x0000, "DICOM object 1 C-STORE status 0x0000: stored"),
    ],
)
def test_the_sender_says_where_a_lost_connection_stopped_it(
    monkeypatch, caplog, still_established, status, outcome
):
    association = Mock(is_established=True)

    def send_c_store(_):
        association.is_established = still_established
        response = pydicom.Dataset()
        if status is not None:
            response.Status = status
        return response

    association.send_c_store.side_effect = send_c_store
    ae = Mock()
    ae.associate.return_value = association
    monkeypatch.setattr(pynetdicom, "AE", lambda: ae)

    # The second file doesn't exist, so reading it would raise another error.
    caplog.set_level(logging.DEBUG)
    with pytest.raises(RuntimeError, match="stopped before every object was sent"):
        DicomSender().send([pydicom.Dataset(), "missing.dcm", "missing.dcm"])
    association.send_c_store.assert_called_once()
    association.release.assert_called_once()

    messages = [each.message for each in caplog.records]
    assert outcome in messages
    assert sum("DICOM object 2 and any after" in each for each in messages) == 1
    assert "Sending DICOM object 2" not in messages


def test_the_send_command_does_not_guess_why_storage_could_not_start(
    monkeypatch, caplog, tmp_path
):
    path = tmp_path / "synthetic.dcm"
    path.touch()
    monkeypatch.setattr(pydicom, "dcmread", lambda _: pydicom.Dataset())
    monkeypatch.setattr(DicomSender, "verify", lambda _: True)
    ae = Mock()
    ae.associate.return_value = Mock(is_established=False)
    monkeypatch.setattr(pynetdicom, "AE", lambda: ae)
    args = Mock(host="127.0.0.1", port=11112, aetitle="A", dcmfiles=[str(path)])

    with pytest.raises(SystemExit) as caught:
        send.send_cli(args)

    assert caught.value.code == 1
    assert [each.message for each in caplog.records] == [
        "Could not establish a DICOM storage association. No files were sent."
    ]


def test_the_send_command_needs_a_file(capsys):
    with pytest.raises(SystemExit) as caught:
        define_parser().parse_args(["dicom", "send", "127.0.0.1", "11112"])

    assert caught.value.code == 2
    assert "dcmfiles" in capsys.readouterr().err


def test_commands_hide_a_peers_password_and_a_threads_traceback(capsys):
    association_log = logging.getLogger("pynetdicom._handlers")
    original = threading.excepthook

    def fail():
        raise ValueError("SYNTHETIC_PRIVATE")

    with _root_log() as log, transfer_command_diagnostics():
        association_log.debug("Requested User Identity Negotiation:")
        association_log.debug("  Username: [SYNTHETIC_PRIVATE]")
        association_log.debug("  Password: [SYNTHETIC_PRIVATE]")
        association_log.debug("  %s [%s]", "Password:", "SYNTHETIC_PRIVATE")
        thread = threading.Thread(target=fail)
        thread.start()
        thread.join()

    assert log.getvalue() == "Requested User Identity Negotiation:\n"
    shown = capsys.readouterr().err
    assert "Error in a background thread: ValueError." in shown
    assert "SYNTHETIC_PRIVATE" not in shown
    assert threading.excepthook is original


@pytest.mark.pydicom
@pytest.mark.parametrize(
    "setting, reason",
    [
        ({"aetitle": "AN_AE_TITLE_THAT_IS_TOO_LONG"}, "AN_AE_TITLE_THAT_IS_TOO_LONG"),
        ({"port": 70000}, "port"),
    ],
)
def test_send_cli_explains_a_mistaken_connection_setting(caplog, setting, reason):
    args = {"host": "127.0.0.1", "port": 11112, "aetitle": "TEST", "dcmfiles": []}
    with pytest.raises(SystemExit) as caught:
        send.send_cli(SimpleNamespace(**(args | setting)))

    assert caught.value.code == 1
    (record,) = [each for each in caplog.records if "Could not connect" in each.message]
    assert reason in record.message
