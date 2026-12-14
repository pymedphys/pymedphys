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

"""Series and creating equipment for derived RT objects."""

from pymedphys._imports import pydicom, pytest

import pymedphys
from pymedphys._dicom import dose
from pymedphys.tests.delivery.test_rt_plan_export_contract import _template

from .test_dose_sum import _plan_dose, _round_trip


def _source(dataset, number):
    dataset.PatientID = "SYNTHETIC"
    dataset.StudyInstanceUID = f"2.25.{700 + number}"
    dataset.FrameOfReferenceUID = "2.25.900"
    dataset.SeriesInstanceUID = f"2.25.{800 + number}"
    dataset.SeriesNumber = 5
    dataset.ClinicalTrialSeriesID = "A"
    dataset.IssuerOfClinicalTrialSeriesID = "SYNTHETIC"
    dataset.ClinicalTrialSeriesDescription = "Source series"
    dataset.DerivationDescription = "Source calculation"
    series = pydicom.Dataset()
    series.SeriesInstanceUID = "2.25.112"
    reference = pydicom.Dataset()
    reference.ReferencedSOPClassUID = pydicom.uid.RTDoseStorage
    reference.ReferencedSOPInstanceUID = "2.25.113"
    series.ReferencedInstanceSequence = [reference]
    dataset.ReferencedSeriesSequence = [series]
    icon = pydicom.Dataset()
    icon.Rows = icon.Columns = 2
    icon.BitsAllocated = icon.BitsStored = 8
    icon.HighBit = 7
    icon.PixelRepresentation = 0
    icon.PhotometricInterpretation = "MONOCHROME2"
    icon.SamplesPerPixel = 1
    icon.PixelData = bytes([1, 2, 3, 4])
    dataset.IconImageSequence = [icon]
    dataset.SeriesDescription = f"Template {number}"
    dataset.Manufacturer = f"Vendor {number}"
    dataset.ManufacturerModelName = "Original"
    dataset.SoftwareVersions = "V1"
    dataset.DeviceSerialNumber = "12345"
    dataset.StationName = "SOURCE"
    dataset.DateOfLastCalibration = "20261201"
    dataset.file_meta.ImplementationClassUID = "2.25.505"
    dataset.file_meta.ImplementationVersionName = "SOURCE"
    return _round_trip(dataset)


def _check_identity(saved, sources, description):
    first = sources[0]
    assert saved.PatientID == first.PatientID
    assert saved.StudyInstanceUID == first.StudyInstanceUID
    assert saved.FrameOfReferenceUID == first.FrameOfReferenceUID
    assert saved.SeriesInstanceUID.is_valid
    assert saved.SeriesInstanceUID not in {ds.SeriesInstanceUID for ds in sources}
    assert saved.SeriesDescription == description
    assert saved.SeriesNumber is None
    assert saved.Manufacturer == "PyMedPhys"
    assert saved.ManufacturerModelName == "PyMedPhys"
    assert saved.SoftwareVersions == pymedphys.__version__
    for key in (
        "DeviceSerialNumber",
        "StationName",
        "DateOfLastCalibration",
        "ClinicalTrialSeriesID",
        "IssuerOfClinicalTrialSeriesID",
        "ClinicalTrialSeriesDescription",
        "ReferencedSeriesSequence",
        "DerivationDescription",
        "IconImageSequence",
    ):
        assert key not in saved
        assert key in first
    assert (
        saved.file_meta.ImplementationClassUID == pydicom.uid.PYDICOM_IMPLEMENTATION_UID
    )
    assert saved.file_meta.get("ImplementationVersionName") != "SOURCE"
    assert first.file_meta.ImplementationVersionName == "SOURCE"
    assert first.Manufacturer.startswith("Vendor")


@pytest.mark.pydicom
@pytest.mark.usefixtures("pydicom_behaviour")
def test_new_plan_series_keeps_the_treatment_machine():
    plan = _template(20)
    plan.SOPClassUID = pydicom.uid.RTPlanStorage
    plan.SOPInstanceUID = "2.25.600"
    plan.file_meta = pydicom.dataset.FileMetaDataset()
    plan.file_meta.TransferSyntaxUID = pydicom.uid.ExplicitVRLittleEndian
    plan.BeamSequence[0].TreatmentMachineName = "LINAC"
    source = _source(plan, 1)
    delivery = pymedphys.Delivery.from_dicom(_template(60))
    saved = _round_trip(delivery.to_dicom(source))
    _check_identity(saved, [source], "PyMedPhys delivery")
    assert saved.BeamSequence[0].TreatmentMachineName == "LINAC"
    assert saved.SeriesInstanceUID != delivery.to_dicom(source).SeriesInstanceUID


@pytest.mark.pydicom
@pytest.mark.parametrize("order", [(1, 2), (2, 1)])
def test_new_dose_series_identifies_the_summing_software(order):
    sources = [_source(_plan_dose(n), n) for n in order]
    saved = _round_trip(dose.sum_doses_in_datasets(sources))
    _check_identity(saved, sources, "PyMedPhys summed dose")
    assert (
        saved.SeriesInstanceUID != dose.sum_doses_in_datasets(sources).SeriesInstanceUID
    )


def _input(kind, implicit):
    if kind == "plan":
        source = _template(20)
        source.SOPClassUID = pydicom.uid.RTPlanStorage
        source.SOPInstanceUID = "2.25.600"
        source.file_meta = pydicom.dataset.FileMetaDataset()
    else:
        source = _plan_dose(1)
    source.file_meta.TransferSyntaxUID = (
        pydicom.uid.ImplicitVRLittleEndian
        if implicit
        else pydicom.uid.ExplicitVRLittleEndian
    )
    return source


def _derive(source):
    if source.SOPClassUID == pydicom.uid.RTPlanStorage:
        return pymedphys.Delivery.from_dicom(_template(60)).to_dicom(source)
    second = _plan_dose(2)
    if "SpecificCharacterSet" in source:
        second.SpecificCharacterSet = source.SpecificCharacterSet
    return dose.sum_doses_in_datasets([source, second])


@pytest.mark.pydicom
@pytest.mark.parametrize("kind", ["plan", "dose"])
@pytest.mark.parametrize("implicit", [True, False])
@pytest.mark.parametrize("enforce", [False, True])
def test_part_10_after_ordinary_and_enforced_save(tmp_path, kind, implicit, enforce):
    source = _round_trip(_input(kind, implicit))
    derived = _derive(source)
    path = tmp_path / "derived.dcm"
    if enforce:
        derived.save_as(path, enforce_file_format=True)
    else:
        derived.save_as(path)

    # PS3.10 Table 7.1-1. Group 2 always uses explicit VR little endian.
    data = path.read_bytes()
    assert data[128:140] == b"DICM\x02\x00\x00\x00UL\x04\x00"
    end = 144 + int.from_bytes(data[140:144], "little")
    assert data[144:158] == b"\x02\x00\x01\x00OB\x00\x00\x02\x00\x00\x00\x00\x01"
    assert data[end : end + 2] == b"\x08\x00"
    saved = pydicom.dcmread(path)
    meta = saved.file_meta
    assert meta.TransferSyntaxUID == source.file_meta.TransferSyntaxUID
    assert saved.original_encoding == (implicit, True)
    assert meta.MediaStorageSOPClassUID == saved.SOPClassUID == source.SOPClassUID
    assert (
        meta.MediaStorageSOPInstanceUID
        == saved.SOPInstanceUID
        == derived.SOPInstanceUID
    )
    assert saved.SOPInstanceUID != source.SOPInstanceUID
    assert meta.ImplementationClassUID == pydicom.uid.PYDICOM_IMPLEMENTATION_UID


@pytest.mark.pydicom
@pytest.mark.parametrize("qualification", ["PRODUCT", "SERVICE", "RESEARCH"])
@pytest.mark.parametrize("synthetic", ["YES", "NO"])
def test_reconstructed_plan_does_not_claim_source_approval(qualification, synthetic):
    template = _input("plan", True)
    template.ContentQualification = qualification
    template.SyntheticData = synthetic
    saved = _round_trip(_derive(_round_trip(template)))
    assert saved.get("ContentQualification") == (
        None if qualification == "PRODUCT" else qualification
    )
    assert saved.get("SyntheticData") == ("YES" if synthetic == "YES" else None)


@pytest.mark.pydicom
@pytest.mark.parametrize("kind", ["plan", "dose"])
@pytest.mark.parametrize("implicit", [True, False])
@pytest.mark.parametrize("exposed", [True, False])
def test_nested_standard_items_do_not_keep_signatures(
    tmp_path, kind, implicit, exposed
):
    source = _input(kind, implicit)
    source.SpecificCharacterSet = "ISO_IR 192"
    tags = (0x0008001D, 0x00081301)
    for tag in tags:
        item = pydicom.Dataset()
        item.CodeMeaning = "Résumé"
        item.CodeValue = "1"
        item.CodingSchemeDesignator = "99TEST"
        item.DigitalSignaturesSequence = [pydicom.Dataset()]
        item.MACParametersSequence = [pydicom.Dataset()]
        source.add_new(tag, "SQ", [item])
    source = _round_trip(source)
    if exposed:
        for tag in tags:
            _ = source[tag].value
    derived = _derive(source)
    path = tmp_path / "clean.dcm"
    derived.save_as(path)
    data = path.read_bytes()
    # Both tags are little endian in either encoding. Empty marker items
    # test removal only, without claiming cryptographic validity.
    assert b"\xfa\xff\xfa\xff" not in data
    assert b"\xfe\x4f\x01\x00" not in data
    for tag in tags:
        assert derived[tag].VR == "SQ"
        assert derived[tag].value[0].CodeMeaning == "Résumé"
    source.save_as(path)
    assert path.read_bytes().count(b"\xfa\xff\xfa\xff") == 2
    assert path.read_bytes().count(b"\xfe\x4f\x01\x00") == 2


@pytest.mark.pydicom
def test_known_sequence_requires_complete_items_and_private_bytes_stay_opaque():
    source = _input("plan", False)
    opaque = b"\xfe\xff\x00\xe0\x00\x00\x00\x00"
    source.add_new(0x00091042, "UN", opaque)
    source.add_new(0x0008001D, "UN", opaque)
    result = _derive(source)
    assert result[0x00091042].value == opaque
    assert result[0x0008001D].VR == "SQ"
    assert len(result[0x0008001D].value) == 1
    source.add_new(0x0008001D, "UN", opaque + b"\x00\x00")
    with pytest.raises(ValueError, match="sequence"):
        _derive(source)


@pytest.mark.pydicom
def test_unidentified_public_sequence_is_not_guessed():
    source = _input("dose", False)
    source.add_new(0x0008EEEE, "UN", b"opaque")
    with pytest.raises(ValueError, match="standard sequence"):
        _derive(source)


@pytest.mark.pydicom
@pytest.mark.parametrize("implicit", [False, True])
@pytest.mark.parametrize("reverse", [False, True])
def test_sum_retains_all_sensitivity_categories(implicit, reverse):
    sources = []
    for number, scheme, value, visual in [
        (1, "99TEST", "A", "NO"),
        (2, "DCM", "131393", "YES"),
    ]:
        ds = _plan_dose(number)
        ds.file_meta.TransferSyntaxUID = _input(
            "dose", implicit
        ).file_meta.TransferSyntaxUID
        ds.RecognizableVisualFeatures = visual
        item = pydicom.Dataset()
        item.CodingSchemeDesignator = scheme
        item.CodeValue = value
        item.CodeMeaning = "Identifying Content" if visual == "YES" else "Local"
        item.MACParametersSequence = [pydicom.Dataset()]
        ds.add_new(0x0008001D, "SQ", [item])
        sources.append(_round_trip(ds))
    if reverse:
        sources.reverse()
    result = dose.sum_doses_in_datasets(sources)
    assert _round_trip(result).RecognizableVisualFeatures == "YES"
    codes = result[0x0008001D].value
    assert {(item.CodingSchemeDesignator, item.CodeValue) for item in codes} == {
        ("DCM", "131393"),
        ("99TEST", "A"),
    }
    assert all("MACParametersSequence" not in item for item in codes)


@pytest.mark.pydicom
def test_sensitivity_categories_cannot_be_recoded_implicitly():
    first, second = _plan_dose(1), _plan_dose(2)
    first.SpecificCharacterSet = "ISO_IR 192"
    item = pydicom.Dataset()
    item.CodeMeaning = "Géométrie"
    first.add_new(0x0008001D, "SQ", [item])
    for sources in ([first, second], [second, first]):
        with pytest.raises(ValueError, match="character set"):
            dose.sum_doses_in_datasets(sources)
