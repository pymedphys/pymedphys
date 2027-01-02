# Copyright (C) 2026 Matthew Jennings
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

"""Never reuse a stale cached DICOM plan after the file is replaced."""

from pymedphys._imports import pydicom, pytest

from pymedphys._dicom import create
from pymedphys._streamlit.apps.metersetmap import _dicom


@pytest.mark.usefixtures("pydicom_behaviour")
def test_replaced_dicom_plan_is_read_again(tmp_path):
    path = tmp_path / "exported_plan.dcm"
    for name, mu in (("first", 100), ("revised", 125)):
        plan = create.dicom_dataset_from_dict(
            {
                "SOPClassUID": pydicom.uid.RTPlanStorage,
                "SOPInstanceUID": pydicom.uid.generate_uid(),
                "RTPlanName": name,
                "BeamSequence": [{"BeamNumber": 1, "PrimaryDosimeterUnit": "MU"}],
                "FractionGroupSequence": [
                    {
                        "ReferencedBeamSequence": [
                            {"ReferencedBeamNumber": 1, "BeamMeterset": mu}
                        ]
                    }
                ],
            }
        )
        pydicom.dcmwrite(path, plan, enforce_file_format=True)
        loaded = _dicom.load_dicom_file_if_plan(path)
        assert loaded.RTPlanName == name
        assert (
            loaded.FractionGroupSequence[0].ReferencedBeamSequence[0].BeamMeterset == mu
        )

    # A subsequent file without a SOP Class UID must not return either plan.
    path.write_bytes(b"")
    assert _dicom.load_dicom_file_if_plan(path) is None
