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

"""Saved RT Plan units, geometry, angles, and device coordinates."""

import copy

from pymedphys._imports import numpy as np
from pymedphys._imports import pydicom, pytest

import pymedphys
from pymedphys.tests.dicom._synthetic_rtdose import rtdose

from pymedphys.tests.dicom.conftest import (  # pylint: disable=unused-import
    fixture_pydicom_behaviour,  # noqa: F401
)

from .test_from_dicom import _field, _plan_referencing
from .test_to_dicom import _item, _two_control_point_plan
from .test_to_dicom_gantry_assignment import _write_synthetic_rt_plan


def _template(meterset=20, unit="MU", dynamic=False):
    plan = _two_control_point_plan((0, 0), (0, 0))
    plan.FractionGroupSequence[0].ReferencedBeamSequence[0].BeamMeterset = meterset
    beam = plan.BeamSequence[0]
    if unit is not None:
        beam.PrimaryDosimeterUnit = unit
    beam.BeamType = "DYNAMIC" if dynamic else "STATIC"
    for index, point in enumerate(beam.ControlPointSequence):
        width = 15 - 5 * index if dynamic else 15
        jaws, leaves = point.BeamLimitingDevicePositionSequence
        jaws.LeafJawPositions = [-10, 10]
        leaves.LeafJawPositions = [-width] * 4 + [width] * 4
    return plan


def _save_and_read(plan, filepath):
    _write_synthetic_rt_plan(plan, filepath)
    return pydicom.dcmread(filepath)


@pytest.mark.parametrize("unit", ["MINUTE", "UNKNOWN"])
def test_cannot_read_explicit_non_mu_as_monitor_units(tmp_path, unit):
    source = _save_and_read(_template(60, unit), tmp_path / "source.dcm")
    with pytest.raises(ValueError, match="Primary Dosimeter Unit"):
        pymedphys.Delivery.from_dicom(source)


@pytest.mark.parametrize("meterset", [0, 20])
def test_cannot_write_60_mu_as_60_minutes(tmp_path, meterset):
    delivery = pymedphys.Delivery.from_dicom(_template(60))
    template = _save_and_read(_template(meterset, "MINUTE"), tmp_path / "minutes.dcm")
    with pytest.raises(ValueError, match="Primary Dosimeter Unit"):
        delivery.to_dicom(template)
    assert (
        template.FractionGroupSequence[0].ReferencedBeamSequence[0].BeamMeterset
        == meterset
    )


@pytest.mark.parametrize("setup", [True, False])
def test_unused_beam_keeps_its_original_unit(tmp_path, setup):
    active = _field(1, 90, 6, 15)
    other = _field(2, 0, 6, 15)
    other.PrimaryDosimeterUnit = "MINUTE"
    if setup:
        other.TreatmentDeliveryType = "SETUP"
    original = _plan_referencing((active, 60), (other, 10 if setup else 0))
    original.FractionGroupSequence[0].ReferencedBeamSequence[
        1
    ].BeamDeliveryDurationLimit = 5
    template = _save_and_read(original, tmp_path / "template.dcm")
    delivery = pymedphys.Delivery.from_dicom(template)
    np.testing.assert_array_equal(delivery.mu, [0, 60])
    reread = _save_and_read(delivery.to_dicom(template), tmp_path / "written.dcm")
    assert reread.BeamSequence[1] == template.BeamSequence[1]
    assert (
        reread.FractionGroupSequence[0]
        .ReferencedBeamSequence[1]
        .BeamDeliveryDurationLimit
        == 5
    )


@pytest.mark.parametrize("declare", [False, True])
@pytest.mark.parametrize("meterset", [0, 20])
def test_template_must_not_clip_a_30_mm_leaf_opening_to_4_mm(
    tmp_path, declare, meterset
):
    delivery = pymedphys.Delivery.from_dicom(_template(60))
    template = _template(meterset)
    beam = template.BeamSequence[0]
    if declare:
        beam.BeamLimitingDeviceSequence.append(
            _item(RTBeamLimitingDeviceType="ASYMX", NumberOfLeafJawPairs=1)
        )
    for point in beam.ControlPointSequence:
        point.BeamLimitingDevicePositionSequence.append(
            _item(RTBeamLimitingDeviceType="ASYMX", LeafJawPositions=[-2, 2])
        )
    template = _save_and_read(template, tmp_path / "clipped.dcm")
    with pytest.raises(ValueError, match="beam limiting device"):
        delivery.to_dicom(template)


@pytest.mark.parametrize("unit", ["MU", None])
@pytest.mark.parametrize("source_moves", [True, False])
@pytest.mark.parametrize("template_moves", [True, False])
def test_beam_type_matches_written_control_points(
    tmp_path, unit, source_moves, template_moves
):
    source = _save_and_read(_template(60, unit, source_moves), tmp_path / "source.dcm")
    template = _save_and_read(
        _template(20, unit, template_moves), tmp_path / "template.dcm"
    )
    written = pymedphys.Delivery.from_dicom(source).to_dicom(template)
    reread = _save_and_read(written, tmp_path / "written.dcm")
    beam = reread.BeamSequence[0]
    assert beam.get("PrimaryDosimeterUnit") == unit
    assert beam.BeamType == ("DYNAMIC" if source_moves else "STATIC")
    assert reread.FractionGroupSequence[0].ReferencedBeamSequence[0].BeamMeterset == 60
    first, last = beam.ControlPointSequence
    assert [first.CumulativeMetersetWeight, last.CumulativeMetersetWeight] == [0, 1]
    assert (
        first.BeamLimitingDevicePositionSequence[1].LeafJawPositions
        == [-15] * 4 + [15] * 4
    )
    if source_moves:
        (leaves,) = last.BeamLimitingDevicePositionSequence
        assert leaves.RTBeamLimitingDeviceType == "MLCX"
        assert leaves.LeafJawPositions == [-10] * 4 + [10] * 4
    else:
        assert "BeamLimitingDevicePositionSequence" not in last
    assert pymedphys.Delivery.from_dicom(reread) == pymedphys.Delivery.from_dicom(
        source
    )


@pytest.mark.parametrize(
    "keyword, start, end",
    [
        ("TableTopLateralPosition", 0, 10),
        ("PatientSupportAngle", 0, 20),
        ("PatientSupportRotationDirection", "CW", "NONE"),
        ("PatientSupportRotationDirection", "NONE", "CW"),
        ("TableTopPitchRotationDirection", "NONE", "CC"),
        ("IsocenterPosition", [0, 0, 0], [0, 1, 0]),
        ("GantryPitchAngle", 0, 10),
    ],
)
def test_refuse_unmodelled_template_motion(tmp_path, keyword, start, end):
    template = _template(20)
    first, last = template.BeamSequence[0].ControlPointSequence
    setattr(first, keyword, start)
    setattr(last, keyword, end)
    template = _save_and_read(template, tmp_path / "template.dcm")
    delivery = pymedphys.Delivery.from_dicom(_template(60))
    with pytest.raises(ValueError, match="unsupported motion"):
        delivery.to_dicom(template)


@pytest.mark.parametrize("decimal", [False, True])
@pytest.mark.parametrize("dtype", [np.float32, np.float64])
def test_decimal_strings_are_finite_and_fit_in_16_bytes(
    tmp_path, monkeypatch, dtype, decimal
):
    template_path = tmp_path / "template.dcm"
    _write_synthetic_rt_plan(_template(), template_path)
    mlc = np.full((2, 4, 2), 1.2, dtype=dtype)
    jaw = np.full((2, 2), 2.4, dtype=dtype)
    if dtype == np.float64:
        mlc[1, 0] = [np.pi, np.sqrt(2)]
        jaw[1, 1] = 1 / 3
    delivery = pymedphys.Delivery([0, 60], [0, 0], [0, 0], mlc, jaw)
    previous = pydicom.config.use_DS_decimal
    try:
        monkeypatch.setattr(
            pydicom.config.settings, "writing_validation_mode", pydicom.config.RAISE
        )
        pydicom.config.DS_decimal(decimal)
        with pydicom.config.strict_reading():
            written = delivery.to_dicom(pydicom.dcmread(template_path))
            reread = _save_and_read(written, tmp_path / "written.dcm")
            for element in reread.iterall():
                if element.VR != "DS" or element.is_empty:
                    continue
                values = element.value if element.VM > 1 else [element.value]
                for value in values:
                    assert len(value.original_string.encode("ascii")) <= 16
                    assert np.isfinite(float(value))
            restored = pymedphys.Delivery.from_dicom(reread)
            if dtype == np.float32:
                np.testing.assert_array_equal(
                    np.asarray(restored.jaw, dtype=dtype), jaw
                )
                np.testing.assert_array_equal(
                    np.asarray(restored.mlc, dtype=dtype), mlc
                )
            else:
                # A signed value between 1 and 10 has room for 13 decimal
                # places. Each stored position is within one rounding unit.
                np.testing.assert_allclose(
                    np.asarray(restored.jaw, dtype=float), jaw, rtol=0, atol=5e-14
                )
                np.testing.assert_allclose(
                    np.asarray(restored.mlc, dtype=float), mlc, rtol=0, atol=5e-14
                )
    finally:
        pydicom.config.DS_decimal(previous)


@pytest.mark.parametrize("device", ["mlc", "jaw"])
@pytest.mark.parametrize("value", [np.nan, np.inf, -np.inf])
def test_nonfinite_positions_are_not_decimal_strings(device, value):
    mlc = np.full((2, 4, 2), 1.2)
    jaw = np.full((2, 2), 2.4)
    positions = mlc if device == "mlc" else jaw
    positions.flat[0] = value
    delivery = pymedphys.Delivery([0, 60], [0, 0], [0, 0], mlc, jaw)
    with pytest.raises(ValueError, match="finite"):
        delivery.to_dicom(_template())


@pytest.mark.parametrize(
    "attribute,first,last", [("DoseRateSet", 300, 600), ("NominalBeamEnergy", 6, 10)]
)
def test_changing_beam_settings_cannot_be_replayed_from_endpoints(
    tmp_path, attribute, first, last
):
    template = _template(dynamic=True)
    points = template.BeamSequence[0].ControlPointSequence
    setattr(points[0], attribute, first)
    setattr(points[-1], attribute, last)
    template = _save_and_read(template, tmp_path / "varying.dcm")
    measured = pymedphys.Delivery(
        [0, 20, 40, 60], [0] * 4, [0] * 4, np.full((4, 4, 2), 15), np.full((4, 2), 10)
    )
    with pytest.raises(ValueError, match=attribute):
        measured.to_dicom(template)

    # Omitting a setting after the first point preserves its original value.
    delattr(template.BeamSequence[0].ControlPointSequence[-1], attribute)
    output = _save_and_read(measured.to_dicom(template), tmp_path / "fixed.dcm")
    beam = output.BeamSequence[0]
    assert beam.BeamType == "STATIC"
    assert len(beam.ControlPointSequence) == 4
    assert getattr(beam.ControlPointSequence[0], attribute) == first
    assert all(
        point.get(attribute, first) == first for point in beam.ControlPointSequence
    )


@pytest.mark.usefixtures("pydicom_behaviour")
def test_changed_plan_has_independent_identity_and_no_approval(tmp_path):
    active = _field(1, 0, 6, 15)
    setup = _field(2, 90, 6, 15)
    setup.TreatmentDeliveryType = "SETUP"
    plan = _plan_referencing((active, 20), (setup, 0))
    plan.ApprovalStatus = "APPROVED"
    plan.RTPlanDate = plan.InstanceCreationDate = "20260101"
    plan.RTPlanTime = plan.InstanceCreationTime = "120000"
    plan.SOPInstanceStatus = "AO"
    plan.SOPAuthorizationDateTime = "20260101120000"
    plan.SOPAuthorizationComment = "Synthetic"
    plan.AuthorizationEquipmentCertificationNumber = "42"
    assertion = _item()
    assertion.add_new(
        0x00440101,
        "SQ",
        [
            _item(
                CodeValue="131316",
                CodingSchemeDesignator="DCM",
                CodeMeaning="Plan QA passed",
            )
        ],
    )
    plan.add_new(0x00440110, "SQ", [assertion])
    plan.ReviewerName = "Synthetic"
    plan.ReviewDate = "20260101"
    plan.ReviewTime = "120000"
    for item in (plan, setup, active.ControlPointSequence[0]):
        item.DigitalSignaturesSequence = [_item(MACIDNumber=1)]
        item.MACParametersSequence = [_item(MACIDNumber=1)]

    template = _save_and_read(plan, tmp_path / "template.dcm")
    uid = template.SOPInstanceUID
    delivery = pymedphys.Delivery.from_dicom(
        _plan_referencing((_field(1, 0, 6, 15), 60))
    )
    result = delivery.to_dicom(template)
    assert result.SOPInstanceUID != uid
    assert result.SOPInstanceUID != delivery.to_dicom(template).SOPInstanceUID
    assert result.file_meta.MediaStorageSOPInstanceUID == result.SOPInstanceUID
    assert result.file_meta.MediaStorageSOPClassUID == pydicom.uid.RTPlanStorage
    # Save directly. The synthetic input writer would replace the very IDs under test.
    result.save_as(tmp_path / "result.dcm", enforce_file_format=True)
    saved = pydicom.dcmread(tmp_path / "result.dcm")
    assert (
        saved.SOPInstanceUID
        == saved.file_meta.MediaStorageSOPInstanceUID
        == result.SOPInstanceUID
    )
    assert saved.ApprovalStatus == "UNAPPROVED"
    assert 0x00440110 not in saved
    assert not saved.RTPlanDate and not saved.RTPlanTime
    for key in (
        "ReviewerName",
        "ReviewDate",
        "ReviewTime",
        "InstanceCreationDate",
        "InstanceCreationTime",
        "SOPInstanceStatus",
        "SOPAuthorizationDateTime",
        "SOPAuthorizationComment",
        "AuthorizationEquipmentCertificationNumber",
    ):
        assert key not in saved
    assert not any(
        elem.keyword in {"DigitalSignaturesSequence", "MACParametersSequence"}
        for elem in saved.iterall()
    )
    assert [
        beam.BeamMeterset
        for beam in saved.FractionGroupSequence[0].ReferencedBeamSequence
    ] == [60, 0]
    assert template == pydicom.dcmread(tmp_path / "template.dcm")
    assert template.file_meta.MediaStorageSOPInstanceUID == uid


def test_rewritten_beam_discards_calculated_doses_but_keeps_prescription(tmp_path):
    from .test_from_dicom import _beam

    beam = _beam(1, 0, (0, 0.25, 0.25, 1), 1)
    plan = _plan_referencing((beam, 80))
    group = plan.FractionGroupSequence[0]
    group.BeamDoseMeaning = "BEAM_LEVEL"
    reference = group.ReferencedBeamSequence[0]
    reference.BeamDose = 0.8
    reference.BeamDoseType = "PHYSICAL"
    reference.AlternateBeamDose = 0.88
    reference.AlternateBeamDoseType = "EFFECTIVE"
    for node in (plan, group, beam, *beam.ControlPointSequence):
        node.ReferencedDoseSequence = [
            _item(
                ReferencedSOPClassUID=pydicom.uid.RTDoseStorage,
                ReferencedSOPInstanceUID="2.25.8",
            )
        ]
    plan.DoseReferenceSequence = [
        _item(DoseReferenceNumber=1, TargetPrescriptionDose=2)
    ]
    beam.ReferencedDoseReferenceSequence = [
        _item(
            ReferencedDoseReferenceNumber=1,
            BeamDoseVerificationControlPointSequence=[
                _item(ReferencedControlPointIndex=i) for i in (0, 3)
            ],
        )
    ]
    template = _save_and_read(plan, tmp_path / "plan.dcm")
    delivery = pymedphys.Delivery.from_dicom(
        _plan_referencing((_field(1, 0, 6, 15), 120))
    )
    exported = delivery.to_dicom(template)
    exported.save_as(tmp_path / "out.dcm", enforce_file_format=True)
    saved = pydicom.dcmread(tmp_path / "out.dcm")
    assert saved.DoseReferenceSequence == template.DoseReferenceSequence
    assert saved.BeamSequence[0].NumberOfControlPoints == 2
    assert "ReferencedDoseReferenceSequence" not in saved.BeamSequence[0]
    assert not any(elem.keyword == "ReferencedDoseSequence" for elem in saved.iterall())
    written = saved.FractionGroupSequence[0].ReferencedBeamSequence[0]
    assert written.BeamMeterset == 120
    for key in (
        "BeamDose",
        "BeamDoseType",
        "AlternateBeamDose",
        "AlternateBeamDoseType",
    ):
        assert key not in written
        assert key in template.FractionGroupSequence[0].ReferencedBeamSequence[0]


@pytest.mark.usefixtures("pydicom_behaviour")
def test_short_irradiation_and_hold_stay_distinct_on_disk(tmp_path):
    template = _template(meterset=120)
    template.BeamSequence[0].FinalCumulativeMetersetWeight = 1
    shape = pymedphys.Delivery.from_dicom(_template())
    # A collimator moves across 0.00001 MU, then returns during a hold.
    mu = [0, 60, 60.00001, 60.00001, 120]
    delivery = pymedphys.Delivery(
        mu, [0] * 5, [0, 0, 1, 0, 0], [shape.mlc[0]] * 5, [shape.jaw[0]] * 5
    )
    saved = _save_and_read(delivery.to_dicom(template), tmp_path / "short.dcm")
    beam = saved.BeamSequence[0]
    weights = [
        float(point.CumulativeMetersetWeight) for point in beam.ControlPointSequence
    ]
    assert weights[1] < weights[2] == weights[3]
    assert beam.BeamType == "DYNAMIC"
    # A DS near 0.5 has up to 14 fractional digits plus "0.".
    np.testing.assert_allclose(np.array(weights) * 120, mu, rtol=0, atol=120 * 1e-14)


def test_unencodable_short_irradiation_is_not_written_as_a_hold():
    shape = pymedphys.Delivery.from_dicom(_template())
    delivery = pymedphys.Delivery(
        [0, 60, np.nextafter(60.0, 61.0), 120],
        [0] * 4,
        [0, 0, 1, 1],
        [shape.mlc[0]] * 4,
        [shape.jaw[0]] * 4,
    )
    with pytest.raises(ValueError, match="irradiation interval"):
        delivery.to_dicom(_template(meterset=120))


def test_duration_limit_requires_independent_reassessment(tmp_path):
    plan = _template()
    plan.FractionGroupSequence[0].ReferencedBeamSequence[
        0
    ].BeamDeliveryDurationLimit = 3
    plan.BeamSequence[0].ControlPointSequence[0].DoseRateSet = 600
    template = _save_and_read(plan, tmp_path / "limited.dcm")
    # 120 MU at 600 MU/min takes 12 seconds even without holds.
    with pytest.raises(ValueError, match="BeamDeliveryDurationLimit"):
        pymedphys.Delivery.from_dicom(_template(120)).to_dicom(template)
    assert (
        template.FractionGroupSequence[0]
        .ReferencedBeamSequence[0]
        .BeamDeliveryDurationLimit
        == 3
    )


@pytest.mark.parametrize("gantry", [0, 360])
@pytest.mark.parametrize("setup", [False, True])
def test_changed_axis_cannot_reuse_a_template_surface(tmp_path, gantry, setup):
    active = _field(1, 2.290610042639, 6, 15)
    other = _field(2, 0, 6, 15)
    other.TreatmentDeliveryType = "SETUP"
    for beam, x, distance in ((active, 4, 899.920032), (other, 6, 900)):
        beam.SourceAxisDistance = 1000
        for point in beam.ControlPointSequence:
            point.IsocenterPosition = [0, 0, 0]
            point.SurfaceEntryPoint = [x, -100, 0]
            point.SourceToSurfaceDistance = distance
            point.ExternalContourEntryPoint = [x, -100, 0]
            point.SourceToExternalContourDistance = distance
    beams = [(active, 20)]
    if setup:
        beams.append((other, 0))
    template = _save_and_read(_plan_referencing(*beams), tmp_path / "angled.dcm")
    delivery = pymedphys.Delivery.from_dicom(
        _plan_referencing((_field(1, 0, 6, 15), 20))
    )
    written = delivery._replace(gantry=(gantry, gantry)).to_dicom(template)
    saved = _save_and_read(written, tmp_path / "changed.dcm")
    # The plane y=-100 intersects the old axis at x=100 tan(theta)=4.
    # At zero degrees x=0, so D=1+0.05x Gy should give 1 Gy, not 1.2.
    shape = (2, 3, 5)
    dose = rtdose(
        "HFS",
        position=(0, -100, 0),
        shape=shape,
        pixel_spacing=(10, 2),
        pixel_values=np.broadcast_to(10000 + 1000 * np.arange(5), shape),
    )
    with pytest.raises(ValueError, match="SourceToSurfaceDistance"):
        pymedphys.dicom.depth_dose([10], dose, saved)
    with pytest.raises(ValueError, match="SourceToSurfaceDistance"):
        pymedphys.dicom.profile([0], 10, "crossplane", dose, saved)
    for point in saved.BeamSequence[0].ControlPointSequence:
        for key in (
            "SurfaceEntryPoint",
            "ExternalContourEntryPoint",
            "SourceToSurfaceDistance",
            "SourceToExternalContourDistance",
        ):
            assert key not in point
    assert template.BeamSequence[0].ControlPointSequence[0].SurfaceEntryPoint == [
        4,
        -100,
        0,
    ]
    if setup:
        assert saved.BeamSequence[1].ControlPointSequence[0].SurfaceEntryPoint == [
            6,
            -100,
            0,
        ]
    else:
        first = saved.BeamSequence[0].ControlPointSequence[0]
        first.SurfaceEntryPoint = [0, -100, 0]
        first.SourceToSurfaceDistance = 900
        assert pymedphys.dicom.depth_dose([10], dose, saved) == 1
        assert pymedphys.dicom.profile([0], 10, "crossplane", dose, saved) == 1


def test_equivalent_gantry_retains_surface(tmp_path):
    plan = _template()
    first = plan.BeamSequence[0].ControlPointSequence[0]
    first.SurfaceEntryPoint = [0, -100, 0]
    first.SourceToSurfaceDistance = 900
    delivery = pymedphys.Delivery.from_dicom(plan)._replace(gantry=(360, 360))
    saved = _save_and_read(delivery.to_dicom(plan), tmp_path / "alias.dcm")
    point = saved.BeamSequence[0].ControlPointSequence[0]
    assert point.SurfaceEntryPoint == [0, -100, 0]
    assert point.SourceToSurfaceDistance == 900


@pytest.mark.parametrize("exposure", [20, None])
def test_planned_verification_requires_reassessment(tmp_path, exposure):
    plan = _template(meterset=20)
    acquisition = _item(StartCumulativeMetersetWeight=0, EndCumulativeMetersetWeight=1)
    if exposure is not None:
        acquisition.MetersetExposure = exposure
    plan.BeamSequence[0].PlannedVerificationImageSequence = [acquisition]
    template = _save_and_read(plan, tmp_path / "verification.dcm")
    # The new beam cannot supply a 20 MU acquisition. With weights alone
    # the acquisition would span 5 MU instead of 20 MU.
    with pytest.raises(ValueError, match="PlannedVerificationImageSequence"):
        pymedphys.Delivery.from_dicom(_template(5)).to_dicom(template)
    assert template == pydicom.dcmread(tmp_path / "verification.dcm")


def test_unused_setup_beam_keeps_its_verification_instructions(tmp_path):
    active = _field(1, 0, 6, 15)
    setup = _field(2, 90, 6, 15)
    setup.TreatmentDeliveryType = "SETUP"
    setup.PlannedVerificationImageSequence = [_item(MetersetExposure=2)]
    template = _plan_referencing((active, 20), (setup, 2))
    source = _plan_referencing((_field(1, 0, 6, 15), 5))
    output = pymedphys.Delivery.from_dicom(source).to_dicom(template)
    saved = _save_and_read(output, tmp_path / "setup.dcm")
    assert (
        saved.BeamSequence[1].PlannedVerificationImageSequence[0].MetersetExposure == 2
    )
    assert [
        beam.BeamMeterset
        for beam in saved.FractionGroupSequence[0].ReferencedBeamSequence
    ] == [5, 2]


def test_discarding_an_intermediate_point_cannot_hide_inconsistent_surfaces():
    template = _template()
    beam = template.BeamSequence[0]
    first, last = beam.ControlPointSequence
    beam.NumberOfControlPoints = 3
    middle = copy.deepcopy(first)
    middle.ControlPointIndex = 1
    middle.CumulativeMetersetWeight = 0.5
    last.ControlPointIndex = 2
    beam.ControlPointSequence.insert(1, middle)
    for point, y in [(first, -100), (middle, -96), (last, -100)]:
        point.SurfaceEntryPoint = [0, y, 0]
        point.SourceToSurfaceDistance = 1000 + y
    written = pymedphys.Delivery.from_dicom(_template()).to_dicom(template)
    for point in written.BeamSequence[0].ControlPointSequence:
        assert "SurfaceEntryPoint" not in point
        assert "SourceToSurfaceDistance" not in point


@pytest.mark.parametrize("implicit", [False, True])
@pytest.mark.parametrize(
    "angle,expected", [("719.51", 359.51), ("-360.0011", 359.9989), ("1e27", 280)]
)
@pytest.mark.parametrize("decimal", [False, True])
def test_context_independent_dicom_positions(
    tmp_path, implicit, angle, expected, decimal
):
    from decimal import localcontext

    plan = _template()
    for point in plan.BeamSequence[0].ControlPointSequence:
        point.BeamLimitingDeviceAngle = angle
        jaws, leaves = point.BeamLimitingDevicePositionSequence
        jaws.LeafJawPositions = [-123.456, 100]
        leaves.LeafJawPositions = [-12.345] * 4 + [10] * 4
    path = tmp_path / "positions.dcm"
    _write_synthetic_rt_plan(plan, path)
    if implicit:
        plan.file_meta.TransferSyntaxUID = pydicom.uid.ImplicitVRLittleEndian
        plan.save_as(path, enforce_file_format=True)
    previous = pydicom.config.use_DS_decimal
    try:
        pydicom.config.DS_decimal(decimal)
        for precision in (3, 4, 28):
            with localcontext(prec=precision):
                delivery = pymedphys.Delivery.from_dicom(pydicom.dcmread(path))
            assert delivery.jaw[0][1] == 123.456
            assert delivery.mlc[0][0][1] == 12.345
            saved = _save_and_read(delivery.to_dicom(plan), tmp_path / "out.dcm")
            for point in saved.BeamSequence[0].ControlPointSequence:
                assert float(point.BeamLimitingDeviceAngle) == expected
    finally:
        pydicom.config.DS_decimal(previous)


@pytest.mark.parametrize("positions", [[4], [-100, 100, 4]])
def test_asymmetric_jaw_requires_exactly_one_pair(positions):
    plan = _template()
    for point in plan.BeamSequence[0].ControlPointSequence:
        point.BeamLimitingDevicePositionSequence[0].LeafJawPositions = positions
    with pytest.raises(ValueError, match="jaw pair"):
        pymedphys.Delivery.from_dicom(plan)


def test_decimal_final_weight_does_not_require_implicit_float_comparison(tmp_path):
    from decimal import FloatOperation, localcontext

    path = tmp_path / "template.dcm"
    _write_synthetic_rt_plan(_template(), path)
    previous = pydicom.config.use_DS_decimal
    try:
        pydicom.config.DS_decimal(True)
        template = pydicom.dcmread(path)
        delivery = pymedphys.Delivery.from_dicom(template)
        with localcontext(prec=3) as context:
            context.traps[FloatOperation] = True
            written = delivery.to_dicom(template)
        saved = _save_and_read(written, tmp_path / "derived.dcm")
        assert pymedphys.Delivery.from_dicom(saved).mu == delivery.mu
    finally:
        pydicom.config.DS_decimal(previous)
