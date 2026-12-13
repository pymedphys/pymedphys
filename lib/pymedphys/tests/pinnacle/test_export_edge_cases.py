# Copyright (C) 2026 Marchant Van der Walt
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

"""Exercise Pinnacle export edge cases without downloading patient datasets."""

import logging
import struct
from types import MethodType, SimpleNamespace

from pymedphys._imports import numpy as np
from pymedphys._imports import pydicom, pytest, scipy

from pymedphys._pinnacle.pinnacle_exceptions import (
    MissingBeamDoseError,
    MissingCTImageError,
    MissingTrialBeamsError,
)
from pymedphys._pinnacle.pinnacle_plan import PinnaclePlan
from pymedphys._pinnacle.rtstruct import _set_image_reference
from pymedphys.dicom import zyx_and_dose_from_dataset
from pymedphys.pinnacle import PinnacleExport
from pymedphys.tests.dicom.conftest import (  # pylint: disable=unused-import
    fixture_pydicom_behaviour,
)

pytestmark = pytest.mark.pydicom

VALID_DOSE = struct.pack(">8f", *([1.0] * 8))
ZERO_DOSE = bytes(32)

# Signs that take Pinnacle x, y and z (cm) to DICOM patient x, y and z (mm,
# after multiplying by 10), as PinnaclePlan.convert_point maps points.
PINNACLE_TO_DICOM_SIGNS = {
    "HFS": (1, -1, -1),
    "HFP": (-1, 1, -1),
    "FFS": (-1, -1, 1),
    "FFP": (1, 1, 1),
}
GRID_DIMENSIONS = (4, 5, 6)
GRID_ORIGIN_CM = (-1.5, 2.0, -3.0)
# Off-centre on every axis, so that mirroring the grid moves this voxel's dose.
PRESCRIPTION_INDEX = (1, 3, 1)


def _make_plan(path, payloads):
    """Supply a two-voxel-per-axis plan with 1 Gy per valid beam.

    Each beam has 1 cGy/MU at every voxel and is prescribed 100 cGy in
    one fraction. The prescription point lies at the grid centre, so
    normalisation and DICOM scaling should preserve that 1 Gy dose.
    A None payload represents an absent file.
    """
    beams = []
    for index, payload in enumerate(payloads, 1):
        if payload is not None:
            (path / f"plan.Trial.binary.{index:03}").write_bytes(payload)
        beams.append(
            {
                "Name": f"beam{index}",
                "DoseVolume": str(index),
                "PrescriptionName": "rx",
                "PrescriptionPointName": "point",
                "MonitorUnitInfo": {"PrescriptionDose": 100},
            }
        )

    version = {"WriteTimeStamp": "2026-09-25 10:00:00"}
    trial = {
        "ObjectVersion": version,
        "BeamList": beams,
        "PrescriptionList": [{"Name": "rx", "NumberOfFractions": 1}],
    }
    for axis in "XYZ":
        trial[f"DoseGrid .Dimension .{axis}"] = 2
        trial[f"DoseGrid .VoxelSize .{axis}"] = 1
        trial[f"DoseGrid .Origin .{axis}"] = 0

    return SimpleNamespace(
        path=str(path),
        logger=logging.getLogger(__name__),
        patient_position="HFS",
        primary_image=SimpleNamespace(
            image_info=[{"StudyInstanceUID": "1.2.3.4", "FrameUID": "1.2.3.5"}],
            image={"StudyID": "1"},
        ),
        dose_inst_uid="1.2.3.6",
        plan_inst_uid="1.2.3.7",
        struct_inst_uid="1.2.3.8",
        machine_info={},
        plan_info={
            "ObjectVersion": version,
            "PinnacleVersionDescription": "16",
            "PlanName": "Synthetic",
        },
        trial_info=trial,
        pinnacle=SimpleNamespace(
            patient_info={
                "RadiationOncologist": "",
                "FullName": "Synthetic^Test",
                "DOB": "20000101",
                "MedicalRecordNumber": "synthetic",
                "Gender": "M",
                "Comment": "",
            }
        ),
        points=[{"Name": "point", "XCoord": 0.5, "YCoord": 0.5, "ZCoord": 0.5}],
        convert_point=lambda point: [5, -5, -5],
    )


@pytest.mark.parametrize(
    "payloads, expected_dose",
    [
        pytest.param([VALID_DOSE], 1, id="one-valid"),
        pytest.param([VALID_DOSE, VALID_DOSE], 2, id="two-valid"),
        pytest.param([b"", VALID_DOSE], 1, id="empty-first"),
        pytest.param([VALID_DOSE, b""], 1, id="empty-last"),
        pytest.param([ZERO_DOSE, VALID_DOSE], 1, id="zero-first"),
        pytest.param([VALID_DOSE, ZERO_DOSE], 1, id="zero-last"),
        pytest.param([b"", VALID_DOSE, ZERO_DOSE, VALID_DOSE, b""], 2, id="mixed"),
    ],
)
def test_export_dose_preserves_valid_beam_sum(tmp_path, payloads, expected_dose):
    """Read back the actual RTDOSE, checking dose values and its plan reference."""
    plan = _make_plan(tmp_path, payloads)

    PinnacleExport.export_dose(plan, export_path=tmp_path)

    files = list(tmp_path.glob("RD.*.dcm"))
    assert len(files) == 1
    dose = pydicom.dcmread(files[0])
    assert dose.Modality == "RTDOSE"
    assert dose.DoseUnits == "GY"
    assert dose.DoseSummationType == "PLAN"
    assert dose.pixel_array.shape == (2, 2, 2)
    np.testing.assert_allclose(
        dose.pixel_array * dose.DoseGridScaling, expected_dose, rtol=0, atol=1e-6
    )
    assert (
        dose.ReferencedRTPlanSequence[0].ReferencedSOPInstanceUID == plan.plan_inst_uid
    )


@pytest.mark.parametrize("payloads", [[b""], [ZERO_DOSE], [b"", ZERO_DOSE]])
def test_export_dose_rejects_all_empty_beams(tmp_path, payloads):
    plan = _make_plan(tmp_path, payloads)

    with pytest.raises(MissingBeamDoseError, match="All beams"):
        PinnacleExport.export_dose(plan, export_path=tmp_path)

    assert not list(tmp_path.glob("*.dcm"))


@pytest.mark.parametrize("payloads", [[None], [None, VALID_DOSE], [VALID_DOSE, None]])
def test_missing_dose_file_aborts_export(tmp_path, caplog, payloads):
    """A missing file must not crash or result in a partial summed RTDOSE."""
    plan = _make_plan(tmp_path, payloads)

    PinnacleExport.export_dose(plan, export_path=tmp_path)

    assert "Dose file not found:" in caplog.text
    assert "Skipping generating RTDOSE" in caplog.text
    assert not list(tmp_path.glob("*.dcm"))


@pytest.mark.parametrize(
    "exporter",
    [
        PinnacleExport.export_dose,
        PinnacleExport.export_plan,
        PinnacleExport.export_struct,
    ],
)
def test_exports_reject_missing_primary_image(tmp_path, exporter):
    plan = _make_plan(tmp_path, [])
    plan.primary_image = None

    with pytest.raises(MissingCTImageError, match="no primary image"):
        exporter(plan, export_path=tmp_path)

    assert not list(tmp_path.glob("*.dcm"))


def test_export_struct_writes_referring_physician_name(tmp_path):
    (tmp_path / "plan.roi").write_text("")
    plan = _make_plan(tmp_path, [])
    plan.points = []
    plan.pinnacle.patient_info["ReferringPhysician"] = "Referrer^Synthetic"
    plan.primary_image.image_header = {"patient_position": "HFS"}
    plan.primary_image.image_info[0].update(
        TablePosition=0, SeriesUID="1.2.3.9", InstanceUID="1.2.3.10"
    )

    PinnacleExport.export_struct(plan, export_path=tmp_path)

    (struct_file,) = tmp_path.glob("RS.*.dcm")
    assert pydicom.dcmread(struct_file).ReferringPhysicianName == "Referrer^Synthetic"


@pytest.mark.parametrize(
    "exporter", [PinnacleExport.export_dose, PinnacleExport.export_plan]
)
@pytest.mark.parametrize("beam_list", [[], None])
def test_exports_reject_missing_trial_beams(tmp_path, exporter, beam_list):
    plan = _make_plan(tmp_path, [])
    plan.trial_info["BeamList"] = beam_list

    with pytest.raises(MissingTrialBeamsError, match="No Beams"):
        exporter(plan, export_path=tmp_path)

    assert not list(tmp_path.glob("*.dcm"))


def _make_oriented_plan(
    path,
    patient_position,
    voxel_size_cm,
    cgy_per_mu,
    prescription_index=PRESCRIPTION_INDEX,
):
    """Supply a one-beam plan on GRID_DIMENSIONS, prescribed 1 Gy.

    ``cgy_per_mu[i, j, k]`` is the beam's dose per MU at Pinnacle voxel
    (i, j, k), which lies at Origin + (i, j, k) * VoxelSize in Pinnacle
    coordinates. Pinnacle stores it as big-endian float32 with x varying
    fastest, then y from the highest Pinnacle y down, then z from the lowest
    Pinnacle z up. The prescription point lies at ``prescription_index``,
    given in voxels from the first voxel centre and not necessarily whole.
    """
    nx, ny, nz = GRID_DIMENSIONS
    payload = b"".join(
        struct.pack(">f", cgy_per_mu[x, y, z])
        for z in range(nz)
        for y in reversed(range(ny))
        for x in range(nx)
    )
    plan = _make_plan(path, [payload])
    plan.patient_position = patient_position
    plan.primary_image.image_header = {"patient_position": patient_position}
    for axis, dimension, size, origin in zip(
        "XYZ", GRID_DIMENSIONS, voxel_size_cm, GRID_ORIGIN_CM
    ):
        plan.trial_info[f"DoseGrid .Dimension .{axis}"] = dimension
        plan.trial_info[f"DoseGrid .VoxelSize .{axis}"] = size
        plan.trial_info[f"DoseGrid .Origin .{axis}"] = origin

    x, y, z = (
        origin + index * size
        for origin, index, size in zip(
            GRID_ORIGIN_CM, prescription_index, voxel_size_cm
        )
    )
    plan.points = [{"Name": "point", "XCoord": x, "YCoord": y, "ZCoord": z}]
    plan.convert_point = MethodType(PinnaclePlan.convert_point, plan)
    return plan


def _axes_mm(x, y, z):
    """Round axes to 0.001 mm, so that a failure shows every axis that differs."""
    return {name: np.round(axis, 3).tolist() for name, axis in zip("xyz", (x, y, z))}


@pytest.mark.parametrize("patient_position", ["HFS", "HFP", "FFS", "FFP"])
@pytest.mark.parametrize(
    "voxel_size_cm",
    [
        pytest.param((0.25, 0.25, 0.25), id="isotropic"),
        pytest.param((0.25, 0.5, 0.375), id="anisotropic"),
    ],
)
def test_export_dose_places_each_voxel_at_its_patient_position(
    tmp_path, patient_position, voxel_size_cm
):
    """Read the RTDOSE back by DICOM PS3.3 and compare it with Pinnacle's grid.

    Every voxel has its own cGy/MU, so a mirrored, stretched or transposed
    grid puts a different dose at a given patient position.
    """
    i, j, k = np.indices(GRID_DIMENSIONS)
    nx, ny, _ = GRID_DIMENSIONS
    cgy_per_mu = 1.0 + i + nx * j + nx * ny * k
    plan = _make_oriented_plan(tmp_path, patient_position, voxel_size_cm, cgy_per_mu)

    PinnacleExport.export_dose(plan, export_path=tmp_path)

    (dose_path,) = tmp_path.glob("RD.*.dcm")
    dataset = pydicom.dcmread(dose_path)
    (z, y, x), dose = zyx_and_dose_from_dataset(dataset)
    one_stored_step = float(dataset.DoseGridScaling)

    # Patient coordinate (mm) of each Pinnacle index along x, y and z
    patient_axes = [
        10 * sign * (origin + size * np.arange(dimension))
        for sign, origin, size, dimension in zip(
            PINNACLE_TO_DICOM_SIGNS[patient_position],
            GRID_ORIGIN_CM,
            voxel_size_cm,
            GRID_DIMENSIONS,
        )
    ]
    ascending = [np.argsort(axis) for axis in patient_axes]
    assert _axes_mm(x, y, z) == _axes_mm(
        *(axis[order] for axis, order in zip(patient_axes, ascending))
    )

    # 100 cGy in one fraction at the prescription point
    point_mm = plan.convert_point(dict(plan.points[0]))
    voxel = tuple(
        int(np.argmin(np.abs(axis - value)))
        for axis, value in zip((z, y, x), reversed(point_mm))
    )
    assert dose[voxel] == pytest.approx(1, abs=one_stored_step)

    expected_dose = cgy_per_mu / cgy_per_mu[PRESCRIPTION_INDEX]
    np.testing.assert_allclose(
        dose,
        expected_dose[np.ix_(*ascending)].transpose(),
        rtol=0,
        atol=one_stored_step,
    )


def _read_exported_dose(tmp_path):
    (dose_path,) = tmp_path.glob("RD.*.dcm")
    dataset = pydicom.dcmread(dose_path)
    (z, y, x), dose = zyx_and_dose_from_dataset(dataset)
    return (z, y, x), dose, float(dataset.DoseGridScaling)


def _field_with_curvature():
    """A dose per MU that is not linear along any axis, so that normalising by
    the wrong neighbours or the wrong weights gives a different scale."""
    i, j, k = np.indices(GRID_DIMENSIONS)
    return 1.0 + i**2 + 3 * j + 7 * k**2 + 0.5 * i * k


@pytest.mark.parametrize("patient_position", ["HFS", "HFP", "FFS", "FFP"])
@pytest.mark.parametrize(
    "prescription_index",
    [
        pytest.param((0, 0, 0), id="first-voxel-centre"),
        pytest.param((3, 4, 5), id="last-voxel-centre"),
        pytest.param((0, 4, 0), id="first-x-z-last-y"),
        pytest.param((3, 0, 5), id="last-x-z-first-y"),
        pytest.param((1, 2, 5), id="last-slice"),
        pytest.param((1.25, 2.5, 3.75), id="fractional-interior"),
        pytest.param((2.5, 3.5, 0.5), id="fractional-near-first-slice"),
        pytest.param((0.5, 0.25, 4.5), id="fractional-near-last-slice"),
    ],
)
def test_export_dose_normalises_at_prescription_point_within_grid(
    tmp_path, patient_position, prescription_index
):
    """Every point from the first to the last voxel centre sets the scale.

    The expected dose per MU at the point is the trilinear interpolation of the
    field at that point, taken in Pinnacle's own voxel indices.
    """
    voxel_size_cm = (0.25, 0.5, 0.375)
    cgy_per_mu = _field_with_curvature()
    plan = _make_oriented_plan(
        tmp_path,
        patient_position,
        voxel_size_cm,
        cgy_per_mu,
        prescription_index=prescription_index,
    )

    PinnacleExport.export_dose(plan, export_path=tmp_path)

    _, dose, one_stored_step = _read_exported_dose(tmp_path)
    axes = [np.arange(n) for n in GRID_DIMENSIONS]
    at_point = scipy.interpolate.RegularGridInterpolator(axes, cgy_per_mu)(
        [prescription_index]
    )[0]
    patient_axes = [
        10 * sign * (origin + size * np.arange(dimension))
        for sign, origin, size, dimension in zip(
            PINNACLE_TO_DICOM_SIGNS[patient_position],
            GRID_ORIGIN_CM,
            voxel_size_cm,
            GRID_DIMENSIONS,
        )
    ]
    ascending = [np.argsort(axis) for axis in patient_axes]
    np.testing.assert_allclose(
        dose,
        (cgy_per_mu / at_point)[np.ix_(*ascending)].transpose(),
        rtol=0,
        atol=one_stored_step,
    )


@pytest.mark.parametrize("patient_position", ["HFS", "HFP", "FFS", "FFP"])
@pytest.mark.parametrize("axis", [0, 1, 2])
@pytest.mark.parametrize("side", ["below-first-voxel", "above-last-voxel"])
def test_export_dose_rejects_prescription_point_outside_grid(
    tmp_path, patient_position, axis, side
):
    """A point half a voxel beyond either edge on any axis is not normalised."""
    index = [1.0, 2.0, 2.0]
    index[axis] = -0.5 if side == "below-first-voxel" else GRID_DIMENSIONS[axis] - 0.5
    plan = _make_oriented_plan(
        tmp_path,
        patient_position,
        (0.25, 0.5, 0.375),
        _field_with_curvature(),
        prescription_index=tuple(index),
    )

    with pytest.raises(ValueError, match="outside the dose grid"):
        PinnacleExport.export_dose(plan, export_path=tmp_path)

    assert not list(tmp_path.glob("RD.*.dcm"))


@pytest.mark.parametrize("patient_position", ["HFS", "HFP", "FFS", "FFP"])
@pytest.mark.parametrize("outside", [False, True])
def test_prescription_and_origin_keep_full_native_precision(
    tmp_path, patient_position, outside
):
    plan = _make_oriented_plan(
        tmp_path,
        patient_position,
        (0.25, 0.5, 0.375),
        _field_with_curvature(),
        prescription_index=(0, 0, 0),
    )
    plan.trial_info["DoseGrid .Origin .X"] = 0.1000004
    plan.points[0]["XCoord"] = 0.1000003 if outside else 0.1000004
    if outside:
        with pytest.raises(ValueError, match="outside the dose grid"):
            PinnacleExport.export_dose(plan, export_path=tmp_path)
        assert not list(tmp_path.glob("RD.*.dcm"))
        return
    PinnacleExport.export_dose(plan, export_path=tmp_path)
    dose = pydicom.dcmread(next(tmp_path.glob("RD.*.dcm")))
    assert len(str(dose.DoseGridScaling)) <= 16
    # Native low corner is always in the last row. Frames are inferior first.
    frame = 0 if patient_position.startswith("FF") else -1
    assert dose.pixel_array[frame, -1, 0] * dose.DoseGridScaling == pytest.approx(
        1, abs=float(dose.DoseGridScaling) / 2
    )


@pytest.mark.parametrize("duplicate", [True, False])
def test_invalid_prescription_aborts_entire_dose(tmp_path, duplicate):
    plan = _make_plan(tmp_path, [VALID_DOSE, VALID_DOSE])
    if duplicate:
        plan.points.append(dict(plan.points[0]))
    else:
        plan.trial_info["BeamList"][1]["PrescriptionPointName"] = "missing"
    with pytest.raises(ValueError, match="one prescription point"):
        PinnacleExport.export_dose(plan, export_path=tmp_path)
    assert not list(tmp_path.glob("*.dcm"))


@pytest.mark.parametrize("patient_position", ["HFS", "HFP", "FFS", "FFP"])
def test_rtstruct_image_references_use_native_table_positions(
    tmp_path, patient_position
):
    """A marker and a triangle lie on different CT planes in native cm."""
    plan = _make_oriented_plan(
        tmp_path, patient_position, (0.25, 0.5, 0.375), _field_with_curvature()
    )
    plan.pinnacle.patient_info["ReferringPhysician"] = ""
    plan.points[0].update(Color="red", ZCoord=2)
    plan.primary_image.image_info = [
        dict(
            plan.primary_image.image_info[0],
            TablePosition=position,
            SeriesUID="1.2.3.9",
            InstanceUID=f"1.2.3.{index}",
        )
        for index, position in enumerate([-2, -1, 1, 2], 10)
    ]
    (tmp_path / "plan.roi").write_text(
        "//  Beginning of ROI: Triangle\n//  Curve 1\nnum_points = 3;\npoints={\n"
        "1 0 1\n0 1 1\n0 0 1\n };  // End of points for curve 1\n}; // End of ROI\n"
    )
    PinnacleExport.export_struct(plan, export_path=tmp_path)
    structure_set = pydicom.dcmread(next(tmp_path.glob("RS.*.dcm")))
    marker, polygon = (
        item.ContourSequence[0] for item in structure_set.ROIContourSequence
    )
    assert marker.ContourImageSequence[0].ReferencedSOPInstanceUID == "1.2.3.13"
    assert polygon.ContourImageSequence[0].ReferencedSOPInstanceUID == "1.2.3.12"
    sign = PINNACLE_TO_DICOM_SIGNS[patient_position][2]
    assert marker.ContourData[-1] == sign * 20
    assert polygon.ContourData[2::3] == [sign * 10] * 3
    assert all(
        "ContourSequence" not in roi for roi in structure_set.StructureSetROISequence
    )


@pytest.mark.parametrize(
    "z, expected",
    [("1.000001", True), ("0.999999", True), ("1.000002", False), ("1.5", False)],
)
def test_contour_image_reference_respects_native_precision(z, expected):
    contour = pydicom.dataset.Dataset()
    info = [{"InstanceUID": "1.2.3", "TablePosition": 1}]
    _set_image_reference(contour, info, z)
    assert ("ContourImageSequence" in contour) == expected


def test_ambiguous_image_reference_is_refused():
    info = [
        {"InstanceUID": "1.2.3", "TablePosition": 1},
        {"InstanceUID": "1.2.4", "TablePosition": 1.000001},
    ]
    with pytest.raises(ValueError, match="Multiple CT planes"):
        _set_image_reference(pydicom.dataset.Dataset(), info, 1)


def _stored_components(path, group, element):
    """Read implicit VR Little Endian values without decoding through pydicom."""
    data = path.read_bytes()
    tag = struct.pack("<HH", group, element)
    # The Frame Increment Pointer also contains the offset vector's tag.
    # Skip this first occurrence, which precedes the actual data element.
    offset = data.index(tag) + 4 if (group, element) == (0x3004, 0x000C) else 0
    components = []
    while (offset := data.find(tag, offset)) != -1:
        (length,) = struct.unpack_from("<I", data, offset + 4)
        offset += 8
        components.extend(data[offset : offset + length].rstrip(b" ").split(b"\\"))
        offset += length
    assert components
    assert all(1 <= len(component) <= 16 for component in components)
    return [float(component) for component in components]


def test_saved_contour_decimal_strings_preserve_point_and_polygon(
    tmp_path, pydicom_behaviour
):
    """In HFS, a native y of 0.57 cm maps to -5.7 mm (PS3.5 Table 6.2-1)."""
    plan = _make_oriented_plan(
        tmp_path, "HFS", (0.25, 0.5, 0.375), _field_with_curvature()
    )
    plan.pinnacle.patient_info["ReferringPhysician"] = ""
    plan.points[0].update(Color="red", XCoord=0.1000004, YCoord=0.57, ZCoord=2)
    plan.primary_image.image_info[0].update(
        TablePosition=1, SeriesUID="1.2.3.9", InstanceUID="1.2.3.10"
    )
    (tmp_path / "plan.roi").write_text(
        "//  Beginning of ROI: Triangle\n//  Curve 1\nnum_points = 3;\npoints={\n"
        "0.1000004 0 1\n0 0.57 1\n0 0 1\n };  // End of points for curve 1\n}; // End of ROI\n"
    )
    PinnacleExport.export_struct(plan, export_path=tmp_path)
    (path,) = tmp_path.glob("RS.*.dcm")
    expected = [1.000004, -5.7, -20, 1.000004, 0, -10, 0, -5.7, -10, 0, 0, -10]
    assert _stored_components(path, 0x3006, 0x0050) == expected
    ds = pydicom.dcmread(path)
    marker, polygon = (item.ContourSequence[0] for item in ds.ROIContourSequence)
    assert list(marker.ContourData) + list(polygon.ContourData) == expected
    assert "ContourImageSequence" not in marker
    assert polygon.ContourImageSequence[0].ReferencedSOPInstanceUID == "1.2.3.10"


def test_saved_feet_first_offsets_fit_decimal_strings(tmp_path, pydicom_behaviour):
    """A 3.2 mm pitch reaches -9.6 mm along the feet-first normal at slice 3."""
    plan = _make_oriented_plan(
        tmp_path, "FFS", (0.25, 0.5, 0.32), _field_with_curvature()
    )
    PinnacleExport.export_dose(plan, export_path=tmp_path)
    (path,) = tmp_path.glob("RD.*.dcm")
    assert _stored_components(path, 0x3004, 0x000C) == [0, -3.2, -6.4, -9.6, -12.8, -16]
    assert _stored_components(path, 0x0020, 0x0032) == [15, -40, -30]
    assert _stored_components(path, 0x0028, 0x0030) == [5, 2.5]
