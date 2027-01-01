# Copyright (C) 2026 Jeffrey D. Cooney
# Copyright (C) 2026 Matthew Jennings
# Copyright (C) 2020 University of New South Wales & Ingham Institute
# Copyright (C) 2020 Stuart Swerdloff and Simon Biggs

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

# pylint: disable=redefined-outer-name, no-member

import os
import pathlib
import re
import shutil
import socket
import subprocess
import tempfile
import threading
import types
import zlib
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from copy import deepcopy
from decimal import Decimal
from unittest.mock import Mock, call

from pymedphys._imports import psutil, pydicom, pynetdicom, pytest

import pymedphys._utilities.test as pmp_test_utils
from pymedphys._dicom.connect import listen
from pymedphys._dicom.connect.listen import (
    DicomListener,
    _install_stored_object,
    hierarchical_dicom_storage_directory,
)
from pymedphys._dicom.connect.send import DicomSender
from pymedphys._dicom.create import dicom_dataset_from_dict
from pymedphys.cli import define_parser

METHOD_MOCK = Mock()


def _build_hierarchical_path_to_plan(
    storage_path: pathlib.Path, test_dataset: "pydicom.dataset.Dataset"
) -> pathlib.Path:
    file_path = hierarchical_dicom_storage_directory(
        storage_path, test_dataset
    ).joinpath(f"RP.{test_dataset.SOPInstanceUID}.dcm")
    return file_path


def check_dicom_agrees(ds1, ds2):
    """Asserts that the two DICOM datasets are identical on certain fields."""

    assert ds1.SOPInstanceUID == ds2.SOPInstanceUID
    assert ds1.SeriesInstanceUID == ds2.SeriesInstanceUID
    assert ds1.StudyInstanceUID == ds2.StudyInstanceUID
    assert ds1.PatientID == ds2.PatientID
    assert ds1.Modality == ds2.Modality
    assert ds1.Manufacturer == ds2.Manufacturer

    assert len(ds1.BeamSequence) == len(ds2.BeamSequence)
    assert ds1.BeamSequence[0].Manufacturer == ds2.BeamSequence[0].Manufacturer


def prepare_listen_command(port, receive_directory, ae_title):
    return [
        pmp_test_utils.get_executable_even_when_embedded(),
        "-m",
        "pymedphys",
        "--verbose",
        "dicom",
        "listen",
        str(port),
        "-d",
        str(receive_directory),
        "-a",
        str(ae_title),
    ]


def prepare_send_command(port, ae_title, send_file):
    return [
        pmp_test_utils.get_executable_even_when_embedded(),
        "-m",
        "pymedphys",
        "--verbose",
        "dicom",
        "send",
        "-a",
        str(ae_title),
        "localhost",
        str(port),
        str(send_file),
    ]


@contextmanager
def listener_process(port, receive_directory, ae_title):
    listener_command = prepare_listen_command(port, receive_directory, ae_title)
    proc = subprocess.Popen(
        listener_command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT
    )

    try:
        stream_output = b""
        for line in proc.stdout:
            stream_output += line
            ready = re.search(rb"Listener Ready on port (\d+)\s*$", line)
            if ready:
                break
        else:
            raise RuntimeError(
                "The DICOM listener exited before it was ready:\n"
                + stream_output.decode(errors="replace")
            )

        yield proc, int(ready[1])

    finally:
        # A listener that failed to start has already exited, and on some
        # platforms, such as Windows, psutil can no longer find it.
        try:
            children = psutil.Process(proc.pid).children(recursive=True)
        except psutil.NoSuchProcess:
            children = []
        for child in children:
            try:
                child.kill()
            except psutil.NoSuchProcess:
                pass
        proc.kill()
        proc.wait()


@pytest.fixture()
def listener():
    """Initiate the DICOM SCP, and prime the mocking method
    so that whatever is done in the on_association_released handler
    is in the mock

    Yields
    -------
    pymedphys._dicom.connect.listen.DicomListener
        reference to the DICOM SCP object
    """
    dicom_listener = DicomListener(port=0, on_released_callback=METHOD_MOCK.method)
    dicom_listener.start()

    yield dicom_listener

    dicom_listener.stop()


@pytest.mark.pydicom
def test_dicom_listener_echo(listener):
    """Test to ensure that running dicom listener responds to C-ECHO"""

    # Send C-ECHO
    ae = pynetdicom.AE()
    ae.requested_contexts = pynetdicom.VerificationPresentationContexts

    assoc = ae.associate(listener.host, listener.port, ae_title=listener.ae_title)

    result = None
    if assoc.is_established:
        status = assoc.send_c_echo()

        if status:
            result = status.Status

        assoc.release()

    # Check we got a valid result
    assert result == 0


@pytest.mark.pydicom
def test_dicom_listeners_reserve_distinct_ports():
    """Overlapping listeners keep their own operating-system-assigned ports."""
    listeners = [DicomListener(host="127.0.0.1", port=0) for _ in range(2)]
    try:
        for dicom_listener in listeners:
            dicom_listener.start()
        ports = {dicom_listener.port for dicom_listener in listeners}
        assert len(ports) == 2
        assert all(0 < port < 65536 for port in ports)
    finally:
        for dicom_listener in listeners:
            dicom_listener.stop()


@pytest.mark.pydicom
def test_dicom_listener_rejects_an_occupied_port():
    """An explicit port conflict fails instead of choosing a different port."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen()
        dicom_listener = DicomListener(host="127.0.0.1", port=sock.getsockname()[1])
        try:
            with pytest.raises(OSError):
                dicom_listener.start()
        finally:
            dicom_listener.stop()


@pytest.fixture()
def test_dataset():
    """pytest fixture to returns a dummy DICOM dataset for testing

    Returns
    -------
    test_dataset : ``pydicom.dataset.Dataset``
        A dummy DICOM dataset
    """

    # Create a test DICOM object
    test_uid = pydicom.uid.generate_uid()
    test_series_uid = pydicom.uid.generate_uid()
    test_study_uid = pydicom.uid.generate_uid()
    patient_id = "987654321PyMedPhysID"
    test_dataset = dicom_dataset_from_dict(
        {
            "SOPClassUID": pynetdicom.sop_class.RTPlanStorage,
            "SOPInstanceUID": test_uid,
            "SeriesInstanceUID": test_series_uid,
            "StudyInstanceUID": test_study_uid,
            "PatientID": patient_id,
            "Modality": "RTPLAN",
            "Manufacturer": "PyMedPhys",
            "BeamSequence": [{"Manufacturer": "PyMedPhys"}],
        }
    )

    file_meta = pydicom.dataset.FileMetaDataset(
        dicom_dataset_from_dict(
            {
                "FileMetaInformationVersion": bytes([0, 1]),
                "MediaStorageSOPClassUID": pynetdicom.sop_class.RTPlanStorage,
                "MediaStorageSOPInstanceUID": test_uid,
                "TransferSyntaxUID": pydicom.uid.ImplicitVRLittleEndian,
                "ImplementationClassUID": pydicom.uid.PYDICOM_IMPLEMENTATION_UID,
                "ImplementationVersionName": "PYMEDPHYSDCM",
            }
        )
    )

    test_dataset.file_meta = file_meta
    # pynetdicom 3.0 reads the legacy encoding flags, which pydicom 4 removes,
    # of a dataset that has no original encoding.
    test_dataset.set_original_encoding(is_implicit_vr=True, is_little_endian=True)

    return test_dataset


@pytest.mark.pydicom
def test_hierarchical_dicom_storage_directory(test_dataset):
    """Test to ensure the constructed directory for storing a DICOM object
    is in the Patient/Study/Series hierarchy that aligns with DICOM Query
    """
    test_dir = pathlib.Path(tempfile.mkdtemp())
    expected_directory = test_dir.joinpath(
        test_dataset.PatientID,
        test_dataset.StudyInstanceUID,
        test_dataset.SeriesInstanceUID,
    )
    created_directory = hierarchical_dicom_storage_directory(test_dir, test_dataset)
    assert created_directory == expected_directory


@pytest.mark.pydicom
# The UID values are deliberately invalid, so pydicom warns when they are set.
@pytest.mark.filterwarnings("ignore:Invalid value for VR UI:UserWarning")
@pytest.mark.parametrize(
    "keyword, value",
    [
        ("PatientID", "../outside"),
        ("PatientID", "/outside"),
        ("PatientID", ".."),
        ("StudyInstanceUID", ".."),
        ("SeriesInstanceUID", "../../outside"),
    ],
)
def test_hierarchical_dicom_storage_directory_stays_inside_storage(
    tmp_path, test_dataset, keyword, value
):
    """Each identifier names one folder inside the storage directory,
    whatever value the sender gives it."""
    setattr(test_dataset, keyword, value)

    series_directory = hierarchical_dicom_storage_directory(tmp_path, test_dataset)

    assert series_directory.parent.parent.parent == tmp_path
    assert ".." not in series_directory.parts


@pytest.mark.timeout(10)
def test_listener_cli_waits_after_startup(monkeypatch):
    events = Mock(port=0)
    events.sleep.side_effect = [None, InterruptedError]
    monkeypatch.setattr(listen, "DicomListener", Mock(return_value=events))
    monkeypatch.setattr(listen, "signal", Mock())
    monkeypatch.setattr(listen, "time", events)
    args = types.SimpleNamespace(
        host="127.0.0.1", port=0, aetitle="TEST", storage_directory=None
    )
    with pytest.raises(InterruptedError):
        listen.listen_cli(args)
    assert events.method_calls == [call.start(), call.sleep(1), call.sleep(1)]


def test_listen_help_describes_stored_names(capsys, monkeypatch):
    """The storage folder's help text renders, with its literal % signs."""
    # A wide terminal keeps argparse from wrapping inside "two-digit".
    monkeypatch.setenv("COLUMNS", "500")
    with pytest.raises(SystemExit) as exit_info:
        define_parser().parse_args(["dicom", "listen", "--help"])

    assert exit_info.value.code == 0
    help_text = " ".join(capsys.readouterr().out.split())
    assert "written as % and their two-digit hexadecimal code" in help_text
    assert "as %2E and %2E%2E." in help_text


@pytest.mark.pydicom
def test_dicom_listener_stores_inside_storage_directory(tmp_path, test_dataset):
    """An object whose PatientID points outside the storage directory is
    stored inside it."""
    storage_directory = tmp_path / "storage"
    storage_directory.mkdir()
    test_dataset.PatientID = "../outside"
    dicom_listener = DicomListener(storage_directory=storage_directory)
    event = types.SimpleNamespace(
        dataset=test_dataset,
        context=types.SimpleNamespace(
            transfer_syntax=pydicom.uid.ImplicitVRLittleEndian
        ),
    )

    status = dicom_listener.on_c_store(event)

    assert status.Status == 0x0000
    (stored_path,) = tmp_path.rglob("*.dcm")
    assert stored_path.is_relative_to(storage_directory)


@pytest.mark.pydicom
@pytest.mark.usefixtures("pydicom_behaviour")
@pytest.mark.parametrize(
    "transfer_syntax",
    [
        pydicom.uid.ImplicitVRLittleEndian,
        pydicom.uid.ExplicitVRLittleEndian,
        pydicom.uid.DeflatedExplicitVRLittleEndian,
        pydicom.uid.ExplicitVRBigEndian,
    ],
    ids=lambda uid: uid.name,
)
def test_dicom_listener_stores_the_received_transfer_syntax(
    tmp_path, test_dataset, transfer_syntax
):
    """A received object is stored in the DICOM File Format, encoded with
    the transfer syntax of the presentation context it arrived on."""
    dicom_listener = DicomListener(storage_directory=tmp_path)
    event = types.SimpleNamespace(
        dataset=test_dataset,
        context=types.SimpleNamespace(transfer_syntax=transfer_syntax),
    )

    status = dicom_listener.on_c_store(event)

    assert status.Status == 0x0000
    (stored_path,) = tmp_path.rglob("*.dcm")
    stored = pydicom.dcmread(stored_path)
    assert stored.preamble == b"\0" * 128
    assert stored.file_meta.TransferSyntaxUID == transfer_syntax
    assert stored.original_encoding == (
        transfer_syntax.is_implicit_VR,
        transfer_syntax.is_little_endian,
    )
    check_dicom_agrees(stored, test_dataset)


@pytest.mark.pydicom
def test_dicom_listener_send(listener, test_dataset):
    """Test to ensure that running DicomListener receives a stores a DICOM file"""

    METHOD_MOCK.reset_mock()

    # Send the data to the listener
    ae = pynetdicom.AE()
    ae.add_requested_context(pynetdicom.sop_class.RTPlanStorage)
    assoc = ae.associate(listener.host, listener.port, ae_title="PYMEDPHYSTEST")
    assert assoc.is_established
    status = assoc.send_c_store(test_dataset)
    assert status.Status == 0
    assoc.release()

    # Check that it was received
    METHOD_MOCK.method.assert_called_once()
    # The mocked method was on_association_release (see fixture above)
    # on_association_release assigns the ultimate directory in which data was stored
    # which is at the series level, rather than the top level directory above the patient level
    args, _ = METHOD_MOCK.method.call_args_list[0]
    association_storage_path = args[0]
    assert association_storage_path.exists()
    file_path = pathlib.Path(association_storage_path).joinpath(
        f"RP.{test_dataset.SOPInstanceUID}.dcm"
    )
    assert file_path.exists()

    read_dataset = pydicom.dcmread(file_path)
    assert read_dataset.SeriesInstanceUID == test_dataset.SeriesInstanceUID

    # Clean up after ourselves
    shutil.rmtree(association_storage_path)


@pytest.mark.pydicom
def test_dicom_listener_send_conflicting_file(listener, test_dataset):
    """Test to ensure that running DicomListener handles conflicting DICOM files
    properly.
    """

    METHOD_MOCK.reset_mock()

    # Send the data to the listener
    ae = pynetdicom.AE()
    ae.add_requested_context(pynetdicom.sop_class.RTPlanStorage)
    assoc = ae.associate(listener.host, listener.port, ae_title="PYMEDPHYSTEST")
    assert assoc.is_established
    status = assoc.send_c_store(test_dataset)
    assert status.Status == 0
    assoc.release()

    # Send again, should succeed without writing the same file again
    ae = pynetdicom.AE()
    ae.add_requested_context(pynetdicom.sop_class.RTPlanStorage)
    assoc = ae.associate(listener.host, listener.port, ae_title="PYMEDPHYSTEST")
    assert assoc.is_established
    status = assoc.send_c_store(test_dataset)
    assert status.Status == 0
    assoc.release()

    # Modify the file to make it conflict
    args, _ = METHOD_MOCK.method.call_args_list[0]
    association_storage_path = args[0]
    file_path = pathlib.Path(association_storage_path).joinpath(
        f"RP.{test_dataset.SOPInstanceUID}.dcm"
    )
    ds = pydicom.dcmread(file_path)
    ds.Manufacturer = "PyMedPhysModified"
    ds.save_as(file_path, enforce_file_format=True)

    # Send again, should save the file in the orphan directory
    ae = pynetdicom.AE()
    ae.add_requested_context(pynetdicom.sop_class.RTPlanStorage)
    assoc = ae.associate(listener.host, listener.port, ae_title="PYMEDPHYSTEST")
    assert assoc.is_established
    status = assoc.send_c_store(test_dataset)
    assert status.Status == 0
    assoc.release()

    # Check the original file is the same
    read_dataset = pydicom.dcmread(file_path)
    assert read_dataset.Manufacturer == "PyMedPhysModified"

    # Check the other file was written to the orphan directory
    orphan_files = list(association_storage_path.joinpath("orphan").glob("*"))
    assert len(orphan_files) == 1
    orphan_dataset = pydicom.dcmread(orphan_files[0])
    assert orphan_dataset.Manufacturer == "PyMedPhys"

    # Clean up after ourselves
    shutil.rmtree(association_storage_path)


@pytest.mark.pydicom
def test_dicom_listener_cli(test_dataset):
    """Test the command line interface to the DicomListener"""

    scp_ae_title = "PYMEDPHYSTEST"

    with tempfile.TemporaryDirectory() as tmp_directory:
        test_directory = pathlib.Path(tmp_directory)

        with listener_process(0, test_directory, scp_ae_title) as (_, port):
            # Send the data to the listener
            ae = pynetdicom.AE()
            ae.add_requested_context(pynetdicom.sop_class.RTPlanStorage)
            assoc = ae.associate("127.0.0.1", port, ae_title=scp_ae_title)
            assert assoc.is_established
            status = assoc.send_c_store(test_dataset)
            assert status.Status == 0
            assoc.release()

        file_path = _build_hierarchical_path_to_plan(test_directory, test_dataset)
        read_dataset = pydicom.dcmread(file_path)
        assert read_dataset.SeriesInstanceUID == test_dataset.SeriesInstanceUID


@pytest.mark.pydicom
@pytest.mark.parametrize(
    "exited_listener_visible", [True, False], ids=["visible", "not visible"]
)
def test_listener_process_reports_a_listener_that_fails_to_start(
    tmp_path, monkeypatch, exited_listener_visible
):
    """A listener that exits during startup raises with its own output, even
    where the exited process can no longer be found during cleanup."""
    if not exited_listener_visible:
        # As on Windows, where psutil cannot find the exited listener.
        def exited(pid):
            raise psutil.NoSuchProcess(pid)

        monkeypatch.setattr(psutil, "Process", exited)

    # No socket can bind port -1, so the listener fails on every platform.
    with pytest.raises(RuntimeError, match="exited before it was ready") as caught:
        with listener_process(-1, tmp_path, "PYMEDPHYSTEST"):
            pass

    assert "OverflowError" in str(caught.value)


@pytest.mark.pydicom
def test_dicom_sender(test_dataset):
    """Test sending DICOM objects using the DicomSender"""

    scp_ae_title = "PYMEDPHYSTEST"

    with tempfile.TemporaryDirectory() as tmp_directory:
        test_directory = pathlib.Path(tmp_directory)
        receive_directory = test_directory.joinpath("receive")
        receive_directory.mkdir()

        with listener_process(0, receive_directory, scp_ae_title) as (_, port):
            dicom_sender = DicomSender(
                host="127.0.0.1", port=port, ae_title=scp_ae_title
            )

            assert dicom_sender.verify()
            dicom_sender.send([test_dataset])

        dcm_files = receive_directory.glob("**/*.dcm")
        dcm_file = next(dcm_files)
        ds = pydicom.dcmread(dcm_file)
        check_dicom_agrees(ds, test_dataset)


@pytest.mark.pydicom
def test_dicom_sender_cli(test_dataset):
    """Test the command line interface to the DicomSender"""

    scp_ae_title = "PYMEDPHYSTEST"

    with tempfile.TemporaryDirectory() as tmp_directory:
        test_directory = pathlib.Path(tmp_directory)
        send_directory = test_directory.joinpath("send")
        send_directory.mkdir()
        send_file = send_directory.joinpath("test.dcm")
        test_dataset.save_as(send_file, enforce_file_format=True)

        receive_directory = test_directory.joinpath("receive")
        receive_directory.mkdir()

        with listener_process(0, receive_directory, scp_ae_title) as (lp, port):
            sender_command = prepare_send_command(port, scp_ae_title, send_file)
            subprocess.call(sender_command)

            stream_output = b""
            for b in iter(lambda: lp.stdout.read(1), b""):
                stream_output += b
                if b"DICOM object received" in stream_output:
                    break

        dcm_files = receive_directory.glob("**/*.dcm")
        dcm_file = next(dcm_files)
        ds = pydicom.dcmread(dcm_file)
        check_dicom_agrees(ds, test_dataset)


@pytest.mark.pydicom
@pytest.mark.usefixtures("pydicom_behaviour")
@pytest.mark.parametrize("dangling", [False, True])
def test_dicom_listener_refuses_symlinked_destination(tmp_path, test_dataset, dangling):
    storage = tmp_path / "storage"
    storage.mkdir()
    series = hierarchical_dicom_storage_directory(storage, test_dataset)
    series.mkdir(parents=True)
    external = tmp_path / "external.dcm"
    if not dangling:
        external.write_bytes(b"synthetic file")
    destination = series / f"RP.{test_dataset.SOPInstanceUID}.dcm"
    try:
        destination.symlink_to(external)
    except (OSError, NotImplementedError):
        pytest.skip("File symlinks are unavailable")
    listener = DicomListener(storage_directory=storage)
    event = types.SimpleNamespace(
        dataset=test_dataset,
        context=types.SimpleNamespace(
            transfer_syntax=pydicom.uid.ImplicitVRLittleEndian
        ),
    )

    result = listener.on_c_store(event)
    assert result.Status == 0xA700
    if dangling:
        assert not external.exists()
    else:
        assert external.read_bytes() == b"synthetic file"


def _receive_together(listener, events, monkeypatch):
    """Make both associations reach the first install before either can win."""
    writers = threading.Barrier(2, timeout=30)
    attempts = []

    def simultaneous_install(staged, destination):
        if destination.suffix == ".dcm":
            attempts.append(destination)
            writers.wait()
        _install_stored_object(staged, destination)

    monkeypatch.setattr(listen, "_install_stored_object", simultaneous_install)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(listener.on_c_store, events))
    assert [result.Status for result in results] == [0, 0]
    assert len(attempts) == 2 and attempts[0] == attempts[1]


def _dose_event(syntax):
    dose = pydicom.Dataset()
    dose.PatientID = "SYNTHETIC"
    dose.StudyInstanceUID = "1.2.3.1"
    dose.SeriesInstanceUID = "1.2.3.2"
    dose.SOPInstanceUID = "1.2.3.3"
    dose.SOPClassUID = pydicom.uid.RTDoseStorage
    dose.Modality = "RTDOSE"
    dose.DoseUnits = "GY"
    dose.DoseGridScaling = "0.01"
    dose.Rows = dose.Columns = dose.SamplesPerPixel = 1
    dose.PhotometricInterpretation = "MONOCHROME2"
    dose.BitsAllocated = dose.BitsStored = 16
    dose.HighBit = 15
    dose.PixelRepresentation = 0
    # Same raw word, different integer under the two negotiated byte orders.
    dose.add_new(0x7FE00010, "OW", b"\x01\x00")
    return types.SimpleNamespace(
        dataset=dose, context=types.SimpleNamespace(transfer_syntax=syntax)
    )


@pytest.mark.pydicom
@pytest.mark.usefixtures("pydicom_behaviour")
@pytest.mark.parametrize("order", ["little-first", "big-first", "concurrent"])
def test_receiver_preserves_different_doses_with_identical_pixel_bytes(
    tmp_path, monkeypatch, order
):
    listener = DicomListener(storage_directory=tmp_path)
    little = pydicom.uid.ExplicitVRLittleEndian
    big = pydicom.uid.ExplicitVRBigEndian
    events = [_dose_event(little), _dose_event(big)]
    assert events[0].dataset.to_json() == events[1].dataset.to_json()
    if order == "concurrent":
        _receive_together(listener, events, monkeypatch)
    else:
        if order == "big-first":
            events.reverse()
        assert listener.on_c_store(events[0]).Status == 0
        (target,) = tmp_path.rglob("*.dcm")
        original = target.read_bytes()
        assert pydicom.dcmread(target).to_json() == events[1].dataset.to_json()
        assert listener.on_c_store(events[0]).Status == 0
        assert list(target.parent.iterdir()) == [target]
        assert listener.on_c_store(events[1]).Status == 0
        assert target.read_bytes() == original

    (target,) = tmp_path.rglob("*.dcm")
    (conflict,) = (target.parent / "orphan").iterdir()
    doses = {}
    for path in (target, conflict):
        stored = pydicom.dcmread(path)
        syntax = stored.file_meta.TransferSyntaxUID
        assert stored.file_meta.MediaStorageSOPClassUID == pydicom.uid.RTDoseStorage
        assert stored.file_meta.MediaStorageSOPInstanceUID == stored.SOPInstanceUID
        assert stored.DoseUnits == "GY"
        value = int.from_bytes(stored.PixelData, {little: "little", big: "big"}[syntax])
        doses[syntax] = value * Decimal(str(stored.DoseGridScaling))
    assert doses == {little: Decimal("0.01"), big: Decimal("2.56")}


@pytest.mark.pydicom
@pytest.mark.usefixtures("pydicom_behaviour")
def test_receiver_keeps_original_across_little_endian_dose_retransmissions(tmp_path):
    listener = DicomListener(storage_directory=tmp_path)
    event = _dose_event(pydicom.uid.ImplicitVRLittleEndian)
    assert listener.on_c_store(event).Status == 0
    (target,) = tmp_path.rglob("*.dcm")
    original = target.read_bytes()
    for syntax in (
        pydicom.uid.ExplicitVRLittleEndian,
        pydicom.uid.DeflatedExplicitVRLittleEndian,
    ):
        assert listener.on_c_store(_dose_event(syntax)).Status == 0
        assert target.read_bytes() == original
        assert list(target.parent.iterdir()) == [target]


@pytest.mark.pydicom
@pytest.mark.usefixtures("pydicom_behaviour")
@pytest.mark.parametrize("syntax", [None, "2.25.42", pydicom.uid.JPEGBaseline8Bit])
def test_receiver_retains_incoming_dose_when_stored_encoding_is_uncertain(
    tmp_path, monkeypatch, syntax
):
    listener = DicomListener(storage_directory=tmp_path)
    event = _dose_event(pydicom.uid.ExplicitVRLittleEndian)
    assert listener.on_c_store(event).Status == 0
    (target,) = tmp_path.rglob("*.dcm")
    original = target.read_bytes()
    stored = pydicom.dcmread(target)
    if syntax is None:
        del stored.file_meta.TransferSyntaxUID
    else:
        stored.file_meta.TransferSyntaxUID = syntax
    with monkeypatch.context() as patch:
        patch.setattr(pydicom, "dcmread", lambda _: stored)
        assert listener.on_c_store(event).Status == 0
    assert target.read_bytes() == original
    (conflict,) = (target.parent / "orphan").iterdir()
    copy = pydicom.dcmread(conflict)
    assert copy.file_meta.TransferSyntaxUID == event.context.transfer_syntax
    assert copy.PixelData == event.dataset.PixelData


@pytest.mark.pydicom
@pytest.mark.usefixtures("pydicom_behaviour")
def test_receiver_reports_failure_when_the_stored_deflated_file_is_damaged(tmp_path):
    listener = DicomListener(storage_directory=tmp_path)
    event = _dose_event(pydicom.uid.DeflatedExplicitVRLittleEndian)
    assert listener.on_c_store(event).Status == 0
    (target,) = tmp_path.rglob("*.dcm")
    damaged = target.read_bytes()[:-4]
    target.write_bytes(damaged)
    with pytest.raises(zlib.error):
        pydicom.dcmread(target)

    assert listener.on_c_store(event).Status == 0xA700
    assert target.read_bytes() == damaged
    assert list(target.parent.iterdir()) == [target]


def _store_event(dataset):
    return types.SimpleNamespace(
        dataset=dataset,
        context=types.SimpleNamespace(
            transfer_syntax=pydicom.uid.ImplicitVRLittleEndian
        ),
    )


@pytest.mark.pydicom
@pytest.mark.usefixtures("pydicom_behaviour")
@pytest.mark.skipif(os.name != "posix", reason="POSIX directory link traversal")
def test_listener_stages_in_series_after_following_link_then_dotdot(
    tmp_path, test_dataset, monkeypatch
):
    actual = tmp_path / "actual"
    (actual / "sub").mkdir(parents=True)
    link = tmp_path / "linked"
    link.symlink_to(actual / "sub", target_is_directory=True)
    listener = DicomListener(storage_directory=link / ".." / "incoming")
    event = _store_event(test_dataset)
    staged_in = []

    def record_install(staged, destination):
        staged_in.append(staged.parent.resolve(strict=True))
        _install_stored_object(staged, destination)

    monkeypatch.setattr(listen, "_install_stored_object", record_install)
    assert listener.on_c_store(event).Status == 0x0000
    target = _build_hierarchical_path_to_plan(actual / "incoming", test_dataset)
    original = target.read_bytes()
    check_dicom_agrees(pydicom.dcmread(target), test_dataset)
    assert target.stat().st_mode & 0o077 == 0

    assert listener.on_c_store(event).Status == 0x0000
    assert staged_in == [target.parent.resolve(strict=True)]
    assert target.read_bytes() == original
    assert list(target.parent.iterdir()) == [target]
    assert not (tmp_path / "incoming").exists()


@pytest.mark.pydicom
@pytest.mark.usefixtures("pydicom_behaviour")
def test_dicom_listener_duplicate_never_rewrites_existing_file(
    tmp_path, test_dataset, monkeypatch
):
    listener = DicomListener(storage_directory=tmp_path)
    event = _store_event(test_dataset)
    assert listener.on_c_store(event).Status == 0x0000
    destination = _build_hierarchical_path_to_plan(tmp_path, test_dataset)
    original = destination.read_bytes()
    check_dicom_agrees(pydicom.dcmread(destination), test_dataset)

    def reject_rewrite(*_args, **_kwargs):
        pytest.fail("An identical DICOM should not be rewritten")

    monkeypatch.setattr(pydicom.FileDataset, "save_as", reject_rewrite)
    assert listener.on_c_store(event).Status == 0x0000
    assert destination.read_bytes() == original
    assert list(destination.parent.iterdir()) == [destination]


@pytest.mark.pydicom
@pytest.mark.usefixtures("pydicom_behaviour")
@pytest.mark.parametrize(
    "field", ["MediaStorageSOPClassUID", "MediaStorageSOPInstanceUID"]
)
@pytest.mark.parametrize("missing", [True, False])
def test_matching_dicom_requires_consistent_file_meta(
    tmp_path, test_dataset, monkeypatch, field, missing
):
    listener = DicomListener(storage_directory=tmp_path)
    event = _store_event(test_dataset)
    assert listener.on_c_store(event).Status == 0
    target = _build_hierarchical_path_to_plan(tmp_path, test_dataset)
    original = target.read_bytes()
    stored = pydicom.dcmread(target)
    # Simulate damage to file meta alone. A conforming writer would repair
    # the missing or inconsistent UID from the matching dataset on save.
    if missing:
        delattr(stored.file_meta, field)
    else:
        setattr(stored.file_meta, field, pydicom.uid.generate_uid())
    monkeypatch.setattr(pydicom, "dcmread", lambda _: stored)

    assert listener.on_c_store(event).Status == 0xA700
    assert target.read_bytes() == original
    assert list(target.parent.iterdir()) == [target]


@pytest.mark.pydicom
@pytest.mark.usefixtures("pydicom_behaviour")
@pytest.mark.parametrize("inside", [False, True])
def test_dicom_listener_conflict_stays_in_series(tmp_path, test_dataset, inside):
    storage = tmp_path / "storage"
    listener = DicomListener(storage_directory=storage)
    event = types.SimpleNamespace(
        dataset=test_dataset,
        context=types.SimpleNamespace(
            transfer_syntax=pydicom.uid.ImplicitVRLittleEndian
        ),
    )
    assert listener.on_c_store(event).Status == 0
    (stored,) = storage.rglob("*.dcm")
    original = stored.read_bytes()
    other = (storage if inside else tmp_path) / "other"
    other.mkdir()
    try:
        (stored.parent / "orphan").symlink_to(other, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Directory symlinks are unavailable")
    test_dataset.Manufacturer = "Changed"
    assert listener.on_c_store(event).Status == 0xA700
    assert stored.read_bytes() == original
    assert not list(other.iterdir())


@pytest.mark.pydicom
@pytest.mark.usefixtures("pydicom_behaviour")
def test_dicom_listener_refuses_an_orphan_junction(tmp_path, test_dataset, monkeypatch):
    listener = DicomListener(storage_directory=tmp_path)
    event = _store_event(test_dataset)
    assert listener.on_c_store(event).Status == 0
    target = _build_hierarchical_path_to_plan(tmp_path, test_dataset)
    orphan = target.parent / "orphan"
    orphan.mkdir()
    monkeypatch.setattr(pathlib.Path, "is_junction", lambda path: path == orphan)
    test_dataset.Manufacturer = "Changed"
    assert listener.on_c_store(event).Status == 0xA700
    assert not list(orphan.iterdir())


@pytest.mark.pydicom
@pytest.mark.usefixtures("pydicom_behaviour")
def test_storage_write_failure_allows_retry(tmp_path, test_dataset, monkeypatch):
    listener = DicomListener(storage_directory=tmp_path)
    event = _store_event(test_dataset)
    target = _build_hierarchical_path_to_plan(tmp_path, test_dataset)

    def interrupt_save(_self, output, **_kwargs):
        output.write(b"partial")
        raise OSError("synthetic interruption")

    with monkeypatch.context() as patch:
        patch.setattr(pydicom.FileDataset, "save_as", interrupt_save)
        assert listener.on_c_store(event).Status == 0xA700
    assert not list(target.parent.iterdir())

    assert listener.on_c_store(event).Status == 0
    check_dicom_agrees(pydicom.dcmread(target), test_dataset)
    assert list(target.parent.iterdir()) == [target]


@pytest.mark.pydicom
@pytest.mark.usefixtures("pydicom_behaviour")
@pytest.mark.parametrize("different", [False, True])
def test_simultaneous_transfers_keep_both_distinct_datasets(
    tmp_path, test_dataset, monkeypatch, different
):
    listener = DicomListener(storage_directory=tmp_path)
    other = deepcopy(test_dataset)
    if different:
        other.Manufacturer = "Changed"
    target = _build_hierarchical_path_to_plan(tmp_path, test_dataset)
    events = [_store_event(test_dataset), _store_event(other)]
    _receive_together(listener, events, monkeypatch)
    assert target.is_file()
    if different:
        (conflict,) = (target.parent / "orphan").iterdir()
        assert {pydicom.dcmread(path).Manufacturer for path in (target, conflict)} == {
            test_dataset.Manufacturer,
            other.Manufacturer,
        }
        assert set(target.parent.iterdir()) == {target, conflict.parent}
    else:
        check_dicom_agrees(pydicom.dcmread(target), test_dataset)
        assert list(target.parent.iterdir()) == [target]


@pytest.mark.pydicom
def test_listener_resolves_only_folders_that_exist(tmp_path, test_dataset, monkeypatch):
    # On Windows, resolving a path while another transfer creates it can return
    # it in a different form. The listener then refused one of two transfers
    # for the same new patient.
    resolve = pathlib.Path.resolve
    missing = []

    def record_missing(path, strict=False):
        if not path.exists():
            missing.append(path)
        return resolve(path, strict=strict)

    monkeypatch.setattr(pathlib.Path, "resolve", record_missing)
    listener = DicomListener(storage_directory=tmp_path / "new" / "storage")
    changed = deepcopy(test_dataset)
    changed.Manufacturer = "Changed"
    for dataset in (test_dataset, changed):
        assert listener.on_c_store(_store_event(dataset)).Status == 0
    assert len(list(tmp_path.rglob("orphan/*"))) == 1
    assert not missing


@pytest.mark.pydicom
@pytest.mark.usefixtures("pydicom_behaviour")
@pytest.mark.parametrize(
    "condition", ["collision", "unreadable", "disk full", "cannot install"]
)
def test_listener_refuses_storage_failure(
    tmp_path, test_dataset, condition, monkeypatch, caplog
):
    listener = DicomListener(storage_directory=tmp_path)
    event = types.SimpleNamespace(
        dataset=test_dataset,
        context=types.SimpleNamespace(
            transfer_syntax=pydicom.uid.ImplicitVRLittleEndian
        ),
    )
    series = hierarchical_dicom_storage_directory(tmp_path, test_dataset)
    series.mkdir(parents=True)
    target = series / f"RP.{test_dataset.SOPInstanceUID}.dcm"

    def fail_write(*_args, **_kwargs):
        raise OSError("synthetic-storage-error")

    def introduce_collision(staged, destination):
        assert destination == target
        assert not target.exists()
        check_dicom_agrees(pydicom.dcmread(staged), test_dataset)
        target.write_bytes(b"other writer")
        _install_stored_object(staged, destination)

    if condition == "collision":
        monkeypatch.setattr(listen, "_install_stored_object", introduce_collision)
    elif condition == "unreadable":
        target.write_bytes(b"other writer")
    elif condition == "cannot install":
        monkeypatch.setattr(listen, "_install_stored_object", fail_write)
    else:
        monkeypatch.setattr(pydicom.FileDataset, "save_as", fail_write)

    response = listener.on_c_store(event)
    assert response.Status == 0xA700
    if condition in ("collision", "unreadable"):
        assert target.read_bytes() == b"other writer"
        assert list(series.iterdir()) == [target]
    else:
        assert not list(series.iterdir())
    diagnostics = caplog.text + response.ErrorComment
    assert "synthetic-storage-error" not in diagnostics
    assert str(tmp_path) not in diagnostics
    assert test_dataset.PatientID not in diagnostics
    assert test_dataset.SOPInstanceUID not in diagnostics
