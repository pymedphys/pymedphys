# Copyright (C) 2026 Marchant Van der Walt
# Copyright (C) 2026 Matthew Jennings
# Copyright (C) 2025-2026 Matthew Ward
# Copyright (C) 2019 South Western Sydney Local Health District,
# University of New South Wales

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

# This work is derived from:
# https://github.com/AndrewWAlexander/Pinnacle-tar-DICOM
# which is released under the following license:

# Copyright (c) [2017] [Colleen Henschel, Andrew Alexander]

# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:

# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.

# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.

# pylint: disable = redefined-outer-name

import logging
import os
import struct
import tempfile
from pathlib import Path
from types import SimpleNamespace
from zipfile import ZipFile

from pymedphys._imports import numpy as np
from pymedphys._imports import pydicom, pytest

from pymedphys._data import download
from pymedphys._pinnacle.image import convert_image
from pymedphys._pinnacle.pinnacle_cli import export_cli
from pymedphys._pinnacle.rtdose import construct_dose_from_binary, read_binary_data
from pymedphys.pinnacle import PinnacleExport
from pymedphys.tests.dicom._synthetic_rtdose import ORIENTATIONS, voxel_positions
from pymedphys.tests.dicom.conftest import (  # pylint: disable=unused-import
    fixture_pydicom_behaviour,
)
from pymedphys.tests.pinnacle.test_export_edge_cases import (
    PINNACLE_TO_DICOM_SIGNS,
    _field_with_curvature,
    _make_oriented_plan,
)

working_path = tempfile.mkdtemp()
data_path = os.path.join(working_path, "data")


def get_online_data(filename):
    return download.get_file_within_data_zip("pinnacle_test_data.zip", filename)


@pytest.fixture(scope="session")
def data():
    zip_ref = ZipFile(get_online_data("pinnacle_16.0_test_data.zip"), "r")
    zip_ref.extractall(data_path)
    zip_ref.close()

    return data_path


@pytest.fixture
def pinn(data):
    pinn_objs = []

    for d in os.listdir(data):
        pinn_dir = os.path.join(data, d, "Pinnacle")
        for pat_dir in os.listdir(pinn_dir):
            pinn_objs.append(PinnacleExport(os.path.join(pinn_dir, pat_dir), None))

    return pinn_objs


@pytest.mark.slow
def test_pinnacle(pinn):
    for p in pinn:
        plans = p.plans
        assert len(plans) == 1


def find_corresponding_dicom(dcm):
    for root, _, files in os.walk(data_path):
        dicom_files = [f for f in files if f.endswith(".dcm")]
        for f in dicom_files:
            dcm_file = os.path.join(root, f)
            ds = pydicom.dcmread(dcm_file)

            if ds.PatientID == dcm.PatientID and ds.Modality == dcm.Modality:
                if ds.Modality == "CT":
                    # Also match the SliceLocation
                    if not ds.SliceLocation == dcm.SliceLocation:
                        continue
                return ds

    return None


@pytest.mark.slow
@pytest.mark.pydicom
def test_ct(pinn, tmp_path):
    """Compare all 240 CT planes with the separate vendor reference export."""
    for i, p in enumerate(pinn):
        export_path = tmp_path / str(i)
        export_path.mkdir()
        image = p.plans[0].primary_image
        p.export_image(image, export_path=export_path)

        native = Path(image.path).parent
        references = {}
        for path in native.parent.rglob("*.dcm"):
            if native in path.parents:
                continue
            ds = pydicom.dcmread(path, stop_before_pixels=True)
            if ds.Modality == "CT":
                references[ds.SOPInstanceUID] = path
        assert len(references) == len(image.image_info)
        for path in export_path.glob("CT.*.dcm"):
            saved = pydicom.dcmread(path)
            original = pydicom.dcmread(references.pop(saved.SOPInstanceUID))
            assert saved.Modality == "CT"
            assert saved.PatientID == original.PatientID
            assert saved.SliceLocation == original.SliceLocation
            assert saved.ImagePositionPatient == original.ImagePositionPatient
            assert saved.ImageOrientationPatient == original.ImageOrientationPatient
            assert saved.FrameOfReferenceUID == original.FrameOfReferenceUID
            assert saved.PixelSpacing == original.PixelSpacing
            assert saved.RescaleSlope == original.RescaleSlope
            assert saved.RescaleIntercept == original.RescaleIntercept
            np.testing.assert_array_equal(saved.pixel_array, original.pixel_array)
        assert not references


@pytest.mark.slow
@pytest.mark.pydicom
def test_struct(pinn):
    for p in pinn:
        export_path = os.path.join(
            working_path, "output", p.patient_info["MedicalRecordNumber"], "RTSTRUCT"
        )
        os.makedirs(export_path)

        export_plan = p.plans[0]

        p.export_struct(export_plan, export_path=export_path)

        (path,) = Path(export_path).glob("RS.*.dcm")
        exported_struct = pydicom.dcmread(path)
        assert exported_struct.Modality == "RTSTRUCT"
        _assert_decimal_lengths(exported_struct)
        (frame,) = exported_struct.ReferencedFrameOfReferenceSequence
        (study,) = frame.RTReferencedStudySequence
        (series,) = study.RTReferencedSeriesSequence
        info = export_plan.primary_image.image_info
        assert frame.FrameOfReferenceUID == info[0]["FrameUID"]
        assert study.ReferencedSOPInstanceUID == info[0]["StudyInstanceUID"]
        assert series.SeriesInstanceUID == info[0]["SeriesUID"]
        assert {
            item.ReferencedSOPInstanceUID for item in series.ContourImageSequence
        } == {entry["InstanceUID"] for entry in info}

        # Get the ground truth RTSTRUCT file
        pinn_struct = find_corresponding_dicom(exported_struct)
        assert pinn_struct is not None

        assert len(pinn_struct.StructureSetROISequence) == len(
            exported_struct.StructureSetROISequence
        )

        for s1, s2 in zip(
            pinn_struct.StructureSetROISequence, exported_struct.StructureSetROISequence
        ):
            assert s1.ROIName == s2.ROIName

        # TODO: Generate a mask for each contour and do a comparison of these


def _assert_decimal_lengths(dataset):
    """Check every stored DS component, including multi-valued coordinates."""
    for element in dataset.iterall():
        if element.VR == "DS" and element.VM:
            values = [element.value] if element.VM == 1 else element.value
            assert all(
                len(value.original_string.encode("ascii")) <= 16 for value in values
            )


def assert_same_dose(dose_a, dose_b):
    # Check the same patient orientation
    assert dose_a.ImageOrientationPatient == dose_b.ImageOrientationPatient

    # Get the dose volumes
    exported_vol = dose_a.pixel_array.astype(float)
    pinn_vol = dose_b.pixel_array.astype(float)

    # Ensure dose volumes are the same size
    assert exported_vol.shape == pinn_vol.shape

    # Check the same voxel positions, which equal pixel data cannot show
    for attribute in ("ImagePositionPatient", "PixelSpacing", "GridFrameOffsetVector"):
        assert np.allclose(getattr(dose_a, attribute), getattr(dose_b, attribute))

    # Apply dose grid scaling
    exported_vol = exported_vol * dose_a.DoseGridScaling
    pinn_vol = pinn_vol * dose_b.DoseGridScaling

    # Make sure the maximum values are in the same locations
    assert exported_vol.argmax() == pinn_vol.argmax()

    # Make sure the absolute difference is (close to) zero
    assert np.allclose(exported_vol, pinn_vol, atol=0.01)


@pytest.mark.slow
@pytest.mark.pydicom
def test_dose(pinn):
    for p in pinn:
        export_path = os.path.join(
            working_path, "output", p.patient_info["MedicalRecordNumber"], "RTDOSE"
        )
        os.makedirs(export_path)

        export_plan = p.plans[0]

        p.export_dose(export_plan, export_path)

        (path,) = Path(export_path).glob("RD.*.dcm")
        exported_dose = pydicom.dcmread(path)
        assert exported_dose.Modality == "RTDOSE"

        # Get the ground truth RTDOSE file
        pinn_dose = find_corresponding_dicom(exported_dose)
        assert pinn_dose is not None

        _assert_decimal_lengths(exported_dose)
        assert_same_dose(pinn_dose, exported_dose)


@pytest.mark.slow
@pytest.mark.pydicom
def test_plan(pinn):
    for p in pinn:
        export_path = os.path.join(
            working_path, "output", p.patient_info["MedicalRecordNumber"], "RTPLAN"
        )
        os.makedirs(export_path)

        export_plan = p.plans[0]

        p.export_plan(export_plan, export_path)

        (path,) = Path(export_path).glob("RP.*.dcm")
        exported_plan = pydicom.dcmread(path)
        assert exported_plan.Modality == "RTPLAN"

        # Get the ground truth RTDOSE file
        pinn_plan = find_corresponding_dicom(exported_plan)
        assert pinn_plan is not None

        _assert_decimal_lengths(exported_plan)
        assert (
            exported_plan.ReferencedStructureSetSequence[0].ReferencedSOPInstanceUID
            == export_plan.struct_inst_uid
        )
        assert pinn_plan.RTPlanName == exported_plan.RTPlanName
        assert pinn_plan.RTPlanLabel == exported_plan.RTPlanLabel

        # TODO The RTPLAN export isn't fully functional yet, so we need
        # to test more as we add that functionality


@pytest.mark.slow
def test_missing_image():
    zip_ref = ZipFile(get_online_data("pinnacle_test_data_no_image.zip"), "r")
    zip_ref.extractall(data_path)
    zip_ref.close()

    pinn_path = os.path.join(data_path, "Pt3", "Pinnacle", "Patient_7430")
    pinn = PinnacleExport(pinn_path, None)

    # There is no image to export, so this line should fail gracefully and simply output
    # a warning to the logger
    pinn.export_image(pinn.plans[0].primary_image, export_path=".")


@pytest.fixture(scope="session")
def orientation_data():
    zip_ref = ZipFile(get_online_data("pinnacle_orientations_test_data.zip"), "r")

    zip_ref.extractall(data_path)
    zip_ref.close()

    return data_path


@pytest.fixture
def orientation_pinn(orientation_data):
    pinn_path = os.path.join(orientation_data, "pinnacle", "Patient_22902")

    pinn_obj = PinnacleExport(pinn_path, None)

    return pinn_obj


@pytest.mark.slow
@pytest.mark.pydicom
@pytest.mark.parametrize(
    "plan_index, position, filename",
    [
        (0, "HFS", "1.3.46.670589.13.997910418.20200707132626.548267.dcm"),
        (1, "HFP", "1.3.46.670589.13.997910418.20200707132247.647011.dcm"),
        (2, "FFS", "1.3.46.670589.13.997910418.20200707132449.572508.dcm"),
        (3, "FFP", "1.3.46.670589.13.997910418.20200707132737.923688.dcm"),
    ],
    ids=["HFS", "HFP", "FFS", "FFP"],
)
def test_native_dose_and_ct_landmarks(
    orientation_pinn, tmp_path, plan_index, position, filename
):
    """Compare each native dose with Pinnacle, including its location relative to CT."""
    plan = orientation_pinn.plans[plan_index]
    assert plan.patient_position == position
    image = plan.primary_image
    orientation_pinn.export_dose(plan, tmp_path)
    orientation_pinn.export_image(image, export_path=tmp_path)

    (dose_path,) = tmp_path.glob("RD.*.dcm")
    exported_dose = pydicom.dcmread(dose_path)
    assert exported_dose.Modality == "RTDOSE"
    pinn_dose = pydicom.dcmread(Path(data_path) / "dicom" / position / filename)
    _assert_decimal_lengths(exported_dose)
    assert_same_dose(exported_dose, pinn_dose)

    # The archive includes the original first CT plane per orientation.
    (ct_path,) = tmp_path.glob("CT.*.dcm")
    ct = pydicom.dcmread(ct_path)
    stem = f"ImageSet_{image.image['ImageSetID']}.DICOM"
    (original_path,) = (Path(image.path) / stem).glob("*.dcm")
    original = pydicom.dcmread(original_path)
    assert ct.FrameOfReferenceUID == exported_dose.FrameOfReferenceUID
    assert (
        ct.FrameOfReferenceUID
        == original.FrameOfReferenceUID
        == pinn_dose.FrameOfReferenceUID
    )

    # Compare two landmarks at the common precision of the native files.
    # Pinnacle rounds some dose coordinates to 0.001 mm.
    def displacement(dose, scan, frame):
        x, y = np.asarray(dose.ImageOrientationPatient, dtype=float).reshape(2, 3)
        point = _pixel_centre(dose, 7, 12) + float(
            dose.GridFrameOffsetVector[frame]
        ) * np.cross(x, y)
        return point - _pixel_centre(scan, 0, 0)

    for frame in (0, -1):
        np.testing.assert_array_equal(
            np.round(displacement(exported_dose, ct, frame), 3),
            np.round(displacement(pinn_dose, original, frame), 3),
        )


@pytest.fixture
def temp_binary_file():
    """Fixture to create and cleanup temporary binary files"""
    files = []

    def _create_file(data):
        tf = tempfile.NamedTemporaryFile(delete=False)
        tf.write(data)
        tf.flush()
        tf.close()
        files.append(tf.name)
        return tf.name

    yield _create_file

    # Cleanup
    for f in files:
        if os.path.exists(f):
            os.unlink(f)


# Tests for construct_dose_from_binary
def test_basic_dose_construction():
    """Test basic dose array construction from binary data"""
    # Create a 2x2x2 array
    array = np.zeros((2, 2, 2), dtype=np.float32)

    # Create binary data for 8 float values (2*2*2)
    values = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0]
    binary_data = b"".join(struct.pack(">f", v) for v in values)

    result = construct_dose_from_binary(binary_data, array)

    # Verify shape is preserved
    assert result.shape == (2, 2, 2)

    # Verify data is populated
    assert isinstance(result, np.ndarray)
    np.testing.assert_array_equal(result, [[[5, 1], [7, 3]], [[6, 2], [8, 4]]])


def test_non_cubic_dose_construction():
    """Keep X, Y, and reversed Z in order when all dimensions differ."""
    array = np.zeros((2, 3, 4), dtype=np.float32)
    binary_data = struct.pack(">24f", *range(24))

    result = construct_dose_from_binary(binary_data, array)

    expected = [
        [[18, 12, 6, 0], [20, 14, 8, 2], [22, 16, 10, 4]],
        [[19, 13, 7, 1], [21, 15, 9, 3], [23, 17, 11, 5]],
    ]
    np.testing.assert_array_equal(result, expected)


def test_single_voxel_array():
    """Test with 1x1x1 array"""
    array = np.zeros((1, 1, 1), dtype=np.float32)
    binary_data = struct.pack(">f", 42.5)

    result = construct_dose_from_binary(binary_data, array)

    assert result[0, 0, 0] == 42.5


def test_negative_values():
    """Test handling of negative dose values"""
    array = np.zeros((2, 1, 1), dtype=np.float32)
    binary_data = struct.pack(">f", -10.5) + struct.pack(">f", -20.3)

    result = construct_dose_from_binary(binary_data, array)

    assert result[0, 0, 0] == -10.5
    assert result[1, 0, 0] == pytest.approx(-20.3)


def test_z_axis_reversal():
    """Test that z-axis is filled in reverse order"""
    array = np.zeros((1, 1, 3), dtype=np.float32)
    values = [1.0, 2.0, 3.0]
    binary_data = b"".join(struct.pack(">f", v) for v in values)

    result = construct_dose_from_binary(binary_data, array)

    # First value in binary should go to highest z index
    assert result[0, 0, 2] == 1.0
    assert result[0, 0, 1] == 2.0
    assert result[0, 0, 0] == 3.0


def test_large_array():
    """Test with a larger array"""
    shape = (10, 10, 10)
    array = np.zeros(shape, dtype=np.float32)
    binary_data = b"".join(struct.pack(">f", float(i)) for i in range(1000))

    result = construct_dose_from_binary(binary_data, array)

    assert result.shape == shape
    assert np.any(result != 0)


def test_exact_binary_size():
    """Test that binary data size matches array size"""
    array = np.zeros((2, 2, 2), dtype=np.float32)
    # Each float is 4 bytes, so 2*2*2*4 = 32 bytes
    binary_data = b"".join(struct.pack(">f", 1.0) for _ in range(8))

    result = construct_dose_from_binary(binary_data, array)

    assert len(binary_data) == 32
    assert result is not None


def test_preserves_array_type():
    """Test that the returned array maintains float32 type"""
    array = np.zeros((2, 2, 2), dtype=np.float32)
    binary_data = b"".join(struct.pack(">f", 1.0) for _ in range(8))

    result = construct_dose_from_binary(binary_data, array)

    assert result.dtype == np.float32


# Tests for read_binary_data
def test_read_valid_binary_file(temp_binary_file):
    """Test reading a valid binary file with data"""
    test_data = struct.pack(">f", 1.5) + struct.pack(">f", 2.5)
    file_path = temp_binary_file(test_data)

    result = read_binary_data(file_path)

    assert result == test_data


def test_read_all_zeros_file(temp_binary_file):
    """Test that file with all zeros returns False"""
    test_data = b"\x00" * 16
    file_path = temp_binary_file(test_data)

    result = read_binary_data(file_path)

    assert result is False


def test_nonexistent_file(tmp_path):
    """Test handling of nonexistent file"""
    result = read_binary_data(tmp_path / "missing.bin")

    assert result is None


def test_empty_file(temp_binary_file):
    """Test reading an empty file"""
    file_path = temp_binary_file(b"")

    result = read_binary_data(file_path)

    # An empty beam has the same sentinel as a zero-filled beam.
    assert result is False


def test_mixed_zeros_and_data(temp_binary_file):
    """Test file with some zeros and some data"""
    test_data = b"\x00\x00\x01\x02"
    file_path = temp_binary_file(test_data)

    result = read_binary_data(file_path)

    # Should return data since not all bytes are zero
    assert result == test_data


def test_large_binary_file(temp_binary_file):
    """Test reading a larger binary file"""
    test_data = b"".join(struct.pack(">f", float(i)) for i in range(1000))
    file_path = temp_binary_file(test_data)

    result = read_binary_data(file_path)

    assert result == test_data
    assert len(result) == 4000  # 1000 floats * 4 bytes


def test_single_nonzero_byte(temp_binary_file):
    """Test file with single non-zero byte"""
    test_data = b"\x01"
    file_path = temp_binary_file(test_data)

    result = read_binary_data(file_path)

    assert result == test_data


def test_file_size_check(temp_binary_file):
    """Test that file size is correctly evaluated"""
    test_data = struct.pack(">f", 1.0) * 100
    file_path = temp_binary_file(test_data)

    result = read_binary_data(file_path)

    assert result is not None
    assert len(result) == 400  # 100 floats * 4 bytes


# Tests for converting image sets that have no DICOM files
def _make_image_set(path, x_dim, y_dim, pixel_size_cm, patient_position="HFS"):
    """Supply a two-slice Pinnacle image set that has no DICOM files.

    ``ImageSet_0.img`` holds int16 pixel values, one slice after another,
    and there is no ``ImageSet_0.DICOM`` directory until the test supplies
    the originals. Header values are strings, as
    ``PinnacleImage.image_header`` reads them from ``ImageSet_0.header``.
    """
    number_of_slices = 2
    pixels = np.arange(number_of_slices * y_dim * x_dim, dtype="<i2")
    pixels.tofile(path / "ImageSet_0.img")
    x_pixdim, y_pixdim = pixel_size_cm

    return SimpleNamespace(
        logger=logging.getLogger(__name__),
        path=str(path),
        image={"ImageSetID": 0},
        pinnacle=SimpleNamespace(
            patient_info={
                "FullName": "Synthetic^Test",
                "MedicalRecordNumber": "synthetic",
                "DOB": "20000101",
            }
        ),
        image_header={
            "patient_position": patient_position,
            "x_dim": str(x_dim),
            "y_dim": str(y_dim),
            "z_dim": str(number_of_slices),
            "x_pixdim": str(x_pixdim),
            "y_pixdim": str(y_pixdim),
            "z_pixdim": "0.3",
            "x_start_dicom": "-1.5",
            "y_start_dicom": "2.5",
            "byte_order": "0",
            "bytes_pix": "2",
        },
        image_info=[
            {
                "TablePosition": -0.3 * index,
                "InstanceUID": f"1.2.3.{10 + index}",
                "ClassUID": "1.2.840.10008.5.1.4.1.1.2",
                "SliceNumber": index + 1,
                "FrameUID": "1.2.3.5",
                "StudyInstanceUID": "1.2.3.4",
                "SeriesUID": "1.2.3.6",
            }
            for index in range(number_of_slices)
        ],
        image_set={"scan_date": "20260101", "scan_time": "120000"},
    )


def _supply_originals(image, *, first_only=False):
    """Supply signed CT originals with known patient landmarks and rescaling."""
    header = image.image_header
    position = header["patient_position"]
    sx, sy, sz = PINNACLE_TO_DICOM_SIGNS[position]
    rows, columns = int(header["y_dim"]), int(header["x_dim"])
    dx, dy = float(header["x_pixdim"]) * 10, float(header["y_pixdim"]) * 10
    directory = Path(image.path) / "ImageSet_0.DICOM"
    directory.mkdir()
    for i, info in enumerate(image.image_info):
        ds = pydicom.dataset.Dataset()
        ds.file_meta = pydicom.dataset.FileMetaDataset()
        ds.file_meta.TransferSyntaxUID = pydicom.uid.ExplicitVRLittleEndian
        ds.SOPClassUID = info["ClassUID"]
        ds.SOPInstanceUID = info["InstanceUID"]
        ds.StudyInstanceUID = info["StudyInstanceUID"]
        ds.SeriesInstanceUID = info["SeriesUID"]
        ds.FrameOfReferenceUID = info["FrameUID"]
        ds.Modality = "CT"
        ds.PatientName = "Synthetic^Test"
        ds.PatientBirthDate = "20000101"
        ds.PatientID = "synthetic"
        ds.InstanceNumber = i + 1
        ds.Rows, ds.Columns = rows, columns
        ds.PixelSpacing = [dy, dx]
        ds.ImageOrientationPatient = list(ORIENTATIONS[position])
        # The fixture begins at native x = -15 mm. Its lowest y is 25 mm.
        ds.ImagePositionPatient = [
            sx * -15,
            sy * (25 + (rows - 1) * dy),
            sz * 10 * info["TablePosition"],
        ]
        ds.PhotometricInterpretation = "MONOCHROME2"
        ds.BitsAllocated = ds.BitsStored = 16
        ds.HighBit = 15
        ds.SamplesPerPixel = 1
        ds.PixelRepresentation = 1
        ds.RescaleSlope = 2
        ds.RescaleIntercept = -1000
        pixels = np.arange(rows * columns, dtype="<i2") + i * rows * columns
        ds.PixelData = pixels.astype("<i2").tobytes()
        ds.save_as(directory / f"slice{i}.dcm", enforce_file_format=True)
        if first_only:
            break
    return directory


def _convert(image, export_path):
    export_path.mkdir()
    _supply_originals(image)
    convert_image(image, str(export_path))
    return sorted(
        (pydicom.dcmread(path) for path in export_path.glob("CT.*.dcm")),
        key=lambda ds: ds.InstanceNumber,
    )


def _pixel_centre(dataset, row, column):
    """Patient position (mm) of a pixel centre, by DICOM PS3.3 C.7.6.2.1.1.

    Pixel Spacing is the spacing between adjacent rows, then between
    adjacent columns (PS3.3 10.7.1.3). Moving one column moves along the
    row direction, and moving one row moves along the column direction.
    """
    position = np.array(dataset.ImagePositionPatient, dtype=float)
    row_direction = np.array(dataset.ImageOrientationPatient[:3], dtype=float)
    column_direction = np.array(dataset.ImageOrientationPatient[3:], dtype=float)
    row_spacing, column_spacing = (float(value) for value in dataset.PixelSpacing)

    return (
        position
        + column * column_spacing * row_direction
        + row * row_spacing * column_direction
    )


@pytest.mark.pydicom
@pytest.mark.parametrize("patient_position", ["HFS", "HFP", "FFS", "FFP"])
def test_image_conversion_spaces_pixels_by_their_x_and_y_size(
    tmp_path, patient_position
):
    """Space pixel centres 1 mm apart along x and 2.5 mm apart along y.

    The image set has 0.1 cm X pixels and 0.25 cm Y pixels. Each row of
    the converted CT runs along the patient's x axis, so adjacent columns
    must be one X pixel apart and adjacent rows one Y pixel apart.
    """
    image = _make_image_set(
        tmp_path, 3, 3, pixel_size_cm=(0.1, 0.25), patient_position=patient_position
    )

    datasets = _convert(image, tmp_path / "export")

    assert len(datasets) == 2
    for dataset in datasets:
        assert (dataset.Rows, dataset.Columns) == (3, 3)
        first_pixel = _pixel_centre(dataset, 0, 0)
        np.testing.assert_allclose(
            np.abs(_pixel_centre(dataset, 0, 1) - first_pixel), [1.0, 0.0, 0.0]
        )
        np.testing.assert_allclose(
            np.abs(_pixel_centre(dataset, 1, 0) - first_pixel), [0.0, 2.5, 0.0]
        )


@pytest.mark.pydicom
@pytest.mark.parametrize("x_dim, y_dim", [(4, 2), (2, 4)])
def test_image_conversion_refuses_unequal_x_and_y_dimensions(tmp_path, x_dim, y_dim):
    """Write nothing for an image set whose X and Y dimensions differ.

    No test data yet shows how Pinnacle orders the pixel values of such an
    image set, so its Rows and Columns cannot be checked (issue #1653).
    """
    image = _make_image_set(tmp_path, x_dim, y_dim, pixel_size_cm=(0.1, 0.1))
    export_path = tmp_path / "export"
    export_path.mkdir()

    with pytest.raises(ValueError, match="calibration"):
        convert_image(image, str(export_path))

    assert not list(export_path.iterdir())


@pytest.mark.pydicom
def test_image_conversion_writes_patient_name_and_birth_date(tmp_path):
    image = _make_image_set(tmp_path, 2, 2, pixel_size_cm=(0.1, 0.1))

    datasets = _convert(image, tmp_path / "export")

    assert len(datasets) == 2
    for dataset in datasets:
        assert dataset.PatientName == "Synthetic^Test"
        assert dataset.PatientID == "synthetic"
        assert dataset.PatientBirthDate == "20000101"


class _StubPinnacleExport:
    """Two image sets without DICOM files, and RT exporters that record calls."""

    def __init__(self, images):
        self.images = images
        self.logger = logging.getLogger(__name__)
        self.calls = []
        primary = images[0]
        self.plans = [
            SimpleNamespace(
                plan_info={"PlanName": "Plan"},
                primary_image=primary,
                uid_prefix=None,
            )
        ]

    def export_image(self, image=None, series_uid="", export_path="."):
        return PinnacleExport.export_image(self, image, series_uid, export_path)

    def export_struct(self, **_):
        self.calls.append("RTSTRUCT")

    def export_plan(self, **_):
        self.calls.append("RTPLAN")

    def export_dose(self, **_):
        self.calls.append("RTDOSE")


def _two_image_sets(tmp_path, second_dims):
    images = []
    for index, (x_dim, y_dim) in enumerate([(2, 2), second_dims]):
        folder = tmp_path / f"image_{index}"
        folder.mkdir()
        image = _make_image_set(folder, x_dim, y_dim, pixel_size_cm=(0.1, 0.1))
        image.image_header["series_UID"] = f"1.2.3.{index}"
        for info in image.image_info:
            info["SeriesUID"] = f"1.2.3.{index}"
            info["InstanceUID"] = f"1.2.3.{index}.{info['SliceNumber']}"
        images.append(image)
    return images


def _cli_args(output_directory, image, modality):
    return SimpleNamespace(
        output_directory=str(output_directory),
        verbose=False,
        modality=modality,
        plan=None,
        trial=None,
        list=False,
        image=image,
        uid_prefix=None,
        roiskip=None,
        input_path=str(output_directory),
        mrn=False,
    )


@pytest.mark.pydicom
def test_cli_checks_all_raw_images_before_export_and_allows_rt_only_rerun(
    tmp_path, monkeypatch
):
    """``--image all`` checks later series before saving any earlier CT.

    The second image set has 4 X and 2 Y pixels. Running again without
    ``--image`` and with ``-m RTSTRUCT -m RTPLAN -m RTDOSE`` exports the RT
    objects and no CT.
    """
    images = _two_image_sets(tmp_path, (4, 2))
    _supply_originals(images[0])
    stub = _StubPinnacleExport(images)
    monkeypatch.setattr(
        "pymedphys._pinnacle.pinnacle_cli.PinnacleExport", lambda *_: stub
    )
    output = tmp_path / "out"

    with pytest.raises(ValueError, match="calibration"):
        export_cli(_cli_args(output, "all", ["RTSTRUCT", "RTPLAN", "RTDOSE"]))

    assert not list(output.iterdir())
    assert not stub.calls

    export_cli(_cli_args(output, None, ["RTSTRUCT", "RTPLAN", "RTDOSE"]))

    assert stub.calls == ["RTSTRUCT", "RTPLAN", "RTDOSE"]
    assert not list(output.iterdir())


@pytest.mark.pydicom
@pytest.mark.parametrize("patient_position", ["HFS", "HFP", "FFS", "FFP"])
def test_ct_and_dose_share_the_same_landmarks(tmp_path, patient_position):
    """Four CT rows coincide with the first four rows of a five-row dose.

    Native x starts at -1.5 cm in both files. The highest native y centre
    is 4 cm in both files. The CT planes have native z indices 1 and 2 in
    the dose. The prescription is at column 1, row 1 on the first CT.
    """
    spacing = (0.25, 0.5, 0.375)
    plan = _make_oriented_plan(
        tmp_path, patient_position, spacing, _field_with_curvature()
    )
    image = _make_image_set(tmp_path, 4, 4, spacing[:2], patient_position)
    image.image_header["z_pixdim"] = "0.375"
    image.image["StudyID"] = "1"
    for index, info in enumerate(image.image_info):
        info["TablePosition"] = -3 + (index + 1) * spacing[2]
    plan.primary_image = image
    output = tmp_path / "export"
    ct_slices = _convert(image, output)
    PinnacleExport.export_dose(plan, export_path=output)
    dose = pydicom.dcmread(next(output.glob("RD.*.dcm")))
    positions = voxel_positions(dose)
    for index, ct in enumerate(ct_slices):
        assert ct.FrameOfReferenceUID == dose.FrameOfReferenceUID
        frame = index + 1 if patient_position.startswith("FF") else 4 - index
        np.testing.assert_array_equal(
            ct.pixel_array, index * 16 + np.arange(16).reshape(4, 4)
        )
        for row, column in np.ndindex((4, 4)):
            np.testing.assert_array_equal(
                _pixel_centre(ct, row, column), positions[frame, row, column]
            )
        if index == 0:
            np.testing.assert_array_equal(
                _pixel_centre(ct, 1, 1), plan.convert_point(dict(plan.points[0]))
            )
            step = float(dose.DoseGridScaling)
            assert abs(dose.pixel_array[frame, 1, 1] * step - 1) <= step / 2


@pytest.mark.pydicom
@pytest.mark.parametrize(
    "key, value",
    [
        ("x_start_dicom", None),
        ("y_start_dicom", None),
        ("patient_position", "FFDR"),
        ("byte_order", None),
        ("byte_order", "1"),
        ("bytes_pix", "4"),
        ("x_pixdim", "0"),
        ("y_pixdim", "nan"),
        ("z_dim", "3"),
    ],
)
def test_raw_ct_without_verified_geometry_writes_nothing(tmp_path, key, value):
    image = _make_image_set(tmp_path, 4, 4, (0.25, 0.5))
    if value is None:
        del image.image_header[key]
    else:
        image.image_header[key] = value
    with pytest.raises(ValueError, match="original DICOM"):
        convert_image(image, tmp_path)
    assert not list(tmp_path.glob("*.dcm"))


@pytest.mark.slow
@pytest.mark.pydicom
@pytest.mark.parametrize("plan_index", range(4))
def test_native_raw_ct_against_original_ct(orientation_pinn, tmp_path, plan_index):
    """Compare the first available native plane with its original DICOM CT.

    The archive contains one original slice per orientation. Compare the
    corresponding raw plane without writing a second full volume.
    """
    image = orientation_pinn.plans[plan_index].primary_image
    stem = f"ImageSet_{image.image['ImageSetID']}"
    (path,) = (Path(image.path) / f"{stem}.DICOM").glob("*.dcm")
    original = pydicom.dcmread(path)
    info = image.image_info[0]
    assert original.SOPInstanceUID == info["InstanceUID"]
    with (Path(image.path) / f"{stem}.img").open("rb") as stream:
        first = stream.read(original.Rows * original.Columns * 2)
    (tmp_path / f"{stem}.img").write_bytes(first)
    plane = SimpleNamespace(
        logger=image.logger,
        pinnacle=image.pinnacle,
        path=tmp_path,
        image=image.image,
        image_header={**image.image_header, "z_dim": "1"},
        image_info=[info],
        image_set=image.image_set,
    )
    with pytest.raises(ValueError, match="calibration"):
        convert_image(plane, tmp_path)
    assert not list(tmp_path.glob("CT.*.dcm"))

    orientation_pinn.export_image(image, export_path=tmp_path)
    saved = pydicom.dcmread(next(tmp_path.glob("CT.*.dcm")))
    assert saved.FrameOfReferenceUID == original.FrameOfReferenceUID
    assert (
        saved.SOPInstanceUID
        == saved.file_meta.MediaStorageSOPInstanceUID
        == original.SOPInstanceUID
    )
    assert saved.PixelData == original.PixelData
    assert saved.RescaleSlope == original.RescaleSlope
    assert saved.RescaleIntercept == original.RescaleIntercept

    # Native raw CT intensities differ from the original DICOM. Identify
    # the reflection by the least residual variance across the entire plane.
    feet_first = original.PatientPosition.startswith("FF")
    reference = original.pixel_array.astype(float)
    expected = reference[:, ::-1] if feet_first else reference
    pixels = np.frombuffer(first, dtype="<i2").reshape(expected.shape)
    # Even when the raw geometry checks below pass, a single shift of
    # the rescale intercept cannot recover the original plane.
    assert np.median(pixels - expected) == -24
    assert np.ptp(pixels - expected) > 0
    error = np.var(pixels - expected)
    for reflected in (expected[::-1], expected[:, ::-1], expected[::-1, ::-1]):
        assert error < np.var(pixels - reflected)

    # The six-place native header matches single-precision conversion of
    # the original mm coordinates to cm, including the y shift to the last
    # row. In the prone data, computing that shift in double precision
    # instead would give -40.8928125 cm in place of -40.892815 cm.
    start_column = original.Columns - 1 if feet_first else 0
    start = _pixel_centre(original, 0, start_column)
    row_step = np.float32(original.PixelSpacing[0]) / np.float32(10)
    column_step = np.float32(original.PixelSpacing[1]) / np.float32(10)
    row_direction = original.ImageOrientationPatient[4]
    bottom_y = (
        np.float32(start[1]) / np.float32(10)
        + np.float32((original.Rows - 1) * row_direction) * row_step
    )
    first_x = np.float32(start[0]) / np.float32(10)
    header = plane.image_header
    assert abs(float(header["x_start_dicom"])) == abs(float(f"{first_x:.6f}"))
    assert abs(float(header["y_start_dicom"])) == abs(float(f"{bottom_y:.6f}"))
    assert float(header["x_pixdim"]) == float(f"{column_step:.6f}")
    assert float(header["y_pixdim"]) == float(f"{row_step:.6f}")

    # Supplying the original avoids both the reflection and rounding the
    # geometry via a native header. Require exact saved positions.
    for row, column in [(0, 0), (47, 139), (saved.Rows - 1, saved.Columns - 1)]:
        np.testing.assert_array_equal(
            _pixel_centre(saved, row, column),
            _pixel_centre(original, row, column),
        )


@pytest.mark.pydicom
def test_cli_all_writes_each_valid_image_set_then_the_rt_objects(tmp_path, monkeypatch):
    images = _two_image_sets(tmp_path, (4, 4))
    for image in images:
        _supply_originals(image)
    stub = _StubPinnacleExport(images)
    monkeypatch.setattr(
        "pymedphys._pinnacle.pinnacle_cli.PinnacleExport", lambda *_: stub
    )
    output = tmp_path / "out"
    export_cli(_cli_args(output, "all", []))
    paths = list(output.glob("CT.*.dcm"))
    assert sorted(pydicom.dcmread(path).SOPInstanceUID for path in paths) == [
        "1.2.3.0.1",
        "1.2.3.0.2",
        "1.2.3.1.1",
        "1.2.3.1.2",
    ]
    assert all("1.2.3" not in path.name for path in paths)
    assert stub.calls == ["RTSTRUCT", "RTPLAN", "RTDOSE"]


@pytest.mark.pydicom
@pytest.mark.parametrize("position", ["HFS", "HFP", "FFS", "FFP"])
@pytest.mark.parametrize("empty_directory", [False, True])
def test_raw_ct_without_calibration_never_creates_dicom(
    tmp_path, position, empty_directory
):
    """Even with complete geometry, raw words alone cannot establish HU."""
    image = _make_image_set(tmp_path, 3, 3, (0.1, 0.25), position)
    if empty_directory:
        (tmp_path / "ImageSet_0.DICOM").mkdir()
    with pytest.raises(ValueError, match="calibration"):
        convert_image(image, tmp_path)
    assert not list(tmp_path.glob("*.dcm"))


@pytest.mark.pydicom
def test_partial_original_series_warns_and_preserves_signed_words(
    tmp_path, caplog, pydicom_behaviour
):
    """Neither raw words nor an assumed intercept may replace a CT slice."""
    image = _make_image_set(tmp_path, 3, 2, (0.1, 0.25))
    directory = _supply_originals(image, first_only=True)
    path = directory / "slice0.dcm"
    original = pydicom.dcmread(path)
    original.PixelData = struct.pack("<6h", -100, -1, 0, 1, 100, 500)
    original.save_as(path, enforce_file_format=True)
    before = path.read_bytes()
    convert_image(image, tmp_path)
    assert "Incomplete original DICOM series" in caplog.text
    (output,) = tmp_path.glob("CT.*.dcm")
    saved = pydicom.dcmread(output)
    assert saved.PixelRepresentation == 1
    assert saved.PixelData == original.PixelData
    hu = [
        value * saved.RescaleSlope + saved.RescaleIntercept
        for value in struct.unpack("<6h", saved.PixelData)
    ]
    assert hu == [-1200, -1002, -1000, -998, -800, 0]
    assert (
        saved.SOPInstanceUID
        == saved.file_meta.MediaStorageSOPInstanceUID
        == original.SOPInstanceUID
    )
    assert saved.FrameOfReferenceUID == original.FrameOfReferenceUID
    assert output.read_bytes() == path.read_bytes() == before


@pytest.mark.pydicom
@pytest.mark.parametrize(
    "attribute",
    [
        "SOPInstanceUID",
        "SOPClassUID",
        "StudyInstanceUID",
        "SeriesInstanceUID",
        "FrameOfReferenceUID",
        "RescaleSlope",
        "RescaleIntercept",
    ],
)
def test_inconsistent_original_aborts_series_before_any_output(tmp_path, attribute):
    image = _make_image_set(tmp_path, 3, 2, (0.1, 0.25))
    directory = _supply_originals(image)
    path = directory / "slice1.dcm"
    ds = pydicom.dcmread(path)
    if attribute.startswith("Rescale"):
        delattr(ds, attribute)
    else:
        setattr(ds, attribute, "1.2.3.99")
    ds.save_as(path, enforce_file_format=True)
    with pytest.raises(ValueError, match="identity|calibration"):
        convert_image(image, tmp_path)
    assert not list(tmp_path.glob("CT.*.dcm"))


@pytest.mark.pydicom
def test_mismatched_demographics_warn_without_relabelling_original(tmp_path, caplog):
    image = _make_image_set(tmp_path, 3, 2, (0.1, 0.25))
    directory = _supply_originals(image)
    image.pinnacle.patient_info["MedicalRecordNumber"] = "other-id"
    convert_image(image, tmp_path)
    assert "Do not use or combine" in caplog.text
    assert "other-id" not in caplog.text
    assert "synthetic" not in caplog.text
    assert sorted(path.read_bytes() for path in tmp_path.glob("CT.*.dcm")) == sorted(
        path.read_bytes() for path in directory.glob("*.dcm")
    )


@pytest.mark.pydicom
@pytest.mark.parametrize(
    "attribute", ["FrameUID", "StudyInstanceUID", "SeriesUID", "InstanceUID"]
)
def test_invalid_structure_references_abort_before_export(tmp_path, attribute):
    image = _make_image_set(tmp_path, 3, 2, (0.1, 0.25))
    image.image_info[1][attribute] = (
        image.image_info[0][attribute] if attribute == "InstanceUID" else "1.2.3.99"
    )
    plan = SimpleNamespace(primary_image=image)
    with pytest.raises(ValueError, match="Inconsistent or duplicate"):
        PinnacleExport.export_struct(plan, export_path=tmp_path)
    assert not list(tmp_path.glob("RS.*.dcm"))


@pytest.mark.pydicom
@pytest.mark.parametrize(
    "attribute",
    ["PixelData", "ImagePositionPatient", "ImageOrientationPatient", "PixelSpacing"],
)
def test_original_ct_requires_pixels_and_complete_geometry(tmp_path, attribute):
    image = _make_image_set(tmp_path, 3, 2, (0.1, 0.25))
    directory = _supply_originals(image)
    path = directory / "slice1.dcm"
    ds = pydicom.dcmread(path)
    delattr(ds, attribute)
    ds.save_as(path, enforce_file_format=True)
    with pytest.raises(ValueError, match="pixel data|coordinates"):
        convert_image(image, tmp_path)
    assert not list(tmp_path.glob("CT.*.dcm"))
