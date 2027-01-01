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

# pylint: disable=no-member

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
