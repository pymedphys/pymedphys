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

from collections.abc import Sequence

from pymedphys._imports import pydicom

from pymedphys._dicom.uid import generate_uid
from pymedphys._version import __version__

from .qualification import set_derived_qualification


def identify_derived_instance(
    dataset: pydicom.Dataset,
    description: str,
    *,
    sources: Sequence[pydicom.Dataset] | None = None,
) -> None:
    """Identify a new RT series and its creator on an independent copy.

    PS3.3 C.8.8.1 and C.7.5.1 describe the series and producing equipment.
    Preserve the study, spatial frame, and beam-level treatment equipment.
    """
    set_derived_qualification(dataset, sources)
    dataset.SOPInstanceUID = generate_uid()
    dataset.SeriesInstanceUID = generate_uid()
    dataset.SeriesDescription = description
    dataset.SeriesNumber = None
    dataset.OperatorsName = ""
    dataset.Manufacturer = "PyMedPhys"
    dataset.ManufacturerModelName = "PyMedPhys"
    dataset.SoftwareVersions = __version__

    # Keep the pixel encoding. Leave the implementation version to the
    # file writer and discard any source station and network identifiers.
    meta = pydicom.dataset.FileMetaDataset()
    syntax = getattr(getattr(dataset, "file_meta", None), "TransferSyntaxUID", None)
    # PS3.10 Table 7.1-1. Ordinary save_as() recalculates an existing
    # group length, but does not create it or the version field.
    dataset.preamble = bytes(128)
    meta.FileMetaInformationGroupLength = 0
    meta.FileMetaInformationVersion = b"\x00\x01"
    if syntax is None:
        implicit, little = dataset.original_encoding
        if little is False:
            raise ValueError("Big Endian source needs its Transfer Syntax UID.")
        syntax = (
            pydicom.uid.ImplicitVRLittleEndian
            if implicit
            else pydicom.uid.ExplicitVRLittleEndian
        )
    meta.TransferSyntaxUID = syntax
    meta.MediaStorageSOPInstanceUID = dataset.SOPInstanceUID
    meta.MediaStorageSOPClassUID = dataset.SOPClassUID
    meta.ImplementationClassUID = pydicom.uid.PYDICOM_IMPLEMENTATION_UID
    dataset.file_meta = meta

    for keyword in (
        # The optional Common Instance Reference hierarchy (C.12.2)
        # and General Reference module (C.12.4) describe the source.
        # The dose writer adds direct references after this step.
        "ReferencedSeriesSequence",
        "StudiesContainingOtherReferencedInstancesSequence",
        "ReferencedImageSequence",
        "ReferencedInstanceSequence",
        "DerivationDescription",
        "DerivationCodeSequence",
        "SourceImageSequence",
        "SourceInstanceSequence",
        "IconImageSequence",
        "ClinicalTrialSeriesID",
        "IssuerOfClinicalTrialSeriesID",
        "ClinicalTrialSeriesDescription",
        "SeriesDate",
        "SeriesTime",
        "SeriesDescriptionCodeSequence",
        "OperatorIdentificationSequence",
        "ReferencedPerformedProcedureStepSequence",
        "RequestAttributesSequence",
        "TreatmentSessionUID",
        "InstitutionName",
        "InstitutionCodeSequence",
        "InstitutionAddress",
        "InstitutionalDepartmentName",
        "InstitutionalDepartmentTypeCodeSequence",
        "StationName",
        "ManufacturerDeviceClassUID",
        "DeviceSerialNumber",
        "GantryID",
        "UDISequence",
        "DeviceUID",
        "SpatialResolution",
        "DateOfManufacture",
        "DateOfInstallation",
        "DateOfLastCalibration",
        "TimeOfLastCalibration",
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
