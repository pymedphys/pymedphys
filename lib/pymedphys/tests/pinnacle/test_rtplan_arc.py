# Copyright (C) 2026 Marchant Van der Walt

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Dynamic Arc RT Plan export with synthetic records and no downloaded data.

The beam, machine and numbers here are synthetic. The comparison with the
vendor DICOM of the public Pinnacle 16.0 data is in ``test_pinnacle.py``.
"""

# pylint: disable = protected-access, unused-argument

# pylint: disable = redefined-outer-name

import copy
import io
from types import SimpleNamespace

from pymedphys._imports import pydicom, pytest

from pymedphys._pinnacle import rtplan
from pymedphys._pinnacle._metadata import _series_uid

LEAF_PAIRS = 80
POINTS = 5


def _machine():
    return {
        "Name": "Acc9_1",
        "VersionTimestamp": "2014-01-27 07:40:24",
        "SAD": 100,
        "MonitorUnitDecimalPlaces": 1,
        "LeftJawName": "X2",
        "RightJawName": "X1",
        "TopJawName": "Y1",
        "BottomJawName": "Y2",
        "PhotonEnergyList": [
            {
                "Name": "X-6 MV",
                "Value": 6,
                "PhysicsData": {"OutputFactor": {"DosePerMuAtCalibration": 0.8}},
            }
        ],
        "MultiLeaf": {
            "AlignedWithLeftRightJaw": 1,
            "NegateLeafCoordinates": 0,
            "ReplacesJaw": 1,
            "LeafPairList": [
                {
                    "YCenterPosition": -19.75 + i * 0.5,
                    "Width": 0.5,
                    "NegateLeafCoordinate": 0,
                }
                for i in range(LEAF_PAIRS)
            ],
        },
    }


def _control_point(index):
    # Gantry angles decrease through zero (counterclockwise); leaves are
    # an awkward third of a centimetre to exercise the 16 byte limit.
    leaves = ",".join(
        f"{0.3333333333333333 + 0.001 * index:.16f},{-0.2 - 0.001 * index:.4f}"
        for _ in range(LEAF_PAIRS)
    )
    return {
        "Gantry": [4, 2, 0, 358, 356][index],
        "Couch": 0,
        "Collimator": 15,
        "WedgeContext": {"WedgeName": "No Wedge"},
        "RightJawPosition": 5.55 + index,
        "LeftJawPosition": 4.46,
        "TopJawPosition": 10.5,
        "BottomJawPosition": 6,
        "MLCLeafPositions": {"RawData": {"Points[]": leaves}},
        "Weight": [0.3, 0.3, 0.2, 0.2, 0][index],
    }


def _beam():
    return {
        "Name": "arc",
        "FieldID": "",
        "Modality": "Photons",
        "SetBeamType": "Dynamic Arc",
        "UseMLC": 1,
        "MachineNameAndVersion": "Acc9_1: 2014-01-27 07:40:24",
        "MachineEnergyName": "X-6 MV",
        "IsocenterName": "ISO",
        "DoseRate": 440,
        "DynamicBlocks": 0,
        "Compensator": {"IsValid": 0},
        "RelyOnBolusNames": "&",
        "MonitorUnitsValid": 1,
        "MonitorUnitsApproximate": 0,
        "UsePoiForPrescriptionPoint": 1,
        "SpecifyDosePerMuAtPrescriptionPoint": 0,
        "MonitorUnitInfo": {"PrescriptionDose": 200, "NormalizedDose": 1},
        "CPManager": {
            "CPManagerObject": {
                "GantryIsCCW": 1,
                "NumberOfControlPoints": POINTS,
                "ControlPointList": [_control_point(i) for i in range(POINTS)],
            }
        },
    }


def _plan(position="HFS"):
    return SimpleNamespace(
        points=[{"Name": "ISO"}],
        convert_point=lambda point: [1.0, -2.5, 1 / 3],
        patient_position=position,
        uid_prefix="1.2.826.0.1.3680043.8.498.",
    )


def _plan_dataset():
    ds = pydicom.dataset.Dataset()
    ds.PatientSetupSequence = []
    ds.BeamSequence = []
    group = pydicom.dataset.Dataset()
    group.ReferencedBeamSequence = []
    ds.FractionGroupSequence = [group]
    return ds


@pytest.fixture(autouse=True)
def _meterset(monkeypatch):
    # The dose grid is not part of these synthetic records. An awkward float
    # checks that the Beam Meterset still fits a 16 byte Decimal String.
    monkeypatch.setattr(
        rtplan, "_beam_meterset", lambda plan, beam, machine: (543.9999999999999, 33)
    )


def _export(beam=None, machine=None, plan=None):
    ds = _plan_dataset()
    fractions = rtplan._add_beam(
        plan or _plan(), ds, beam or _beam(), machine or _machine(), 1
    )
    return ds, fractions


def _roundtrip(ds):
    """Write and read the dataset back, as a file would be."""
    ds.file_meta = pydicom.dataset.FileMetaDataset()
    ds.file_meta.TransferSyntaxUID = pydicom.uid.ExplicitVRLittleEndian
    buffer = io.BytesIO()
    pydicom.dcmwrite(buffer, ds, enforce_file_format=False)
    buffer.seek(0)
    return pydicom.dcmread(buffer, force=True)


def _decimal_strings(dataset):
    for element in dataset.iterall():
        if element.VR == "DS" and element.VM:
            values = [element.value] if element.VM == 1 else element.value
            for value in values:
                yield value.original_string


def test_valid_arc_is_written_with_the_native_trajectory():
    ds, fractions = _export()
    assert fractions == 33
    (beam,) = ds.BeamSequence
    assert beam.BeamType == "DYNAMIC"
    assert beam.NumberOfControlPoints == POINTS
    points = beam.ControlPointSequence
    assert [float(cp.GantryAngle) for cp in points] == [4, 2, 0, 358, 356]
    assert [cp.GantryRotationDirection for cp in points] == ["CC"] * 4 + ["NONE"]
    assert [float(cp.CumulativeMetersetWeight) for cp in points] == [
        0,
        0.3,
        0.6,
        0.8,
        1,
    ]
    assert beam.FinalCumulativeMetersetWeight == 1
    # Jaws are rounded to the nearest millimetre: 5.55 cm is 55.5 mm, a tie,
    # and goes to the even 56 mm, and 4.46 cm is 44.6 mm.
    first = {
        item.RTBeamLimitingDeviceType: list(item.LeafJawPositions)
        for item in points[0].BeamLimitingDevicePositionSequence
    }
    assert first["ASYMX"] == [-56, 45]
    assert first["ASYMY"] == [-105, 60]
    assert len(first["MLCX"]) == 2 * LEAF_PAIRS


def test_source_to_surface_distance_and_dose_references_are_omitted():
    ds, _ = _export()
    (beam,) = ds.BeamSequence
    assert "SourceToSurfaceDistance" not in beam
    for cp in beam.ControlPointSequence:
        assert "SourceToSurfaceDistance" not in cp
        assert "ReferencedDoseReferenceSequence" not in cp
    (ref,) = ds.FractionGroupSequence[0].ReferencedBeamSequence
    assert "BeamDoseSpecificationPoint" not in ref
    assert "ReferencedDoseReferenceUID" not in ref
    assert "DoseReferenceSequence" not in ds


def test_every_decimal_string_fits_16_bytes():
    ds, _ = _export()
    texts = [
        text if isinstance(text, str) else text.decode("ascii")
        for text in _decimal_strings(_roundtrip(ds))
    ]
    # 3 jaw and leaf devices of 4 + 160 values at each of 5 control points
    assert len(texts) > POINTS * (4 + 2 * LEAF_PAIRS)
    assert all(len(text.encode("ascii")) <= 16 for text in texts)
    stored = _roundtrip(ds).FractionGroupSequence[0].ReferencedBeamSequence[0]
    assert float(stored.BeamMeterset) == pytest.approx(544.0)
    assert len(stored.BeamMeterset.original_string) <= 16


@pytest.mark.parametrize(
    "centimetres, millimetres",
    [
        (5.55, 56),  # 55.5 mm, a tie: even is 56
        (5.45, 54),  # 54.5 mm, a tie: even is 54
        (0.25, 2),  # 2.5 mm
        (0.35, 4),  # 3.5 mm
        (10.5, 105),
        (4.46, 45),
        (4.44, 44),
        (-0.25, -2),
        (-0.35, -4),
    ],
)
def test_jaws_round_to_the_nearest_millimetre_with_ties_to_even(
    centimetres, millimetres
):
    assert rtplan._jaw_mm(centimetres) == millimetres


def test_jaw_that_is_not_finite_is_refused():
    with pytest.raises(ValueError, match="jaw position"):
        rtplan._jaw_mm(float("nan"))


def test_cumulative_weight_at_a_rounding_boundary_uses_the_raw_prefix():
    # The prefix 0.46534949 is close to the boundary between 0.465349 and
    # 0.46535. Dividing by the weights' sum (about 0.999999) would give 0.46535
    # and the native DICOM has 0.465349.
    weights = [0.46534949, 0.53464968, 0.0]
    assert abs(sum(weights) - 1) < 1e-5
    assert rtplan._cumulative_meterset_weights(weights) == [0.0, 0.465349, 1.0]
    assert rtplan._round_significant(0.46534949) == 0.465349
    assert rtplan._round_significant(0.465349501) == 0.46535
    assert rtplan._round_significant(0.0491867499) == 0.0491867


def test_cumulative_weights_never_decrease_and_end_at_one():
    weights = [1e-7, 0.2, 0.3, 0.1234567, 1 - 0.6234568 - 1e-7, 0.0]
    cumulative = rtplan._cumulative_meterset_weights(weights)
    assert cumulative[0] == 0 and cumulative[-1] == 1
    assert cumulative == sorted(cumulative)


def test_weights_summing_slightly_above_one_do_not_decrease():
    weights = [0.5, 0.500008, 0.0, 0.0]
    assert abs(sum(weights) - 1 - 8e-6) < 1e-12
    cumulative = rtplan._cumulative_meterset_weights(weights)
    assert cumulative == sorted(cumulative)
    assert max(cumulative) == 1
    assert cumulative[0] == 0 and cumulative[-1] == 1


@pytest.mark.parametrize("total", [1.00002, 0.99998])
def test_weight_total_outside_tolerance_is_refused(total):
    with pytest.raises(ValueError, match="Dynamic Arc"):
        rtplan._cumulative_meterset_weights([0.5, total - 0.5, 0.0])


@pytest.mark.parametrize(
    "weights",
    [
        [0.5, 0.5],  # the last weight is not 0
        [0.5, 0.4, 0.0],  # does not sum to 1
        [0.6, -0.1, 0.5, 0.0],
        [0.5, float("nan"), 0.0],
        [0.0],
    ],
)
def test_weights_that_are_not_an_arc_are_refused(weights):
    with pytest.raises(ValueError, match="Dynamic Arc"):
        rtplan._cumulative_meterset_weights(weights)


_REFUSED = "Unsupported Pinnacle Dynamic Arc|calibration|monitor unit"


def _refuse(mutate, match=_REFUSED):
    beam, machine, plan = _beam(), _machine(), _plan()
    mutate(beam, machine, plan)
    ds = _plan_dataset()
    with pytest.raises(ValueError, match=match):
        rtplan._add_beam(plan, ds, beam, machine, 1)
    # nothing is written for a refused beam
    assert not ds.BeamSequence
    assert not ds.PatientSetupSequence
    assert not ds.FractionGroupSequence[0].ReferencedBeamSequence


def _manager(beam):
    return beam["CPManager"]["CPManagerObject"]


def _clockwise(beam, machine, plan):
    manager = _manager(beam)
    manager["GantryIsCCW"] = 0
    for cp, angle in zip(manager["ControlPointList"], [0, 2, 4, 6, 8]):
        cp["Gantry"] = angle


def _clockwise_angles_only(beam, machine, plan):
    for cp, angle in zip(_manager(beam)["ControlPointList"], [0, 2, 4, 6, 8]):
        cp["Gantry"] = angle


def _step_of_180(beam, machine, plan):
    _manager(beam)["ControlPointList"][2]["Gantry"] = 182


def _stationary_gantry(beam, machine, plan):
    for cp in _manager(beam)["ControlPointList"]:
        cp["Gantry"] = 10


def _collimator_moves(beam, machine, plan):
    _manager(beam)["ControlPointList"][3]["Collimator"] = 20


def _couch_moves(beam, machine, plan):
    _manager(beam)["ControlPointList"][3]["Couch"] = 5


def _wedge(beam, machine, plan):
    _manager(beam)["ControlPointList"][1]["WedgeContext"]["WedgeName"] = "EDW"


def _count_mismatch(beam, machine, plan):
    _manager(beam)["NumberOfControlPoints"] = POINTS + 1


def _crossed_leaves(beam, machine, plan):
    positions = _manager(beam)["ControlPointList"][2]["MLCLeafPositions"]["RawData"]
    positions["Points[]"] = "-1.0,-1.0," + positions["Points[]"].split(",", 2)[2]


def _leaf_count(beam, machine, plan):
    positions = _manager(beam)["ControlPointList"][2]["MLCLeafPositions"]["RawData"]
    positions["Points[]"] = positions["Points[]"].rsplit(",", 2)[0]


def _closed_jaws(beam, machine, plan):
    cp = _manager(beam)["ControlPointList"][1]
    cp["RightJawPosition"], cp["LeftJawPosition"] = 0, 0


def _jaws_close_after_rounding(beam, machine, plan):
    cp = _manager(beam)["ControlPointList"][1]
    cp["RightJawPosition"], cp["LeftJawPosition"] = 0.02, -0.01


def _missing_key(beam, machine, plan):
    del _manager(beam)["ControlPointList"][1]["Weight"]


def _missing_machine_key(beam, machine, plan):
    del machine["TopJawName"]


@pytest.mark.parametrize(
    "mutate",
    [
        _clockwise,
        _clockwise_angles_only,
        _step_of_180,
        _stationary_gantry,
        _collimator_moves,
        _couch_moves,
        _wedge,
        _count_mismatch,
        _crossed_leaves,
        _leaf_count,
        _closed_jaws,
        _jaws_close_after_rounding,
        _missing_key,
        _missing_machine_key,
        lambda beam, machine, plan: beam.update(UseMLC=0),
        lambda beam, machine, plan: beam.update(Modality="Electrons"),
        lambda beam, machine, plan: beam.update(MachineEnergyName="X-10 MV"),
        lambda beam, machine, plan: beam.update(DynamicBlocks=1),
        lambda beam, machine, plan: beam.update(Compensator={"IsValid": 1}),
        lambda beam, machine, plan: beam.update(RelyOnBolusNames="bolus"),
        lambda beam, machine, plan: beam.update(MonitorUnitsApproximate=1),
        lambda beam, machine, plan: machine.update(Name="Other"),
        lambda beam, machine, plan: machine.update(VersionTimestamp="2020"),
        lambda beam, machine, plan: machine.update(RightJawName="X2"),
        lambda beam, machine, plan: setattr(plan, "patient_position", "HFP"),
        lambda beam, machine, plan: setattr(plan, "patient_position", "FFS"),
    ],
    ids=lambda mutate: getattr(mutate, "__name__", "inline"),
)
def test_unverified_arcs_are_refused_before_anything_is_written(mutate):
    _refuse(mutate)


def test_clockwise_arc_message_names_the_support():
    _refuse(_clockwise, match="counterclockwise")


def test_other_beam_types_are_still_refused():
    for beam_type in ("Step & Shoot MLC", "Dynamic Arc ", "Conformal Arc"):
        beam = _beam()
        beam["SetBeamType"] = beam_type
        with pytest.raises(ValueError, match="only static photon beams"):
            rtplan._add_beam(_plan(), _plan_dataset(), beam, _machine(), 1)


def test_wrap_of_the_gantry_through_zero_is_one_unbroken_arc():
    # 4, 2, 0, 358, 356 degrees turn counterclockwise by 2 degrees each time
    assert rtplan._arc_angles([4, 2, 0, 358, 356]) == [4, 2, 0, 358, 356]
    assert rtplan._arc_angles([4, 2, 0, -2, -4]) == [4, 2, 0, 358, 356]


def test_series_and_sop_instance_uids_differ_and_are_stable():
    plan = _plan()
    sop_uid = "1.2.826.0.1.3680043.8.498.1234"
    series = _series_uid(plan, sop_uid)
    assert series != sop_uid
    assert series == _series_uid(plan, sop_uid)
    assert series != _series_uid(plan, sop_uid + "5")


def test_the_input_records_are_not_modified():
    beam, machine = _beam(), _machine()
    before = copy.deepcopy((beam, machine))
    rtplan._add_beam(_plan(), _plan_dataset(), beam, machine, 1)
    assert (beam, machine) == before
