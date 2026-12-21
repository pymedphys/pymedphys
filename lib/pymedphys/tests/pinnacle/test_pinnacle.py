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
from pymedphys._pinnacle.rtdose import construct_dose_from_binary, read_binary_data
from pymedphys.pinnacle import PinnacleExport
from pymedphys.tests.pinnacle.test_image_export import _pixel_centre
from pymedphys.tests.pinnacle._static_plans import assert_static_plan


def get_online_data(filename):
    return download.get_file_within_data_zip("pinnacle_test_data.zip", filename)


@pytest.fixture(scope="module")
def data():
    with tempfile.TemporaryDirectory() as directory:
        with ZipFile(get_online_data("pinnacle_16.0_test_data.zip")) as archive:
            archive.extractall(directory)
        yield Path(directory)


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


def find_corresponding_dicom(dcm, data_path):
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
def test_struct(pinn, data, tmp_path):
    for index, p in enumerate(pinn):
        export_path = tmp_path / str(index)
        export_path.mkdir()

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
        pinn_struct = find_corresponding_dicom(exported_struct, data)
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
def test_dose(pinn, data, tmp_path):
    for index, p in enumerate(pinn):
        export_path = tmp_path / str(index)
        export_path.mkdir()

        export_plan = p.plans[0]

        p.export_dose(export_plan, export_path)

        (path,) = Path(export_path).glob("RD.*.dcm")
        exported_dose = pydicom.dcmread(path)
        assert exported_dose.Modality == "RTDOSE"

        # Get the ground truth RTDOSE file
        pinn_dose = find_corresponding_dicom(exported_dose, data)
        assert pinn_dose is not None

        _assert_decimal_lengths(exported_dose)
        assert_same_dose(pinn_dose, exported_dose)


@pytest.mark.slow
@pytest.mark.pydicom
def test_plan(pinn, data, tmp_path):
    for index, p in enumerate(pinn):
        export_path = tmp_path / str(index)
        export_path.mkdir()

        export_plan = p.plans[0]

        if export_plan.trial_info["BeamList"][0]["SetBeamType"] == "Dynamic Arc":
            with pytest.raises(ValueError, match="only static photon beams"):
                p.export_plan(export_plan, export_path)
            assert not list(Path(export_path).iterdir())
            continue
        p.export_plan(export_plan, export_path)
        (path,) = Path(export_path).glob("RP.*.dcm")
        exported_plan = pydicom.dcmread(path)
        assert exported_plan.Modality == "RTPLAN"

        # Get the ground truth RTDOSE file
        pinn_plan = find_corresponding_dicom(exported_plan, data)
        assert pinn_plan is not None

        _assert_decimal_lengths(exported_plan)
        assert (
            exported_plan.ReferencedStructureSetSequence[0].ReferencedSOPInstanceUID
            == export_plan.struct_inst_uid
        )
        assert pinn_plan.RTPlanName == exported_plan.RTPlanName
        assert pinn_plan.RTPlanLabel == exported_plan.RTPlanLabel

        p.export_struct(export_plan, export_path)
        structure = pydicom.dcmread(next(export_path.glob("RS.*.dcm")))
        assert_static_plan(exported_plan, pinn_plan, structure)


@pytest.mark.slow
def test_missing_image(tmp_path):
    data_path = tmp_path
    zip_ref = ZipFile(get_online_data("pinnacle_test_data_no_image.zip"), "r")
    zip_ref.extractall(data_path)
    zip_ref.close()

    pinn_path = os.path.join(data_path, "Pt3", "Pinnacle", "Patient_7430")
    pinn = PinnacleExport(pinn_path, None)

    # There is no image to export, so this line should fail gracefully and simply output
    # a warning to the logger
    pinn.export_image(pinn.plans[0].primary_image, export_path=".")


@pytest.fixture(scope="module")
def orientation_data():
    with tempfile.TemporaryDirectory() as directory:
        with ZipFile(get_online_data("pinnacle_orientations_test_data.zip")) as archive:
            archive.extractall(directory)
        yield Path(directory)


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
    orientation_pinn, orientation_data, tmp_path, plan_index, position, filename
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
    pinn_dose = pydicom.dcmread(orientation_data / "dicom" / position / filename)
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


@pytest.mark.slow
@pytest.mark.pydicom
def test_native_plan_and_dose_references(pinn, tmp_path, caplog):
    for index, p in enumerate(pinn):
        path = tmp_path / str(index)
        path.mkdir()
        source = p.plans[0]
        if source.trial_info["BeamList"][0]["SetBeamType"] != "Static":
            continue
        p.export_plan(source, path)
        p.export_dose(source, path)
        assert "Missing referenced RT Plan" not in caplog.text
        p.export_struct(source, path)
        (rp, rd, rs) = (
            pydicom.dcmread(next(path.glob(f"{prefix}.*.dcm")))
            for prefix in ("RP", "RD", "RS")
        )
        assert (
            len(
                {ds.SeriesInstanceUID for ds in (rp, rd, rs)}
                | {ds.SOPInstanceUID for ds in (rp, rd, rs)}
            )
            == 6
        )
        for ds in (rp, rd, rs):
            assert ds.file_meta.MediaStorageSOPInstanceUID == ds.SOPInstanceUID
        assert (
            rd.ReferencedRTPlanSequence[0].ReferencedSOPInstanceUID == rp.SOPInstanceUID
        )
        assert (
            rp.ReferencedStructureSetSequence[0].ReferencedSOPInstanceUID
            == rs.SOPInstanceUID
        )
        for beam in rp.BeamSequence:
            for cp in beam.ControlPointSequence:
                assert "ReferencedDoseReferenceSequence" not in cp


@pytest.mark.slow
@pytest.mark.pydicom
def test_native_plan_rejects_wrong_machine_version(pinn, tmp_path):
    for p in pinn:
        source = p.plans[0]
        source.machine_info["VersionTimestamp"] = "different"
        with pytest.raises(ValueError, match="calibration"):
            p.export_plan(source, tmp_path)
        assert not list(tmp_path.glob("RP.*.dcm"))


@pytest.mark.slow
@pytest.mark.pydicom
@pytest.mark.parametrize("index", range(4))
def test_static_plans_against_vendor(
    orientation_pinn, orientation_data, tmp_path, index
):
    source = orientation_pinn.plans[index]
    orientation_pinn.export_plan(source, tmp_path)
    (path,) = tmp_path.glob("RP.*.dcm")
    actual = pydicom.dcmread(path)
    (reference,) = (
        ds
        for ds in (
            pydicom.dcmread(file, stop_before_pixels=True)
            for file in (orientation_data / "dicom" / source.patient_position).glob(
                "*.dcm"
            )
        )
        if ds.Modality == "RTPLAN"
    )
    _assert_decimal_lengths(actual)
    # The native DICOM BeamDose and the corresponding trial prescription
    # differ by 1 or 2 microgray for three 16.2 beams. The dose exporter
    # is normalised to the trial prescription. Check that source exactly.
    orientation_pinn.export_struct(source, tmp_path)
    structure = pydicom.dcmread(next(tmp_path.glob("RS.*.dcm")))
    assert_static_plan(actual, reference, structure, source.trial_info["BeamList"])
