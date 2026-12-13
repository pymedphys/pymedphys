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


from __future__ import annotations

from pymedphys._imports import pydicom


def invalidate_source_credentials(dataset: pydicom.Dataset) -> None:
    """Discard creation and authorisation details specific to a prior SOP instance."""
    for keyword in (
        "InstanceCreationDate",
        "InstanceCreationTime",
        "InstanceCreatorUID",
        "InstanceCoercionDateTime",
        "SOPInstanceStatus",
        "SOPAuthorizationDateTime",
        "SOPAuthorizationComment",
        "AuthorizationEquipmentCertificationNumber",
    ):
        if keyword in dataset:
            delattr(dataset, keyword)
    _remove_signatures(dataset)


def _remove_signatures(dataset: pydicom.Dataset) -> None:
    """Remove signatures and their MAC parameters from a derived dataset.

    DICOM PS3.3 C.12.1 permits signatures on individual sequence items.
    The caller must supply the derived copy, leaving the source intact.
    """
    for keyword in ("DigitalSignaturesSequence", "MACParametersSequence"):
        if keyword in dataset:
            delattr(dataset, keyword)
    for element in dataset:
        if element.VR == "SQ":
            for item in element.value:
                _remove_signatures(item)
