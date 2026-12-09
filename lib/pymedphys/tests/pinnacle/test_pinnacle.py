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
from zipfile import ZipFile

from pymedphys._imports import numpy as np
from pymedphys._imports import pydicom, pytest

from pymedphys._data import download
from pymedphys._dicom.rtplan.core import get_leaf_jaw_positions_for_type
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


def _assert_same_aperture_geometry(exported_beam, pinn_beam):
    """Compare a beam's MLC and jaws with those of Pinnacle's own RTPLAN.

    Pinnacle's RTPLANs of the test data are an arc and two static beams
    with an asymmetric aperture, so an aperture turned about the beam axis
    or a leaf order that is not Pinnacle's differs. The number of leaf
    pairs, the Leaf Position Boundaries, and the effective MLCX, ASYMX and
    ASYMY positions of every control point are compared, with a missing
    device taking its last positions. The leaf positions are equal.
    Pinnacle writes each jaw position in whole mm, but the plan file has
    it to 0.01 cm, so the exported jaw positions are within 0.5 mm.
    """
    exported_mlc = _mlc_device(exported_beam)
    pinn_mlc = _mlc_device(pinn_beam)
    pairs = int(pinn_mlc.NumberOfLeafJawPairs)
    assert pairs == 80
    assert int(exported_mlc.NumberOfLeafJawPairs) == pairs
    assert len(exported_mlc.LeafPositionBoundaries) == pairs + 1
    assert [float(v) for v in exported_mlc.LeafPositionBoundaries] == pytest.approx(
        [float(v) for v in pinn_mlc.LeafPositionBoundaries]
    )

    assert len(exported_beam.ControlPointSequence) == len(
        pinn_beam.ControlPointSequence
    )
    for device_type, tolerance in (
        ("MLCX", 1e-9),
        ("ASYMX", 0.5 + 1e-9),
        ("ASYMY", 0.5 + 1e-9),
    ):
        exported_positions = _effective_positions(exported_beam, device_type)
        pinn_positions = _effective_positions(pinn_beam, device_type)
        assert len(exported_positions) == len(pinn_positions)
        for exported, expected in zip(exported_positions, pinn_positions):
            assert len(exported) == len(expected)
            np.testing.assert_allclose(exported, expected, rtol=0, atol=tolerance)

    # Each control point of the MLC has two leaf positions for each pair
    assert all(
        len(positions) == 2 * pairs
        for positions in _effective_positions(exported_beam, "MLCX")
    )


@pytest.mark.slow
@pytest.mark.pydicom
def test_plan(pinn):
    beams_compared = 0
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

        assert len(exported_plan.BeamSequence) == len(pinn_plan.BeamSequence)
        for exported_beam, pinn_beam in zip(
            exported_plan.BeamSequence, pinn_plan.BeamSequence
        ):
            _assert_same_aperture_geometry(exported_beam, pinn_beam)
            beams_compared += 1

        # TODO The RTPLAN export isn't fully functional yet, so we need
        # to test more as we add that functionality

    # The arc and the two static beams of the test data
    assert beams_compared == 3


@pytest.mark.slow
@pytest.mark.pydicom
def test_plan_arc_matches_native_gantry_and_weights(pinn):
    """Compare an exported arc's gantry motion and weights with Pinnacle's own.

    The repository's Pinnacle 16.0 data holds a VMAT arc turning
    counter-clockwise through 180 control points. Pinnacle's own RT Plan
    gives each control point's angle and direction, and ends with NONE.
    Its cumulative weights have at most 7 significant digits, so they
    agree with the export, which sums the source's weights, to 1e-5.
    """
    arcs_compared = 0
    for p in pinn:
        export_path = os.path.join(
            working_path, "output", p.patient_info["MedicalRecordNumber"], "RTPLAN_ARC"
        )
        os.makedirs(export_path)
        p.export_plan(p.plans[0], export_path)

        (exported_file,) = [f for f in os.listdir(export_path) if f.startswith("RP")]
        exported_plan = pydicom.dcmread(os.path.join(export_path, exported_file))
        native_plan = find_corresponding_dicom(exported_plan)
        assert len(exported_plan.BeamSequence) == len(native_plan.BeamSequence)

        for exported, native in zip(
            exported_plan.BeamSequence, native_plan.BeamSequence
        ):
            exported_points = exported.ControlPointSequence
            if len(exported_points) <= 2:
                continue
            arcs_compared += 1
            native_points = native.ControlPointSequence

            assert len(exported_points) == len(native_points)
            assert [float(cp.GantryAngle) for cp in exported_points] == pytest.approx(
                [float(cp.GantryAngle) for cp in native_points]
            )
            assert [cp.GantryRotationDirection for cp in exported_points] == [
                cp.GantryRotationDirection for cp in native_points
            ]
            assert exported_points[-1].GantryRotationDirection == "NONE"
            assert [
                float(cp.CumulativeMetersetWeight) for cp in exported_points
            ] == pytest.approx(
                [float(cp.CumulativeMetersetWeight) for cp in native_points],
                abs=1e-5,
            )
            assert all(
                len(str(cp.CumulativeMetersetWeight)) <= 16 for cp in exported_points
            )
            assert str(exported_points[-1].CumulativeMetersetWeight) == "1"

    assert arcs_compared == 1


def _mlc_device(beam):
    """Return the MLCX item of a beam's Beam Limiting Device Sequence."""
    (mlc,) = [
        device
        for device in beam.BeamLimitingDeviceSequence
        if device.RTBeamLimitingDeviceType == "MLCX"
    ]
    return mlc


def _effective_positions(beam, device_type):
    """Return each control point's positions of one device.

    After the first control point a plan lists only the devices that move,
    and a device left out keeps its last positions (PS3.3 C.8.8.14.5).
    PyMedPhys' own reader applies that rule, and raises if the first
    control point gives no such device.
    """
    return [
        np.array([float(value) for value in positions])
        for positions in get_leaf_jaw_positions_for_type(
            [
                getattr(control_point, "BeamLimitingDevicePositionSequence", [])
                for control_point in beam.ControlPointSequence
            ],
            device_type,
        )
    ]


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
