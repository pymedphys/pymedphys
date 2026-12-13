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
from types import SimpleNamespace
from zipfile import ZipFile

from pymedphys._imports import numpy as np
from pymedphys._imports import pydicom, pytest

from pymedphys._data import download
from pymedphys._pinnacle.image import convert_image
from pymedphys._pinnacle.pinnacle_cli import export_cli
from pymedphys._pinnacle.rtdose import construct_dose_from_binary, read_binary_data
from pymedphys.pinnacle import PinnacleExport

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
def test_ct(pinn):
    for p in pinn:
        export_path = os.path.join(
            working_path, "output", p.patient_info["MedicalRecordNumber"], "CT"
        )
        os.makedirs(export_path)

        export_plan = p.plans[0]

        p.export_image(export_plan.primary_image, export_path=export_path)

        # Get the exported CT file
        for f in os.listdir(export_path):
            if f.startswith("CT"):
                exported_ct = pydicom.dcmread(os.path.join(export_path, f))
                assert exported_ct.Modality == "CT"

                # Get the ground truth CT file
                pinn_ct = find_corresponding_dicom(exported_ct)
                assert pinn_ct is not None

                # Some (very) basic sanity checks
                assert pinn_ct.PatientID == exported_ct.PatientID
                assert pinn_ct.SliceLocation == exported_ct.SliceLocation

                # Get the image data
                exported_img = exported_ct.pixel_array.astype(np.int16)
                pinn_img = pinn_ct.pixel_array.astype(np.int16)

                # Ensure images are the same size
                assert exported_img.shape == pinn_img.shape

                # Make sure the absolute difference is (close to) zero
                assert np.allclose(exported_img, pinn_img, atol=0.00001)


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

        # Get the exported struct file
        for f in os.listdir(export_path):
            if f.startswith("RS"):
                exported_struct = pydicom.dcmread(os.path.join(export_path, f))
                assert exported_struct.Modality == "RTSTRUCT"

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


def assert_same_dose(dose_a, dose_b):
    # Check the same patient orientation
    assert dose_a.ImageOrientationPatient == dose_b.ImageOrientationPatient

    # Get the dose volumes
    exported_vol = dose_a.pixel_array.astype(np.int16)
    pinn_vol = dose_b.pixel_array.astype(np.int16)

    # Ensure dose volumes are the same size
    assert exported_vol.shape == pinn_vol.shape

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

        # Get the exported RTDOSE file
        for f in os.listdir(export_path):
            if f.startswith("RD"):
                exported_dose = pydicom.dcmread(os.path.join(export_path, f))
                assert exported_dose.Modality == "RTDOSE"
                break

        # Get the ground truth RTDOSE file
        pinn_dose = find_corresponding_dicom(exported_dose)
        assert pinn_dose is not None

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

        # Get the exported RTPLAN file
        for f in os.listdir(export_path):
            if f.startswith("RP"):
                exported_plan = pydicom.dcmread(os.path.join(export_path, f))
                assert exported_plan.Modality == "RTPLAN"
                break

        # Get the ground truth RTDOSE file
        pinn_plan = find_corresponding_dicom(exported_plan)
        assert pinn_plan is not None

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
def test_dose_hfs(orientation_pinn):
    # Test exporting dose for patients in HFS position

    export_path = os.path.join(
        working_path, "output", "pinn_orientations", "RTDOSE", "HFS"
    )
    os.makedirs(export_path)

    export_plan = orientation_pinn.plans[0]

    orientation_pinn.export_dose(export_plan, export_path)

    # Get the exported RTDOSE file
    for f in os.listdir(export_path):
        if f.startswith("RD"):
            exported_dose = pydicom.dcmread(os.path.join(export_path, f))
            assert exported_dose.Modality == "RTDOSE"
            break

    # Get the ground truth RTDOSE file
    gt_dose_file = "1.3.46.670589.13.997910418.20200707132626.548267.dcm"
    gt_dose_path = os.path.join(data_path, "dicom", "HFS", gt_dose_file)
    pinn_dose = pydicom.dcmread(gt_dose_path)
    assert pinn_dose is not None

    assert_same_dose(exported_dose, pinn_dose)


@pytest.mark.slow
@pytest.mark.pydicom
def test_dose_hfp(orientation_pinn):
    # Test exporting dose for patients in HFP position

    export_path = os.path.join(
        working_path, "output", "pinn_orientations", "RTDOSE", "HFP"
    )
    os.makedirs(export_path)

    export_plan = orientation_pinn.plans[1]

    orientation_pinn.export_dose(export_plan, export_path)

    # Get the exported RTDOSE file
    for f in os.listdir(export_path):
        if f.startswith("RD"):
            exported_dose = pydicom.dcmread(os.path.join(export_path, f))
            assert exported_dose.Modality == "RTDOSE"
            break

    # Get the ground truth RTDOSE file
    gt_dose_file = "1.3.46.670589.13.997910418.20200707132247.647011.dcm"
    gt_dose_path = os.path.join(data_path, "dicom", "HFP", gt_dose_file)
    pinn_dose = pydicom.dcmread(gt_dose_path)
    assert pinn_dose is not None

    assert_same_dose(exported_dose, pinn_dose)


@pytest.mark.slow
@pytest.mark.pydicom
def test_dose_ffs(orientation_pinn):
    # Test exporting dose for patients in FFS position

    export_path = os.path.join(
        working_path, "output", "pinn_orientations", "RTDOSE", "FFS"
    )
    os.makedirs(export_path)

    export_plan = orientation_pinn.plans[2]

    orientation_pinn.export_dose(export_plan, export_path)

    # Get the exported RTDOSE file
    for f in os.listdir(export_path):
        if f.startswith("RD"):
            exported_dose = pydicom.dcmread(os.path.join(export_path, f))
            assert exported_dose.Modality == "RTDOSE"
            break

    # Get the ground truth RTDOSE file
    gt_dose_file = "1.3.46.670589.13.997910418.20200707132449.572508.dcm"
    gt_dose_path = os.path.join(data_path, "dicom", "FFS", gt_dose_file)
    pinn_dose = pydicom.dcmread(gt_dose_path)
    assert pinn_dose is not None

    assert_same_dose(exported_dose, pinn_dose)


@pytest.mark.slow
@pytest.mark.pydicom
def test_dose_ffp(orientation_pinn):
    # Test exporting dose for patients in FFP position

    export_path = os.path.join(
        working_path, "output", "pinn_orientations", "RTDOSE", "FFP"
    )
    os.makedirs(export_path)

    export_plan = orientation_pinn.plans[3]

    orientation_pinn.export_dose(export_plan, export_path)

    # Get the exported RTDOSE file
    for f in os.listdir(export_path):
        if f.startswith("RD"):
            exported_dose = pydicom.dcmread(os.path.join(export_path, f))
            assert exported_dose.Modality == "RTDOSE"
            break

    # Get the ground truth RTDOSE file
    gt_dose_file = "1.3.46.670589.13.997910418.20200707132737.923688.dcm"
    gt_dose_path = os.path.join(data_path, "dicom", "FFP", gt_dose_file)
    pinn_dose = pydicom.dcmread(gt_dose_path)
    assert pinn_dose is not None

    assert_same_dose(exported_dose, pinn_dose)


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
    and there is no ``ImageSet_0.DICOM`` directory, so ``convert_image``
    creates CT files from the pixel values. Header values are strings, as
    ``PinnacleImage.image_header`` reads them from ``ImageSet_0.header``.
    """
    number_of_slices = 2
    pixels = np.arange(number_of_slices * y_dim * x_dim, dtype=np.int16)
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


def _convert(image, export_path):
    export_path.mkdir()
    convert_image(image, str(export_path))
    return [pydicom.dcmread(path) for path in sorted(export_path.glob("CT.*.dcm"))]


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

    with pytest.raises(ValueError, match="X and Y dimensions are not equal"):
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
def test_cli_image_all_stops_at_unequal_dimensions_and_rt_only_rerun_exports(
    tmp_path, monkeypatch
):
    """``--image all`` keeps earlier CT files and skips the RT objects.

    The second image set has 4 X and 2 Y pixels. Running again without
    ``--image`` and with ``-m RTSTRUCT -m RTPLAN -m RTDOSE`` exports the RT
    objects and no CT.
    """
    images = _two_image_sets(tmp_path, (4, 2))
    stub = _StubPinnacleExport(images)
    monkeypatch.setattr(
        "pymedphys._pinnacle.pinnacle_cli.PinnacleExport", lambda *_: stub
    )
    output = tmp_path / "out"

    with pytest.raises(ValueError, match="X and Y dimensions are not equal"):
        export_cli(_cli_args(output, "all", ["RTSTRUCT", "RTPLAN", "RTDOSE"]))

    assert sorted(path.name for path in output.glob("CT.*.dcm")) == [
        "CT.1.2.3.0.1.dcm",
        "CT.1.2.3.0.2.dcm",
    ]
    assert not stub.calls

    export_cli(_cli_args(output, None, ["RTSTRUCT", "RTPLAN", "RTDOSE"]))

    assert stub.calls == ["RTSTRUCT", "RTPLAN", "RTDOSE"]
    assert len(list(output.glob("CT.*.dcm"))) == 2
