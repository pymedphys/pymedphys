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

import logging
import struct
from pathlib import Path
from types import MethodType, SimpleNamespace

from pymedphys._imports import numpy as np
from pymedphys._imports import pydicom, pytest

from pymedphys._pinnacle.image import convert_image
from pymedphys._pinnacle.pinnacle_cli import export_cli
from pymedphys._pinnacle.pinnacle_plan import PinnaclePlan
from pymedphys.pinnacle import PinnacleExport
from pymedphys.tests.dicom._synthetic_rtdose import ORIENTATIONS, voxel_positions
from pymedphys.tests.dicom.conftest import (  # pylint: disable=unused-import
    fixture_pydicom_behaviour,
)
from pymedphys.tests.pinnacle.test_export_edge_cases import (
    PINNACLE_TO_DICOM_SIGNS,
    _field_with_curvature,
    _make_oriented_plan,
    _static_plan,
)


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

    def export_dose(self, export_path, **_):
        self.calls.append("RTDOSE")
        (Path(export_path) / "RD.stub.dcm").touch()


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
    assert list(output.iterdir()) == [output / "RD.stub.dcm"]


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
@pytest.mark.usefixtures("pydicom_behaviour")
def test_partial_original_series_warns_and_preserves_signed_words(tmp_path, caplog):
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
    "writer", [PinnacleExport.export_plan, PinnacleExport.export_dose]
)
@pytest.mark.parametrize("key", ["StudyInstanceUID", "FrameUID"])
@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("replacement", ["1.2.3.99", "1.02.4", None])
def test_standalone_image_identifiers(tmp_path, writer, key, reverse, replacement):
    plan = _static_plan(tmp_path)
    images = plan.primary_image.image_info
    other = images[0].copy()
    if replacement is None:
        del other[key]
    else:
        other[key] = replacement
    images.append(other)
    if reverse:
        images.reverse()

    output = tmp_path / "output"
    output.mkdir()
    with pytest.raises(ValueError, match=key):
        writer(plan, output)
    assert not list(output.iterdir())


@pytest.mark.pydicom
@pytest.mark.parametrize(
    "writer", [PinnacleExport.export_plan, PinnacleExport.export_dose]
)
def test_standalone_empty_image_references(tmp_path, writer):
    plan = _static_plan(tmp_path)
    plan.primary_image.image_info.clear()
    with pytest.raises(ValueError, match="Missing Pinnacle image references"):
        writer(plan, tmp_path)
    assert not list(tmp_path.glob("*.dcm"))


@pytest.mark.pydicom
@pytest.mark.parametrize("reverse", [False, True])
def test_standalone_multislice_plan_and_dose(tmp_path, reverse):
    plan = _static_plan(tmp_path)
    images = plan.primary_image.image_info
    # Neither standalone export needs CT series or instance identifiers.
    images.append(dict(images[0], TablePosition=0.5))
    if reverse:
        images.reverse()
    PinnacleExport.export_plan(plan, tmp_path)
    PinnacleExport.export_dose(plan, tmp_path)
    rp = pydicom.dcmread(next(tmp_path.glob("RP.*.dcm")))
    rd = pydicom.dcmread(next(tmp_path.glob("RD.*.dcm")))
    for ds in (rp, rd):
        assert ds.StudyInstanceUID == "1.2.3.4"
        assert ds.FrameOfReferenceUID == "1.2.3.5"
    (reference,) = rd.ReferencedRTPlanSequence
    assert reference.ReferencedSOPClassUID == rp.SOPClassUID
    assert reference.ReferencedSOPInstanceUID == rp.SOPInstanceUID
    # 100 cGy at 1 cGy/MU gives 100 MU, delivered once to a uniform grid.
    (beam,) = rp.FractionGroupSequence[0].ReferencedBeamSequence
    assert beam.BeamMeterset == 100
    assert beam.BeamDose == 1
    assert rd.DoseUnits == "GY"
    np.testing.assert_allclose(rd.pixel_array * rd.DoseGridScaling, np.ones((2, 2, 2)))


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


@pytest.mark.pydicom
def test_cli_does_not_publish_a_set_when_the_dose_is_missing(tmp_path, monkeypatch):
    images = _two_image_sets(tmp_path, (4, 4))
    for image in images:
        _supply_originals(image)
    stub = _StubPinnacleExport(images)
    monkeypatch.setattr(
        "pymedphys._pinnacle.pinnacle_cli.PinnacleExport", lambda *_: stub
    )
    monkeypatch.setattr(stub, "export_dose", lambda **kwargs: None)
    output = tmp_path / "out"
    with pytest.raises(ValueError, match="requested RT Dose"):
        export_cli(_cli_args(output, "all", []))
    assert not list(output.iterdir())


def _plan_with_structures(tmp_path):
    plan = _static_plan(tmp_path)
    (tmp_path / "plan.roi").write_text("")
    plan.convert_point = MethodType(PinnaclePlan.convert_point, plan)
    plan.points[0]["Color"] = "red"
    plan.primary_image.image_header = {"patient_position": "HFS"}
    plan.primary_image.image_info[0].update(
        TablePosition=0, SeriesUID="1.2.3.9", InstanceUID="1.2.3.10"
    )
    return plan


@pytest.mark.pydicom
@pytest.mark.parametrize(
    "name, label, long_name, description",
    [
        ("A = B", "A = B", "A = B", None),
        # The RT Plan's label, with ".0", has up to 16 characters.
        ("A plan nam {1}", "A plan nam {1}", "A plan nam {1}", None),
        ("A plan name {1}", "Folder 7", "A plan name {1}", "A plan name {1}"),
        ("N" * 64, "Folder 7", "N" * 64, "N" * 64),
        ("N" * 65, "Folder 7", "Folder 7", "N" * 65),
        ("N" * 1025, "Folder 7", "Folder 7", None),
        # A label needs one value, which a backslash would split.
        ("A\\B", "Folder 7", "Folder 7", "A\\B"),
        ("A\tB", "Folder 7", "Folder 7", "A\tB"),
        ("A\nB", "Folder 7", "Folder 7", "A\nB"),
        ("A\x85B", "Folder 7", "Folder 7", None),
        ("", "Folder 7", "Folder 7", None),
        (" ", "Folder 7", "Folder 7", None),
        (None, "Folder 7", "Folder 7", None),
    ],
)
def test_saved_labels_fit_dicom(tmp_path, caplog, name, label, long_name, description):
    plan = _plan_with_structures(tmp_path)
    plan.plan_info["PlanID"] = 7
    if name is None:
        del plan.plan_info["PlanName"]
    else:
        plan.plan_info["PlanName"] = name

    PinnacleExport.export_struct(plan, export_path=tmp_path)
    PinnacleExport.export_plan(plan, tmp_path)

    structures = pydicom.dcmread(next(tmp_path.glob("RS.*.dcm")))
    saved = pydicom.dcmread(next(tmp_path.glob("RP.*.dcm")))
    assert structures.StructureSetLabel == label
    assert saved.RTPlanLabel == f"{label}.0"
    assert saved.RTPlanName == long_name
    assert structures.get("StructureSetDescription") == description
    assert ("so the label is" in caplog.text) is (label != name)


@pytest.mark.pydicom
def test_a_label_from_the_folder_fits_dicom(tmp_path):
    plan = _plan_with_structures(tmp_path)
    plan.plan_info.update(PlanName="", PlanID=1234567)
    PinnacleExport.export_plan(plan, tmp_path)
    (path,) = tmp_path.glob("RP.*.dcm")
    assert pydicom.dcmread(path).RTPlanLabel == "Folder 1234567.0"
    assert len("Folder 1234567.0") == 16
    path.unlink()

    plan.plan_info["PlanID"] = 12345678
    for export in (PinnacleExport.export_plan, PinnacleExport.export_struct):
        with pytest.raises(ValueError, match="identifier is too long"):
            export(plan, export_path=tmp_path)
    assert not list(tmp_path.glob("*.dcm"))


@pytest.mark.pydicom
def test_a_comment_over_several_lines_is_saved_on_one(tmp_path):
    plan = _plan_with_structures(tmp_path)
    plan.pinnacle.patient_info["Comment"] = "Synthetic \n\n comment\x85at\tend"
    PinnacleExport.export_struct(plan, export_path=tmp_path)
    PinnacleExport.export_plan(plan, tmp_path)
    (structures,) = tmp_path.glob("RS.*.dcm")
    (saved,) = tmp_path.glob("RP.*.dcm")
    expected = "Synthetic comment at end"
    assert pydicom.dcmread(structures).StudyDescription == expected
    assert pydicom.dcmread(saved).RTPlanDescription == expected


@pytest.mark.pydicom
@pytest.mark.parametrize("length", [64, 65, 1024, 1025])
def test_a_long_comment_is_kept_where_dicom_can_hold_it(tmp_path, caplog, length):
    plan = _plan_with_structures(tmp_path)
    comment = plan.pinnacle.patient_info["Comment"] = "C" * length
    PinnacleExport.export_struct(plan, export_path=tmp_path)
    PinnacleExport.export_plan(plan, tmp_path)
    (structures,) = tmp_path.glob("RS.*.dcm")
    (saved,) = tmp_path.glob("RP.*.dcm")

    for path, keyword, longest in (
        (structures, "StudyDescription", 64),
        (saved, "RTPlanDescription", 1024),
    ):
        fits = length <= longest
        expected = comment if fits else None
        assert pydicom.dcmread(path).get(keyword) == expected
        warning = f"as the {keyword}, because it has more than {longest} characters"
        assert (warning in caplog.text) is not fits
    assert comment not in caplog.text


@pytest.mark.pydicom
@pytest.mark.parametrize(
    "text, longest, fits",
    [
        ("TreatmentMachineName", 16, True),
        ("TreatmentMachineName", 16, False),
        ("PatientID", 64, True),
        ("PatientID", 64, False),
    ],
)
def test_a_text_longer_than_dicom_allows_is_refused(tmp_path, text, longest, fits):
    plan = _plan_with_structures(tmp_path)
    value = "N" * (longest if fits else longest + 1)
    if text == "TreatmentMachineName":
        plan.machine_info["Name"] = value
        version = plan.machine_info["VersionTimestamp"]
        (beam,) = plan.trial_info["BeamList"]
        beam["MachineNameAndVersion"] = f"{value}: {version}"
    else:
        plan.pinnacle.patient_info["MedicalRecordNumber"] = value

    if fits:
        PinnacleExport.export_plan(plan, tmp_path)
        (path,) = tmp_path.glob("RP.*.dcm")
        saved = pydicom.dcmread(path)
        holder = saved.BeamSequence[0] if text not in saved else saved
        assert holder[text].value == value
    else:
        message = f"this plan's {text}, because it has more than {longest} characters"
        with pytest.raises(ValueError, match=message) as error:
            PinnacleExport.export_plan(plan, tmp_path)
        assert value not in str(error.value)
        assert not list(tmp_path.glob("*.dcm"))


@pytest.mark.pydicom
@pytest.mark.parametrize(
    "writer",
    [
        PinnacleExport.export_plan,
        PinnacleExport.export_dose,
        PinnacleExport.export_struct,
    ],
)
@pytest.mark.parametrize("key", ["FullName", "ReferringPhysician"])
@pytest.mark.parametrize(
    "name, fault",
    [
        # The limit of 64 characters includes the "=" that ends a group.
        ("N" * 64, None),
        ("N" * 65, "64 characters in a group"),
        ("=".join(["A" * 63, "B" * 63, "C" * 64]), None),
        # So does the space that gives the whole name an even length.
        ("AB=" + "C" * 64, "64 characters in a group"),
        ("AB=" + "C" * 63, None),
        ("A=" + "C" * 64, None),
        ("=".join(["A" * 64, "B"]), "64 characters in a group"),
        ("=".join(["A", "B" * 64, "C"]), "64 characters in a group"),
        ("=".join(["A", "B", "C" * 65]), "64 characters in a group"),
        ("A^B^C^D^E=^F", None),
        ("A^B^C^D^E^F", "three groups, or five parts"),
        ("A=B=C=D", "three groups, or five parts"),
    ],
)
def test_names_of_people_fit_dicom(tmp_path, writer, key, name, fault):
    plan = _plan_with_structures(tmp_path)
    plan.pinnacle.patient_info[key] = name
    keyword = {"FullName": "PatientName"}.get(key, "ReferringPhysicianName")

    if fault is None:
        writer(plan, export_path=tmp_path)
        (path,) = tmp_path.glob("*.dcm")
        saved = pydicom.dcmread(path)
        written = saved.get_item(keyword).value
        assert len(written) % 2 == 0
        *groups, last = written.decode("latin-1").split("=")
        assert len(last) <= 64 and all(len(group) < 64 for group in groups)
        assert str(saved[keyword].value) == name
    else:
        with pytest.raises(
            ValueError, match=f"this plan's {keyword}.*{fault}"
        ) as error:
            writer(plan, export_path=tmp_path)
        assert name not in str(error.value)
        assert not list(tmp_path.glob("*.dcm"))


@pytest.mark.pydicom
def test_the_last_of_several_names_can_fill_its_group(tmp_path):
    """The space that ends the whole text doesn't count then (PS3.5, 6.4)."""
    plan = _plan_with_structures(tmp_path)
    names = ["ABCD", "AB=" + "C" * 64]
    plan.pinnacle.patient_info["RadiationOncologist"] = "\\".join(names)
    PinnacleExport.export_plan(plan, tmp_path)
    (path,) = tmp_path.glob("RP.*.dcm")
    saved = pydicom.dcmread(path)
    assert [str(name) for name in saved.PhysiciansOfRecord] == names

    plan.pinnacle.patient_info["RadiationOncologist"] = names[1]
    with pytest.raises(ValueError, match="this plan's PhysiciansOfRecord"):
        PinnacleExport.export_plan(plan, tmp_path)


@pytest.mark.pydicom
@pytest.mark.parametrize(
    "written, expected",
    [
        ("2019-06-26 07:49:35", ("20190626", "074935")),
        ("2019-6-6 7:4:5", ("20190606", "070405")),
        ("2019-06-26 07:49:35.25", ("20190626", "074935.25")),
        ("2019-06-26 7:49", ("20190626", "0749")),
        ("2019-13-26 07:49:35", ("", "")),
        (None, ("", "")),
        ("26/06/2019 07:49", ("", "")),
        ("", ("", "")),
    ],
)
def test_saved_dates_and_times_fit_dicom(tmp_path, caplog, written, expected):
    plan = _plan_with_structures(tmp_path)
    plan.trial_info["ObjectVersion"] = (
        {} if written is None else {"WriteTimeStamp": written}
    )
    for writer in (
        PinnacleExport.export_plan,
        PinnacleExport.export_dose,
        PinnacleExport.export_struct,
    ):
        writer(plan, export_path=tmp_path)
    paths = list(tmp_path.glob("*.dcm"))
    assert len(paths) == 3
    for path in paths:
        saved = pydicom.dcmread(path)
        assert (saved.StudyDate, saved.StudyTime) == expected
    assert ("saved can't be read" in caplog.text) is (expected == ("", ""))


@pytest.mark.pydicom
def test_a_comment_with_a_backslash_is_left_out(tmp_path, caplog):
    for comment in ("Synthetic\\comment", "Synthetic comment"):
        plan = _plan_with_structures(tmp_path)
        plan.pinnacle.patient_info["Comment"] = comment
        PinnacleExport.export_struct(plan, export_path=tmp_path)
        (path,) = tmp_path.glob("RS.*.dcm")
        described = pydicom.dcmread(path).get("StudyDescription")
        assert described == (None if "\\" in comment else comment)
        assert ("it was left out" in caplog.text) is ("\\" in comment)
        assert comment not in caplog.text
        caplog.clear()
        path.unlink()


@pytest.mark.pydicom
@pytest.mark.parametrize(
    "writer",
    [
        PinnacleExport.export_plan,
        PinnacleExport.export_dose,
        PinnacleExport.export_struct,
    ],
)
@pytest.mark.parametrize("separator", ["\\", "\n", "\x85", "\t"])
def test_another_text_that_dicom_cannot_hold_is_refused(tmp_path, writer, separator):
    plan = _plan_with_structures(tmp_path)
    plan.pinnacle.patient_info["MedicalRecordNumber"] = f"SYNTHETIC{separator}1"

    with pytest.raises(ValueError, match="this plan's PatientID") as error:
        writer(plan, export_path=tmp_path)

    assert "SYNTHETIC" not in str(error.value)
    assert not list(tmp_path.glob("*.dcm"))


@pytest.mark.pydicom
def test_control_characters_follow_the_kind_of_text(tmp_path):
    plan = _plan_with_structures(tmp_path)
    beam = plan.trial_info["BeamList"][0]
    beam["Name"] = "Synthetic\tbeam"
    PinnacleExport.export_plan(plan, tmp_path)
    (path,) = tmp_path.glob("RP.*.dcm")
    (saved,) = pydicom.dcmread(path).BeamSequence
    assert saved.BeamDescription == "Synthetic\tbeam"
    path.unlink()

    beam["Name"] = "Synthetic\x85beam"
    with pytest.raises(ValueError, match="this plan's BeamDescription"):
        PinnacleExport.export_plan(plan, tmp_path)
    beam["Name"] = "Synthetic beam"
    plan.pinnacle.patient_info["DOB"] = "20000101\t"
    with pytest.raises(ValueError, match="this plan's PatientBirthDate"):
        PinnacleExport.export_plan(plan, tmp_path)
    assert not list(tmp_path.glob("*.dcm"))
