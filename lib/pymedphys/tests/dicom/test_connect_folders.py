# Copyright (C) 2026-2027 Matthew Jennings

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

# pylint: disable=no-member

import io
import pathlib
import types

from pymedphys._imports import pydicom, pynetdicom, pytest

from pymedphys._dicom.connect.listen import DicomListener
from pymedphys._dicom.create import dicom_dataset_from_dict


def _rt_plan(instance_uid, manufacturer):
    return dicom_dataset_from_dict(
        {
            "SOPClassUID": pynetdicom.sop_class.RTPlanStorage,
            "SOPInstanceUID": instance_uid,
            "SeriesInstanceUID": "1.2.3",
            "StudyInstanceUID": "1.2.4",
            "PatientID": "synthetic",
            "Modality": "RTPLAN",
            "Manufacturer": manufacturer,
        }
    )


@pytest.mark.pydicom
def test_listener_refuses_a_folder_it_cannot_resolve(tmp_path, monkeypatch):
    storage = tmp_path / "storage"
    outside = tmp_path / "outside"
    storage.mkdir()
    outside.mkdir()
    try:
        (storage / "synthetic").symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("This filesystem does not permit creating symlinks")
    resolve = pathlib.Path.resolve

    def resolve_in_part(path, strict=False):
        # The operating system can refuse to resolve a path. Without strict,
        # Python then returns the part that it has not followed.
        if storage in path.parents:
            if strict:
                raise OSError("Synthetic failure")
            return path
        return resolve(path, strict=strict)

    monkeypatch.setattr(pathlib.Path, "resolve", resolve_in_part)
    event = types.SimpleNamespace(
        dataset=_rt_plan(pydicom.uid.generate_uid(), "PyMedPhys"),
        context=types.SimpleNamespace(
            transfer_syntax=pydicom.uid.ImplicitVRLittleEndian
        ),
    )
    listener = DicomListener(storage_directory=storage)
    assert listener.on_c_store(event).Status == 0xA700
    assert not list(outside.iterdir())


@pytest.mark.pydicom
def test_listener_resolves_only_folders_that_exist(tmp_path, monkeypatch):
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
    instance_uid = pydicom.uid.generate_uid()
    for manufacturer in ("PyMedPhys", "Changed"):
        event = types.SimpleNamespace(
            dataset=_rt_plan(instance_uid, manufacturer),
            context=types.SimpleNamespace(
                transfer_syntax=pydicom.uid.ImplicitVRLittleEndian
            ),
        )
        assert listener.on_c_store(event).Status == 0
    assert len(list(tmp_path.rglob("orphan/*"))) == 1
    assert not missing


@pytest.mark.pydicom
def test_receiver_keeps_texts_that_cannot_be_decoded(tmp_path):
    # Neither value is valid UTF-8, and both read as the same text.
    listener = DicomListener(storage_directory=tmp_path)
    values = (b"A\xffBC", b"A\xfeBC")
    for value in values:
        plan = _rt_plan("1.2.5", "ABCD")
        plan.SpecificCharacterSet = "ISO_IR 192"
        contents = pydicom.filebase.DicomBytesIO()
        contents.is_implicit_VR, contents.is_little_endian = False, True
        pydicom.filewriter.write_dataset(contents, plan)
        received = io.BytesIO(contents.getvalue().replace(b"ABCD", value))
        event = types.SimpleNamespace(
            dataset=pydicom.filereader.read_dataset(received, False, True),
            context=types.SimpleNamespace(
                transfer_syntax=pydicom.uid.ExplicitVRLittleEndian
            ),
        )
        assert listener.on_c_store(event).Status == 0

    stored = [path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()]
    assert len(stored) == 2
    assert all(any(value in contents for contents in stored) for value in values)


@pytest.mark.pydicom
@pytest.mark.usefixtures("pydicom_behaviour")
def test_receiver_stores_an_undecodable_patient_id_as_it_arrived(tmp_path):
    plan = _rt_plan("1.2.5", "PyMedPhys")
    plan.PatientID = "ABCD"
    plan.SpecificCharacterSet = "ISO_IR 192"
    contents = pydicom.filebase.DicomBytesIO()
    contents.is_implicit_VR, contents.is_little_endian = False, True
    pydicom.filewriter.write_dataset(contents, plan)
    received = io.BytesIO(contents.getvalue().replace(b"ABCD", b"A\xffBC"))
    event = types.SimpleNamespace(
        dataset=pydicom.filereader.read_dataset(received, False, True),
        context=types.SimpleNamespace(
            transfer_syntax=pydicom.uid.ExplicitVRLittleEndian
        ),
    )

    assert DicomListener(storage_directory=tmp_path).on_c_store(event).Status == 0

    (stored,) = tmp_path.rglob("*.dcm")
    assert b"A\xffBC" in stored.read_bytes()


def _private_plan(syntax, text):
    plan = _rt_plan("1.2.5", "PyMedPhys")
    plan.SpecificCharacterSet = "ISO_IR 192"
    block = plan.private_block(0x0011, "SYNTHETIC", create=True)
    block.add_new(0x01, "LO", "ABCD")
    block.add_new(0x02, "DS", "0.10")
    contents = pydicom.filebase.DicomBytesIO()
    contents.is_implicit_VR = syntax.is_implicit_VR
    contents.is_little_endian = syntax.is_little_endian
    pydicom.filewriter.write_dataset(contents, plan)
    return io.BytesIO(contents.getvalue().replace(b"ABCD", text))


@pytest.mark.pydicom
@pytest.mark.usefixtures("pydicom_behaviour")
@pytest.mark.parametrize(
    "uid",
    [
        "1.2.840.10008.1.2",
        "1.2.840.10008.1.2.1",
        "1.2.840.10008.1.2.1.99",
        "1.2.840.10008.1.2.2",
    ],
)
def test_listener_stores_private_text_as_it_arrived(tmp_path, uid):
    syntax = pydicom.uid.UID(uid)
    values = (b"A\xffBC", b"A\xfeBC")
    listener = DicomListener(storage_directory=tmp_path, port=0)
    listener.start()
    try:
        ae = pynetdicom.AE()
        ae.add_requested_context(pynetdicom.sop_class.RTPlanStorage, syntax)
        association = ae.associate("127.0.0.1", listener.port)
        for value in values:
            received = pydicom.filereader.read_dataset(
                _private_plan(syntax, value),
                syntax.is_implicit_VR,
                syntax.is_little_endian,
            )
            received.set_original_encoding(
                syntax.is_implicit_VR, syntax.is_little_endian
            )
            received.file_meta = pydicom.dataset.FileMetaDataset()
            received.file_meta.TransferSyntaxUID = syntax
            assert association.send_c_store(received).Status == 0
        association.release()
    finally:
        listener.stop()

    stored = []
    for path in tmp_path.rglob("*"):
        if path.is_file():
            item = pydicom.dcmread(path).get_item((0x0011, 0x1001))
            stored.append(bytes(item.value))
    assert sorted(stored) == sorted(values)
