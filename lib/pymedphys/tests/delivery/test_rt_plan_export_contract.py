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

from pymedphys._imports import numpy as np
from pymedphys._imports import pydicom, pytest

import pymedphys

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
    template = _save_and_read(original, tmp_path / "template.dcm")
    delivery = pymedphys.Delivery.from_dicom(template)
    np.testing.assert_array_equal(delivery.mu, [0, 60])
    reread = _save_and_read(delivery.to_dicom(template), tmp_path / "written.dcm")
    assert reread.BeamSequence[1] == template.BeamSequence[1]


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
    width = 10 if source_moves else 15
    assert (
        last.BeamLimitingDevicePositionSequence[1].LeafJawPositions
        == [-width] * 4 + [width] * 4
    )
    np.testing.assert_array_equal(pymedphys.Delivery.from_dicom(reread).mu, [0, 60])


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
