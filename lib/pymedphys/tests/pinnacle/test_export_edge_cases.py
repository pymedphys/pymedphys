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
from types import SimpleNamespace

from pymedphys._imports import numpy as np
from pymedphys._imports import pydicom, pytest

from pymedphys._pinnacle.pinnacle_exceptions import (
    MissingBeamDoseError,
    MissingCTImageError,
    MissingTrialBeamsError,
)
from pymedphys._pinnacle.rtstruct import find_iso_center
from pymedphys.pinnacle import PinnacleExport, PinnaclePlan

pytestmark = pytest.mark.pydicom

VALID_DOSE = struct.pack(">8f", *([1.0] * 8))
ZERO_DOSE = bytes(32)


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
        points=[{"Name": "point", "XCoord": 0, "YCoord": 0, "ZCoord": 0}],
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


def _control_point(gantry, weight, leaf_cm, jaw_cm=5):
    """Supply a Pinnacle control point with two leaf pairs.

    Every leaf is leaf_cm and every jaw jaw_cm from the central axis, so
    in DICOM its MLCX positions are -10 * leaf_cm mm on the first bank
    and 10 * leaf_cm mm on the second, and each jaw pair is at
    -10 * jaw_cm and 10 * jaw_cm mm.
    """
    return {
        "Gantry": gantry,
        "Collimator": 0,
        "Couch": 0,
        "Weight": weight,
        "LeftJawPosition": jaw_cm,
        "RightJawPosition": jaw_cm,
        "TopJawPosition": jaw_cm,
        "BottomJawPosition": jaw_cm,
        "WedgeContext": {"WedgeName": "No Wedge"},
        "MLCLeafPositions": {"RawData": {"Points[]": ", ".join([str(leaf_cm)] * 4)}},
    }


def _beam(name, isocenter_name, beam_type, control_points):
    """Supply a beam prescribed to its isocentre."""
    return {
        "Name": name,
        "FieldID": name,
        "IsocenterName": isocenter_name,
        "PrescriptionName": "rx",
        "PrescriptionPointName": isocenter_name,
        "MachineNameAndVersion": "Linac: 2026-01-01",
        "MachineEnergyName": "6X",
        "Modality": "Photons",
        "SetBeamType": beam_type,
        "SSD": 95,
        "MonitorUnitInfo": {"PrescriptionDose": 100, "NormalizedDose": 1},
        "CPManager": {
            "CPManagerObject": {
                "NumberOfControlPoints": len(control_points),
                "ControlPointList": control_points,
            }
        },
    }


def _make_rtplan(path, beams):
    """Supply a head first supine plan with two isocentre points.

    For this orientation the Pinnacle point (x, y, z) cm is the DICOM
    point (10x, -10y, -10z) mm, so Iso1 at (1, 2, 3) cm is
    (10, -20, -30) mm and Iso2 at (-4, -5, -6) cm is (-40, 50, 60) mm.
    As for a plan read from Pinnacle files, the plan's own isocentre is
    the last point named like an isocentre, Iso2.
    """
    plan = _make_plan(path, [])
    plan.trial_info["BeamList"] = beams
    plan.machine_info = {
        "Name": "Linac",
        "VersionTimestamp": "2026-01-01",
        "PhotonEnergyList": [
            {
                "Name": "6X",
                "PhysicsData": {"OutputFactor": {"DosePerMuAtCalibration": 0.01}},
            }
        ],
    }
    plan.primary_image.image_header = {"patient_position": "HFS"}
    plan.points = [
        {"Name": "Iso1", "XCoord": 1, "YCoord": 2, "ZCoord": 3},
        {"Name": "Iso2", "XCoord": -4, "YCoord": -5, "ZCoord": -6},
    ]
    plan.convert_point = functools.partial(PinnaclePlan.convert_point, plan)
    find_iso_center(plan)
    return plan


def _export_rtplan(plan, path):
    PinnacleExport.export_plan(plan, export_path=path)
    (rtplan_path,) = path.glob("RP.*.dcm")
    return pydicom.dcmread(rtplan_path)


def _floats(values):
    return None if values is None else [float(value) for value in values]


def _positions(control_point, device_type):
    """Return a control point's positions of one device, or None."""
    for device in control_point.BeamLimitingDevicePositionSequence:
        if device.RTBeamLimitingDeviceType == device_type:
            return _floats(device.LeafJawPositions)
    return None


def _cumulative_weights(beam):
    return [float(cp.CumulativeMetersetWeight) for cp in beam.ControlPointSequence]


def test_export_plan_step_and_shoot_segments(tmp_path):
    """Each segment keeps its own aperture and weight, each beam its isocentre.

    A step and shoot segment is a pair of DICOM control points with its
    aperture, between which the segment's Pinnacle weight is delivered
    (PS3.3 C.8.8.14.5). A value that changes during a beam, such as the
    jaws of the first beam, is given at every control point, and one that
    does not, such as the gantry angle, at the first only.
    """
    plan = _make_rtplan(
        tmp_path,
        [
            _beam(
                "B1",
                "Iso1",
                "Step & Shoot MLC",
                [
                    _control_point(0, 0.3, 1, jaw_cm=2),
                    _control_point(0, 0.7, 2, jaw_cm=3),
                ],
            ),
            _beam(
                "B2",
                "Iso2",
                "Step & Shoot MLC",
                [_control_point(90, 0.6, 3), _control_point(90, 0.4, 4)],
            ),
        ],
    )

    first, second = _export_rtplan(plan, tmp_path).BeamSequence

    assert first.NumberOfControlPoints == 4
    assert _cumulative_weights(first) == pytest.approx([0, 0.3, 0.3, 1])
    assert [_positions(cp, "MLCX") for cp in first.ControlPointSequence] == [
        [-10, -10, 10, 10],
        [-10, -10, 10, 10],
        [-20, -20, 20, 20],
        [-20, -20, 20, 20],
    ]
    for device_type in ("ASYMX", "ASYMY"):
        assert [_positions(cp, device_type) for cp in first.ControlPointSequence] == [
            [-20, 20],
            [-20, 20],
            [-30, 30],
            [-30, 30],
        ]
    assert [cp.get("GantryAngle") for cp in first.ControlPointSequence] == [
        0,
        None,
        None,
        None,
    ]
    assert _floats(first.ControlPointSequence[0].IsocenterPosition) == [10, -20, -30]

    assert second.NumberOfControlPoints == 4
    assert _cumulative_weights(second) == pytest.approx([0, 0.6, 0.6, 1])
    assert [_positions(cp, "MLCX") for cp in second.ControlPointSequence] == [
        [-30, -30, 30, 30],
        [-30, -30, 30, 30],
        [-40, -40, 40, 40],
        [-40, -40, 40, 40],
    ]
    assert [_positions(cp, "ASYMX") for cp in second.ControlPointSequence] == [
        [-50, 50],
        None,
        None,
        None,
    ]
    assert [cp.get("GantryAngle") for cp in second.ControlPointSequence] == [
        90,
        None,
        None,
        None,
    ]
    assert _floats(second.ControlPointSequence[0].IsocenterPosition) == [-40, 50, 60]


def test_export_plan_dynamic_arc_control_points(tmp_path):
    """Each Pinnacle control point of an arc is one DICOM control point.

    The weight of a dynamic beam's Pinnacle control point is the fraction
    of the beam's MU delivered from it to the next one, so the last weight
    is 0 and the cumulative meterset weight of a DICOM control point is the
    sum of the weights before it. The gantry angle changes during the arc,
    so it is given at every control point (PS3.3 C.8.8.14.5).
    """
    plan = _make_rtplan(
        tmp_path,
        [
            _beam(
                "ARC",
                "Iso1",
                "Dynamic Arc",
                [
                    _control_point(181, 0.5, 1),
                    _control_point(270, 0.5, 2),
                    _control_point(359, 0, 3),
                ],
            )
        ],
    )

    (arc,) = _export_rtplan(plan, tmp_path).BeamSequence

    assert arc.NumberOfControlPoints == 3
    assert [cp.get("GantryAngle") for cp in arc.ControlPointSequence] == [
        181,
        270,
        359,
    ]
    assert _cumulative_weights(arc) == pytest.approx([0, 0.5, 1])
    assert [_positions(cp, "MLCX") for cp in arc.ControlPointSequence] == [
        [-10, -10, 10, 10],
        [-20, -20, 20, 20],
        [-30, -30, 30, 30],
    ]
    assert [_positions(cp, "ASYMY") for cp in arc.ControlPointSequence] == [
        [-50, 50],
        None,
        None,
    ]
    assert _floats(arc.ControlPointSequence[0].IsocenterPosition) == [10, -20, -30]


def test_export_plan_static_beam_after_step_and_shoot(tmp_path):
    """A static beam's single control point opens and closes its field."""
    plan = _make_rtplan(
        tmp_path,
        [
            _beam(
                "B1",
                "Iso1",
                "Step & Shoot MLC",
                [_control_point(0, 0.3, 1), _control_point(0, 0.7, 2)],
            ),
            _beam("B2", "Iso1", "Static", [_control_point(45, 1, 2)]),
        ],
    )

    _, static = _export_rtplan(plan, tmp_path).BeamSequence

    assert static.NumberOfControlPoints == 2
    assert _cumulative_weights(static) == pytest.approx([0, 1])
    assert [_positions(cp, "MLCX") for cp in static.ControlPointSequence] == [
        [-20, -20, 20, 20],
        [-20, -20, 20, 20],
    ]
    assert [cp.get("GantryAngle") for cp in static.ControlPointSequence] == [45, None]


def test_export_plan_isocentre_fallbacks(tmp_path):
    """Use the plan's isocentre only for a beam whose isocentre is not a point.

    No beam's prescription point is a point, so each beam's dose is
    specified at its isocentre.
    """
    beams = [
        _beam(name, isocenter_name, "Static", [_control_point(0, 1, 1)])
        for name, isocenter_name in [("B1", "Iso1"), ("B2", "Missing"), ("B3", None)]
    ]
    del beams[2]["IsocenterName"]
    for beam in beams:
        beam["PrescriptionPointName"] = "Missing"
    plan = _make_rtplan(tmp_path, beams)

    rtplan = _export_rtplan(plan, tmp_path)

    expected = [[10, -20, -30], [-40, 50, 60], [-40, 50, 60]]
    assert [
        _floats(beam.ControlPointSequence[0].IsocenterPosition)
        for beam in rtplan.BeamSequence
    ] == expected
    assert [
        _floats(reference.BeamDoseSpecificationPoint)
        for reference in rtplan.FractionGroupSequence[0].ReferencedBeamSequence
    ] == expected
