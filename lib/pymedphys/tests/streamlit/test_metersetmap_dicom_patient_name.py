# Copyright (C) 2026 Marchant Van der Walt

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""A DICOM RT Plan loads in MetersetMap whatever its Person Name groups are.

DICOM PS3.5 Section 6.2.1.2 and Table 6.2-1 allow any component group of a
Person Name, including the alphabetic one, to be absent, and any component to be
empty. The plans here are synthetic.
"""

import io
from unittest import mock

from pymedphys._imports import pydicom, pytest

from pymedphys._dicom.uid import DICOM_PLAN_UID
from pymedphys._streamlit.apps.metersetmap import _dicom


def _synthetic_plan_bytes(patient_name):
    file_meta = pydicom.dataset.FileMetaDataset()
    file_meta.MediaStorageSOPClassUID = DICOM_PLAN_UID
    file_meta.MediaStorageSOPInstanceUID = pydicom.uid.generate_uid()
    file_meta.TransferSyntaxUID = pydicom.uid.ExplicitVRLittleEndian

    plan = pydicom.dataset.FileDataset(
        None, {}, file_meta=file_meta, preamble=b"\0" * 128
    )
    plan.SOPClassUID = DICOM_PLAN_UID
    plan.SOPInstanceUID = file_meta.MediaStorageSOPInstanceUID
    plan.SpecificCharacterSet = "ISO_IR 192"
    plan.PatientName = patient_name
    plan.PatientID = "SYNTHETIC1"
    plan.RTPlanName = "Synthetic plan"

    buffer = io.BytesIO()
    pydicom.dcmwrite(buffer, plan, enforce_file_format=True)
    buffer.seek(0)

    return buffer


@pytest.mark.usefixtures("pydicom_behaviour")
@pytest.mark.parametrize(
    "patient_name, expected_label",
    [
        ("Yamada^Tarou=山田^太郎=やまだ^たろう", "YAMADA, Tarou"),
        ("=山田^太郎=やまだ^たろう", "山田, 太郎"),
        ("Sample=山田^太郎", "山田, 太郎"),
        ("Sample^^Middle=山田^太郎", "SAMPLE, "),
    ],
)
def test_file_upload_reaches_delivery_extraction(patient_name, expected_label):
    sentinel_delivery = object()
    streamlit = mock.MagicMock()
    streamlit.radio.return_value = "File upload"
    streamlit.file_uploader.return_value = _synthetic_plan_bytes(patient_name)

    with (
        mock.patch.object(_dicom, "st", streamlit),
        mock.patch.object(
            _dicom.pymedphys.Delivery,
            "from_dicom",
            return_value={1: sentinel_delivery},
        ) as from_dicom,
    ):
        result = _dicom.dicom_input_method({})

    from_dicom.assert_called_once()
    streamlit.write.assert_any_call(f"Patient Name: `{expected_label}`")
    assert result["patient_name"] == expected_label
    assert result["deliveries"] == [sentinel_delivery]
