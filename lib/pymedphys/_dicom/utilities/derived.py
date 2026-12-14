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

from pymedphys._dicom.deidentify.file_layout import reads_as_items
from pymedphys._dicom.deidentify.standard import dictionary_attribute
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


def decode_implicit_sequence(value, tag, encodings):
    """Decode an identified SQ only if complete items fill its value."""
    value = b"" if value is None else value
    if not isinstance(value, bytes) or not reads_as_items(value, explicit=False):
        raise ValueError(f"Cannot decode standard sequence {tag}.")
    return pydicom.values.convert_SQ(value, True, True, encodings)


def standard_sequence(dataset, tag, encodings):
    """Recover standard sequences missing from the reader's dictionary.

    PS3.5 6.2.2 encodes UN items in implicit VR little endian. Only
    interpret bytes identified by PS3.6 as SQ, and require complete items.
    Private payloads have no standard interpretation and remain opaque.
    """
    tag = pydicom.tag.Tag(tag)
    element = dataset.get_item(tag)
    unknown = element.VR == "UN" or (
        element.VR is None and not pydicom.datadict.dictionary_has_tag(tag)
    )
    if unknown and not tag.is_private:
        attribute = dictionary_attribute(f"({tag.group:04X},{tag.element:04X})")
        if attribute is None:
            raise ValueError(f"Cannot establish whether {tag} is a standard sequence.")
        if attribute.vr == "SQ":
            items = decode_implicit_sequence(element.value, tag, encodings)
            dataset.add_new(tag, "SQ", items)
    element = dataset[tag]
    if element.VR == "SQ":
        return element.value
    if not tag.is_private and element.VR != "UN":
        # A wrong explicit VR must not hide a standard sequence either.
        attribute = dictionary_attribute(f"({tag.group:04X},{tag.element:04X})")
        if attribute is not None and attribute.vr == "SQ":
            raise ValueError(f"Unexpected representation for standard sequence {tag}.")
    return None


def standard_datasets(dataset: pydicom.Dataset, encodings=None):
    """Visit the root and every readable item on an independent copy.

    Resolve implicit standard sequences before descending, including when a
    previous read exposed the value as UN. Inherit the enclosing character set.
    """
    yield dataset
    if encodings is None or "SpecificCharacterSet" in dataset:
        encodings = pydicom.charset.convert_encodings(
            dataset.get("SpecificCharacterSet")
        )
    for tag in dataset.keys():
        for item in standard_sequence(dataset, tag, encodings) or ():
            yield from standard_datasets(item, encodings)


def _remove_signatures(dataset: pydicom.Dataset) -> None:
    """PS3.3 C.12.1 permits signatures on individual sequence items."""
    for item in standard_datasets(dataset):
        for keyword in ("DigitalSignaturesSequence", "MACParametersSequence"):
            if keyword in item:
                delattr(item, keyword)
