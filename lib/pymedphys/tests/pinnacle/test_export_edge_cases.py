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

import functools
import logging
import struct
from copy import deepcopy
from pathlib import Path
from types import MethodType, SimpleNamespace

from pymedphys._imports import numpy as np
from pymedphys._imports import pydicom, pytest, scipy

from pymedphys._pinnacle import pinnacle_image, rtstruct
from pymedphys._pinnacle.pinnacle_exceptions import (
    MissingBeamDoseError,
    MissingCTImageError,
    MissingTrialBeamsError,
)
from pymedphys._pinnacle.pinnacle_plan import PinnaclePlan
from pymedphys._pinnacle.rtstruct import _set_image_reference
from pymedphys.dicom import zyx_and_dose_from_dataset
from pymedphys.pinnacle import PinnacleExport, PinnacleImage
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


@pytest.mark.parametrize("second_cgy, expected_gy", [(50, 3), (0, 2)])
def test_two_fraction_plan_dose(tmp_path, second_cgy, expected_gy):
    """Two fractions of 100 + 50 cGy give 3 Gy. Only a prescribed zero
    with a verifiable normalisation grid reduces the total to 2 Gy.
    """
    plan = _make_plan(tmp_path, [VALID_DOSE, VALID_DOSE])
    plan.trial_info["PrescriptionList"][0]["NumberOfFractions"] = 2
    plan.trial_info["BeamList"][1]["MonitorUnitInfo"]["PrescriptionDose"] = second_cgy

    PinnacleExport.export_dose(plan, tmp_path)

    dose = pydicom.dcmread(next(tmp_path.glob("RD.*.dcm")))
    assert dose.DoseSummationType == "PLAN"
    np.testing.assert_array_equal(dose.pixel_array * dose.DoseGridScaling, expected_gy)


@pytest.mark.parametrize(
    "payloads",
    [
        [b""],
        [ZERO_DOSE],
        [b"", ZERO_DOSE],
        [b"", VALID_DOSE],
        [VALID_DOSE, b""],
        [ZERO_DOSE, VALID_DOSE],
        [VALID_DOSE, ZERO_DOSE],
        [VALID_DOSE, b"\0"],
        [b"", VALID_DOSE, ZERO_DOSE, VALID_DOSE, b""],
    ],
)
def test_export_dose_rejects_unverified_beam(tmp_path, payloads):
    plan = _make_plan(tmp_path, payloads)
    plan.trial_info["PrescriptionList"][0]["NumberOfFractions"] = 2
    if len(payloads) == 2:
        plan.trial_info["BeamList"][1]["MonitorUnitInfo"]["PrescriptionDose"] = 50

    with pytest.raises(MissingBeamDoseError, match="empty or zero-filled"):
        PinnacleExport.export_dose(plan, export_path=tmp_path)

    assert not list(tmp_path.glob("*.dcm"))


@pytest.mark.parametrize(
    "second_grid, reason",
    [
        (VALID_DOSE[:-1], "Binary dose size"),
        (struct.pack(">8f", *([-0.0] * 8)), "prescription point must be positive"),
    ],
)
def test_invalid_grid_with_nonzero_bytes_aborts_plan_dose(
    tmp_path, second_grid, reason
):
    plan = _make_plan(tmp_path, [VALID_DOSE, second_grid])
    with pytest.raises(ValueError, match=reason):
        PinnacleExport.export_dose(plan, tmp_path)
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


@pytest.mark.usefixtures("pydicom_behaviour")
def test_saved_contour_decimal_strings_preserve_point_and_polygon(tmp_path):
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


@pytest.mark.usefixtures("pydicom_behaviour")
def test_saved_feet_first_offsets_fit_decimal_strings(tmp_path):
    """A 3.2 mm pitch reaches -9.6 mm along the feet-first normal at slice 3."""
    plan = _make_oriented_plan(
        tmp_path, "FFS", (0.25, 0.5, 0.32), _field_with_curvature()
    )
    PinnacleExport.export_dose(plan, export_path=tmp_path)
    (path,) = tmp_path.glob("RD.*.dcm")
    assert _stored_components(path, 0x3004, 0x000C) == [0, -3.2, -6.4, -9.6, -12.8, -16]
    assert _stored_components(path, 0x0020, 0x0032) == [15, -40, -30]
    assert _stored_components(path, 0x0028, 0x0030) == [5, 2.5]


def _two_trials(path, monkeypatch, orientation="Head First"):
    """Build two trials in one study with distinct dose and plan instances."""
    source = _make_plan(path, [VALID_DOSE])
    source.pinnacle.logger = source.logger
    source.primary_image.image_header = {"patient_position": "HFS"}
    source.primary_image.image["ImageSetID"] = 1
    source.plan_info["PrimaryCTImageSetID"] = 1
    source.pinnacle.images = [source.primary_image]
    source.primary_image.image_info[0].update(
        TablePosition=0, SeriesUID="1.2.3.9", InstanceUID="1.2.3.10"
    )
    plan = PinnaclePlan(source.pinnacle, path, source.plan_info)
    files = {
        "plan.Points": source.points,
        "plan.PatientSetup": {"Position": "supine", "Orientation": orientation},
        "plan.Trial": [deepcopy(source.trial_info), deepcopy(source.trial_info)],
    }
    monkeypatch.setattr(
        "pymedphys._pinnacle.pinnacle_plan.pinn_to_dict",
        lambda name: files[Path(name).name],
    )
    for number, trial in enumerate(files["plan.Trial"], 1):
        trial["Name"] = f"Trial_{number}"
        trial["BeamList"][0]["MonitorUnitInfo"]["PrescriptionDose"] = 100 * number
    plan.active_trial = "Trial_1"
    return plan


def test_trial_instances_and_references_follow_active_trial(tmp_path, monkeypatch):
    plan = _two_trials(tmp_path, monkeypatch)
    ids = []
    for i in (1, 2):
        plan.active_trial = f"Trial_{i}"
        ids.append((plan.plan_inst_uid, plan.dose_inst_uid, plan.struct_inst_uid))
        PinnacleExport.export_dose(plan, tmp_path)
        dose = pydicom.dcmread(tmp_path / f"RD.{plan.dose_inst_uid}.dcm")
        np.testing.assert_allclose(
            dose.pixel_array * dose.DoseGridScaling,
            i,
            atol=dose.DoseGridScaling / 2,
            rtol=0,
        )
        assert dose.ReferencedRTPlanSequence[0].ReferencedSOPInstanceUID == ids[-1][0]
        assert (
            dose.SOPInstanceUID
            == dose.file_meta.MediaStorageSOPInstanceUID
            == ids[-1][1]
        )
        assert dose.SeriesInstanceUID not in ids[-1]
    assert len(set(ids[0] + ids[1])) == 6
    assert len(list(tmp_path.glob("RD.*.dcm"))) == 2
    plan.active_trial = "Trial_1"
    assert (plan.plan_inst_uid, plan.dose_inst_uid, plan.struct_inst_uid) == ids[0]


def test_changing_uid_prefix_updates_every_reference(tmp_path, monkeypatch):
    plan = _two_trials(tmp_path, monkeypatch)
    before = plan.plan_inst_uid
    plan.uid_prefix = "1.2.3.4."
    assert plan.plan_inst_uid != before
    assert all(
        uid.startswith(plan.uid_prefix)
        for uid in (plan.plan_inst_uid, plan.dose_inst_uid, plan.struct_inst_uid)
    )
    with pytest.raises(ValueError, match="prefix"):
        plan.uid_prefix = "not-a-uid."


@pytest.mark.parametrize(
    "exporter",
    [
        PinnacleExport.export_plan,
        PinnacleExport.export_dose,
        PinnacleExport.export_struct,
    ],
)
def test_reject_conflicting_image_and_patient_setup(tmp_path, exporter, monkeypatch):
    plan = _two_trials(tmp_path, monkeypatch, "Feet First")
    with pytest.raises(ValueError, match="position"):
        exporter(plan, tmp_path)
    assert not list(tmp_path.glob("*.dcm"))


def test_standalone_dose_warns_about_missing_plan(tmp_path, caplog):
    plan = _make_plan(tmp_path, [VALID_DOSE])
    PinnacleExport.export_dose(plan, tmp_path)
    assert "Missing referenced RT Plan" in caplog.text
    assert plan.plan_inst_uid not in caplog.text
    assert len(list(tmp_path.glob("RD.*.dcm"))) == 1


def test_existing_mismatched_plan_cannot_be_linked_to_dose(tmp_path):
    plan = _make_plan(tmp_path, [VALID_DOSE])
    wrong = pydicom.dataset.Dataset()
    wrong.file_meta = pydicom.dataset.FileMetaDataset()
    wrong.file_meta.TransferSyntaxUID = pydicom.uid.ExplicitVRLittleEndian
    wrong.SOPClassUID = pydicom.uid.RTPlanStorage
    wrong.SOPInstanceUID = "1.2.3.99"
    wrong.save_as(tmp_path / f"RP.{plan.plan_inst_uid}.dcm", enforce_file_format=True)
    with pytest.raises(ValueError, match="RT Plan identity"):
        PinnacleExport.export_dose(plan, tmp_path)
    assert not list(tmp_path.glob("RD.*.dcm"))


def _static_plan(path):
    """An open 10 cm field with 1 cGy/MU at the prescription point."""
    plan = _make_plan(path, [VALID_DOSE])
    plan.machine_info.update(
        Name="Synthetic",
        VersionTimestamp="version",
        MonitorUnitDecimalPlaces=1,
        SAD=100,
        PhotonEnergyList=[
            {
                "Name": "6 MV",
                "Value": 6,
                "PhysicsData": {"OutputFactor": {"DosePerMuAtCalibration": 1}},
            }
        ],
    )
    point = {
        "Weight": 1,
        "WedgeContext": {"WedgeName": "No Wedge"},
        "LeftJawPosition": 5,
        "RightJawPosition": 5,
        "TopJawPosition": 5,
        "BottomJawPosition": 5,
        "Gantry": 90,
        "Collimator": 0,
        "Couch": 0,
    }
    beam = plan.trial_info["BeamList"][0]
    beam.update(
        FieldID="1",
        IsocenterName="point",
        Modality="Photons",
        MachineNameAndVersion="Synthetic: version",
        MachineEnergyName="6 MV",
        SetBeamType="Static",
        UseMLC=0,
        DynamicBlocks=0,
        Compensator={"IsValid": 0},
        RelyOnBolusNames="",
        CPManager={"NumberOfControlPoints": 1, "ControlPointList": [point]},
        MonitorUnitsValid=1,
        MonitorUnitsApproximate=0,
        UsePoiForPrescriptionPoint=1,
        SpecifyDosePerMuAtPrescriptionPoint=0,
        SSD=90,
        SSDValid=1,
        DoseRate=500,
    )
    beam["MonitorUnitInfo"]["NormalizedDose"] = 1
    return plan


@pytest.mark.usefixtures("pydicom_behaviour")
def test_generated_rt_file_headers(tmp_path):
    """Inspect the actual Part 10 group length and version bytes (PS3.10 §7)."""
    plan = _static_plan(tmp_path)
    plan.primary_image.image_header = {"patient_position": "HFS"}
    plan.primary_image.image_info[0].update(
        TablePosition=0.5, SeriesUID="1.2.3.9", InstanceUID="1.2.3.10"
    )
    plan.points[0]["Color"] = "red"
    plan.convert_point = MethodType(PinnaclePlan.convert_point, plan)
    plan.pinnacle.patient_info["ReferringPhysician"] = ""
    (tmp_path / "plan.roi").write_text("")
    PinnacleExport.export_struct(plan, tmp_path)
    PinnacleExport.export_plan(plan, tmp_path)
    PinnacleExport.export_dose(plan, tmp_path)

    for prefix in ("RS", "RP", "RD"):
        (path,) = tmp_path.glob(f"{prefix}.*.dcm")
        data = path.read_bytes()
        assert data[128:132] == b"DICM"
        assert data[132:140] == struct.pack("<HH2sH", 2, 0, b"UL", 4)
        (length,) = struct.unpack_from("<I", data, 140)
        assert data[144:158] == struct.pack("<HH2sHI2s", 2, 1, b"OB", 0, 2, b"\x00\x01")
        # Group length counts from the end of (0002,0000) to the first
        # dataset element, which is in group 0008 for these three objects.
        assert struct.unpack_from("<H", data, 144 + length) == (8,)
        ds = pydicom.dcmread(path)
        assert ds.file_meta.MediaStorageSOPInstanceUID == ds.SOPInstanceUID
        assert ds.file_meta.MediaStorageSOPClassUID == ds.SOPClassUID


def test_static_open_plan_with_valid_calibration(tmp_path):
    plan = _static_plan(tmp_path)
    PinnacleExport.export_plan(plan, tmp_path)
    rp = pydicom.dcmread(next(tmp_path.glob("RP.*.dcm")))
    beam = rp.FractionGroupSequence[0].ReferencedBeamSequence[0]
    PinnacleExport.export_dose(plan, tmp_path)
    rd = pydicom.dcmread(next(tmp_path.glob("RD.*.dcm")))
    for dataset in (rp, rd):
        assert "ReferringPhysicianName" in dataset
        assert "SeriesNumber" in dataset
    assert "BeamDoseSpecificationPoint" not in beam
    assert "ReferencedDoseReferenceUID" not in beam
    assert beam.BeamDose == 1
    assert beam.BeamMeterset == 100
    assert rp.ApprovalStatus == "UNAPPROVED"
    first, last = rp.BeamSequence[0].ControlPointSequence
    assert [first.CumulativeMetersetWeight, last.CumulativeMetersetWeight] == [0, 1]
    assert list(first.IsocenterPosition) == [5, -5, -5]
    assert [
        list(x.LeafJawPositions) for x in first.BeamLimitingDevicePositionSequence
    ] == [[-50, 50], [-50, 50]]
    assert rp.SeriesInstanceUID != rp.SOPInstanceUID
    assert all("ReferencedDoseReferenceSequence" not in p for p in (first, last))


@pytest.mark.parametrize("invalid", [0, -1, None, float("inf"), float("nan")])
def test_invalid_machine_dose_per_mu_aborts_before_export(tmp_path, invalid):
    plan = _static_plan(tmp_path)
    energy = plan.machine_info["PhotonEnergyList"][0]
    energy["PhysicsData"]["OutputFactor"]["DosePerMuAtCalibration"] = invalid
    with pytest.raises(ValueError, match="machine calibration"):
        PinnacleExport.export_plan(plan, tmp_path)
    assert not list(tmp_path.glob("RP.*.dcm"))


@pytest.mark.parametrize(
    "failure", ["unknown", "duplicate", "output", "machine", "normalisation"]
)
def test_missing_or_ambiguous_machine_calibration(tmp_path, failure):
    plan = _static_plan(tmp_path)
    energies = plan.machine_info["PhotonEnergyList"]
    if failure == "unknown":
        energies[0]["Name"] = "another energy"
    elif failure == "duplicate":
        energies.append(deepcopy(energies[0]))
    elif failure == "output":
        del energies[0]["PhysicsData"]["OutputFactor"]
    elif failure == "normalisation":
        plan.trial_info["BeamList"][0]["MonitorUnitInfo"]["NormalizedDose"] = 0
    else:
        plan.machine_info.clear()
    with pytest.raises(ValueError, match="machine calibration"):
        PinnacleExport.export_plan(plan, tmp_path)
    assert not list(tmp_path.glob("RP.*.dcm"))


@pytest.mark.parametrize(
    "failure", ["missing grid", "unequal jaws", "wedge", "MLC", "arc", "point"]
)
def test_refuse_unsupported_plan_geometry_and_incomplete_input(tmp_path, failure):
    plan = _static_plan(tmp_path)
    beam = plan.trial_info["BeamList"][0]
    cp = beam["CPManager"]["ControlPointList"][0]
    if failure == "missing grid":
        beam["DoseVolume"] = "007"
    elif failure == "unequal jaws":
        cp["LeftJawPosition"] = 1
    elif failure == "wedge":
        cp["WedgeContext"]["WedgeName"] = "EDW"
    elif failure == "MLC":
        beam["UseMLC"] = 1
    elif failure == "arc":
        beam["SetBeamType"] = "Dynamic Arc"
    else:
        beam["IsocenterName"] = "missing"
    with pytest.raises(ValueError):
        PinnacleExport.export_plan(plan, tmp_path)
    assert not list(tmp_path.glob("RP.*.dcm"))


def test_generated_instances_follow_trial_content_dose_files_and_filter(
    tmp_path, monkeypatch
):
    plan = _two_trials(tmp_path, monkeypatch)

    def identifiers():
        return plan.struct_inst_uid, plan.plan_inst_uid, plan.dose_inst_uid

    original = identifiers()
    PinnacleExport.export_dose(plan, tmp_path)
    assert identifiers() == original
    plan.trial_info["BeamList"][0]["MonitorUnitInfo"]["PrescriptionDose"] = 200
    PinnacleExport.export_dose(plan, tmp_path)
    revised = identifiers()
    assert set(revised).isdisjoint(original)
    (tmp_path / "plan.Trial.binary.001").write_bytes(struct.pack(">8f", *range(1, 9)))
    PinnacleExport.export_dose(plan, tmp_path)
    grid_change = identifiers()
    assert set(grid_change).isdisjoint(revised)
    plan.prepare_export("exclude")
    filtered = identifiers()
    assert set(filtered).isdisjoint(grid_change)
    PinnacleExport.export_dose(plan, tmp_path)
    assert identifiers() == filtered
    dose = pydicom.dcmread(tmp_path / f"RD.{filtered[2]}.dcm")
    assert dose.ReferencedRTPlanSequence[0].ReferencedSOPInstanceUID == filtered[1]
    plan.primary_image.image_info[0]["SeriesUID"] = "1.2.3.99"
    plan.prepare_export()
    assert set(identifiers()).isdisjoint(filtered)


@pytest.mark.parametrize(
    "key", ["StudyInstanceUID", "FrameUID", "SeriesUID", "InstanceUID"]
)
@pytest.mark.parametrize(
    "writer", [PinnacleExport.export_plan, PinnacleExport.export_dose]
)
def test_invalid_image_uid_cannot_be_inherited(tmp_path, key, writer):
    plan = _static_plan(tmp_path)
    plan.primary_image.image_info[0][key] = "1.02.4"
    with pytest.raises(ValueError, match=key):
        writer(plan, tmp_path)
    assert not list(tmp_path.glob("*.dcm"))


@pytest.mark.parametrize(
    "label, expected",
    [("Unknown", ""), ("Other", "O"), ("", ""), ("Female", "F"), ("M", "M")],
)
def test_read_back_study_attributes(tmp_path, label, expected):
    plan = _static_plan(tmp_path)
    plan.pinnacle.patient_info["Gender"] = label
    PinnacleExport.export_plan(plan, tmp_path)
    PinnacleExport.export_dose(plan, tmp_path)
    for path in tmp_path.glob("*.dcm"):
        ds = pydicom.dcmread(path)
        assert ds.PatientSex == expected
        assert ds.OperatorsName == ""
        assert ds.SeriesNumber is None


def test_ssd_must_be_verified_before_plan_export(tmp_path):
    plan = _static_plan(tmp_path)
    plan.trial_info["BeamList"][0]["SSDValid"] = 0
    with pytest.raises(ValueError, match="source distance"):
        PinnacleExport.export_plan(plan, tmp_path)


def test_revised_point_cannot_reuse_instance_uids(tmp_path, monkeypatch):
    plan = _two_trials(tmp_path, monkeypatch)
    before = {plan.struct_inst_uid, plan.plan_inst_uid, plan.dose_inst_uid}
    plan.points[0]["XCoord"] = 1.0
    PinnacleExport.export_dose(plan, tmp_path)
    assert before.isdisjoint(
        {plan.struct_inst_uid, plan.plan_inst_uid, plan.dose_inst_uid}
    )


@pytest.fixture
def utf8_default_open(monkeypatch):
    """Make UTF-8 the default encoding of the Pinnacle readers' ``open``.

    ``open`` without an encoding uses the locale's, which is UTF-8 on Linux
    and macOS but usually code page 1252 on Windows, where every Latin-1
    letter decodes as in ISO 8859-1. A UTF-8 default makes the tests below
    fail without an explicit encoding on every platform. An encoding given
    in the call takes precedence over this default.
    """
    utf8_open = functools.partial(open, encoding="utf-8")
    for module in (pinnacle_image, rtstruct):
        monkeypatch.setattr(module, "open", utf8_open, raising=False)


@pytest.mark.usefixtures("utf8_default_open")
def test_image_header_is_read_as_latin_1(tmp_path):
    """Read the image header as ISO 8859-1 (Latin-1), whatever the default encoding.

    The exporter reads Pinnacle's other text files as ISO 8859-1, the
    character set that its DICOM files declare (ISO_IR 100). Decoded with
    the locale's encoding instead, these letters cannot be read where that
    encoding is UTF-8, as on Linux and macOS, and the image, RTSTRUCT,
    RTPLAN and RTDOSE exports read this header. Byte 0x81, which code page
    1252 cannot decode, is the control character U+0081 in ISO 8859-1.
    """
    header = "patient_position : HFS\ndb_name : Synthétique^Zoë\x81\n"
    (tmp_path / "ImageSet_0.header").write_bytes(header.encode("iso-8859-1"))
    pinnacle = SimpleNamespace(logger=logging.getLogger(__name__))

    image = PinnacleImage(pinnacle, str(tmp_path), {"ImageSetID": 0})

    assert image.image_header == {
        "patient_position": "HFS",
        "db_name": "Synthétique^Zoë\x81",
    }


def test_image_header_logs_file_names_not_paths(tmp_path, caplog):
    """Give the image header's file name in the log, not its path.

    The folders above a Pinnacle file can identify the patient.
    """
    caplog.set_level(logging.DEBUG, logger=__name__)
    folder = tmp_path / "source"
    folder.mkdir()
    (folder / "ImageSet_0.header").write_bytes(b"patient_position : HFS\n")
    pinnacle = SimpleNamespace(logger=logging.getLogger(__name__))

    assert PinnacleImage(pinnacle, str(folder), {"ImageSetID": 1}).image_header is None
    assert PinnacleImage(pinnacle, str(folder), {"ImageSetID": 0}).image_header == {
        "patient_position": "HFS"
    }

    assert [r.getMessage() for r in caplog.records if r.name == __name__] == [
        "ImageHeader file doesn't exist: ImageSet_1.header",
        "Reading image data from: ImageSet_0.header",
    ]


def _export_struct(path, roi_names, skip_pattern="^$", points=(), color="red"):
    """Export an RTSTRUCT from an ISO 8859-1 plan.roi with one triangle per ROI.

    plan.roi is written to ``path / "source"`` and the RTSTRUCT to
    ``path / "export"``. The plan is the synthetic dose plan above, with
    the fields that ``convert_struct`` needs (``ReferringPhysician``,
    ``TablePosition``, ``SeriesUID``, ``InstanceUID`` and a header with
    ``patient_position``), the given points of interest, and the given
    colour for every ROI.
    """
    source, export = path / "source", path / "export"
    source.mkdir()
    export.mkdir()
    roi_file = "".join(
        f"//  Beginning of ROI: {roi_name}\n"
        "roi={\n"
        "  roiinterpretedtype: ORGAN\n"
        f"  color: {color}\n"
        "//  Curve 1 of 1\n"
        "  curve={\n"
        "    num_points =  3;\n"
        "    points={\n"
        "0 0 0\n"
        "1 0 0\n"
        "1 1 0\n"
        "    };  // End of points for curve 1\n"
        "  }; // End of curve 1\n"
        "}; // End of ROI\n"
        for roi_name in roi_names
    )
    (source / "plan.roi").write_bytes(roi_file.encode("iso-8859-1"))
    plan = _make_plan(source, [])
    plan.convert_point = MethodType(PinnaclePlan.convert_point, plan)
    plan.points = list(points)
    plan.pinnacle.patient_info["ReferringPhysician"] = ""
    plan.primary_image.image_header = {"patient_position": "HFS"}
    plan.primary_image.image_info[0].update(
        TablePosition=0, SeriesUID="1.2.3.9", InstanceUID="1.2.3.10"
    )

    PinnacleExport.export_struct(plan, export_path=export, skip_pattern=skip_pattern)

    (struct_file,) = export.glob("RS.*.dcm")
    return pydicom.dcmread(struct_file)


def _roi_warnings(caplog):
    """Account for the original-image warning once and return every other warning."""
    warnings = [
        (record.levelno, record.getMessage())
        for record in caplog.records
        if record.name == __name__ and record.levelno >= logging.WARNING
    ]
    image_warning = (
        logging.WARNING,
        "The RT Structure Set references original DICOM images. Verify "
        "that every referenced instance is available before using the set.",
    )
    assert warnings.count(image_warning) == 1
    warnings.remove(image_warning)
    return warnings


@pytest.mark.usefixtures("utf8_default_open")
@pytest.mark.parametrize(
    "roi_name, exported_name",
    [
        pytest.param("Cord\x92s \x81\x9f", "Cord?s ??", id="inside"),
        pytest.param("Cord\x85", "Cord?", id="trailing-0x85"),
    ],
)
def test_struct_export_replaces_control_codes_in_roi_names(
    tmp_path, caplog, roi_name, exported_name
):
    """Export each byte from 0x80 to 0x9F in an ROI name as ``?``, with a warning.

    ISO 8859-1 reads these bytes as control codes, which an ROI Name, a
    Long String (LO), cannot contain. Code page 1252 reads 0x85, 0x92 and
    0x9F as punctuation and a letter that ISO_IR 100 cannot encode, and
    cannot decode 0x81. ``str.rstrip`` removes U+0085 as whitespace, so the
    trailing 0x85 shows that the name is stripped after the replacement.
    The warning gives the ROI's position in plan.roi and its ROI Number,
    which differ because a point of interest comes first.
    """
    caplog.set_level(logging.WARNING, logger=__name__)
    point = {"Name": "Iso", "Color": "red", "XCoord": 0, "YCoord": 0, "ZCoord": 0}

    structure_set = _export_struct(tmp_path, [roi_name], points=[point])

    assert structure_set.StructureSetROISequence[1].ROIName == exported_name
    assert _roi_warnings(caplog) == [
        (
            logging.WARNING,
            "The name of ROI 1 in plan.roi (ROI Number 2) contains bytes from 0x80 "
            "to 0x9F, which ISO 8859-1 reads as control codes. Each is exported as '?'",
        )
    ]


@pytest.mark.usefixtures("utf8_default_open")
def test_struct_export_logs_roi_positions_instead_of_names(tmp_path, caplog):
    """Identify each ROI in the export's log by its position in plan.roi.

    The log must not contain the names of the ROIs in plan.roi, other
    values from plan.roi, the skip pattern, which names an ROI here, or the
    source path, whether an ROI is exported or skipped. A point of interest
    comes first, so an ROI's position and its ROI Number differ. The skip
    pattern sees the name as exported, with ``?`` for byte 0x92, and the
    skipped ROI gives no warning.
    """
    caplog.set_level(logging.DEBUG, logger=__name__)
    roi_names = ["Moelle épinière", "Skipped Zoë", "Cord\x92s"]
    point = {"Name": "Iso", "Color": "red", "XCoord": 0, "YCoord": 0, "ZCoord": 0}

    structure_set = _export_struct(
        tmp_path,
        roi_names,
        skip_pattern=r"^(Skipped Zoë|Cord[?]s)$",
        points=[point],
        color="unlisted",
    )

    assert structure_set.SpecificCharacterSet == "ISO_IR 100"
    assert [roi.ROINumber for roi in structure_set.StructureSetROISequence] == [1, 2]
    assert [roi.ReferencedROINumber for roi in structure_set.ROIContourSequence] == [
        1,
        2,
    ]
    assert [
        roi.ReferencedROINumber for roi in structure_set.RTROIObservationsSequence
    ] == [1, 2]
    assert [roi.ROIName for roi in structure_set.StructureSetROISequence] == [
        "Iso",
        "Moelle épinière",
    ]
    records = [r for r in caplog.records if r.name == __name__]
    messages = [r.getMessage() for r in records]
    assert "Exporting ROI 1 in plan.roi as ROI Number 2" in messages
    assert "Skipping ROI 2 in plan.roi: its name matches the skip pattern" in messages
    assert "Skipping ROI 3 in plan.roi: its name matches the skip pattern" in messages
    colour_messages = [m for m in messages if m.startswith("The colour of ROI 1 ")]
    assert len(colour_messages) == 1
    assert colour_messages[0].startswith(
        "The colour of ROI 1 in plan.roi is unknown. Assigning "
    )
    assert not _roi_warnings(caplog)
    forbidden = [*roi_names, "Cord?s", "Cord[?]", "unlisted", str(tmp_path / "source")]
    assert not [m for m in messages if any(value in m for value in forbidden)]
