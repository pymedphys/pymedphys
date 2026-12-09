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

# pylint: disable = too-many-lines
# One module holds the synthetic plan helpers that every export case shares.

import functools
import logging
import struct
from types import SimpleNamespace

from pymedphys._imports import numpy as np
from pymedphys._imports import pydicom, pytest

from pymedphys._pinnacle.pinn_yaml import pinn_to_dict
from pymedphys._pinnacle.pinnacle_exceptions import (
    MissingBeamDoseError,
    MissingCTImageError,
    MissingTrialBeamsError,
    UnsupportedBeamError,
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


def _control_point(gantry, weight, leaf_cm, jaw_cm=5, leaf_pairs=2, points=None):
    """Supply a Pinnacle control point with an MLC of leaf_pairs leaf pairs.

    Every leaf is leaf_cm and every jaw jaw_cm from the central axis, so
    in DICOM its MLCX positions are -10 * leaf_cm mm on the first bank
    and 10 * leaf_cm mm on the second, and each jaw pair is at
    -10 * jaw_cm and 10 * jaw_cm mm. Points, if given, are the leaf
    positions in cm as Pinnacle lists them, two for each leaf pair.
    """
    if points is None:
        points = [leaf_cm] * (2 * leaf_pairs)
    points = ", ".join(str(point) for point in points)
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
        "MLCLeafPositions": {"RawData": {"Points[]": points}},
    }


def _beam(name, isocenter_name, beam_type, control_points, use_mlc=1):
    """Supply a beam prescribed to its isocentre.

    The beam uses its MLC (Pinnacle's "UseMLC" is 1) unless use_mlc says
    otherwise, and has no "UseMLC" at all if use_mlc is None.
    """
    beam = {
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
    if use_mlc is not None:
        beam["UseMLC"] = use_mlc
    return beam


def _multileaf(path, widths_mm):
    """Read the MultiLeaf of a machine whose leaf pairs have these widths.

    The leaf pairs are adjacent, centred on the central axis and listed
    from the most negative Y. As in plan.Pinnacle.Machines, each is given
    by its YCenterPosition and Width in cm.
    """
    lower_mm = -sum(widths_mm) / 2
    leaf_pairs = ""
    for width_mm in widths_mm:
        leaf_pairs += (
            "    MLCLeafPair ={\n"
            f"      YCenterPosition = {(lower_mm + width_mm / 2) / 10:g};\n"
            "      NegateLeafCoordinate = 0;\n"
            f"      Width = {width_mm / 10:g};\n"
            "    };\n"
        )
        lower_mm += width_mm

    machines_path = path / "plan.Pinnacle.Machines"
    machines_path.write_text(
        f"MultiLeaf ={{\n  LeafPairList ={{\n{leaf_pairs}  }};\n}};\n"
    )
    return pinn_to_dict(str(machines_path))["MultiLeaf"]


def _make_rtplan(path, beams):
    """Supply a head first supine plan with two isocentre points.

    For this orientation the Pinnacle point (x, y, z) cm is the DICOM
    point (10x, -10y, -10z) mm, so Iso1 at (1, 2, 3) cm is
    (10, -20, -30) mm and Iso2 at (-4, -5, -6) cm is (-40, 50, 60) mm.
    As for a plan read from Pinnacle files, the plan's own isocentre is
    the last point named like an isocentre, Iso2. The machine's MLC has
    two leaf pairs 10 mm wide, as _control_point gives by default.
    """
    plan = _make_plan(path, [])
    plan.trial_info["BeamList"] = beams
    plan.machine_info = {
        "Name": "Linac",
        "VersionTimestamp": "2026-01-01",
        "RightJawName": "X1",
        "LeftJawName": "X2",
        "TopJawName": "Y1",
        "BottomJawName": "Y2",
        "PhotonEnergyList": [
            {
                "Name": "6X",
                "PhysicsData": {"OutputFactor": {"DosePerMuAtCalibration": 0.01}},
            }
        ],
        "MultiLeaf": _multileaf(path, [10, 10]),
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


def _mlc(beam):
    """Return a beam's MLCX item of its Beam Limiting Device Sequence."""
    (mlc,) = [
        device
        for device in beam.BeamLimitingDeviceSequence
        if device.RTBeamLimitingDeviceType == "MLCX"
    ]
    return mlc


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
    assert [cp.GantryRotationDirection for cp in arc.ControlPointSequence] == [
        "CW",
        "CW",
        "NONE",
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


def _export_arc(tmp_path, gantries, weights, beam_type="Dynamic Arc", **cp_manager):
    """Export one beam with a control point for each gantry angle and weight.

    cp_manager gives further entries of the beam's control point manager,
    such as the GantryIsCCW flag.
    """
    control_points = [
        _control_point(gantry, weight, 1 + index)
        for index, (gantry, weight) in enumerate(zip(gantries, weights))
    ]
    beam = _beam("ARC", "Iso1", beam_type, control_points)
    beam["CPManager"]["CPManagerObject"].update(cp_manager)
    plan = _make_rtplan(tmp_path, [beam])
    (arc,) = _export_rtplan(plan, tmp_path).BeamSequence
    return arc


def _written_weights(beam):
    """Return the cumulative weights as written in the file, as text."""
    return [str(cp.CumulativeMetersetWeight) for cp in beam.ControlPointSequence]


@pytest.mark.parametrize(
    "gantries, cp_manager, directions",
    [
        pytest.param([181, 270, 359], {}, ["CW", "CW", "NONE"], id="cw-no-flag"),
        pytest.param(
            [181, 270, 359], {"GantryIsCCW": 0}, ["CW", "CW", "NONE"], id="cw-not-ccw"
        ),
        pytest.param(
            [181, 270, 359], {"GantryIsCW": 1}, ["CW", "CW", "NONE"], id="cw-flag"
        ),
        pytest.param(
            [350, 0, 10], {"GantryIsCW": 1}, ["CW", "CW", "NONE"], id="cw-across-zero"
        ),
        pytest.param(
            [350, 0, 10], {}, ["CW", "CW", "NONE"], id="cw-across-zero-derived"
        ),
        pytest.param(
            [10, 0, 350], {"GantryIsCCW": 1}, ["CC", "CC", "NONE"], id="ccw-across-zero"
        ),
        pytest.param(
            [10, 0, 350], {}, ["CC", "CC", "NONE"], id="ccw-across-zero-derived"
        ),
        pytest.param([180, 90, 0], {"GantryIsCCW": 1}, ["CC", "CC", "NONE"], id="ccw"),
        pytest.param([0, 0, 90], {}, ["NONE", "CW", "NONE"], id="pause-before-turn"),
        pytest.param([45, 45, 45], {"GantryIsCCW": 1}, ["NONE"] * 3, id="stationary"),
    ],
)
def test_export_plan_arc_rotation_directions(
    tmp_path, gantries, cp_manager, directions
):
    """Write the direction of each segment, and NONE where the arc ends.

    PS3.3 C.8.8.14.5 gives the rotation direction of the segment after a
    control point and ends an arc with NONE. Increasing gantry angle is
    clockwise, so a rise through 0 degrees, such as 350 to 10, is clockwise
    and a fall through it counter-clockwise. A gantry that does not move
    has no direction, whatever the plan's flags say.
    """
    arc = _export_arc(tmp_path, gantries, [0.5, 0.5, 0], **cp_manager)

    written = [cp.get("GantryRotationDirection") for cp in arc.ControlPointSequence]
    if len(set(gantries)) == 1:
        assert written == ["NONE", None, None]
    else:
        assert written == directions
        assert [cp.GantryAngle for cp in arc.ControlPointSequence] == gantries


@pytest.mark.parametrize(
    "gantries, cp_manager",
    [
        pytest.param([181, 270, 359], {"GantryIsCCW": 1}, id="rises-flagged-ccw"),
        pytest.param([359, 270, 181], {"GantryIsCW": 1}, id="falls-flagged-cw"),
        pytest.param([359, 270, 181], {"GantryIsCCW": 0}, id="falls-flagged-not-ccw"),
        pytest.param([10, 20, 10], {}, id="turns-both-ways"),
        pytest.param([0, 180, 90], {}, id="turn-of-180"),
    ],
)
def test_export_plan_refuses_arc_without_a_direction(tmp_path, gantries, cp_manager):
    """Refuse a moving gantry whose direction the source cannot settle."""
    with pytest.raises(UnsupportedBeamError, match="Beam 1"):
        _export_arc(tmp_path, gantries, [0.5, 0.5, 0], **cp_manager)

    assert not list(tmp_path.glob("RP.*.dcm"))


@pytest.mark.parametrize("keyword", ["Collimator", "Couch"])
def test_export_plan_refuses_changing_collimator_or_couch(tmp_path, keyword):
    """Refuse an angle that changes, as its rotation direction is unverified."""
    control_points = [_control_point(0, 1, 1), _control_point(0, 0, 1)]
    control_points[1][keyword] = 5
    beam = _beam("B1", "Iso1", "Dynamic Arc", control_points)
    plan = _make_rtplan(tmp_path, [beam])

    with pytest.raises(UnsupportedBeamError, match=keyword.lower()):
        PinnacleExport.export_plan(plan, export_path=tmp_path)


@pytest.mark.parametrize(
    "beam_type", ["Conformal Arc", "Sliding Window", "Static", "Motorised Wedge"]
)
def test_export_plan_refuses_other_beams_with_several_control_points(
    tmp_path, beam_type
):
    """Only Dynamic Arc, whose weights were compared with Pinnacle, converts.

    The weights of other beam types may follow other conventions, such as
    a wedged and an open control point, so they are not guessed.
    """
    control_points = [_control_point(0, 0.5, 1), _control_point(0, 0.5, 2)]
    plan = _make_rtplan(tmp_path, [_beam("B1", "Iso1", beam_type, control_points)])

    with pytest.raises(UnsupportedBeamError, match="Beam 1"):
        PinnacleExport.export_plan(plan, export_path=tmp_path)

    assert not list(tmp_path.glob("RP.*.dcm"))


@pytest.mark.parametrize(
    "weights",
    [
        pytest.param([0, 0.5, 1], id="cumulative-weights"),
        pytest.param([0.5, 0.4, 0], id="sum-below-one"),
        pytest.param([0.6, 0.6, 0], id="sum-above-one"),
        pytest.param([0.5, 0.5, 0.0001], id="last-weight-not-zero"),
        pytest.param([1.5, -0.5, 0], id="negative"),
        pytest.param([0.5, float("nan"), 0], id="not-finite"),
        pytest.param([0.5, float("inf"), 0], id="infinite"),
    ],
)
def test_export_plan_refuses_arc_weights_that_are_not_fractions(tmp_path, weights):
    """Refuse weights that do not end at 0 and sum to 1 within rounding."""
    with pytest.raises(UnsupportedBeamError, match="weights|weight"):
        _export_arc(tmp_path, [181, 270, 359], weights)


@pytest.mark.parametrize(
    "fractions, expected",
    [
        pytest.param(
            [0.57, 0.29, 0.12, 0.02, 0],
            ["0", "0.57", "0.86", "0.98", "1"],
            id="review-example",
        ),
        pytest.param([0.1, 0.2, 0.7, 0], ["0", "0.1", "0.3", "1"], id="tenths"),
        pytest.param(
            [0.333333, 0.333333, 0.333333, 0],
            ["0", "0.33333333", "0.66666667", "1"],
            id="rounded-thirds",
        ),
    ],
)
def test_export_plan_arc_cumulative_weights_are_decimal_strings(
    tmp_path, fractions, expected
):
    """Write cumulative weights of at most 16 bytes ending at the final weight.

    The expected values are the decimal sums of the fractions, which sum to
    1 within 1e-6 where the source rounds them, and the cumulative weights
    are scaled by that sum so that the beam ends at its declared weight.
    """
    arc = _export_arc(tmp_path, list(range(len(fractions))), fractions, GantryIsCW=1)

    written = _written_weights(arc)
    assert all(len(text) <= 16 for text in written)
    assert written[-1] == "1" == arc.FinalCumulativeMetersetWeight
    assert [float(text) for text in written] == pytest.approx(
        [float(text) for text in expected], abs=1e-8
    )
    assert written == sorted(written, key=float)


def test_export_plan_arc_weights_keep_the_pinnacle_proportions(tmp_path):
    """Scale by the weights' rounded sum, which keeps each interval's share."""
    fractions = [0.333333, 0.333333, 0.333333, 0]
    arc = _export_arc(tmp_path, [0, 1, 2, 3], fractions)

    cumulative = _cumulative_weights(arc)
    intervals = [after - before for before, after in zip(cumulative, cumulative[1:])]

    assert intervals == pytest.approx([1 / 3] * 3, abs=1e-8)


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


@pytest.mark.parametrize(
    "widths, boundaries",
    [
        pytest.param([10] * 40, list(range(-200, 201, 10)), id="40-pairs-10-mm"),
        pytest.param(
            [5] * 14 + [2.5] * 32 + [5] * 14,
            list(range(-110, -40, 5))
            + [2.5 * step for step in range(-16, 16)]
            + list(range(40, 111, 5)),
            id="60-pairs-2.5-and-5-mm",
        ),
        pytest.param(
            [2.4] * 40,
            # The floats nearest to -48 + 2.4 * pair mm
            [(24 * pair - 480) / 10 for pair in range(41)],
            id="40-pairs-2.4-mm",
        ),
    ],
)
def test_export_plan_leaf_position_boundaries_from_machine(
    tmp_path, widths, boundaries
):
    """Each beam's MLC has the boundaries of its machine's leaf pairs.

    An MLC of N leaf pairs has N + 1 Leaf Position Boundaries, the edges
    of its leaf pairs in mm (PS3.3 C.8.8.14). The 60 leaf pairs of 2.5
    and 5 mm, as in a Varian HD120 MLC, differ from the 60 pairs of 5
    and 10 mm that earlier versions wrote for every MLC. Floating point
    can give an edge of the 2.4 mm leaves, such as -45.6 mm, as
    -45.60000000000001, but each boundary must be exact and fit the 16
    characters of a DS value (PS3.5 Table 6.2-1).
    """
    leaf_pairs = len(widths)
    plan = _make_rtplan(
        tmp_path,
        [
            _beam(
                "B1", "Iso1", "Static", [_control_point(0, 1, 1, leaf_pairs=leaf_pairs)]
            ),
            _beam(
                "B2",
                "Iso1",
                "Step & Shoot MLC",
                [
                    _control_point(0, 0.5, 1, leaf_pairs=leaf_pairs),
                    _control_point(0, 0.5, 2, leaf_pairs=leaf_pairs),
                ],
            ),
        ],
    )
    plan.machine_info["MultiLeaf"] = _multileaf(tmp_path, widths)

    for beam in _export_rtplan(plan, tmp_path).BeamSequence:
        mlc = _mlc(beam)
        assert mlc.NumberOfLeafJawPairs == leaf_pairs
        assert _floats(mlc.LeafPositionBoundaries) == boundaries
        assert max(len(str(value)) for value in mlc.LeafPositionBoundaries) <= 16
        for cp in beam.ControlPointSequence:
            assert len(_positions(cp, "MLCX")) == 2 * leaf_pairs


@pytest.mark.parametrize(
    "widths",
    [
        pytest.param([10, 5, 5, 10], id="outer-10-inner-5"),
        pytest.param([10, 10, 5, 5, 5, 5, 10, 10], id="millennium-like"),
        pytest.param([20, 10, 30, 10, 20], id="odd-count-centre-30"),
    ],
)
def test_export_plan_leaf_positions_belong_to_their_boundaries(tmp_path, widths):
    """Each leaf pair's positions are those of the machine row it spans.

    The rows of the machine are listed from the most negative Y, unequal
    in width and symmetric about Y = 0 (the only tables that are
    exported). Row k has its own openings, 10 (k + 1) mm on the second
    bank and 5 (k + 1) mm on the first, as Pinnacle lists the positions
    of its rows, so no two rows have the same openings. Leaf
    pair k of the export is the machine's row k: it spans boundaries k and
    k + 1 and has that row's openings, so a leaf pair mapped to another row
    of the same width would show.
    """
    # (second bank, first bank) of each row, in cm
    points = [value * (row + 1) / 10 for row in range(len(widths)) for value in (10, 5)]
    plan = _make_rtplan(
        tmp_path,
        [
            _beam(
                "B1",
                "Iso1",
                "Step & Shoot MLC",
                [
                    _control_point(0, 0.5, 1, points=points),
                    _control_point(0, 0.5, 1, points=points),
                ],
            )
        ],
    )
    plan.machine_info["MultiLeaf"] = _multileaf(tmp_path, widths)

    (beam,) = _export_rtplan(plan, tmp_path).BeamSequence

    boundaries = _floats(_mlc(beam).LeafPositionBoundaries)
    assert boundaries[0] == -sum(widths) / 2
    assert boundaries[-1] == sum(widths) / 2
    leaf_pair_widths = [
        upper - lower for lower, upper in zip(boundaries, boundaries[1:])
    ]
    assert leaf_pair_widths == widths
    for cp in beam.ControlPointSequence:
        positions = _positions(cp, "MLCX")
        assert positions[: len(widths)] == [
            -5 * (row + 1) for row in range(len(widths))
        ]
        assert positions[len(widths) :] == [
            10 * (row + 1) for row in range(len(widths))
        ]


def _shift_leaf_pairs(machine, shift_cm):
    for pair in machine["MultiLeaf"]["LeafPairList"]:
        pair["YCenterPosition"] += shift_cm


@pytest.mark.parametrize(
    "widths, shift_cm",
    [
        pytest.param([10, 20], 0, id="unequal-rows"),
        pytest.param([10, 20, 30], 0, id="rising-widths"),
        pytest.param([30, 10, 20, 15], 0, id="mixed-widths"),
        pytest.param([10, 10, 10, 10], 0.5, id="four-10-mm-pairs-5-mm-off-axis"),
        pytest.param(
            [10, 10, 10, 10], -0.5, id="four-10-mm-pairs-5-mm-off-axis-negative"
        ),
        pytest.param([10, 5, 5, 15], 0, id="outer-widths-differ"),
    ],
)
def test_export_plan_rejects_leaf_pairs_not_symmetric_about_the_axis(
    tmp_path, widths, shift_cm
):
    """Refuse a table whose row mapping the data cannot settle.

    The test data's 80 leaf pairs are 5 mm wide and centred on the axis, so
    it does not show whether Pinnacle's row k is the machine list's row k,
    or whether Pinnacle's Y is the DICOM one. Those readings give different
    boundaries for rows of unequal width on either side of the axis, and
    for a table that is off the axis: four 10 mm pairs centred 5 mm off it
    would span -25 to 15 mm or -15 to 25 mm. Neither is written.
    """
    pairs = len(widths)
    plan = _make_rtplan(
        tmp_path,
        [_beam("B1", "Iso1", "Static", [_control_point(0, 1, 1, leaf_pairs=pairs)])],
    )
    plan.machine_info["MultiLeaf"] = _multileaf(tmp_path, widths)
    _shift_leaf_pairs(plan.machine_info, shift_cm)

    with pytest.raises(UnsupportedBeamError, match="not symmetric about the central"):
        PinnacleExport.export_plan(plan, export_path=tmp_path)

    assert not list(tmp_path.glob("*.dcm"))


@pytest.mark.parametrize(
    "names",
    [
        {"RightJawName": "X2", "LeftJawName": "X1"},
        {"RightJawName": "X2"},
        {"LeftJawName": "X1"},
        {"TopJawName": "Y2", "BottomJawName": "Y1"},
        {"TopJawName": "Y2"},
        {"BottomJawName": "Y1"},
        {"RightJawName": "Right"},
    ],
)
def test_export_plan_refuses_jaw_names_that_are_not_verified(tmp_path, names):
    """A machine that names its jaws otherwise than the test data's is refused.

    The test data's machines name the Right, Left, Top and Bottom jaws X1,
    X2, Y1 and Y2, and their exports equal Pinnacle's own RT Plan. Whether
    another naming gives IEC axes or only display names has no evidence
    here, so the jaw positions are not guessed: no RT Plan is written.
    """
    plan = _make_rtplan(
        tmp_path, [_beam("B1", "Iso1", "Static", [_control_point(0, 1, 1)])]
    )
    plan.machine_info.update(names)

    key = next(iter(names))
    with pytest.raises(ValueError, match=f"names its {key} {names[key]!r}"):
        PinnacleExport.export_plan(plan, export_path=tmp_path)

    assert not list(tmp_path.glob("*.dcm"))


@pytest.mark.parametrize(
    "missing",
    [
        ["RightJawName", "LeftJawName", "TopJawName", "BottomJawName"],
        ["LeftJawName", "TopJawName", "BottomJawName"],
        ["RightJawName"],
        ["BottomJawName"],
    ],
    ids=["none-given", "only-right-given", "right-missing", "bottom-missing"],
)
def test_export_plan_refuses_missing_jaw_names(tmp_path, missing):
    """A machine that does not name all four jaws is refused.

    Every machine of the Pinnacle test data names its Right, Left, Top and
    Bottom jaws, which is what the X1, X2, Y1 and Y2 mapping rests on. A
    machine without a name would be exported with that mapping unchecked.
    """
    plan = _make_rtplan(
        tmp_path, [_beam("B1", "Iso1", "Static", [_control_point(0, 1, 1)])]
    )
    for key in missing:
        del plan.machine_info[key]

    with pytest.raises(ValueError, match=f"does not give its {missing[0]}"):
        PinnacleExport.export_plan(plan, export_path=tmp_path)

    assert not list(tmp_path.glob("*.dcm"))


def test_export_plan_accepts_the_verified_jaw_names(tmp_path):
    plan = _make_rtplan(
        tmp_path, [_beam("B1", "Iso1", "Static", [_control_point(0, 1, 1)])]
    )
    plan.machine_info.update(
        {
            "RightJawName": "X1",
            "LeftJawName": "X2",
            "TopJawName": "Y1",
            "BottomJawName": "Y2",
        }
    )

    (beam,) = _export_rtplan(plan, tmp_path).BeamSequence

    assert _positions(beam.ControlPointSequence[0], "ASYMX") == [-50, 50]


def test_export_plan_asymmetric_aperture_orientation(tmp_path):
    """Pinnacle's X1, X2, Y1 and Y2 are its Right, Left, Top and Bottom.

    The machine in plan.Pinnacle.Machines names its Right jaw X1, its
    Left jaw X2, its Top jaw Y1 and its Bottom jaw Y2, and a Pinnacle
    leaf pair lists the second bank's leaf (the X2 side) and then the
    first bank's (the X1 side) in the order of the machine's leaf pairs.
    The first bank of MLCX and the first jaw of a pair are at the
    negative side of the beam limiting device's axis (PS3.3 Table C.8-50),
    so X1 = -Right, X2 = Left, Y1 = -Top and Y2 = Bottom, and the first
    bank is the negated second value of each leaf pair. The aperture is
    asymmetric about both axes so that turning it 180 degrees changes
    every value.
    """
    control_point = _control_point(0, 1, 1)
    control_point.update(
        {
            "LeftJawPosition": 1,
            "RightJawPosition": 2,
            "TopJawPosition": 3,
            "BottomJawPosition": 4,
            # (second bank, first bank) of the leaf pair at the most
            # negative Y, then of the next, in cm
            "MLCLeafPositions": {"RawData": {"Points[]": "1.0, 1.5, 2.0, 2.5"}},
        }
    )
    plan = _make_rtplan(tmp_path, [_beam("B1", "Iso1", "Static", [control_point])])

    (beam,) = _export_rtplan(plan, tmp_path).BeamSequence

    cp = beam.ControlPointSequence[0]
    assert _positions(cp, "ASYMX") == [-20, 10]
    assert _positions(cp, "ASYMY") == [-30, 40]
    assert _positions(cp, "MLCX") == [-15, -25, 10, 20]


def _rows_of_the_review_example(machine):
    """Give three rows centres of -25, 15 and -10 mm and widths of 10, 30 and 20 mm.

    The rows are adjacent, but their order is neither increasing nor
    decreasing, so no single reversal pairs them with their openings.
    """
    for pair, (centre_cm, width_cm) in zip(
        machine["MultiLeaf"]["LeafPairList"], [(-2.5, 1), (1.5, 3), (-1.0, 2)]
    ):
        pair.update(YCenterPosition=centre_cm, Width=width_cm)


@pytest.mark.parametrize(
    "change_machine, message",
    [
        pytest.param(
            lambda machine: machine["MultiLeaf"]["LeafPairList"].reverse(),
            "not listed from the most negative Y",
            id="listed-from-positive-y",
        ),
        pytest.param(
            lambda machine: machine["MultiLeaf"]["LeafPairList"].insert(
                1, machine["MultiLeaf"]["LeafPairList"].pop(2)
            ),
            "not listed from the most negative Y",
            id="out-of-order",
        ),
        pytest.param(
            lambda machine: machine["MultiLeaf"]["LeafPairList"][2].update(
                YCenterPosition=0
            ),
            "not listed from the most negative Y",
            id="repeated-position",
        ),
        pytest.param(
            _rows_of_the_review_example,
            "not listed from the most negative Y",
            id="rows-minus-25-15-minus-10-mm",
        ),
    ],
)
def test_export_plan_rejects_leaf_pairs_in_an_unverified_order(
    tmp_path, change_machine, message
):
    """Refuse a leaf pair list that is not in increasing order of Y.

    The Pinnacle test data lists its leaf pairs from the most negative Y,
    and the leaf positions of a control point follow that list. A list in
    another order would pair leaf positions with boundaries by a mapping
    that is not verified, so no RT Plan is written.
    """
    plan = _make_rtplan(
        tmp_path,
        [_beam("B1", "Iso1", "Static", [_control_point(0, 1, 1, leaf_pairs=3)])],
    )
    plan.machine_info["MultiLeaf"] = _multileaf(tmp_path, [10, 10, 10])
    change_machine(plan.machine_info)

    with pytest.raises(ValueError, match=message):
        PinnacleExport.export_plan(plan, export_path=tmp_path)

    assert not list(tmp_path.glob("*.dcm"))


@pytest.mark.parametrize("leaf_pairs", [60, 40, 120])
def test_export_plan_refuses_an_mlc_without_machine_leaf_pairs(tmp_path, leaf_pairs):
    """Without its machine's leaf pairs, the MLC's boundaries are unknown.

    A Varian Millennium 120 and a Varian HD120 both have 60 leaf pairs but
    span -200 to 200 mm and -110 to 110 mm, so the number of leaf pairs
    does not identify the MLC. Earlier versions wrote the boundaries of a
    Millennium 120 for every 60-pair MLC.
    """
    plan = _make_rtplan(
        tmp_path,
        [
            _beam(
                "B1",
                "Iso1",
                "Static",
                [_control_point(0, 1, 1, leaf_pairs=leaf_pairs)],
            )
        ],
    )
    del plan.machine_info["MultiLeaf"]

    with pytest.raises(ValueError, match="do not identify the MLC") as error:
        PinnacleExport.export_plan(plan, export_path=tmp_path)

    assert f"{leaf_pairs} leaf pairs" in str(error.value)
    assert not list(tmp_path.glob("*.dcm"))


@pytest.mark.parametrize(
    "change_machine, message",
    [
        pytest.param(
            lambda machine: machine.pop("MultiLeaf"),
            "gives no MLC leaf pairs",
            id="no-leaf-pairs",
        ),
        pytest.param(
            lambda machine: machine.update(Name="Other"),
            "was not found in plan.Pinnacle.Machines",
            id="other-machine",
        ),
        pytest.param(
            lambda machine: machine["MultiLeaf"]["LeafPairList"].pop(),
            "different number of leaf pairs",
            id="one-leaf-pair",
        ),
        pytest.param(
            lambda machine: machine["MultiLeaf"]["LeafPairList"][1].update(
                YCenterPosition=0.6
            ),
            "not adjacent",
            id="gap-between-leaf-pairs",
        ),
    ],
)
def test_export_plan_rejects_unknown_leaf_boundaries(tmp_path, change_machine, message):
    """Export stops rather than write boundaries that the MLC lacks.

    The control points give two leaf pairs, which match the machine's two
    adjacent 10 mm leaf pairs until the machine data is changed. Earlier
    versions wrote the 61 boundaries of a 60-pair MLC.
    """
    plan = _make_rtplan(
        tmp_path, [_beam("B1", "Iso1", "Static", [_control_point(0, 1, 1)])]
    )
    change_machine(plan.machine_info)

    with pytest.raises(ValueError, match=message):
        PinnacleExport.export_plan(plan, export_path=tmp_path)

    assert not list(tmp_path.glob("*.dcm"))


@pytest.mark.parametrize(
    "centre_cm, adjacent",
    [
        pytest.param(0.5, True, id="no-gap"),
        pytest.param(0.50045, True, id="gap-0.009-mm"),
        pytest.param(0.5005, True, id="gap-0.010-mm"),
        pytest.param(0.50055, False, id="gap-0.011-mm"),
        pytest.param(0.4995, True, id="overlap-0.010-mm"),
        pytest.param(0.49945, False, id="overlap-0.011-mm"),
    ],
)
def test_export_plan_leaf_pair_adjacency_threshold(tmp_path, centre_cm, adjacent):
    """A seam of up to 0.010 mm between leaf pairs is rounding, and no more.

    The limit is inclusive, so a seam of exactly 0.010 mm, which binary
    arithmetic gives as a little more than 0.010 mm, passes.
    """
    plan = _make_rtplan(
        tmp_path, [_beam("B1", "Iso1", "Static", [_control_point(0, 1, 1)])]
    )
    pairs = plan.machine_info["MultiLeaf"]["LeafPairList"]
    pairs[0].update(YCenterPosition=-centre_cm, Width=1)
    pairs[1].update(YCenterPosition=centre_cm, Width=1)

    if adjacent:
        (beam,) = _export_rtplan(plan, tmp_path).BeamSequence
        assert _mlc(beam).NumberOfLeafJawPairs == 2
    else:
        with pytest.raises(ValueError, match="not adjacent"):
            PinnacleExport.export_plan(plan, export_path=tmp_path)
        assert not list(tmp_path.glob("*.dcm"))


@pytest.mark.parametrize(
    "beam_type, positions, message",
    [
        pytest.param(
            "Step & Shoot MLC",
            [4, 6],
            "give 2 and 3 MLC leaf pairs",
            id="step-and-shoot-more-later",
        ),
        pytest.param(
            "Step & Shoot MLC",
            [4, 2],
            "give 2 and 1 MLC leaf pairs",
            id="step-and-shoot-fewer-later",
        ),
        pytest.param(
            "Dynamic Arc", [4, 4, 6], "give 2 and 3 MLC leaf pairs", id="arc-last"
        ),
        pytest.param(
            "Step & Shoot MLC",
            [4, 5, 4],
            "gives 5 MLC leaf positions",
            id="odd-interior-array",
        ),
        pytest.param(
            "Step & Shoot MLC", [3, 3, 3], "gives 3 MLC leaf positions", id="odd-all"
        ),
        pytest.param("Static", [3], "gives 3 MLC leaf positions", id="odd-static"),
    ],
)
def test_export_plan_rejects_inconsistent_leaf_counts(
    tmp_path, beam_type, positions, message
):
    """Every control point gives 2N positions for the same N leaf pairs.

    An odd array, and a later control point whose count differs from the
    first's, are refused whichever control point they are at, so no RT Plan
    declares one number of leaf pairs and writes another.
    """
    control_points = [
        _control_point(0, 0.5, 1, points=[1] * count) for count in positions
    ]
    plan = _make_rtplan(tmp_path, [_beam("B1", "Iso1", beam_type, control_points)])

    with pytest.raises(UnsupportedBeamError, match=f"Beam 1.*{message}"):
        PinnacleExport.export_plan(plan, export_path=tmp_path)

    assert not list(tmp_path.glob("*.dcm"))


@pytest.mark.parametrize(
    "beam_type, gantries",
    [
        pytest.param("Static", [0], id="static"),
        pytest.param("Step & Shoot MLC", [0, 0], id="step-and-shoot"),
        pytest.param("Dynamic Arc", [0, 90], id="arc"),
    ],
)
@pytest.mark.parametrize("use_mlc", [0, "0"])
def test_export_plan_beam_not_using_its_mlc_has_jaws_only(
    tmp_path, beam_type, gantries, use_mlc
):
    """A beam whose UseMLC is 0 is shaped by its jaws alone.

    Pinnacle stores the leaf positions of such a beam, here a 5 mm slit,
    but they do not shape it, and its own RT Plan has jaws only. The
    machine needs no leaf table either.
    """
    # The last weight of an arc is 0: each is the fraction of the MU to the next.
    weights = {
        "Static": [1],
        "Step & Shoot MLC": [0.5, 0.5],
        "Dynamic Arc": [1, 0],
    }[beam_type]
    control_points = [
        _control_point(gantry, weight, 0.25, jaw_cm=5)
        for gantry, weight in zip(gantries, weights)
    ]
    plan = _make_rtplan(
        tmp_path,
        [_beam("B1", "Iso1", beam_type, control_points, use_mlc=use_mlc)],
    )
    del plan.machine_info["MultiLeaf"]

    (beam,) = _export_rtplan(plan, tmp_path).BeamSequence

    assert [
        device.RTBeamLimitingDeviceType for device in beam.BeamLimitingDeviceSequence
    ] == ["ASYMX", "ASYMY"]
    assert all("NumberOfLeafJawPairs" in d for d in beam.BeamLimitingDeviceSequence)
    for control_point in beam.ControlPointSequence:
        assert _positions(control_point, "MLCX") is None
    first = beam.ControlPointSequence[0]
    assert _positions(first, "ASYMX") == [-50, 50]
    assert _positions(first, "ASYMY") == [-50, 50]


def test_export_plan_mixes_beams_with_and_without_an_mlc(tmp_path):
    """Only the beam that uses its MLC is given one."""
    plan = _make_rtplan(
        tmp_path,
        [
            _beam("B1", "Iso1", "Static", [_control_point(0, 1, 0.25)], use_mlc=0),
            _beam("B2", "Iso1", "Static", [_control_point(90, 1, 1)], use_mlc=1),
        ],
    )

    without, with_mlc = _export_rtplan(plan, tmp_path).BeamSequence

    assert [d.RTBeamLimitingDeviceType for d in without.BeamLimitingDeviceSequence] == [
        "ASYMX",
        "ASYMY",
    ]
    assert [_positions(cp, "MLCX") for cp in without.ControlPointSequence] == [
        None,
        None,
    ]
    assert _mlc(with_mlc).NumberOfLeafJawPairs == 2
    assert [_positions(cp, "MLCX") for cp in with_mlc.ControlPointSequence] == [
        [-10, -10, 10, 10],
        [-10, -10, 10, 10],
    ]


@pytest.mark.parametrize("use_mlc", [None, 2, -1, "", "yes", True, 0.5])
def test_export_plan_refuses_a_beam_without_a_known_use_of_its_mlc(tmp_path, use_mlc):
    """A beam without a UseMLC of 0 or 1 is refused.

    Whether its MLC shapes the beam cannot be told, so neither its leaf
    positions nor jaws only can be written.
    """
    plan = _make_rtplan(
        tmp_path,
        [_beam("B1", "Iso1", "Static", [_control_point(0, 1, 1)], use_mlc=use_mlc)],
    )

    with pytest.raises(UnsupportedBeamError, match="Beam 1.*UseMLC"):
        PinnacleExport.export_plan(plan, export_path=tmp_path)

    assert not list(tmp_path.glob("*.dcm"))


@pytest.mark.parametrize("field", ["Name", "VersionTimestamp"])
def test_export_plan_refuses_a_machine_not_found_for_a_beam_without_an_mlc(
    tmp_path, field
):
    """The machine gives every beam's dose per MU, so it must be found.

    A beam that does not use its MLC has no leaf pairs to check, but a
    machine that does not match the beam's name and version would give it
    a dose per MU of -1 and a negative Beam Meterset.
    """
    plan = _make_rtplan(
        tmp_path,
        [_beam("B1", "Iso1", "Static", [_control_point(0, 1, 0.25)], use_mlc=0)],
    )
    plan.machine_info[field] = "other"

    with pytest.raises(
        ValueError, match="beam 1 was not found in plan.Pinnacle.Machines"
    ):
        PinnacleExport.export_plan(plan, export_path=tmp_path)

    assert not list(tmp_path.glob("*.dcm"))


def test_export_plan_checks_jaw_names_for_a_beam_without_an_mlc(tmp_path):
    """A beam that does not use its MLC still needs verified jaw names."""
    plan = _make_rtplan(
        tmp_path,
        [_beam("B1", "Iso1", "Static", [_control_point(0, 1, 1)], use_mlc=0)],
    )
    plan.machine_info["RightJawName"] = "X2"
    plan.machine_info["LeftJawName"] = "X1"

    with pytest.raises(ValueError, match="names its RightJawName 'X2'"):
        PinnacleExport.export_plan(plan, export_path=tmp_path)

    assert not list(tmp_path.glob("*.dcm"))
