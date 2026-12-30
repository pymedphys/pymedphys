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


# The plan builders below are shared with the export tests.
# pylint: disable = redefined-outer-name, too-many-lines

from copy import deepcopy

from pymedphys._imports import numpy as np
from pymedphys._imports import pydicom, pytest

import pymedphys
from pymedphys._dicom import rtplan
from pymedphys._dicom import create

# Leaf/Jaw Positions (mm) at each of three control points: Y1 then Y2 for
# the ASYMY jaws, and bank 1 then bank 2 of two leaf pairs for the MLCX.
POSITIONS = {
    "ASYMY": ([-50.0, 60.0], [-40.0, 70.0], [-30.0, 80.0]),
    "MLCX": (
        [-1.0, -2.0, 11.0, 12.0],
        [-3.0, -4.0, 13.0, 14.0],
        [-5.0, -6.0, 15.0, 16.0],
    ),
}


@pytest.fixture
def dataset():
    path = pymedphys.zip_data_paths("dicom-to-delivery-issue-#1047.zip")[0]

    return pydicom.dcmread(path)


def test_converting_dicom_to_delivery(dataset):
    with pytest.raises(ValueError, match=r".*not yet supported.*"):
        pymedphys.Delivery.from_dicom(dataset)


@pytest.mark.parametrize(
    "static_device, moving_device, field, expected",
    [
        # Delivery gives the jaws as (Y2, -Y1).
        pytest.param("ASYMY", "MLCX", "jaw", (60.0, 50.0), id="static-jaws"),
        # Delivery gives the leaf pairs in reverse order, each as
        # (bank 2, -bank 1).
        pytest.param(
            "MLCX", "ASYMY", "mlc", ((12.0, 2.0), (11.0, 1.0)), id="static-leaves"
        ),
    ],
)
def test_static_device_listed_only_at_first_control_point(
    static_device, moving_device, field, expected
):
    # PS3.3 C.8.8.14: the first control point lists every beam limiting
    # device, and later control points list only those whose positions
    # change during the beam. Repeating a static device at every control
    # point describes the same beam.
    static_positions = POSITIONS[static_device][0]
    listed_at_every_control_point = [
        {static_device: static_positions, moving_device: moving_positions}
        for moving_positions in POSITIONS[moving_device]
    ]
    listed_at_first_control_point_only = listed_at_every_control_point[:1] + [
        {moving_device: moving_positions}
        for moving_positions in POSITIONS[moving_device][1:]
    ]

    sparse = pymedphys.Delivery.from_dicom(_plan(listed_at_first_control_point_only))
    repeated = pymedphys.Delivery.from_dicom(_plan(listed_at_every_control_point))

    assert sparse == repeated
    assert getattr(sparse, field) == (expected,) * 3


@pytest.mark.parametrize(
    "later_control_point, message",
    [
        pytest.param({}, "control point 1, counting from 0, is empty", id="empty-list"),
        pytest.param(
            {"ASYMX": [-30.0, 30.0]},
            "Control point 1, counting from 0, leaves out .* does not define",
            id="only-an-undefined-device",
        ),
        pytest.param(
            {"MLCX": POSITIONS["MLCX"][1], "ASYMX": [-30.0, 30.0]},
            "Control point 1, counting from 0, leaves out .* does not define",
            id="leaves-and-an-undefined-device",
        ),
    ],
)
def test_control_point_that_does_not_list_the_beams_devices_raises(
    later_control_point, message
):
    # Leaving a device out of a later control point says that it does not
    # move (PS3.3 C.8.8.14). An empty list, or a list with a device that
    # the beam does not define, does not say that, so it is not read as
    # "nothing moved". The message names the control point, the second of
    # the three.
    every_device = {device: positions[0] for device, positions in POSITIONS.items()}
    plan = _plan([every_device, later_control_point, every_device])

    with pytest.raises(ValueError, match=message):
        pymedphys.Delivery.from_dicom(plan)


def test_extra_device_beside_both_declared_devices_could_clip_the_field():
    # ASYMX can restrict MLC travel even if both supported devices are present.
    every_device = [
        {device: positions[index] for device, positions in POSITIONS.items()}
        for index in range(3)
    ]
    with_another_device = [
        {**positions_by_device, "ASYMX": [-30.0, 30.0]}
        for positions_by_device in every_device
    ]

    with pytest.raises(ValueError, match="undeclared beam limiting device"):
        pymedphys.Delivery.from_dicom(_plan(with_another_device))


def _plan(positions_by_control_point):
    """Return a one-beam RT Plan collimated by ASYMY jaws and MLCX leaves.

    Each control point lists the devices in its dictionary, which maps
    RT Beam Limiting Device Type to Leaf/Jaw Positions.
    """
    control_points = [
        {
            "ControlPointIndex": index,
            "CumulativeMetersetWeight": float(index),
            "BeamLimitingDevicePositionSequence": [
                {"RTBeamLimitingDeviceType": device, "LeafJawPositions": positions}
                for device, positions in positions_by_device.items()
            ],
        }
        for index, positions_by_device in enumerate(positions_by_control_point)
    ]
    control_points[0]["GantryAngle"] = 0.0
    control_points[0]["BeamLimitingDeviceAngle"] = 0.0

    return create.dicom_dataset_from_dict(
        {
            "BeamSequence": [
                {
                    "BeamNumber": 1,
                    "FinalCumulativeMetersetWeight": float(len(control_points) - 1),
                    "NumberOfControlPoints": len(control_points),
                    "BeamLimitingDeviceSequence": [
                        {
                            "RTBeamLimitingDeviceType": "ASYMY",
                            "NumberOfLeafJawPairs": 1,
                        },
                        {
                            "RTBeamLimitingDeviceType": "MLCX",
                            "NumberOfLeafJawPairs": 2,
                            "LeafPositionBoundaries": [-10.0, 0.0, 10.0],
                        },
                    ],
                    "ControlPointSequence": control_points,
                }
            ],
            "FractionGroupSequence": [
                {
                    "FractionGroupNumber": 1,
                    "NumberOfBeams": 1,
                    "ReferencedBeamSequence": [
                        {"ReferencedBeamNumber": 1, "BeamMeterset": 100.0}
                    ],
                }
            ],
        }
    )


# Synthetic RT Plans whose beams are open 100 mm x 100 mm static fields on
# the MLCX and ASYMY collimators that Delivery.from_dicom supports.

# Marks an attribute that a synthetic plan leaves out.
ABSENT = object()

# DICOM PS3.3 C.8.8.14.1: the meterset at a control point is the Beam
# Meterset multiplied by the control point's Cumulative Meterset Weight and
# divided by the Final Cumulative Meterset Weight. The first treatment beam
# has 100 MU and weights 0, 0.5 and 2 out of 2, so 0, 25 and 100 MU. The
# second has 50 MU and weights 0 and 1 out of 1, so 0 and 50 MU, which the
# delivery accumulates after the first beam's 100 MU.
EXPECTED_TREATMENT_MU = [0, 25, 100, 100, 150]


def _item(**elements):
    item = pydicom.Dataset()
    for keyword, value in elements.items():
        setattr(item, keyword, value)

    return item


def _beam(
    number,
    gantry_angle,
    weights,
    final_weight,
    delivery_type="TREATMENT",
    collimator_positions=True,
):
    beam = _item(BeamNumber=number)
    if delivery_type is not None:
        beam.TreatmentDeliveryType = delivery_type

    beam.BeamLimitingDeviceSequence = [
        _item(RTBeamLimitingDeviceType="ASYMY", NumberOfLeafJawPairs=1),
        _item(
            RTBeamLimitingDeviceType="MLCX",
            NumberOfLeafJawPairs=80,
            LeafPositionBoundaries=[float(edge) for edge in range(-200, 201, 5)],
        ),
    ]

    if final_weight is not ABSENT:
        beam.FinalCumulativeMetersetWeight = final_weight

    control_points = []
    for index, weight in enumerate(weights):
        control_point = _item(ControlPointIndex=index, CumulativeMetersetWeight=weight)
        if index == 0:
            control_point.GantryAngle = gantry_angle
            control_point.BeamLimitingDeviceAngle = 0.0

        if collimator_positions:
            control_point.BeamLimitingDevicePositionSequence = [
                _item(RTBeamLimitingDeviceType="ASYMY", LeafJawPositions=[-50.0, 50.0]),
                _item(
                    RTBeamLimitingDeviceType="MLCX",
                    LeafJawPositions=[-50.0] * 80 + [50.0] * 80,
                ),
            ]

        control_points.append(control_point)

    beam.NumberOfControlPoints = len(control_points)
    beam.ControlPointSequence = control_points

    return beam


def _plan_referencing(*beams_and_metersets):
    """Reference each beam from one fraction group with its Beam Meterset."""
    references = []
    for beam, beam_meterset in beams_and_metersets:
        reference = _item(ReferencedBeamNumber=beam.BeamNumber)
        if beam_meterset is not ABSENT:
            reference.BeamMeterset = beam_meterset

        references.append(reference)

    return _item(
        BeamSequence=[beam for beam, _ in beams_and_metersets],
        FractionGroupSequence=[
            _item(
                FractionGroupNumber=1,
                NumberOfBeams=len(references),
                ReferencedBeamSequence=references,
            )
        ],
    )


def _treatment_beams():
    return [
        (_beam(1, gantry_angle=0.0, weights=(0.0, 0.5, 2.0), final_weight=2.0), 100.0),
        (_beam(2, gantry_angle=90.0, weights=(0.0, 1.0), final_weight=1.0), 50.0),
    ]


def test_treatment_beams_follow_their_meterset_weights():
    delivery = pymedphys.Delivery.from_dicom(_plan_referencing(*_treatment_beams()))

    np.testing.assert_allclose(delivery.mu, EXPECTED_TREATMENT_MU)


# Beams that deliver no meterset, given as the keyword arguments for _beam
# and the beam's Beam Meterset in the fraction group (issue #1925).
NO_METERSET_BEAMS = {
    "setup-beam-without-beam-meterset": (
        {"delivery_type": "SETUP", "weights": (0.0, 1.0), "final_weight": 1.0},
        ABSENT,
    ),
    "setup-beam-with-empty-weights": (
        {"delivery_type": "SETUP", "weights": (None, None), "final_weight": ABSENT},
        0.0,
    ),
    "setup-beam-with-zero-weights": (
        {"delivery_type": "SETUP", "weights": (0.0, 0.0), "final_weight": 0.0},
        0.0,
    ),
    "setup-beam-without-collimator-positions": (
        {
            "delivery_type": "SETUP",
            "weights": (0.0, 1.0),
            "final_weight": 1.0,
            "collimator_positions": False,
        },
        0.0,
    ),
    "setup-beam-with-a-beam-meterset": (
        {"delivery_type": "SETUP", "weights": (0.0, 1.0), "final_weight": 1.0},
        10.0,
    ),
    "beam-with-zero-beam-meterset": (
        {"weights": (0.0, 1.0), "final_weight": 1.0},
        0.0,
    ),
    "beam-with-zero-beam-meterset-and-zero-weights": (
        {"delivery_type": None, "weights": (0.0, 0.0), "final_weight": 0.0},
        0.0,
    ),
}


@pytest.mark.parametrize(
    "beam_options, beam_meterset",
    list(NO_METERSET_BEAMS.values()),
    ids=list(NO_METERSET_BEAMS),
)
def test_beams_that_deliver_no_meterset_are_left_out(beam_options, beam_meterset):
    first, second = _treatment_beams()
    no_meterset = (_beam(3, gantry_angle=270.0, **beam_options), beam_meterset)
    plan = _plan_referencing(first, no_meterset, second)

    delivery = pymedphys.Delivery.from_dicom(plan)

    np.testing.assert_allclose(delivery.mu, EXPECTED_TREATMENT_MU)

    treatment_only = pymedphys.Delivery.from_dicom(
        _plan_referencing(*_treatment_beams())
    )
    for field in treatment_only._fields:
        np.testing.assert_array_equal(
            getattr(delivery, field), getattr(treatment_only, field)
        )

    all_fraction_groups = pymedphys.Delivery.from_dicom(
        plan, fraction_group_number="all"
    )
    np.testing.assert_allclose(all_fraction_groups[1].mu, EXPECTED_TREATMENT_MU)


def test_a_setup_beam_with_zero_meterset_weights_adds_nothing_to_the_metersetmap():
    first, second = _treatment_beams()
    setup = _beam(
        3,
        gantry_angle=270.0,
        weights=(0.0, 0.0),
        final_weight=0.0,
        delivery_type="SETUP",
    )

    metersetmap = pymedphys.Delivery.from_dicom(
        _plan_referencing(first, (setup, 0.0), second)
    ).metersetmap()

    # Both treatment beams are the same open field, so the inside of the field
    # receives their combined 150 MU.
    assert not np.isnan(metersetmap).any()
    assert np.max(metersetmap) == pytest.approx(150)


@pytest.mark.parametrize(
    "weights, final_weight, message",
    [
        ((0.0, 0.0), 0.0, "Final Cumulative Meterset Weight"),
        ((0.0, 1.0), ABSENT, "Final Cumulative Meterset Weight"),
        ((None, None), ABSENT, "Cumulative Meterset weight not set"),
        ((0.0, "", 1.0), 1.0, "Cumulative Meterset weight not set"),
        ((0.0, None, 1.0), 1.0, "Cumulative Meterset weight not set"),
    ],
    ids=[
        "zero-weights",
        "no-final-cumulative-meterset-weight",
        "empty-weights",
        "blank-string-intermediate-weight",
        "none-intermediate-weight",
    ],
)
def test_a_beam_meterset_without_meterset_weights_is_an_error(
    weights, final_weight, message
):
    first, second = _treatment_beams()
    beam = _beam(3, gantry_angle=270.0, weights=weights, final_weight=final_weight)

    with pytest.raises(ValueError, match=message):
        pymedphys.Delivery.from_dicom(_plan_referencing(first, (beam, 20.0), second))


def test_a_fraction_group_that_delivers_no_meterset_is_an_error():
    setup = _beam(
        1, gantry_angle=0.0, weights=(0.0, 1.0), final_weight=1.0, delivery_type="SETUP"
    )

    with pytest.raises(ValueError, match="No beam in this fraction group"):
        pymedphys.Delivery.from_dicom(_plan_referencing((setup, ABSENT)))


def _two_fraction_group_plan(second_group_beams_and_metersets):
    """Group 1 holds one treatment beam; group 2 the beams given."""
    treatment = (
        _beam(1, gantry_angle=0.0, weights=(0.0, 0.5, 2.0), final_weight=2.0),
        100.0,
    )
    plan = _plan_referencing(treatment)
    other = _plan_referencing(*second_group_beams_and_metersets)

    plan.BeamSequence.extend(other.BeamSequence)
    second_group = other.FractionGroupSequence[0]
    second_group.FractionGroupNumber = 2
    plan.FractionGroupSequence.append(second_group)

    return plan


def _setup_beam(beam_number):
    return _beam(
        beam_number,
        gantry_angle=0.0,
        weights=(0.0, 1.0),
        final_weight=1.0,
        delivery_type="SETUP",
    )


def test_all_fraction_groups_leaves_out_a_group_that_delivers_no_meterset():
    plan = _two_fraction_group_plan([(_setup_beam(2), 0.0)])

    all_fraction_groups = pymedphys.Delivery.from_dicom(plan, "all")
    first_group = pymedphys.Delivery.from_dicom(plan, 1)

    assert list(all_fraction_groups) == [1]
    for field in first_group._fields:
        np.testing.assert_array_equal(
            getattr(all_fraction_groups[1], field), getattr(first_group, field)
        )


def test_all_fraction_groups_is_an_error_when_none_delivers_a_meterset():
    plan = _two_fraction_group_plan([(_setup_beam(2), 0.0)])
    plan.FractionGroupSequence[0].ReferencedBeamSequence[0].BeamMeterset = 0.0

    with pytest.raises(ValueError, match="No beam in any fraction group"):
        pymedphys.Delivery.from_dicom(plan, "all")


# A beam that is not a SETUP beam and whose Beam Meterset (300A,0086) is
# absent or empty may deliver any meterset: DICOM gives a zero-length value
# the meaning of an absent one, and neither is a recorded zero.
@pytest.mark.parametrize(
    "beam_meterset", [ABSENT, None, ""], ids=["absent", "none", "empty"]
)
@pytest.mark.parametrize("delivery_type", ["TREATMENT", None])
@pytest.mark.parametrize("fraction_group_number", [None, 1, "all"])
def test_a_treatment_beam_with_an_unknown_beam_meterset_is_an_error(
    beam_meterset, delivery_type, fraction_group_number
):
    first, second = _treatment_beams()
    unknown = _beam(
        3,
        gantry_angle=270.0,
        weights=(0.0, 1.0),
        final_weight=1.0,
        delivery_type=delivery_type,
    )
    plan = _plan_referencing(first, (unknown, beam_meterset), second)

    with pytest.raises(ValueError, match=r"Beam Meterset \(300A,0086\)"):
        pymedphys.Delivery.from_dicom(plan, fraction_group_number)


def test_an_unknown_beam_meterset_is_an_error_when_read_from_a_file(tmp_path):
    first, second = _treatment_beams()
    unknown = _beam(3, gantry_angle=270.0, weights=(0.0, 1.0), final_weight=1.0)
    plan = _plan_referencing(first, (unknown, ABSENT), second)
    plan.file_meta = pydicom.dataset.FileMetaDataset()
    plan.file_meta.TransferSyntaxUID = pydicom.uid.ExplicitVRLittleEndian
    plan.file_meta.MediaStorageSOPClassUID = pydicom.uid.RTPlanStorage
    plan.file_meta.MediaStorageSOPInstanceUID = pydicom.uid.generate_uid()
    filepath = tmp_path / "plan.dcm"
    plan.save_as(filepath)

    with pytest.raises(ValueError, match=r"Beam Meterset \(300A,0086\)"):
        pymedphys.Delivery.from_dicom(filepath, "all")


def test_a_setup_beam_with_an_unknown_beam_meterset_is_left_out_of_all_groups():
    plan = _two_fraction_group_plan([(_setup_beam(2), ABSENT), (_setup_beam(3), None)])

    all_fraction_groups = pymedphys.Delivery.from_dicom(plan, "all")

    assert list(all_fraction_groups) == [1]


def _plan_with_a_group_that_references_no_beam(number_of_beams, with_sequence):
    plan = _plan_referencing(_treatment_beams()[0])
    group = _item(FractionGroupNumber=2, NumberOfBeams=number_of_beams)
    if with_sequence:
        group.ReferencedBeamSequence = []

    plan.FractionGroupSequence.append(group)

    return plan


@pytest.mark.parametrize("with_sequence", [False, True])
def test_a_fraction_group_that_references_no_beam_has_no_delivery(with_sequence):
    plan = _plan_with_a_group_that_references_no_beam(0, with_sequence)

    all_fraction_groups = pymedphys.Delivery.from_dicom(plan, "all")
    first_group = pymedphys.Delivery.from_dicom(plan, 1)

    assert list(all_fraction_groups) == [1]
    np.testing.assert_array_equal(all_fraction_groups[1].mu, first_group.mu)

    with pytest.raises(ValueError, match="No beam in this fraction group"):
        pymedphys.Delivery.from_dicom(plan, 2)


@pytest.mark.parametrize("fraction_group_number", [2, "all"])
def test_missing_beam_references_with_a_positive_beam_count_stay_an_error(
    fraction_group_number,
):
    plan = _plan_with_a_group_that_references_no_beam(1, with_sequence=False)

    with pytest.raises(AttributeError, match="ReferencedBeamSequence"):
        pymedphys.Delivery.from_dicom(plan, fraction_group_number)


@pytest.mark.parametrize("fraction_group_number", [2, "all"])
def test_empty_beam_references_with_a_positive_beam_count_raise(fraction_group_number):
    plan = _plan_with_a_group_that_references_no_beam(1, with_sequence=True)

    with pytest.raises(ValueError, match=r"Fraction group 2.*Sequence is empty"):
        pymedphys.Delivery.from_dicom(plan, fraction_group_number)


def test_the_rtplan_helper_for_export_still_needs_every_beam_meterset():
    # The shared lookup requires a meterset for every beam it returns.
    plan = _plan_referencing((_treatment_beams()[0][0], ABSENT))

    with pytest.raises(AttributeError, match="BeamMeterset"):
        rtplan.get_fraction_group_beam_sequence_and_meterset(plan, 1)


# Group 1 holds a 100 MU treatment beam at 0 degrees and one beam that
# delivers no meterset at 4 degrees; group 2 holds a 100 MU beam at 2
# degrees. The delivery of group 1 is 100 MU at 0 degrees, which is also
# within 3 degrees and 0.5 MU of group 2's only beam.
@pytest.mark.parametrize(
    "no_meterset_beam, beam_meterset",
    [
        (_setup_beam(2), 10.0),
        (_setup_beam(2), 0.0),
        (_beam(2, gantry_angle=4.0, weights=(0.0, 0.0), final_weight=0.0), 0.0),
    ],
    ids=["setup-with-meterset", "setup-without-meterset", "zero-meterset"],
)
def test_to_dicom_does_not_choose_another_fraction_group_for_a_plan_it_read(
    no_meterset_beam, beam_meterset
):
    no_meterset_beam.ControlPointSequence[0].GantryAngle = 4.0
    first = (_beam(1, gantry_angle=0.0, weights=(0.0, 1.0), final_weight=1.0), 100.0)
    third = (_beam(3, gantry_angle=2.0, weights=(0.0, 1.0), final_weight=1.0), 100.0)

    plan = _plan_referencing(first, (no_meterset_beam, beam_meterset))
    other = _plan_referencing(third)
    plan.BeamSequence.extend(other.BeamSequence)
    other.FractionGroupSequence[0].FractionGroupNumber = 2
    plan.FractionGroupSequence.append(other.FractionGroupSequence[0])

    delivery = pymedphys.Delivery.from_dicom(plan, 1)

    with pytest.raises(ValueError, match="only without their SETUP beams"):
        delivery.to_dicom(plan)


def _plan_with_no_meterset_beam(
    no_meterset_beam, beam_meterset, second_group, setup_angle
):
    no_meterset_beam.ControlPointSequence[0].GantryAngle = setup_angle
    first = (_beam(1, gantry_angle=0.0, weights=(0.0, 1.0), final_weight=1.0), 100.0)
    plan = _plan_referencing(first, (no_meterset_beam, beam_meterset))

    if second_group:
        third = (
            _beam(3, gantry_angle=2.0, weights=(0.0, 1.0), final_weight=1.0),
            100.0,
        )
        other = _plan_referencing(third)
        plan.BeamSequence.extend(other.BeamSequence)
        other.FractionGroupSequence[0].FractionGroupNumber = 2
        plan.FractionGroupSequence.append(other.FractionGroupSequence[0])

    return plan


@pytest.mark.parametrize("second_group", [False, True], ids=["one-group", "two-groups"])
@pytest.mark.parametrize(
    ("no_meterset_beam", "beam_meterset", "setup_angle"),
    [
        (_setup_beam(2), 10.0, 4.0),
        (_setup_beam(2), 10.0, 0.0),
        (_setup_beam(2), 0.0, 4.0),
        (_setup_beam(2), 0.0, 0.0),
        (
            _beam(2, gantry_angle=0.0, weights=(0.0, 0.0), final_weight=0.0),
            0.0,
            4.0,
        ),
    ],
    ids=[
        "setup-with-meterset-own-angle",
        "setup-with-meterset-same-angle",
        "setup-without-meterset-own-angle",
        "setup-without-meterset-same-angle",
        "zero-meterset-own-angle",
    ],
)
def test_to_dicom_writes_the_beams_that_deliver_and_keeps_the_others(
    no_meterset_beam, beam_meterset, setup_angle, second_group
):
    plan = _plan_with_no_meterset_beam(
        no_meterset_beam, beam_meterset, second_group, setup_angle
    )
    template_beam = deepcopy(plan.BeamSequence[1])
    delivery = pymedphys.Delivery.from_dicom(plan, 1)

    written = delivery.to_dicom(plan, fraction_group_number=1)

    assert [beam.BeamNumber for beam in written.BeamSequence] == [1, 2]
    assert len(written.FractionGroupSequence) == 1
    references = written.FractionGroupSequence[0].ReferencedBeamSequence
    assert [float(reference.BeamMeterset) for reference in references] == [
        100.0,
        beam_meterset,
    ]
    # The treatment beam takes the delivery's control points.
    assert len(written.BeamSequence[0].ControlPointSequence) == 2
    assert float(
        written.BeamSequence[0].ControlPointSequence[-1].CumulativeMetersetWeight
    ) == pytest.approx(1.0)
    # The beam that is left out is the template's own.
    assert written.BeamSequence[1] == template_beam


def test_to_dicom_writes_a_chosen_group_of_two_without_the_other_group():
    plan = _plan_with_no_meterset_beam(_setup_beam(2), 10.0, True, 4.0)
    delivery = pymedphys.Delivery.from_dicom(plan, 1)

    written = delivery.to_dicom(plan, fraction_group_number=1)

    assert [group.FractionGroupNumber for group in written.FractionGroupSequence] == [1]
    assert [beam.BeamNumber for beam in written.BeamSequence] == [1, 2]


@pytest.mark.parametrize(
    ("delivery_type", "meterset"),
    [("SETUP", ABSENT), ("TREATMENT", 0.0)],
)
def test_to_dicom_preserves_a_non_delivering_beam_with_a_moving_gantry(
    delivery_type, meterset
):
    omitted = _beam(2, 4.0, (0.0, 0.0), 0.0, delivery_type, collimator_positions=False)
    omitted.ControlPointSequence[0].GantryRotationDirection = "CW"
    omitted.ControlPointSequence[1].GantryAngle = 6.0
    omitted.ControlPointSequence[1].GantryRotationDirection = "NONE"
    plan = _plan_with_no_meterset_beam(omitted, meterset, True, 4.0)
    delivery = pymedphys.Delivery.from_dicom(plan, 1)

    with pytest.raises(ValueError, match="only without their SETUP beams"):
        delivery.to_dicom(plan)

    written = delivery.to_dicom(plan, fraction_group_number=1)
    assert written.BeamSequence[1] == omitted
    assert (
        written.FractionGroupSequence[0].ReferencedBeamSequence[1]
        == plan.FractionGroupSequence[0].ReferencedBeamSequence[1]
    )
    np.testing.assert_array_equal(pymedphys.Delivery.from_dicom(written).mu, [0, 100])


@pytest.mark.parametrize(
    "unknown_meterset", [ABSENT, None, ""], ids=["absent", "none", "blank"]
)
def test_to_dicom_refuses_a_treatment_template_with_unknown_meterset(unknown_meterset):
    plan = _plan_with_no_meterset_beam(_setup_beam(2), 0.0, True, 4.0)
    delivery = pymedphys.Delivery.from_dicom(plan, 1)
    reference = plan.FractionGroupSequence[0].ReferencedBeamSequence[0]
    if unknown_meterset is ABSENT:
        del reference.BeamMeterset
    else:
        reference.BeamMeterset = unknown_meterset

    for fraction_group_number in (None, 1):
        with pytest.raises(ValueError, match="Beam Meterset"):
            delivery.to_dicom(plan, fraction_group_number=fraction_group_number)


def _plan_with_competing_fraction_groups(first_group, second_group):
    plan = _plan_referencing(*first_group)
    plan.FractionGroupSequence[0].NumberOfFractionsPlanned = 1
    other = _plan_referencing(*second_group)
    other_group = other.FractionGroupSequence[0]
    other_group.FractionGroupNumber = 2
    other_group.NumberOfFractionsPlanned = 5
    plan.BeamSequence.extend(other.BeamSequence)
    plan.FractionGroupSequence.append(other_group)

    return plan


def _assert_fixed_energy_and_jaws(beam, energy, jaw, *, rebuilt=True):
    first, *later = beam.ControlPointSequence
    assert all(point.NominalBeamEnergy == energy for point in beam.ControlPointSequence)
    jaws = first.BeamLimitingDevicePositionSequence[0]
    assert jaws.RTBeamLimitingDeviceType == "ASYMY"
    assert jaws.LeafJawPositions == [-jaw, jaw]
    for point in later:
        if rebuilt:
            assert "BeamLimitingDevicePositionSequence" not in point
        else:
            assert (
                point.BeamLimitingDevicePositionSequence
                == first.BeamLimitingDevicePositionSequence
            )


def _field(number, gantry, energy, half_jaw_width):
    beam = _beam(number, gantry, (0.0, 1.0), 1.0)
    for control_point in beam.ControlPointSequence:
        control_point.NominalBeamEnergy = energy
        control_point.BeamLimitingDevicePositionSequence[0].LeafJawPositions = [
            -half_jaw_width,
            half_jaw_width,
        ]

    return beam


@pytest.mark.parametrize("with_setup", [False, True])
def test_adjacent_fields_keep_their_original_fraction_group(with_setup):
    first = (_beam(1, 0.0, (0.0, 1.0), 1.0), 40.0)
    second = (_beam(2, 2.0, (0.0, 1.0), 1.0), 60.0)
    referenced_beams = [first, second]
    if with_setup:
        setup = _setup_beam(3)
        setup.ControlPointSequence[0].GantryAngle = 90.0
        referenced_beams.append((setup, 10.0))

    plan = _plan_with_competing_fraction_groups(
        referenced_beams, [(_beam(4, 1.0, (0.0, 1.0), 1.0), 100.0)]
    )

    delivery = pymedphys.Delivery.from_dicom(plan, 1)
    with pytest.raises(ValueError, match="manually define the fraction group"):
        delivery.to_dicom(plan)

    written = delivery.to_dicom(plan, fraction_group_number=1)
    written_group = written.FractionGroupSequence[0]
    assert written_group.FractionGroupNumber == 1
    assert written_group.NumberOfFractionsPlanned == 1
    assert [ref.BeamMeterset for ref in written_group.ReferencedBeamSequence] == [
        meterset for _, meterset in referenced_beams
    ]


def test_to_dicom_assigns_mu_to_an_adjacent_zero_meterset_template_beam():
    first = (_beam(1, 0.0, (0.0, 1.0), 1.0), 40.0)
    second = _beam(2, 2.0, (0.0, 1.0), 1.0)
    delivery = pymedphys.Delivery.from_dicom(_plan_referencing(first, (second, 60.0)))
    template = _plan_referencing(first, (second, 0.0))

    written = delivery.to_dicom(template, fraction_group_number=1)

    references = written.FractionGroupSequence[0].ReferencedBeamSequence
    assert [ref.BeamMeterset for ref in references] == [40, 60]
    assert [
        [control_point.GantryAngle for control_point in beam.ControlPointSequence]
        for beam in written.BeamSequence
    ] == [[0, 0], [2, 2]]


def test_to_dicom_refuses_to_split_positive_mu_between_template_beams():
    moving = _beam(1, 0.0, (0.0, 1.0), 1.0)
    moving.ControlPointSequence[0].GantryRotationDirection = "CW"
    moving.ControlPointSequence[1].GantryAngle = 2.0
    moving.ControlPointSequence[1].GantryRotationDirection = "NONE"
    delivery = pymedphys.Delivery.from_dicom(_plan_referencing((moving, 100.0)))
    template = _plan_referencing(
        (_beam(1, 0.0, (0.0, 1.0), 1.0), 40.0),
        (_beam(2, 2.0, (0.0, 1.0), 1.0), 0.0),
    )

    with pytest.raises(ValueError, match="monitor units delivered between"):
        delivery.to_dicom(template, fraction_group_number=1)


def test_to_dicom_preserves_the_group_at_the_inclusive_beam_spacing():
    first = _field(1, 30.5, 6, 20)
    zero = _field(2, 30.7, 6, 40)
    setup = _setup_beam(3)
    setup.ControlPointSequence[0].GantryAngle = 90
    other = _field(4, 31.5, 10, 20)
    plan = _plan_with_competing_fraction_groups(
        [(first, 100.0), (zero, 0.0), (setup, 10.0)], [(other, 100.0)]
    )
    delivery = pymedphys.Delivery.from_dicom(plan, 1)

    with pytest.raises(ValueError, match="manually define the fraction group"):
        delivery.to_dicom(plan)

    written = delivery.to_dicom(plan, fraction_group_number=1)
    written_group = written.FractionGroupSequence[0]
    assert written_group.FractionGroupNumber == 1
    assert written_group.NumberOfFractionsPlanned == 1
    assert [beam.BeamNumber for beam in written.BeamSequence] == [1, 2, 3]
    assert written.BeamSequence[0].ControlPointSequence[0].NominalBeamEnergy == 6
    assert written.BeamSequence[1:] == [zero, setup]


@pytest.mark.parametrize(
    ("duplicate_gantry", "planned_mu", "ambiguous"),
    [(0, 60, True), (90, 60, False), (0, 200, False)],
    ids=["possible", "geometry-mismatch", "meterset-mismatch"],
)
def test_to_dicom_checks_whether_an_ambiguous_group_could_match(
    duplicate_gantry, planned_mu, ambiguous
):
    first = _field(1, duplicate_gantry, 6, 20)
    second = _field(2, duplicate_gantry, 15, 40)
    other = _field(3, 1, 10, 20)
    plan = _plan_with_competing_fraction_groups(
        [(first, 40.0), (second, planned_mu)], [(other, 100.0)]
    )
    delivery = pymedphys.Delivery.from_dicom(
        _plan_referencing((_field(4, 0, 6, 20), 40.0), (_field(5, 0, 15, 40), 60.0))
    )

    if ambiguous:
        with pytest.raises(
            ValueError, match=r"beam assignments in fraction group.*\[1\]"
        ):
            delivery.to_dicom(plan)
        with pytest.raises(ValueError, match="more than one template beam"):
            delivery.to_dicom(plan, fraction_group_number=1)
        written = delivery.to_dicom(plan, fraction_group_number=2)
    else:
        written = delivery.to_dicom(plan)

    written_group = written.FractionGroupSequence[0]
    assert written_group.FractionGroupNumber == 2
    assert written_group.NumberOfFractionsPlanned == 5
    assert [beam.BeamNumber for beam in written.BeamSequence] == [3]
    assert written.BeamSequence[0].ControlPointSequence[0].NominalBeamEnergy == 10


@pytest.mark.parametrize("with_narrow_field", [False, True], ids=["wide-only", "both"])
def test_to_dicom_refuses_same_angle_treatment_beams_for_a_separate_delivery(
    with_narrow_field,
):
    narrow = _field(1, 0, 6, 20)
    wide = _field(2, 0, 15, 40)
    template = _plan_referencing((narrow, 40.0), (wide, 0.0))
    source_beams = [(deepcopy(wide), 60.0)]
    if with_narrow_field:
        source_beams.insert(0, (deepcopy(narrow), 40.0))

    delivery = pymedphys.Delivery.from_dicom(_plan_referencing(*source_beams))

    with pytest.raises(ValueError, match="more than one template beam"):
        delivery.to_dicom(template, fraction_group_number=1)


def test_to_dicom_refuses_same_angle_treatment_beams_after_omitting_zero_mu():
    narrow = _field(1, 0, 6, 20)
    zero = _field(2, 0, 15, 40)
    template = _plan_referencing((narrow, 40.0), (zero, 0.0))
    delivery = pymedphys.Delivery.from_dicom(template)
    np.testing.assert_array_equal(delivery.mu, [0, 40])

    with pytest.raises(ValueError, match="more than one template beam"):
        delivery.to_dicom(template, fraction_group_number=1)


@pytest.mark.parametrize("invalid_meterset", [float("nan"), float("inf")])
def test_to_dicom_refuses_to_match_a_non_finite_template_meterset(invalid_meterset):
    delivery = pymedphys.Delivery.from_dicom(
        _plan_referencing((_field(1, 0, 15, 40), 60.0))
    )
    template = _plan_with_competing_fraction_groups(
        [(_field(1, 0, 6, 20), invalid_meterset)], [(_field(2, 90, 6, 20), 40.0)]
    )

    with pytest.raises(
        ValueError,
        match="Fraction group 1 in sequence order has a non-finite Beam Meterset",
    ):
        delivery.to_dicom(template)


def _plan_with_two_definitions_of_beam_one():
    first = _field(1, 0, 6, 20)
    last = _field(1, 90, 15, 40)
    plan = _plan_referencing((first, 40.0))
    plan.BeamSequence = [first, last]

    return plan


@pytest.mark.parametrize("method", ["from_dicom", "to_dicom"])
def test_two_definitions_of_a_referenced_beam_number_are_an_error(method):
    plan = _plan_with_two_definitions_of_beam_one()
    delivery = pymedphys.Delivery.from_dicom(
        _plan_referencing((_field(1, 0, 6, 20), 40.0))
    )

    with pytest.raises(
        ValueError, match=r"reference 1.*Beam Number.*more than one beam"
    ):
        if method == "from_dicom":
            pymedphys.Delivery.from_dicom(plan, 1)
        else:
            delivery.to_dicom(plan, fraction_group_number=1)


def test_a_duplicated_beam_number_that_the_group_does_not_reference_is_not_an_error():
    plan = _plan_referencing((_field(1, 0, 6, 20), 40.0))
    unreferenced = _field(2, 90, 15, 40)
    plan.BeamSequence = [unreferenced, plan.BeamSequence[0], deepcopy(unreferenced)]

    delivery = pymedphys.Delivery.from_dicom(plan, 1)
    written = delivery.to_dicom(plan, fraction_group_number=1)

    np.testing.assert_array_equal(delivery.mu, [0, 40])
    assert [beam.BeamNumber for beam in written.BeamSequence] == [1]
    assert written.BeamSequence[0].ControlPointSequence[0].NominalBeamEnergy == 6


@pytest.mark.parametrize("reverse_definitions", [False, True])
@pytest.mark.parametrize("numbers", [(1, 2), (7, 3)], ids=["consecutive", "unordered"])
def test_unique_beam_numbers_keep_each_beams_energy_and_jaws(
    numbers, reverse_definitions
):
    narrow = _field(numbers[0], 0, 6, 20)
    wide = _field(numbers[1], 90, 15, 40)
    plan = _plan_referencing((narrow, 40.0), (wide, 60.0))
    if reverse_definitions:
        plan.BeamSequence = [wide, narrow]

    delivery = pymedphys.Delivery.from_dicom(plan, 1)
    written = delivery.to_dicom(plan, fraction_group_number=1)

    references = written.FractionGroupSequence[0].ReferencedBeamSequence
    assert [ref.ReferencedBeamNumber for ref in references] == list(numbers)
    assert [float(ref.BeamMeterset) for ref in references] == [40, 60]
    beams = {beam.BeamNumber: beam for beam in written.BeamSequence}
    for number, energy, jaw in [(numbers[0], 6, 20), (numbers[1], 15, 40)]:
        _assert_fixed_energy_and_jaws(beams[number], energy, jaw)


def _plan_with_an_empty_second_group(number_of_beams):
    plan = _plan_referencing(_treatment_beams()[0])
    group = _item(FractionGroupNumber=2, ReferencedBeamSequence=[])
    if number_of_beams is not ABSENT:
        group.NumberOfBeams = number_of_beams

    plan.FractionGroupSequence.append(group)

    return plan


@pytest.mark.parametrize("number_of_beams", [ABSENT, -1], ids=["missing", "negative"])
@pytest.mark.parametrize("fraction_group_number", [2, "all"])
def test_an_empty_group_needs_a_beam_count_of_zero(
    number_of_beams, fraction_group_number
):
    plan = _plan_with_an_empty_second_group(number_of_beams)

    with pytest.raises(ValueError, match=r"Fraction group 2.*Number of Beams"):
        pymedphys.Delivery.from_dicom(plan, fraction_group_number)


def test_an_empty_group_with_a_beam_count_of_zero_is_left_out_of_all_groups():
    plan = _plan_with_an_empty_second_group(0)

    assert list(pymedphys.Delivery.from_dicom(plan, "all")) == [1]
    with pytest.raises(ValueError, match="No beam in this fraction group"):
        pymedphys.Delivery.from_dicom(plan, 2)


@pytest.mark.parametrize("fraction_group_number", [2, "all"])
def test_an_empty_group_with_a_positive_beam_count_is_an_error(fraction_group_number):
    plan = _plan_with_an_empty_second_group(1)

    with pytest.raises(ValueError, match=r"Fraction group 2.*Sequence is empty"):
        pymedphys.Delivery.from_dicom(plan, fraction_group_number)


@pytest.mark.parametrize("count", [0, 1, 2, 3])
def test_declared_beam_count_is_checked_before_filtering(count):
    plan = _two_fraction_group_plan(
        [(_setup_beam(2), ABSENT), (_beam(3, 80, (0, 1), 1), 0)]
    )
    plan.FractionGroupSequence[1].NumberOfBeams = count
    if count == 2:
        assert list(pymedphys.Delivery.from_dicom(plan, "all")) == [1]
    else:
        with pytest.raises(ValueError, match="Number of Beams"):
            pymedphys.Delivery.from_dicom(plan, "all")


@pytest.mark.parametrize(
    ("weights", "final_weight"),
    [
        ([0, 0.7, 0.6, 1], 1),
        ([0.1, 1], 1),
        ([0, 0.9], 1),
        ([0, np.nan, 1], 1),
        ([0, 1], np.inf),
        ([0, -1], -1),
    ],
)
def test_invalid_weights_cannot_silently_change_delivered_mu(weights, final_weight):
    beam = _beam(1, 0, weights, final_weight)
    with pytest.raises(ValueError, match="Cumulative Meterset Weights"):
        pymedphys.Delivery.from_dicom(_plan_referencing((beam, 100)))


def test_negative_meterset_cannot_be_merged_as_a_zero_mu_interval():
    plan = _plan_referencing(*_treatment_beams())
    plan.FractionGroupSequence[0].ReferencedBeamSequence[1].BeamMeterset = -1
    with pytest.raises(ValueError, match="non-negative"):
        pymedphys.Delivery.from_dicom(plan)


def test_duplicate_fraction_group_numbers_cannot_select_the_wrong_beam():
    plan = _two_fraction_group_plan([(_setup_beam(2), 0.0)])
    first, second = plan.FractionGroupSequence
    second.FractionGroupNumber = first.FractionGroupNumber
    with pytest.raises(ValueError, match="exactly one group"):
        pymedphys.Delivery.from_dicom(plan, fraction_group_number="all")


def test_unused_setup_control_points_do_not_participate():
    setup = _setup_beam(3)
    del setup.NumberOfControlPoints
    del setup.ControlPointSequence
    plan = _plan_referencing(*_treatment_beams(), (setup, 0))
    delivery = pymedphys.Delivery.from_dicom(plan)
    np.testing.assert_array_equal(delivery.mu, EXPECTED_TREATMENT_MU)
    assert delivery.to_dicom(plan).BeamSequence[-1].TreatmentDeliveryType == "SETUP"


@pytest.mark.parametrize("middle", ["9999990000000000", "9999990000000002"])
def test_a_small_step_near_the_final_weight_cannot_become_a_hold(middle):
    final = "9999990000000001"
    beam = _beam(1, 0, ["0", middle, final], final)
    with pytest.raises(ValueError, match="Cumulative Meterset Weights"):
        pymedphys.Delivery.from_dicom(_plan_referencing((beam, 100)))


def test_combining_beams_cannot_turn_irradiation_into_a_hold():
    first = _beam(1, 0, (0, 1), 1)
    second = _beam(2, 20, (0, "1e-17", 1), 1)
    # Alone the first step is positive, but adding 1e-15 MU to 100 rounds
    # back to 100 in float64.
    single = pymedphys.Delivery.from_dicom(_plan_referencing((second, 100.0)))
    assert single.mu[1] > 0
    with pytest.raises(ValueError, match="combining beams"):
        pymedphys.Delivery.from_dicom(
            _plan_referencing((first, 100.0), (second, 100.0))
        )
