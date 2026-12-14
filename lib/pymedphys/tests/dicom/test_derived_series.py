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
    return dose.sum_doses_in_datasets([source, _plan_dose(2)])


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
