# Copyright (C) 2026 Matthew Jennings
# Copyright (C) 2026 Marchant Van der Walt
# Copyright (C) 2020 Simon Biggs

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.


from copy import deepcopy

from pymedphys._imports import numpy as np
from pymedphys._imports import pydicom, pytest

import pymedphys

from .test_from_dicom import (
    _assert_fixed_energy_and_jaws,
    _beam,
    _field,
    _plan_referencing,
    _plan_with_competing_fraction_groups,
)


def _prepositioned_field(preposition, first_irradiating_angle, last_irradiating_angle):
    beam = _beam(2, preposition, (0.0, 0.0, 1.0), 1.0)
    first, start, end = beam.ControlPointSequence
    first.GantryRotationDirection = "CW"
    start.GantryAngle = first_irradiating_angle
    end.GantryAngle = last_irradiating_angle
    start.GantryRotationDirection = (
        "NONE" if first_irradiating_angle == last_irradiating_angle else "CW"
    )
    end.GantryRotationDirection = "NONE"
    beam.BeamType = (
        "STATIC" if first_irradiating_angle == last_irradiating_angle else "DYNAMIC"
    )
    for point in beam.ControlPointSequence:
        point.NominalBeamEnergy = 15
        point.BeamLimitingDevicePositionSequence[0].LeafJawPositions = [-40, 40]

    return beam


def _write_synthetic_rt_plan(plan, filepath):
    plan.SOPClassUID = pydicom.uid.RTPlanStorage
    plan.SOPInstanceUID = pydicom.uid.generate_uid()
    plan.file_meta = pydicom.dataset.FileMetaDataset()
    plan.file_meta.TransferSyntaxUID = pydicom.uid.ExplicitVRLittleEndian
    plan.save_as(filepath, enforce_file_format=True)


def test_to_dicom_refuses_a_prepositioned_beam_with_the_same_irradiation_angle(
    tmp_path,
):
    narrow = _field(1, 1, 6, 20)
    narrow.BeamType = "STATIC"
    wide = _prepositioned_field(0, 1, 1)
    original = _plan_referencing((narrow, 0.0), (wide, 60.0))
    template = _plan_referencing((deepcopy(narrow), 40.0), (deepcopy(wide), 0.0))
    original_path = tmp_path / "original.dcm"
    template_path = tmp_path / "template.dcm"
    _write_synthetic_rt_plan(original, original_path)
    _write_synthetic_rt_plan(template, template_path)

    delivery = pymedphys.Delivery.from_dicom(original_path, 1)
    template = pydicom.dcmread(template_path)
    np.testing.assert_array_equal(delivery.mu, [0, 0, 60])
    np.testing.assert_array_equal(delivery.gantry, [0, 1, 1])

    with pytest.raises(ValueError, match="zero-meterset template beam received"):
        delivery.to_dicom(template, fraction_group_number=1)


@pytest.mark.parametrize(
    "last_irradiating_angle",
    [20, 21],
    ids=["static-irradiation", "moving-irradiation"],
)
def test_to_dicom_preserves_prepositioned_beam_that_irradiates_elsewhere(
    last_irradiating_angle,
):
    narrow = _field(1, 1, 6, 20)
    wide = _prepositioned_field(1, 20, last_irradiating_angle)
    template = _plan_referencing((narrow, 40.0), (wide, 0.0))
    delivery = pymedphys.Delivery.from_dicom(template, 1)

    written = delivery.to_dicom(template, fraction_group_number=1)
    refs = written.FractionGroupSequence[0].ReferencedBeamSequence
    assert [ref.BeamMeterset for ref in refs] == [40, 0]
    assert written.BeamSequence[0].ControlPointSequence[0].NominalBeamEnergy == 6
    assert written.BeamSequence[1] == wide


@pytest.mark.parametrize("blank_weights", [None, ""], ids=["missing", "blank"])
def test_to_dicom_refuses_overlapping_geometry_without_irradiation_weights(
    blank_weights,
):
    narrow = _field(1, 1, 6, 20)
    wide = _prepositioned_field(0, 20, 20)
    wide.ControlPointSequence[1].CumulativeMetersetWeight = blank_weights
    template = _plan_referencing((narrow, 40.0), (wide, 0.0))
    delivery = pymedphys.Delivery.from_dicom(template, 1)

    with pytest.raises(ValueError, match="zero-meterset template beam received"):
        delivery.to_dicom(template, fraction_group_number=1)


@pytest.mark.parametrize(
    ("measured_angle", "start", "end"),
    [
        (1.4, 4.4, 4.4),
        (1.5, 4.5, 4.5),
        (4.4, 1.4, 1.4),
        (1.4, 358.4, 358.4),
        (359.7, 2.7, 4.0),
    ],
)
def test_to_dicom_counts_the_inclusive_boundary_of_a_possible_field(
    measured_angle, start, end
):
    narrow = _field(1, measured_angle, 6, 20)
    wide = _prepositioned_field(180, start, end)
    template = _plan_referencing((narrow, 40.0), (wide, 0.0))
    source = _plan_referencing((_field(2, measured_angle, 15, 40), 60.0))
    delivery = pymedphys.Delivery.from_dicom(source, 1)

    with pytest.raises(ValueError, match="zero-meterset template beam received"):
        delivery.to_dicom(template, fraction_group_number=1)


@pytest.mark.parametrize("irradiation_angle", [4.400001, 358.399999])
def test_to_dicom_preserves_a_possible_field_just_outside_the_window(irradiation_angle):
    narrow = _field(1, 1.4, 6, 20)
    wide = _prepositioned_field(180, irradiation_angle, irradiation_angle)
    template = _plan_referencing((narrow, 40.0), (wide, 0.0))
    delivery = pymedphys.Delivery.from_dicom(template, 1)

    written = delivery.to_dicom(template, fraction_group_number=1)
    assert written.BeamSequence[1] == wide
    assert [
        reference.BeamMeterset
        for reference in written.FractionGroupSequence[0].ReferencedBeamSequence
    ] == [40, 0]


@pytest.mark.parametrize("direction", ["NONE", "CW", "CC"])
@pytest.mark.parametrize("prepositions", [False, True])
def test_to_dicom_distinguishes_stationary_aliases_from_a_full_turn(
    direction, prepositions
):
    narrow = _field(1, 90, 6, 20)
    if prepositions:
        alternate = _prepositioned_field(90, 0, 0)
    else:
        alternate = _field(2, 0, 15, 40)
    start, last = alternate.ControlPointSequence[-2:]
    start.GantryRotationDirection = direction
    last.GantryAngle = 360
    last.GantryRotationDirection = "NONE"
    template = _plan_referencing((narrow, 40.0), (alternate, 0.0))
    delivery = pymedphys.Delivery.from_dicom(template, 1)

    if direction == "NONE":
        written = delivery.to_dicom(template, fraction_group_number=1)
        assert written.BeamSequence[1] == alternate
        np.testing.assert_array_equal(
            pymedphys.Delivery.from_dicom(written).mu, [0, 40]
        )
    else:
        with pytest.raises(ValueError, match="zero-meterset template beam received"):
            delivery.to_dicom(template, fraction_group_number=1)


@pytest.mark.parametrize(
    ("neighbour_angle", "error"),
    [
        (-180, "more than one template beam"),
        (181, "positive monitor units to every template beam"),
    ],
    ids=["same-orientation", "neighbouring-orientation"],
)
@pytest.mark.parametrize("stationary_angles", [(180, -180), (-180, 180)])
def test_to_dicom_refuses_wrong_field_near_signed_angle_boundary(
    tmp_path, neighbour_angle, error, stationary_angles
):
    narrow = _field(1, neighbour_angle, 6, 20)
    wide = _field(2, stationary_angles[0], 15, 40)
    for beam in (narrow, wide):
        beam.BeamType = "STATIC"
        for point in beam.ControlPointSequence:
            point.GantryRotationDirection = "NONE"
    wide.ControlPointSequence[-1].GantryAngle = stationary_angles[1]
    source = _plan_referencing((narrow, 0.0), (wide, 60.0))
    template = _plan_referencing((deepcopy(narrow), 40.0), (deepcopy(wide), 0.0))
    source_path = tmp_path / "source.dcm"
    template_path = tmp_path / "template.dcm"
    _write_synthetic_rt_plan(source, source_path)
    _write_synthetic_rt_plan(template, template_path)

    delivery = pymedphys.Delivery.from_dicom(source_path, 1)
    np.testing.assert_array_equal(delivery.mu, [0, 60])
    np.testing.assert_array_equal(delivery.gantry, [-180, -180])

    with pytest.raises(ValueError, match=error):
        delivery.to_dicom(pydicom.dcmread(template_path), fraction_group_number=1)


@pytest.mark.parametrize("measured_angle", [-180, 180])
def test_to_dicom_does_not_skip_a_group_with_equivalent_beams(measured_angle):
    narrow = _field(1, -180, 6, 20)
    wide = _field(2, 180, 15, 40)
    other = _field(3, measured_angle, 10, 30)
    source = _plan_referencing((_field(4, measured_angle, 15, 40), 60.0))
    template = _plan_with_competing_fraction_groups(
        [(narrow, 20.0), (wide, 40.0)], [(other, 60.0)]
    )
    delivery = pymedphys.Delivery.from_dicom(source, 1)

    with pytest.raises(ValueError, match=r"beam assignments in fraction group.*\[1\]"):
        delivery.to_dicom(template)


@pytest.mark.parametrize("other_signed_angle", [180.5, -180])
def test_to_dicom_uses_a_circular_window_for_a_lone_beam(other_signed_angle):
    template = _plan_referencing((_field(1, 180, 6, 20), 60.0))
    near = _plan_referencing((_field(1, 179.5, 6, 20), 60.0))
    across_boundary = _plan_referencing((_field(1, other_signed_angle, 6, 20), 60.0))

    written = pymedphys.Delivery.from_dicom(near).to_dicom(template)
    np.testing.assert_array_equal(pymedphys.Delivery.from_dicom(written).mu, [0, 60])
    written = pymedphys.Delivery.from_dicom(across_boundary).to_dicom(template)
    _assert_each_field_keeps_its_meterset_energy_and_jaws(written, [(60, 6, 20)])
    assert [cp.GantryAngle for cp in written.BeamSequence[0].ControlPointSequence] == [
        other_signed_angle % 360
    ] * 2


def test_to_dicom_matches_a_lone_stationary_zero_mu_beam_using_all_points():
    beam = _field(1, 180, 15, 40)
    first, last = beam.ControlPointSequence
    middle = deepcopy(last)
    middle.ControlPointIndex = 1
    middle.GantryAngle = -180
    middle.CumulativeMetersetWeight = 0.5
    last.ControlPointIndex = 2
    last.GantryAngle = 180
    for point in (first, middle, last):
        point.GantryRotationDirection = "NONE"
    beam.NumberOfControlPoints = 3
    beam.ControlPointSequence = [first, middle, last]
    delivery = pymedphys.Delivery.from_dicom(_plan_referencing((beam, 60.0)), 1)
    np.testing.assert_array_equal(delivery.gantry, [-180, -180, -180])

    written = delivery.to_dicom(_plan_referencing((beam, 0.0)), fraction_group_number=1)
    assert written.FractionGroupSequence[0].ReferencedBeamSequence[0].BeamMeterset == 60
    assert written.BeamSequence[0].ControlPointSequence[0].NominalBeamEnergy == 15


@pytest.mark.parametrize("neighbour_angle", [179, 181])
def test_to_dicom_refuses_assignment_to_a_neighbour_when_signed_encodings_differ(
    neighbour_angle,
):
    narrow = _field(1, neighbour_angle, 6, 20)
    wide = _field(2, 180, 15, 40)
    for point in wide.ControlPointSequence:
        point.GantryRotationDirection = "NONE"
    wide.ControlPointSequence[-1].GantryAngle = -180 if neighbour_angle == 179 else 180
    measured = deepcopy(wide)
    measured.ControlPointSequence[-1].GantryAngle = (
        180 if neighbour_angle == 179 else -180
    )
    delivery = pymedphys.Delivery.from_dicom(_plan_referencing((measured, 60.0)))
    template = _plan_referencing((narrow, 40.0), (wide, 0.0))

    # The 15 MV template now receives its own control points. The 6 MV
    # treatment beam lacks measured MU, so the export must still fail.
    with pytest.raises(
        ValueError, match="positive monitor units to every template beam"
    ):
        delivery.to_dicom(template, fraction_group_number=1)


@pytest.mark.parametrize("measured_angle", [180, 179.9])
def test_to_dicom_keeps_a_fraction_group_plausible_across_the_signed_boundary(
    measured_angle,
):
    measured = _field(4, measured_angle, 15, 40)
    delivery = pymedphys.Delivery.from_dicom(_plan_referencing((measured, 60.0)))
    template = _plan_with_competing_fraction_groups(
        [(_field(1, -180, 15, 40), 60.0), (_field(2, 179, 6, 20), 0.0)],
        [(_field(3, measured_angle, 10, 30), 60.0)],
    )

    with pytest.raises(
        ValueError, match=r"Fraction group.*\[1\].*only without their SETUP beams"
    ):
        delivery.to_dicom(template)


@pytest.mark.parametrize(
    ("wide_template_angle", "wide_measured_angle", "can_export"),
    [
        (180, 180.1, True),
        (179.9, 180.1, True),
        (179.9, 180.45, False),
        (-180, 180.1, True),
        (180, 180, True),
        (179.9, 179.9, True),
    ],
    ids=[
        "closer",
        "closer-off-180",
        "tie",
        "negative-encoding",
        "own-centres",
        "off-180-centres",
    ],
)
def test_to_dicom_compares_competing_fields_across_the_signed_boundary(
    tmp_path, wide_template_angle, wide_measured_angle, can_export
):
    narrow = _field(1, 181, 6, 20)
    source = _plan_referencing(
        (narrow, 40.0), (_field(2, wide_measured_angle, 15, 40), 60.0)
    )
    template = _plan_referencing(
        (deepcopy(narrow), 40.0), (_field(2, wide_template_angle, 15, 40), 0.0)
    )
    for beam in (*source.BeamSequence, *template.BeamSequence):
        beam.BeamType = "STATIC"
        for point in beam.ControlPointSequence:
            point.GantryRotationDirection = "NONE"

    source_path = tmp_path / "source.dcm"
    template_path = tmp_path / "template.dcm"
    _write_synthetic_rt_plan(source, source_path)
    _write_synthetic_rt_plan(template, template_path)
    delivery = pymedphys.Delivery.from_dicom(source_path, 1)
    template = pydicom.dcmread(template_path)

    if not can_export:
        with pytest.raises(
            ValueError,
            match="assign every retained control point",
        ):
            delivery.to_dicom(template, fraction_group_number=1)
        return

    written = delivery.to_dicom(template, fraction_group_number=1)
    references = written.FractionGroupSequence[0].ReferencedBeamSequence
    assert [reference.BeamMeterset for reference in references] == [40, 60]
    for beam, (energy, jaw) in zip(
        written.BeamSequence, [(6, 20), (15, 40)], strict=True
    ):
        _assert_fixed_energy_and_jaws(beam, energy, jaw)


def _static_field(number, gantry, energy, half_jaw_width):
    beam = _field(number, gantry, energy, half_jaw_width)
    beam.BeamType = "STATIC"
    for point in beam.ControlPointSequence:
        point.GantryRotationDirection = "NONE"

    return beam


def _assert_each_field_keeps_its_meterset_energy_and_jaws(written, fields):
    """Check the written beams against (meterset, energy, half jaw) in order."""
    references = written.FractionGroupSequence[0].ReferencedBeamSequence
    assert [float(reference.BeamMeterset) for reference in references] == [
        meterset for meterset, _, _ in fields
    ]
    for beam, (mu, energy, jaw) in zip(written.BeamSequence, fields, strict=True):
        _assert_fixed_energy_and_jaws(beam, energy, jaw, rebuilt=mu > 0)


@pytest.mark.parametrize(
    ("narrow_angle", "wide_measured", "wide_template"),
    [
        (184, 180.1, 180),
        (184, 180.1, -180),
        (176, 179.9, 180),
        (176, 179.9, -180),
    ],
)
def test_to_dicom_asks_for_the_group_when_a_field_matches_across_the_signed_boundary(
    narrow_angle, wide_measured, wide_template
):
    # The 6 and 15 MV fields are physically the template group 1 fields, to
    # within 0.1 degree. Group 2's single 10 MV field covers both measured
    # angles, so only the explicit group can say which energy delivered.
    source = _plan_referencing(
        (_static_field(1, narrow_angle, 6, 20), 50.0),
        (_static_field(2, wide_measured, 15, 40), 50.0),
    )
    other_angle = 182 if narrow_angle > 180 else 178
    template = _plan_with_competing_fraction_groups(
        [
            (_static_field(1, narrow_angle, 6, 20), 50.0),
            (_static_field(2, wide_template, 15, 40), 50.0),
        ],
        [(_static_field(3, other_angle, 10, 30), 100.0)],
    )
    delivery = pymedphys.Delivery.from_dicom(source, 1)

    with pytest.raises(ValueError, match="manually define the fraction group"):
        delivery.to_dicom(template)


def test_to_dicom_rules_out_a_group_whose_field_is_far_from_the_measured_angle():
    source = _plan_referencing(
        (_static_field(1, 184, 6, 20), 50.0),
        (_static_field(2, 180.1, 15, 40), 50.0),
    )
    template = _plan_with_competing_fraction_groups(
        [
            (_static_field(1, 184, 6, 20), 50.0),
            (_static_field(2, 90, 15, 40), 50.0),
        ],
        [(_static_field(3, 182, 10, 30), 100.0)],
    )

    written = pymedphys.Delivery.from_dicom(source, 1).to_dicom(template)

    assert written.FractionGroupSequence[0].FractionGroupNumber == 2
    assert written.FractionGroupSequence[0].NumberOfFractionsPlanned == 5
    assert written.BeamSequence[0].ControlPointSequence[0].NominalBeamEnergy == 10


@pytest.mark.parametrize(
    ("turns", "perturbation"),
    [
        (turns, perturbation)
        for turns in (-2, -1, 0, 1, 2)
        for perturbation in (0.0, 0.1, -0.1)
    ],
)
def test_to_dicom_never_moves_a_field_to_another_energy_across_whole_turns(
    turns, perturbation
):
    # Angles that differ by whole turns are the same orientation (DICOM PS3.3
    # C.8.8.14.13). A 0.1 degree perturbation keeps the 15 MV field nearer
    # to its template angle than the 6 MV field is to its own.
    narrow_angle = 181 + 360 * turns
    wide_measured = f"{180 + 360 * turns + perturbation:.1f}"
    source = _plan_referencing(
        (_static_field(1, narrow_angle, 6, 20), 40.0),
        (_static_field(2, wide_measured, 15, 40), 60.0),
    )
    template = _plan_referencing(
        (_static_field(1, narrow_angle, 6, 20), 40.0),
        (_static_field(2, 180, 15, 40), 0.0),
    )
    delivery = pymedphys.Delivery.from_dicom(source, 1)

    written = delivery.to_dicom(template, fraction_group_number=1)

    _assert_each_field_keeps_its_meterset_energy_and_jaws(
        written, [(40.0, 6, 20), (60.0, 15, 40)]
    )


@pytest.mark.parametrize("first_angle", [-539, 901])
def test_to_dicom_assigns_fields_two_turns_apart_in_the_template(first_angle):
    # Measured 40 MU at 6 MV, then 60 MU at 15 MV one degree away in the
    # stored angle, which is the same orientation as the template's 15 MV
    # field at +180 degrees. DICOM allows both stored values.
    second_angle = first_angle - 1
    source = _plan_referencing(
        (_static_field(1, first_angle, 6, 20), 40.0),
        (_static_field(2, second_angle, 15, 40), 60.0),
    )
    template = _plan_referencing(
        (_static_field(1, first_angle, 6, 20), 40.0),
        (_static_field(2, 180, 15, 40), 0.0),
    )
    delivery = pymedphys.Delivery.from_dicom(source, 1)

    written = delivery.to_dicom(template, fraction_group_number=1)
    _assert_each_field_keeps_its_meterset_energy_and_jaws(
        written, [(40.0, 6, 20), (60.0, 15, 40)]
    )


@pytest.mark.parametrize("wide_template", [180, -180])
def test_to_dicom_keeps_a_distant_field_beside_whole_turn_stored_angles(wide_template):
    source = _plan_referencing(
        (_static_field(1, -539, 6, 20), 40.0),
        (_static_field(2, 90, 15, 40), 60.0),
    )
    template = _plan_referencing(
        (_static_field(1, -539, 6, 20), 40.0),
        (_static_field(2, 90, 15, 40), 0.0),
        (_static_field(3, wide_template, 10, 30), 0.0),
    )
    delivery = pymedphys.Delivery.from_dicom(source, 1)

    written = delivery.to_dicom(template, fraction_group_number=1)

    _assert_each_field_keeps_its_meterset_energy_and_jaws(
        written, [(40.0, 6, 20), (60.0, 15, 40), (0.0, 10, 30)]
    )


@pytest.mark.parametrize("template_angle", [180, -180])
@pytest.mark.parametrize("group", [None, 1], ids=["automatic", "explicit"])
@pytest.mark.parametrize(
    ("first", "second", "error"),
    [
        # The spacing is 1 degree, so both 0.45 and 0.55 degrees miss
        # the 0.4 degree window. The second field must never go to 6 MV.
        (181, 180.55, "assign every retained control point"),
        (180.1, 180.06, "at least 0.2 degrees"),
        (181, 180.4, None),
    ],
)
def test_circular_template_spacing_protects_beam_identity(
    tmp_path, template_angle, group, first, second, error
):
    narrow = _static_field(11, first, 6, 20)
    wide = _static_field(7, second, 15, 40)
    for point in wide.ControlPointSequence:
        point.BeamLimitingDevicePositionSequence[1].LeafJawPositions = [-32] * 80 + [
            35
        ] * 80
    source = _plan_referencing((narrow, 40.0), (wide, 60.0))
    template = _plan_referencing(
        (deepcopy(narrow), 40.0), (_static_field(7, template_angle, 15, 40), 0.0)
    )
    # Match references by beam number even if the stored order differs.
    template.BeamSequence.reverse()
    _write_synthetic_rt_plan(source, tmp_path / "source.dcm")
    _write_synthetic_rt_plan(template, tmp_path / "template.dcm")
    delivery = pymedphys.Delivery.from_dicom(tmp_path / "source.dcm")
    template = pydicom.dcmread(tmp_path / "template.dcm")

    if error:
        with pytest.raises(ValueError, match=error):
            delivery.to_dicom(template, fraction_group_number=group)
        return

    written = delivery.to_dicom(template, fraction_group_number=group)
    written.save_as(tmp_path / "written.dcm", enforce_file_format=True)
    reread = pydicom.dcmread(tmp_path / "written.dcm")
    _assert_each_field_keeps_its_meterset_energy_and_jaws(
        reread, [(40.0, 6, 20), (60.0, 15, 40)]
    )
    references = reread.FractionGroupSequence[0].ReferencedBeamSequence
    assert [ref.ReferencedBeamNumber for ref in references] == [11, 7]
    assert [beam.BeamNumber for beam in reread.BeamSequence] == [11, 7]
    for original, beam in zip(source.BeamSequence, reread.BeamSequence, strict=True):
        assert [cp.CumulativeMetersetWeight for cp in beam.ControlPointSequence] == [
            0,
            1,
        ]
        for expected, actual in zip(
            original.ControlPointSequence, beam.ControlPointSequence, strict=True
        ):
            assert actual.GantryRotationDirection == "NONE"
            assert actual.BeamLimitingDeviceRotationDirection == "NONE"
            assert actual.GantryAngle == original.ControlPointSequence[0].GantryAngle
            assert (
                beam.ControlPointSequence[0].BeamLimitingDevicePositionSequence
                == expected.BeamLimitingDevicePositionSequence
            )


def test_angle_only_data_cannot_choose_a_fraction_group_from_a_signed_jump():
    # One group records one field, another records two. Rejecting a signed
    # jump in a one-field export cannot establish which energy was delivered.
    groups = _plan_with_competing_fraction_groups(
        [(_field(1, 179, 6, 20), 40), (_field(2, 181, 15, 40), 40)],
        [(_field(3, 180, 10, 30), 80)],
    )
    delivery = pymedphys.Delivery.from_dicom(groups, 1)
    with pytest.raises(ValueError, match="manually define the fraction group"):
        delivery.to_dicom(groups)
    with pytest.raises(
        ValueError, match="Cannot determine the gantry rotation direction"
    ):
        delivery.to_dicom(groups, 2)
    written = delivery.to_dicom(groups, 1)
    _assert_each_field_keeps_its_meterset_energy_and_jaws(
        written, [(40, 6, 20), (40, 15, 40)]
    )


@pytest.mark.parametrize("last_digit", ["0", "1", "2"])
def test_zero_meterset_beam_cannot_lose_an_irradiating_step(last_digit):
    narrow = _field(1, 20, 6, 20)
    moving = _prepositioned_field(0, 0, 20)
    first, start, end = moving.ControlPointSequence
    first.GantryRotationDirection = "NONE"
    start.CumulativeMetersetWeight = "9999990000000000"
    end.CumulativeMetersetWeight = "999999000000000" + last_digit
    moving.FinalCumulativeMetersetWeight = end.CumulativeMetersetWeight
    plan = _plan_referencing((narrow, 40.0), (moving, 0.0))
    measured = pymedphys.Delivery.from_dicom(plan)
    if last_digit == "0":
        # A genuine hold during motion. Only the stationary field could match.
        written = measured.to_dicom(plan, fraction_group_number=1)
        assert written.BeamSequence[1] == moving
    else:
        with pytest.raises(ValueError, match="zero-meterset template beam received"):
            measured.to_dicom(plan, fraction_group_number=1)
