# Copyright (C) 2026 Marchant Van der Walt
# Copyright (C) 2018, 2021, 2026 Matthew Jennings

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""A test suite for the DICOM RT Dose toolbox."""

import copy
import io

from pymedphys._imports import numpy as np
from pymedphys._imports import pydicom, pytest

from pymedphys._dicom import collection, create, dose, orientation
from pymedphys._dicom.uid import PYMEDPHYS_ROOT_UID

from ._synthetic_rtdose import DOSE_GRID_SCALING, ORIENTATIONS, rtdose


@pytest.mark.pydicom
@pytest.mark.parametrize(
    "transfer_syntax", ["1.2.840.10008.1.2", "1.2.840.10008.1.2.1"]
)
def test_dicom_dose_reads_known_values_and_coordinates(tmp_path, transfer_syntax):
    # Preserve file decoding, dose scaling and DicomDose property coverage
    # without downloading the historical wedge dose and its JSON baseline.
    expected_dose = np.array(
        [
            [[1.0, 2.5, 4.0], [6.5, 9.0, 12.5]],
            [[0.5, 1.5, 3.0], [5.0, 8.0, 10.0]],
        ]
    )
    dataset = rtdose(
        "HFS",
        shape=expected_dose.shape,
        pixel_values=np.round(expected_dose / 0.01),
    )
    dataset.DoseGridScaling = 0.01
    dataset.file_meta.TransferSyntaxUID = transfer_syntax
    path = tmp_path / "dose.dcm"
    collection.DicomDose(dataset).to_file(path)

    actual = collection.DicomDose.from_file(path)

    assert actual.dataset.file_meta.TransferSyntaxUID == transfer_syntax
    np.testing.assert_allclose(actual.values, expected_dose, rtol=0, atol=1e-12)
    assert actual.units == "GY"
    np.testing.assert_array_equal(actual.x, [100, 103, 106])
    np.testing.assert_array_equal(actual.y, [-200, -198])
    np.testing.assert_array_equal(actual.z, [300, 302.5])
    k, i, j = np.indices(expected_dose.shape)
    expected_coords = np.array((100 + 3 * j, -200 + 2 * i, 300 + 2.5 * k))
    np.testing.assert_array_equal(actual.coords, expected_coords)


@pytest.mark.pydicom
@pytest.mark.parametrize("patient_position", sorted(ORIENTATIONS))
@pytest.mark.parametrize("include_patient_position", [False, True])
def test_require_dicom_patient_position(patient_position, include_patient_position):
    dataset = rtdose(patient_position)
    if include_patient_position:
        dataset.PatientPosition = patient_position
    for required_position in ORIENTATIONS:
        if patient_position == required_position:
            orientation.require_dicom_patient_position(dataset, required_position)
        else:
            with pytest.raises(ValueError):
                orientation.require_dicom_patient_position(dataset, required_position)


@pytest.mark.pydicom
def test_require_dicom_patient_position_without_orientation():
    with pytest.raises(AttributeError, match="ImageOrientationPatient"):
        orientation.require_dicom_patient_position(pydicom.Dataset(), "HFS")


@pytest.mark.pydicom
def test_require_dicom_patient_position_with_conflicting_tag():
    dataset = rtdose("HFS")
    dataset.PatientPosition = "HFP"
    with pytest.raises(ValueError, match="patient position is set"):
        orientation.require_dicom_patient_position(dataset, "HFS")


@pytest.mark.pydicom
def test_sum_doses_in_datasets():
    scale1 = 1e-2
    data1 = (
        np.array(
            [
                [[0.90, 0.80, 0.70], [0.60, 0.50, 0.40]],
                [[0.91, 0.81, 0.71], [0.61, 0.51, 0.41]],
                [[0.92, 0.82, 0.72], [0.62, 0.52, 0.42]],
                [[0.93, 0.83, 0.73], [0.63, 0.53, 0.43]],
            ]
        )
        / scale1
    ).astype(np.uint32)

    scale2 = 5e-9
    data2 = (
        np.array(
            [
                [[0.10, 0.20, 0.30], [0.40, 0.50, 0.60]],
                [[0.09, 0.19, 0.29], [0.39, 0.49, 0.59]],
                [[0.08, 0.18, 0.28], [0.38, 0.48, 0.58]],
                [[0.07, 0.17, 0.27], [0.37, 0.47, 0.57]],
            ]
        )
        / scale2
    ).astype(np.uint32)

    expected_sum = np.ones((4, 2, 3))

    bits_allocated = 32

    test_dicom_dict = {
        "PatientID": "PMP",
        "Modality": "RTDOSE",
        "ImagePositionPatient": [-1.0, -1.0, -1.0],
        "ImageOrientationPatient": [1, 0, 0, 0, 1, 0],
        "BitsAllocated": bits_allocated,
        "BitsStored": bits_allocated,
        "Rows": 2,
        "Columns": 3,
        "NumberOfFrames": 4,
        "PixelRepresentation": 0,
        "SamplesPerPixel": 1,
        "PhotometricInterpretation": "MONOCHROME2",
        "PixelSpacing": [1.0, 1.0],
        "GridFrameOffsetVector": [0, 1, 2, 3],
        "PixelData": data1.tobytes(),
        "DoseGridScaling": scale1,
        "DoseSummationType": "PLAN",
        "DoseType": "PHYSICAL",
        "DoseUnits": "GY",
    }

    ds1 = create.dicom_dataset_from_dict(test_dicom_dict)

    ds2 = copy.deepcopy(ds1)
    ds2.PixelData = data2.tobytes()
    ds2.DoseGridScaling = scale2

    ds_summed = dose.sum_doses_in_datasets([ds1, ds2])
    assert np.allclose(dose.dose_from_dataset(ds_summed), expected_sum)
    assert ds_summed.DoseType == "PHYSICAL"

    # A physical dose has no implicit biological weighting. Previously the
    # mixed sum inherited EFFECTIVE even without a model or plan references.
    ds2.DoseType = "EFFECTIVE"
    for pair in ((ds1, ds2), (ds2, ds1)):
        with pytest.raises(ValueError, match="matching DoseTypes"):
            dose.sum_doses_in_datasets(pair)
    ds1.DoseType = "EFFECTIVE"
    ds_summed = dose.sum_doses_in_datasets([ds1, ds2])
    assert ds_summed.DoseType == "EFFECTIVE"
    assert np.allclose(dose.dose_from_dataset(ds_summed), expected_sum)

    # Single dataset
    ds_summed = dose.sum_doses_in_datasets([ds1])
    assert np.allclose(dose.dose_from_dataset(ds_summed), dose.dose_from_dataset(ds1))

    # More than two doses:
    ds_summed = dose.sum_doses_in_datasets([ds1, ds1, ds2, ds2])
    assert np.allclose(dose.dose_from_dataset(ds_summed), 2 * expected_sum)


@pytest.mark.pydicom
def test_sum_doses_requires_an_input():
    with pytest.raises(ValueError, match="at least one PLAN dose"):
        dose.sum_doses_in_datasets([])


def _rtdose_file(
    pixel_values,
    transfer_syntax,
    sop_instance_uid,
    extended_offsets=False,
    pixel_representation=0,
):
    """Return a 16-bit RT Dose as read back from a file in `transfer_syntax`.

    With `extended_offsets`, an encapsulated dose also carries the Extended
    Offset Table, its Lengths and the Encapsulated Pixel Data Value Total
    Length (PS3.3 C.7.6.3).
    """
    transfer_syntax = pydicom.uid.UID(transfer_syntax)
    dataset = rtdose("HFS", shape=pixel_values.shape)
    dataset.PatientID = "SYNTHETIC"
    dataset.SOPClassUID = pydicom.uid.RTDoseStorage
    dataset.SOPInstanceUID = sop_instance_uid
    dataset.PixelRepresentation = pixel_representation
    # pydicom encodes RLE Lossless with at most 16 bits allocated.
    dataset.BitsAllocated, dataset.BitsStored, dataset.HighBit = 16, 16, 15
    byte_order = "<" if transfer_syntax.is_little_endian else ">"
    sample_type = "i2" if pixel_representation else "u2"
    dataset.PixelData = pixel_values.astype(f"{byte_order}{sample_type}").tobytes()
    dataset.file_meta = pydicom.dataset.FileMetaDataset()
    if transfer_syntax.is_encapsulated:
        dataset.file_meta.TransferSyntaxUID = pydicom.uid.ExplicitVRLittleEndian
        dataset.compress(transfer_syntax, generate_instance_uid=False)
        if extended_offsets:
            frames = list(
                pydicom.encaps.generate_frames(
                    dataset.PixelData, number_of_frames=len(pixel_values)
                )
            )
            encapsulated, offsets, lengths = pydicom.encaps.encapsulate_extended(frames)
            dataset.PixelData = encapsulated
            dataset.ExtendedOffsetTable = offsets
            dataset.ExtendedOffsetTableLengths = lengths
            dataset.EncapsulatedPixelDataValueTotalLength = len(encapsulated)
    else:
        dataset.file_meta.TransferSyntaxUID = transfer_syntax

    buffer = io.BytesIO()
    dataset.save_as(buffer, enforce_file_format=True)
    buffer.seek(0)
    return pydicom.dcmread(buffer)


def _saved_and_read_back(dataset):
    buffer = io.BytesIO()
    dataset.save_as(buffer, enforce_file_format=True)
    buffer.seek(0)
    return pydicom.dcmread(buffer)


def _pixel_array_from_public_decoder(dataset):
    return pydicom.pixels.pixel_array(dataset)


@pytest.fixture(name="public_pixel_decoder")
def fixture_public_pixel_decoder(monkeypatch):
    """Decode pixel data with pydicom's public decoder, in either behaviour.

    pydicom 3.0's `Dataset.pixel_array` fails with pydicom's future behaviour,
    before the code under test runs, so this replaces it for one test with
    `pydicom.pixels.pixel_array`, the decoder that pydicom 4 keeps.
    """
    monkeypatch.setattr(
        pydicom.dataset.Dataset,
        "pixel_array",
        property(_pixel_array_from_public_decoder),
    )


@pytest.mark.pydicom
def test_sum_doses_in_datasets_gives_a_new_sop_instance_uid():
    # The sum is a new RT Dose instance, so it needs a UID of its own (PS3.3
    # C.12.1.1.1), which its File Meta Information repeats (PS3.10 Section
    # 7.1). An archive holding the first dose could otherwise reject the sum
    # as a duplicate, or replace one dose with the other.
    input_uids = ["2.25.1", "2.25.2"]
    datasets = [
        _rtdose_file(
            np.arange(60).reshape(3, 4, 5), pydicom.uid.ExplicitVRLittleEndian, uid
        )
        for uid in input_uids
    ]

    summed = dose.sum_doses_in_datasets(datasets)

    uid = summed.SOPInstanceUID
    assert uid not in input_uids
    assert uid.is_valid
    assert uid.startswith(f"{PYMEDPHYS_ROOT_UID}.")
    assert summed.file_meta.MediaStorageSOPInstanceUID == uid
    assert [ds.SOPInstanceUID for ds in datasets] == input_uids


@pytest.mark.pydicom
def test_sum_doses_in_datasets_clears_the_instance_creation_date_and_time():
    # The creation date and time (PS3.3 Table C.12-1) record when the first
    # dose's UID was assigned, which is not when the sum's was.
    datasets = [
        _rtdose_file(
            np.arange(60).reshape(3, 4, 5), pydicom.uid.ExplicitVRLittleEndian, uid
        )
        for uid in ["2.25.1", "2.25.2"]
    ]
    datasets[0].InstanceCreationDate = "20200101"
    datasets[0].InstanceCreationTime = "101010"

    summed = dose.sum_doses_in_datasets(datasets)

    assert "InstanceCreationDate" not in summed
    assert "InstanceCreationTime" not in summed
    assert datasets[0].InstanceCreationDate == "20200101"


@pytest.mark.pydicom
@pytest.mark.parametrize(
    "transfer_syntax, summed_transfer_syntax",
    [
        ("ImplicitVRLittleEndian", "ImplicitVRLittleEndian"),
        ("ExplicitVRLittleEndian", "ExplicitVRLittleEndian"),
        ("DeflatedExplicitVRLittleEndian", "DeflatedExplicitVRLittleEndian"),
        ("RLELossless", "ExplicitVRLittleEndian"),
    ],
)
def test_sum_doses_in_datasets_pixel_data_match_transfer_syntax(
    transfer_syntax, summed_transfer_syntax
):
    # The sum is stored as native Pixel Data, so an encapsulated (compressed)
    # transfer syntax of the first dataset gives way to Explicit VR Little
    # Endian.
    transfer_syntax = getattr(pydicom.uid, transfer_syntax)
    summed_transfer_syntax = getattr(pydicom.uid, summed_transfer_syntax)
    pixel_values = 100 * np.arange(60).reshape(3, 4, 5)
    datasets = [
        _rtdose_file(pixel_values, transfer_syntax, "2.25.1"),
        _rtdose_file(pixel_values + 50, transfer_syntax, "2.25.2"),
    ]
    # Dose is the stored value times Dose Grid Scaling (PS3.3 C.8.8.3).
    expected = (2 * pixel_values + 50) * DOSE_GRID_SCALING

    summed = dose.sum_doses_in_datasets(datasets)

    assert summed.file_meta.TransferSyntaxUID == summed_transfer_syntax
    # Only encapsulated Pixel Data has an undefined length (PS3.5 A.4).
    # pynetdicom encodes a data set for sending without the correction that
    # dcmwrite makes.
    assert not summed["PixelData"].is_undefined_length
    np.testing.assert_allclose(dose.dose_from_dataset(summed), expected, rtol=1e-6)

    saved = _saved_and_read_back(summed)
    assert saved.file_meta.TransferSyntaxUID == summed_transfer_syntax
    # Native Pixel Data with more than 8 bits allocated is OW (PS3.5 Annex A).
    assert saved["PixelData"].VR == "OW"
    np.testing.assert_allclose(dose.dose_from_dataset(saved), expected, rtol=1e-6)


@pytest.mark.pydicom
@pytest.mark.usefixtures("pydicom_behaviour", "public_pixel_decoder")
def test_sum_doses_in_datasets_writes_the_pixel_bytes_a_dicom_reader_expects():
    # PS3.5 8.2 stores each 16-bit word of native little endian Pixel Data
    # low byte first, and the low word of a 32-bit sample first. The hottest
    # voxel holds 2**31 = 0x80000000, so its bytes are 00 00 00 80, and the
    # others follow from the scaling. The words are read back here as 16-bit
    # little endian values, independently of the code under test.
    pixel_values = 1000 * np.arange(1, 61).reshape(3, 4, 5)
    datasets = [
        _rtdose_file(pixel_values, pydicom.uid.ExplicitVRLittleEndian, "2.25.1"),
        _rtdose_file(pixel_values, pydicom.uid.ExplicitVRLittleEndian, "2.25.2"),
    ]

    summed = _saved_and_read_back(dose.sum_doses_in_datasets(datasets))

    scaling = float(summed.DoseGridScaling)
    codes = np.round(2 * pixel_values * DOSE_GRID_SCALING / scaling).astype(np.int64)
    assert codes.max() == 2**31
    stored = np.frombuffer(summed.PixelData, dtype="<u2")
    # The 32-bit samples are within float32 rounding of the exact codes.
    stored_codes = stored[0::2].astype(np.int64) + (stored[1::2].astype(np.int64) << 16)
    np.testing.assert_allclose(stored_codes, codes.ravel(), rtol=1e-6)
    hottest = int(np.argmax(codes.ravel()))
    assert bytes(summed.PixelData[4 * hottest : 4 * hottest + 4]) == bytes(
        [0x00, 0x00, 0x00, 0x80]
    )


@pytest.mark.pydicom
@pytest.mark.parametrize("first", ["ExplicitVRBigEndian", "ExplicitVRLittleEndian"])
def test_sum_doses_in_datasets_rejects_big_endian_doses(first):
    # A Big Endian 32-bit sum cannot be written in the word order that
    # PS3.5 8.2 prescribes, and a reader that follows it would give 1/65,536
    # of the dose, so Big Endian doses are rejected, wherever they stand.
    pixel_values = np.arange(60).reshape(3, 4, 5)
    transfer_syntaxes = [first, "ExplicitVRBigEndian"]
    datasets = [
        _rtdose_file(pixel_values, getattr(pydicom.uid, syntax), f"2.25.{i}")
        for i, syntax in enumerate(transfer_syntaxes)
    ]
    if first == "ExplicitVRBigEndian":
        datasets = datasets[::-1]

    with pytest.raises(ValueError, match="Big Endian"):
        dose.sum_doses_in_datasets(datasets)


@pytest.mark.pydicom
def test_sum_doses_in_datasets_sums_legacy_signed_doses_into_unsigned_pixel_data():
    # The sum is stored as unsigned 32-bit values, scaled so that the hottest
    # voxel holds 2**31, even when the first dose's values are signed. Read as
    # two's complement (Pixel Representation 1), that voxel would be negative.
    dataset = rtdose("HFS")
    dataset.PatientID = "SYNTHETIC"
    dataset.PixelRepresentation = 1
    expected = 2 * np.arange(60).reshape(3, 4, 5) * DOSE_GRID_SCALING

    summed = dose.sum_doses_in_datasets([dataset, dataset])

    assert summed.PixelRepresentation == 0
    np.testing.assert_allclose(dose.dose_from_dataset(summed), expected, rtol=1e-6)


@pytest.mark.pydicom
def test_sum_doses_in_datasets_rejects_a_negative_sum():
    # Unsigned pixel data would turn a voxel of -1 into a large positive one.
    first = _rtdose_file(
        np.array([-100, 400]).reshape(1, 1, 2),
        pydicom.uid.ExplicitVRLittleEndian,
        "2.25.1",
        pixel_representation=1,
    )
    second = copy.deepcopy(first)
    second.SOPInstanceUID = "2.25.2"

    with pytest.raises(ValueError, match="negative"):
        dose.sum_doses_in_datasets([first, second])
    # Only the sum matters: the same voxels, summed with a larger dose, work.
    third = _rtdose_file(
        np.array([500, 400]).reshape(1, 1, 2),
        pydicom.uid.ExplicitVRLittleEndian,
        "2.25.3",
        pixel_representation=1,
    )
    summed = dose.sum_doses_in_datasets([first, third])
    np.testing.assert_allclose(
        dose.dose_from_dataset(summed).ravel(),
        np.array([400, 800]) * DOSE_GRID_SCALING,
        rtol=1e-6,
    )


@pytest.mark.pydicom
@pytest.mark.usefixtures("pydicom_behaviour", "public_pixel_decoder")
def test_sum_doses_in_datasets_drops_the_offsets_of_the_encapsulated_stream():
    # The Extended Offset Table, its Lengths and the Encapsulated Pixel Data
    # Value Total Length describe encapsulated Pixel Data (PS3.3 C.7.6.3),
    # which the native sum no longer holds.
    pixel_values = 100 * np.arange(60).reshape(3, 4, 5)
    datasets = [
        _rtdose_file(
            pixel_values + shift,
            pydicom.uid.RLELossless,
            f"2.25.{shift}",
            extended_offsets=True,
        )
        for shift in (1, 2)
    ]
    extended_tags = (0x7FE00001, 0x7FE00002, 0x7FE00003)
    assert all(tag in ds for ds in datasets for tag in extended_tags)
    expected = (2 * pixel_values + 3) * DOSE_GRID_SCALING

    summed = dose.sum_doses_in_datasets(datasets)

    assert all(tag in ds for ds in datasets for tag in extended_tags)
    assert not any(tag in summed for tag in extended_tags)
    saved = _saved_and_read_back(summed)
    assert not any(tag in saved for tag in extended_tags)
    assert saved.file_meta.TransferSyntaxUID == pydicom.uid.ExplicitVRLittleEndian
    # The tolerance covers one step of the sum's stored values.
    np.testing.assert_allclose(
        dose.dose_from_dataset(saved), expected, rtol=1e-6, atol=2e-9
    )


@pytest.mark.pydicom
@pytest.mark.parametrize("transfer_syntax", ["ExplicitVRLittleEndian", "RLELossless"])
@pytest.mark.usefixtures("pydicom_behaviour", "public_pixel_decoder")
def test_sum_doses_in_datasets_encoding_with_future_pydicom_behaviour(transfer_syntax):
    # The encoder, the save and the read back use no API that pydicom 4 will
    # remove. `Dataset.pixel_array`, which `dose_from_dataset` uses, is
    # replaced by pydicom's public decoder, as it fails in pydicom 3.0's
    # future behaviour before the encoder is reached.
    transfer_syntax = getattr(pydicom.uid, transfer_syntax)
    pixel_values = 100 * np.arange(60).reshape(3, 4, 5)
    datasets = [
        _rtdose_file(pixel_values, transfer_syntax, "2.25.1"),
        _rtdose_file(pixel_values + 50, transfer_syntax, "2.25.2"),
    ]
    expected = (2 * pixel_values + 50) * DOSE_GRID_SCALING

    summed = dose.sum_doses_in_datasets(datasets)
    saved = _saved_and_read_back(summed)

    assert saved["PixelData"].VR == "OW"
    assert saved.PixelRepresentation == 0
    np.testing.assert_allclose(dose.dose_from_dataset(saved), expected, rtol=1e-6)


@pytest.mark.pydicom
@pytest.mark.usefixtures("pydicom_behaviour")
def test_big_endian_dose_rejected_before_decoding(monkeypatch):
    # Big Endian OW for 65536. The low 16-bit word is stored first.
    ds = rtdose("HFS", shape=(1, 1, 1))
    ds.file_meta.TransferSyntaxUID = pydicom.uid.ExplicitVRBigEndian
    ds.PixelData = bytes([0, 0, 0, 1])

    def unexpected_decode(_):
        pytest.fail("Decoded an unsupported transfer syntax")

    monkeypatch.setattr(
        pydicom.dataset.Dataset, "pixel_array", property(unexpected_decode)
    )
    for reader in (
        dose.dose_grid,
        dose.zyx_and_dose_from_dataset,
        dose.dose_from_dataset,
    ):
        with pytest.raises(ValueError, match="Big Endian"):
            reader(ds)
    with pytest.raises(ValueError, match="Big Endian"):
        _ = collection.DicomDose(ds).values
