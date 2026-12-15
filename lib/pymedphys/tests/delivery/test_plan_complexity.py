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

"""Experimental beam area for complete and sparse device positions."""

import sys
from copy import deepcopy

from pymedphys._imports import numpy as np
from pymedphys._imports import pydicom, pytest

import pymedphys
from pymedphys._experimental.plancomplexity.classes import (
    BeamComplexity,
    ModulationComplexity,
)

from .test_to_dicom import _item, _two_control_point_plan
from .test_to_dicom_gantry_assignment import _write_synthetic_rt_plan


def _export(openings, jaws, final_weight=1):
    template = _two_control_point_plan((0, 0), (0, 0))
    beam = template.BeamSequence[0]
    beam.BeamName = "Synthetic"
    beam.FinalCumulativeMetersetWeight = final_weight
    leaves = beam.BeamLimitingDeviceSequence[1]
    leaves.NumberOfLeafJawPairs = 60
    leaves.LeafPositionBoundaries = [
        *range(-200, -100, 10),
        *range(-100, 100, 5),
        *range(100, 201, 10),
    ]
    mlc = np.broadcast_to(np.array(openings)[:, None, None], (3, 60, 2))
    jaw = np.broadcast_to(np.array(jaws)[:, None], (3, 2))
    delivery = pymedphys.Delivery([0, 10, 20], [0] * 3, [0] * 3, mlc, jaw)
    return delivery.to_dicom(template)


@pytest.mark.parametrize("final_weight", [1, 100])
@pytest.mark.parametrize(
    "openings, jaws, moving, expected_area",
    [
        ([10, 20, 30], [100] * 3, ["MLCX"], 60),
        ([10] * 3, [100, 50, 50], ["ASYMY"], 30),
        ([10] * 3, [100] * 3, [], 40),
    ],
)
def test_beam_area_after_sparse_export(
    tmp_path, final_weight, openings, jaws, moving, expected_area
):
    plan = _export(openings, jaws, final_weight)
    _write_synthetic_rt_plan(plan, tmp_path / "sparse.dcm")
    saved = pydicom.dcmread(tmp_path / "sparse.dcm")
    points = saved.BeamSequence[0].ControlPointSequence
    for point in points[1:]:
        assert [
            item.RTBeamLimitingDeviceType
            for item in point.get("BeamLimitingDevicePositionSequence", [])
        ] == moving
    delivery = pymedphys.Delivery.from_dicom(saved)
    np.testing.assert_array_equal(np.asarray(delivery.mlc)[:, 0, 0], openings)
    np.testing.assert_array_equal(np.asarray(delivery.jaw)[:, 0], jaws)

    # Equal MU weights on the two segment starts. With fixed jaws and
    # moving leaves this is (20 * 200 + 40 * 200) / (2 * 100) cm^2.
    assert BeamComplexity(ds=saved).calcBeamComplexity()[0] == {
        "Synthetic": expected_area
    }


def test_device_type_controls_inheritance_independently_of_item_order():
    plan = _export([10, 20, 30], [100] * 3)
    beam = plan.BeamSequence[0]
    first = beam.ControlPointSequence[0].BeamLimitingDevicePositionSequence
    first.reverse()
    beam.BeamLimitingDeviceSequence.append(
        _item(RTBeamLimitingDeviceType="ASYMX", NumberOfLeafJawPairs=1)
    )
    first.append(_item(RTBeamLimitingDeviceType="ASYMX", LeafJawPositions=[-80, 80]))
    metric = BeamComplexity(ds=plan)
    assert metric.calcBeamComplexity()[0] == {"Synthetic": 60}
    np.testing.assert_array_equal(
        metric.jawData["Synthetic"][1][:, 1].astype(float), [-80, 80, -100, 100]
    )


@pytest.mark.parametrize("error", ["duplicate", "missing", "unexpected", "truncated"])
def test_invalid_positions_cannot_reuse_a_previous_measurement(error):
    plan = _export([10, 20, 30], [100] * 3)
    points = plan.BeamSequence[0].ControlPointSequence
    first = points[0].BeamLimitingDevicePositionSequence
    later = points[1].BeamLimitingDevicePositionSequence
    if error == "duplicate":
        later.append(deepcopy(later[0]))
    elif error == "missing":
        del first[0]
    elif error == "unexpected":
        later[0].RTBeamLimitingDeviceType = "MLCY"
    else:
        later[0].LeafJawPositions = [1, 2]
    with pytest.raises(ValueError, match="device"):
        BeamComplexity(ds=plan)


def test_duplicate_beam_names_do_not_overwrite_a_beam():
    plan = _export([10, 20, 30], [100] * 3)
    second = deepcopy(plan.BeamSequence[0])
    second.BeamNumber = 2
    plan.BeamSequence.append(second)
    with pytest.raises(ValueError, match="distinct beam names"):
        BeamComplexity(ds=plan)


def test_reject_a_different_60_pair_leaf_geometry():
    plan = _export([10, 20, 30], [100] * 3)
    # The central 20 pairs cover 50 mm here, not 100 mm.
    plan.BeamSequence[0].BeamLimitingDeviceSequence[1].LeafPositionBoundaries = [
        *range(-110, -40, 5),
        *(i * 2.5 for i in range(-16, 16)),
        *range(40, 111, 5),
    ]
    with pytest.raises(ValueError, match="boundaries"):
        BeamComplexity(ds=plan)


@pytest.mark.parametrize("beam_type", ["STATIC", "DYNAMIC"])
@pytest.mark.parametrize("fraction", [0.25, 0.75])
def test_modulation_includes_the_last_segment(beam_type, fraction):
    plan = _export([10] * 3, [100] * 3)
    beam = plan.BeamSequence[0]
    beam.BeamType = beam_type
    first, middle, _ = beam.ControlPointSequence
    middle.CumulativeMetersetWeight = fraction
    first.BeamLimitingDevicePositionSequence[1].LeafJawPositions = (
        [-9] + [-10] * 59 + [9] + [10] * 59
    )
    # The only step is outside the Y jaws. Both visible banks are
    # straight, and changing the partition cannot change the score.
    assert ModulationComplexity(ds=plan).calcMCS()[0]["Synthetic"] == 1


def test_dynamic_score_uses_both_endpoints_of_both_intervals():
    plan = _export([10, 20, 30], [200] * 3)
    # Straight banks give LSV 1. The three relative areas are 1/3,
    # 2/3 and 1, with equally weighted adjacent endpoint means.
    score = ModulationComplexity(ds=plan).calcMCS()[0]["Synthetic"]
    np.testing.assert_allclose(score, 2 / 3, rtol=sys.float_info.epsilon)


@pytest.mark.parametrize("offset", [-30, 0, 30])
def test_off_axis_rectangle_has_the_same_area_and_modulation(offset):
    plan = _export([10] * 3, [200] * 3)
    first = plan.BeamSequence[0].ControlPointSequence[0]
    first.BeamLimitingDevicePositionSequence[1].LeafJawPositions = [
        offset - 10
    ] * 60 + [offset + 10] * 60
    assert ModulationComplexity(ds=plan).calcMCS()[0]["Synthetic"] == 1
    area, irregularity, modulation = BeamComplexity(ds=plan).calcBeamComplexity()
    assert area["Synthetic"] == 80
    assert modulation["Synthetic"] == 0
    assert irregularity["Synthetic"] == 84**2 / (4 * np.pi * 80)


def test_square_perimeter_includes_both_jaw_edges():
    plan = _export([50] * 3, [50] * 3)
    area, irregularity, _ = BeamComplexity(ds=plan).calcBeamComplexity()
    assert area["Synthetic"] == 100
    assert irregularity["Synthetic"] == 4 / np.pi


def test_clipped_segments_exclude_the_back_of_the_jaws():
    plan = _export([10, 20, 30], [100] * 3)
    beam = plan.BeamSequence[0]
    beam.BeamLimitingDeviceSequence.append(
        _item(RTBeamLimitingDeviceType="X", NumberOfLeafJawPairs=1)
    )
    beam.ControlPointSequence[0].BeamLimitingDevicePositionSequence.append(
        _item(RTBeamLimitingDeviceType="X", LeafJawPositions=[-5, 5])
    )
    area, _, _ = BeamComplexity(ds=plan).calcBeamComplexity()
    assert area["Synthetic"] == 20


@pytest.mark.parametrize("index", [0, 1])
def test_unknown_beam_type_cannot_reuse_another_beams_score(index):
    plan = _export([10, 20, 30], [100] * 3)
    second = deepcopy(_export([10] * 3, [100] * 3).BeamSequence[0])
    second.BeamNumber = 2
    second.BeamName = "Second"
    plan.BeamSequence.append(second)
    # A straight stationary bank gives 1. The first beam gives 2/3.
    assert ModulationComplexity(ds=plan).calcMCS()[0]["Second"] == 1
    plan.BeamSequence[index].BeamType = "OTHER"
    with pytest.raises(ValueError, match="BeamType"):
        ModulationComplexity(ds=plan).calcMCS()


@pytest.mark.parametrize("error", ["truncated", "misordered"])
def test_require_all_control_points_in_order(error):
    plan = _export([10, 20, 30], [100] * 3)
    beam = plan.BeamSequence[0]
    if error == "truncated":
        del beam.ControlPointSequence[1]
    else:
        beam.ControlPointSequence[1].ControlPointIndex = 0
    with pytest.raises(ValueError, match="control point"):
        BeamComplexity(ds=plan)


def test_x_jaw_clipping_cannot_hide_a_crossed_pair():
    plan = _export([10] * 3, [100] * 3)
    beam = plan.BeamSequence[0]
    beam.BeamLimitingDeviceSequence.append(
        _item(RTBeamLimitingDeviceType="X", NumberOfLeafJawPairs=1)
    )
    devices = beam.ControlPointSequence[0].BeamLimitingDevicePositionSequence
    devices.append(_item(RTBeamLimitingDeviceType="X", LeafJawPositions=[-5, 5]))
    # Both positions clip to 5 mm, concealing the reversed bank order.
    devices[1].LeafJawPositions[30] = 15
    with pytest.raises(ValueError, match="Crossed"):
        BeamComplexity(ds=plan)


@pytest.mark.parametrize("reader", [pymedphys.Delivery.from_dicom, BeamComplexity])
@pytest.mark.parametrize("error", ["omitted", "empty", "partial", "static"])
def test_inconsistent_aperture_cannot_be_inherited(reader, error):
    plan = _export([10, 20, 40], [100] * 3)
    beam = plan.BeamSequence[0]
    first, middle, _ = beam.ControlPointSequence
    middle.CumulativeMetersetWeight = 0.25
    # With weights 1/4 and 3/4, segment starts give 10 + 60 cm².
    assert BeamComplexity(ds=plan).calcBeamComplexity()[0]["Synthetic"] == 70
    if error == "omitted":
        del middle.BeamLimitingDevicePositionSequence
    elif error == "empty":
        middle.BeamLimitingDevicePositionSequence = []
    elif error == "partial":
        middle.BeamLimitingDevicePositionSequence = [
            deepcopy(first.BeamLimitingDevicePositionSequence[0])
        ]
    else:
        beam.BeamType = "STATIC"
    with pytest.raises(ValueError, match="moving device|empty|STATIC"):
        if reader is BeamComplexity:
            reader(ds=plan)
        else:
            reader(plan)


def test_static_beam_can_reposition_leaves_on_a_hold():
    plan = _export([10, 20, 20], [100] * 3)
    beam = plan.BeamSequence[0]
    beam.BeamType = "STATIC"
    second = deepcopy(beam.ControlPointSequence[0])
    second.CumulativeMetersetWeight = 0.5
    beam.ControlPointSequence.insert(1, second)
    beam.NumberOfControlPoints = 4
    for index, point in enumerate(beam.ControlPointSequence):
        point.ControlPointIndex = index
    assert pymedphys.Delivery.from_dicom(plan).mu == (0, 10, 10, 20)
    assert BeamComplexity(ds=plan).calcBeamComplexity()[0]["Synthetic"] == 60

    # Movement solely during a hold still requires every MLC position.
    del beam.ControlPointSequence[-1].BeamLimitingDevicePositionSequence
    with pytest.raises(ValueError, match="moving device"):
        pymedphys.Delivery.from_dicom(plan)
    with pytest.raises(ValueError, match="moving device"):
        BeamComplexity(ds=plan)


@pytest.mark.parametrize("implicit", [False, True])
@pytest.mark.parametrize("as_numpy", [False, True])
def test_numeric_storage_preserves_positions_and_motion(tmp_path, implicit, as_numpy):
    path = tmp_path / "plan.dcm"
    original = pydicom.config.use_DS_numpy
    try:
        for openings in ([10, 30, 10], [10, 10, 10]):
            pydicom.config.DS_numpy(False)
            plan = _export(openings, [100] * 3)
            plan.file_meta.TransferSyntaxUID = (
                pydicom.uid.ImplicitVRLittleEndian
                if implicit
                else pydicom.uid.ExplicitVRLittleEndian
            )
            for point in plan.BeamSequence[0].ControlPointSequence:
                point.IsocenterPosition = [0, 0, 0]
                point.SurfaceEntryPoint = [0, -100, 0]
            plan.save_as(path, enforce_file_format=True)
            pydicom.config.DS_numpy(as_numpy)
            saved = pydicom.dcmread(path)
            delivery = pymedphys.Delivery.from_dicom(saved)
            assert tuple(delivery.monitor_units) == (0, 10, 20)
            # Two equal exposures of width 20 and 60 (or 20) mm, height 200 mm.
            expected = 80 if openings[1] == 30 else 40
            assert (
                BeamComplexity(ds=saved).calcBeamComplexity()[0]["Synthetic"]
                == expected
            )
            rebuilt = delivery.to_dicom(saved)
            first = rebuilt.BeamSequence[0].ControlPointSequence[0]
            np.testing.assert_array_equal(first.SurfaceEntryPoint, [0, -100, 0])
            beam = saved.BeamSequence[0]
            if openings[1] == 30:
                beam.BeamType = "STATIC"
                with pytest.raises(ValueError, match="STATIC"):
                    pymedphys.Delivery.from_dicom(saved)
                beam.BeamType = "DYNAMIC"
                del beam.ControlPointSequence[-1].BeamLimitingDevicePositionSequence
                with pytest.raises(ValueError, match="moving device"):
                    pymedphys.Delivery.from_dicom(saved)
    finally:
        pydicom.config.DS_numpy(original)


@pytest.mark.parametrize("implicit", [False, True])
@pytest.mark.parametrize("mode", ["default", "decimal", "numpy"])
@pytest.mark.parametrize(
    "middle, final",
    [
        ("7e-324", "1e-323"),
        ("2.1e-308", "3e-308"),  # Only the middle weight is subnormal.
        ("7e-308", "1e-307"),
        ("0.7", "1"),
        ("7", "10"),
    ],
)
def test_weight_scale_preserves_exposure_and_area(
    tmp_path, implicit, mode, middle, final
):
    plan = _export([10, 30, 30], [100] * 3)
    plan.file_meta.TransferSyntaxUID = (
        pydicom.uid.ImplicitVRLittleEndian
        if implicit
        else pydicom.uid.ExplicitVRLittleEndian
    )
    plan.FractionGroupSequence[0].ReferencedBeamSequence[0].BeamMeterset = 100
    beam = plan.BeamSequence[0]
    beam.FinalCumulativeMetersetWeight = final
    beam.ControlPointSequence[1].CumulativeMetersetWeight = middle
    beam.ControlPointSequence[2].CumulativeMetersetWeight = final
    path = tmp_path / "weighted.dcm"
    plan.save_as(path, enforce_file_format=True)
    assert middle.encode() in path.read_bytes()

    original_numpy = pydicom.config.use_DS_numpy
    original_decimal = pydicom.config.use_DS_decimal
    try:
        pydicom.config.DS_numpy(False)
        pydicom.config.DS_decimal(mode == "decimal")
        pydicom.config.DS_numpy(mode == "numpy")
        saved = pydicom.dcmread(path)
        if final == "1e-323":
            # Binary64 rounds 7e-324 / 1e-323 to a ratio of 1/2.
            with pytest.raises(ValueError, match="Final Cumulative Meterset Weight"):
                pymedphys.Delivery.from_dicom(saved)
            with pytest.raises(ValueError, match="Final Cumulative Meterset Weight"):
                BeamComplexity(ds=saved)
            return

        delivery = pymedphys.Delivery.from_dicom(saved)
        np.testing.assert_allclose(delivery.mu, [0, 70, 100], rtol=0, atol=1e-12)
        # At +20 mm the cell sees half of 70 MU, then all of 30 MU.
        grid = delivery.metersetmap_grid(
            leaf_pair_widths=[10] * 10 + [5] * 40 + [10] * 10
        )
        assert grid.sel(jaw=0.5, mlc=20).values.item() == pytest.approx(65, abs=1e-12)
        # Segment starts give 0.7 * 40 + 0.3 * 120 cm².
        area = BeamComplexity(ds=saved).calcBeamComplexity()[0]["Synthetic"]
        assert area == pytest.approx(64, abs=1e-12)
    finally:
        pydicom.config.DS_numpy(False)
        pydicom.config.DS_decimal(original_decimal)
        pydicom.config.DS_numpy(original_numpy)


@pytest.mark.parametrize("implicit", [False, True])
def test_missing_middle_point_cannot_erase_the_aperture_sweep(tmp_path, implicit):
    plan = _export([10, 30, 10], [100] * 3)
    plan.file_meta.TransferSyntaxUID = (
        pydicom.uid.ImplicitVRLittleEndian
        if implicit
        else pydicom.uid.ExplicitVRLittleEndian
    )
    path = tmp_path / "sweep.dcm"
    plan.save_as(path, enforce_file_format=True)
    complete = pymedphys.Delivery.from_dicom(path)
    # In a linear sweep the cell at +20 mm is exposed for half of each
    # 10 MU interval. Both surviving endpoints alone would close it.
    grid = complete.metersetmap_grid(leaf_pair_widths=[10] * 10 + [5] * 40 + [10] * 10)
    assert grid.sel(jaw=0.5, mlc=20).values.item() == pytest.approx(10, abs=1e-12)
    del plan.BeamSequence[0].ControlPointSequence[1]
    plan.save_as(path, enforce_file_format=True)
    with pytest.raises(ValueError, match="control point"):
        pymedphys.Delivery.from_dicom(path)
    with pytest.raises(ValueError, match="control point"):
        complete.to_dicom(pydicom.dcmread(path))
    with pytest.raises(ValueError, match="control point"):
        BeamComplexity(ds=pydicom.dcmread(path))


@pytest.mark.parametrize(
    "error",
    [
        "short",
        "count",
        "missing count",
        "missing index",
        "duplicate",
        "gap",
        "reordered",
        "start",
    ],
)
def test_control_point_structure_precedes_inheritance(error):
    plan = _export([10, 30, 10], [100] * 3)
    beam = plan.BeamSequence[0]
    points = beam.ControlPointSequence
    if error == "short":
        del points[1:]
        beam.NumberOfControlPoints = 1
    elif error == "count":
        beam.NumberOfControlPoints = 2
    elif error == "missing count":
        del beam.NumberOfControlPoints
    elif error == "missing index":
        del points[1].ControlPointIndex
    elif error == "reordered":
        points[1].ControlPointIndex, points[2].ControlPointIndex = 2, 1
    elif error == "start":
        points[0].ControlPointIndex = 1
    else:
        points[1].ControlPointIndex = 0 if error == "duplicate" else 3
    with pytest.raises(ValueError, match="control point"):
        pymedphys.Delivery.from_dicom(plan)
    with pytest.raises(ValueError, match="control point"):
        BeamComplexity(ds=plan)
