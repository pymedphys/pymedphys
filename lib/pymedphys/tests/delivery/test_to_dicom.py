# Copyright (C) 2026 Matthew Jennings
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

"""Writing a delivery into small synthetic RT Plan templates.

Each plan has two step-and-shoot beams, at gantry 0 and 90 degrees, with
four control points each. The leaves move between the second and third.

The delivery is read from one plan and written into another, the
template. The two differ in their Beam Metersets, in the meterset
reached at the middle control points and in every jaw and leaf position,
so that what is written can only have come from the delivery.
"""

from copy import deepcopy
from decimal import Decimal

from pymedphys._imports import numpy as np
from pymedphys._imports import pydicom, pytest

import pymedphys
from pymedphys._dicom.rtplan import build

# (Beam Number, Gantry Angle)
BEAMS = [(1, 0.0), (2, 90.0)]

# For each plan: the Beam Meterset of each beam, the ASYMY positions, and
# the fraction of a beam's meterset reached at each of its control points
# with the MLCX positions there. Positions are Leaf/Jaw Positions in mm.
TEMPLATE = {
    "metersets": [100.0, 50.0],
    "jaw": [-50.0, 60.0],
    "control_points": [
        (0.0, [-5.0, -6.0, -7.0, -8.0, 5.0, 6.0, 7.0, 8.0]),
        (0.5, [-5.0, -6.0, -7.0, -8.0, 5.0, 6.0, 7.0, 8.0]),
        (0.5, [-15.0, -16.0, -17.0, -18.0, 15.0, 16.0, 17.0, 18.0]),
        (1.0, [-15.0, -16.0, -17.0, -18.0, 15.0, 16.0, 17.0, 18.0]),
    ],
}
DELIVERED = {
    "metersets": [80.0, 30.0],
    "jaw": [-42.5, 68.75],
    "control_points": [
        (0.0, [-9.0, -4.25, -1.5, -0.5, 12.5, 17.75, 28.0, 3.25]),
        (0.2468, [-9.0, -4.25, -1.5, -0.5, 12.5, 17.75, 28.0, 3.25]),
        (0.2468, [-19.0, -14.25, -11.5, -10.5, 2.5, 7.75, 8.0, 13.25]),
        (1.0, [-19.0, -14.25, -11.5, -10.5, 2.5, 7.75, 8.0, 13.25]),
    ],
}

# The delivery's meterset at each control point of each beam, worked out
# by hand: 0.2468 of 80 MU and of 30 MU at the middle control points.
DELIVERED_METERSETS = [[0.0, 19.744, 19.744, 80.0], [0.0, 7.404, 7.404, 30.0]]
# A Delivery accumulates the monitor units across the beams.
DELIVERED_MONITOR_UNITS = [0.0, 19.744, 19.744, 80.0, 80.0, 87.404, 87.404, 110.0]

# A weight is written to within a millionth of the beam's Final Cumulative
# Meterset Weight, and so a control point's meterset to within a millionth
# of the Beam Meterset.
A_MILLIONTH = 1e-6


def _item(**elements):
    item = pydicom.Dataset()
    for keyword, value in elements.items():
        setattr(item, keyword, value)

    return item


def _plan(
    values,
    final_weight=1.0,
    device_order=("ASYMY", "MLCX"),
    later_devices=None,
    beam_angles=None,
):
    """Return an RT Plan holding ``values``, by default with two beams.

    ``beam_angles`` lists each beam's Beam Number and Gantry Angle, by
    default ``BEAMS``.
    ``final_weight`` is each beam's Final Cumulative Meterset Weight,
    the scale of its Cumulative Meterset Weights. ``device_order``
    orders the beam limiting devices in each beam and in its first
    control point. ``later_devices`` lists the devices that control
    points after the first include, by default all of them. Each control
    point also has a Cumulative Dose Reference Coefficient, rising from
    0 to 1 with the meterset.
    """
    if later_devices is None:
        later_devices = device_order
    if beam_angles is None:
        beam_angles = BEAMS

    beams = []
    for number, gantry_angle in beam_angles:
        control_points = []
        for index, (fraction, mlc) in enumerate(values["control_points"]):
            positions = {"ASYMY": values["jaw"], "MLCX": mlc}
            devices = device_order if index == 0 else later_devices

            control_point = _item(
                ControlPointIndex=index,
                CumulativeMetersetWeight=fraction * final_weight,
                ReferencedDoseReferenceSequence=[
                    _item(
                        ReferencedDoseReferenceNumber=1,
                        CumulativeDoseReferenceCoefficient=fraction,
                    )
                ],
            )
            if devices:
                control_point.BeamLimitingDevicePositionSequence = [
                    _item(
                        RTBeamLimitingDeviceType=device,
                        LeafJawPositions=positions[device],
                    )
                    for device in devices
                ]
            if index == 0:
                control_point.GantryAngle = gantry_angle
                control_point.BeamLimitingDeviceAngle = 0.0

            control_points.append(control_point)

        device_definitions = {
            "ASYMY": _item(RTBeamLimitingDeviceType="ASYMY", NumberOfLeafJawPairs=1),
            "MLCX": _item(
                RTBeamLimitingDeviceType="MLCX",
                NumberOfLeafJawPairs=4,
                LeafPositionBoundaries=[-20.0, -10.0, 0.0, 10.0, 20.0],
            ),
        }
        beams.append(
            _item(
                BeamNumber=number,
                FinalCumulativeMetersetWeight=final_weight,
                NumberOfControlPoints=len(control_points),
                ControlPointSequence=control_points,
                BeamLimitingDeviceSequence=[
                    device_definitions[device] for device in device_order
                ],
            )
        )

    referenced_beams = [
        _item(ReferencedBeamNumber=number, BeamMeterset=meterset)
        for (number, _), meterset in zip(beam_angles, values["metersets"], strict=True)
    ]

    return _item(
        BeamSequence=beams,
        FractionGroupSequence=[
            _item(
                FractionGroupNumber=1,
                NumberOfBeams=len(beam_angles),
                ReferencedBeamSequence=referenced_beams,
            )
        ],
    )


def _delivery():
    delivery = pymedphys.Delivery.from_dicom(_plan(DELIVERED))
    np.testing.assert_allclose(delivery.mu, DELIVERED_MONITOR_UNITS)

    return delivery


def _metersets(written):
    """Return the meterset at each control point of each beam.

    PS3.3 C.8.8.14.1: the Beam Meterset times the Cumulative Meterset
    Weight over the Final Cumulative Meterset Weight, here in decimal
    arithmetic from the values as they are written.
    """
    referenced_beams = written.FractionGroupSequence[0].ReferencedBeamSequence

    return [
        [
            float(
                Decimal(str(referenced_beam.BeamMeterset))
                * Decimal(str(control_point.CumulativeMetersetWeight))
                / Decimal(str(beam.FinalCumulativeMetersetWeight))
            )
            for control_point in beam.ControlPointSequence
        ]
        for beam, referenced_beam in zip(
            written.BeamSequence, referenced_beams, strict=True
        )
    ]


def _assert_metersets_are_the_deliverys(written):
    referenced_beams = written.FractionGroupSequence[0].ReferencedBeamSequence
    assert [float(beam.BeamMeterset) for beam in referenced_beams] == [80.0, 30.0]

    for metersets, expected in zip(
        _metersets(written), DELIVERED_METERSETS, strict=True
    ):
        np.testing.assert_allclose(
            metersets, expected, rtol=0, atol=A_MILLIONTH * expected[-1]
        )


def _positions_by_device(control_point):
    return {
        item.RTBeamLimitingDeviceType: [float(value) for value in item.LeafJawPositions]
        for item in control_point.BeamLimitingDevicePositionSequence
    }


def _assert_positions_are_the_deliverys(written):
    for beam in written.BeamSequence:
        for control_point, (_, mlc) in zip(
            beam.ControlPointSequence, DELIVERED["control_points"], strict=True
        ):
            assert len(control_point.BeamLimitingDevicePositionSequence) == 2
            assert _positions_by_device(control_point) == {
                "ASYMY": DELIVERED["jaw"],
                "MLCX": mlc,
            }


def _assert_reads_back_as(written, delivery):
    read_back = pymedphys.Delivery.from_dicom(written)

    np.testing.assert_allclose(
        read_back.mu, DELIVERED_MONITOR_UNITS, rtol=0, atol=A_MILLIONTH * 80.0
    )
    np.testing.assert_array_equal(read_back.jaw, delivery.jaw)
    np.testing.assert_array_equal(read_back.mlc, delivery.mlc)


@pytest.mark.parametrize(
    "final_weight, weights",
    [
        # Six decimal places, as for every template before.
        (1.0, ["0.000000", "0.246800", "0.246800", "1.000000"]),
        (100.0, ["0.000000", "24.680000", "24.680000", "100.000000"]),
        # One more decimal place for each power of ten below 1.
        (0.0001, ["0.0000000000", "0.0000246800", "0.0000246800", "0.0001000000"]),
        (
            1e-7,
            [
                "0.0000000000000",
                "0.0000000246800",
                "0.0000000246800",
                "0.0000001000000",
            ],
        ),
        # A final weight that seven decimal places cannot hold is itself
        # the weight at the end of the beam.
        (0.123456789, ["0.0000000", "0.0304691", "0.0304691", "0.123456789"]),
        # Where the decimal places do not fit the 16 characters of a
        # Decimal String, the weight has seven significant figures.
        (1e-10, ["0.000000E+00", "2.468000E-11", "2.468000E-11", "1.000000E-10"]),
        (2.5e9, ["0.000000", "617000000.000000", "617000000.000000", "2.500000E+09"]),
        # Towards the ends of what a float holds. At 1E308 the meterset
        # read back overflowed where it multiplied before it divided.
        (1e-307, ["0.000000E+00", "2.468000E-308", "2.468000E-308", "1.000000E-307"]),
        (1e303, ["0.000000", "2.468000E+302", "2.468000E+302", "1.000000E+303"]),
        (1e308, ["0.000000", "2.468000E+307", "2.468000E+307", "1.000000E+308"]),
    ],
)
def test_metersets_are_the_deliverys_on_any_template_weight_scale(
    final_weight, weights
):
    template = _plan(TEMPLATE, final_weight=final_weight)
    delivery = _delivery()

    written = delivery.to_dicom(template)

    _assert_metersets_are_the_deliverys(written)
    for beam in written.BeamSequence:
        control_points = beam.ControlPointSequence
        assert [
            str(control_point.CumulativeMetersetWeight)
            for control_point in control_points
        ] == weights
        # PS3.3 C.8.8.14: the final control point's weight equals the
        # beam's Final Cumulative Meterset Weight, which stays the
        # template's.
        assert float(beam.FinalCumulativeMetersetWeight) == final_weight
        assert float(control_points[-1].CumulativeMetersetWeight) == final_weight

    _assert_reads_back_as(written, delivery)


@pytest.mark.parametrize(
    "final_weight, weight",
    [
        (1.0, "0.666667"),
        (100.0, "66.666667"),
        (0.0001, "0.0000666667"),
        (1e-10, "6.666667E-11"),
        (2.5e9, "1.666667E+09"),
        (1e-307, "6.666667E-308"),
        (1e303, "6.666667E+302"),
    ],
)
def test_weights_are_rounded_to_within_a_millionth_of_the_final_weight(
    final_weight, weight
):
    # Two thirds of the beam's meterset, which no number of decimal places
    # holds exactly.
    written = build._cumulative_meterset_weight(  # pylint: disable = protected-access
        [0.0, 200.0, 300.0], 1, final_weight
    )

    assert written == weight
    exact = 2 * Decimal(repr(final_weight)) / 3
    assert abs(Decimal(written) - exact) <= Decimal(repr(final_weight)) * Decimal(
        repr(A_MILLIONTH)
    )


def test_the_last_weight_is_the_final_weight_as_a_decimal():
    # A valid 16-character Decimal String that a float does not hold: as
    # a float it is 9999990000000000, which 9.999990E+15 also is.
    final_weight = "9999990000000001"
    template = _plan(TEMPLATE, final_weight=float(final_weight))
    for beam in template.BeamSequence:
        beam.FinalCumulativeMetersetWeight = final_weight
    delivery = _delivery()

    written = delivery.to_dicom(template)

    for beam in written.BeamSequence:
        assert str(beam.FinalCumulativeMetersetWeight) == final_weight
        last_weight = beam.ControlPointSequence[-1].CumulativeMetersetWeight
        assert Decimal(str(last_weight)) == Decimal(final_weight)

    _assert_metersets_are_the_deliverys(written)
    _assert_reads_back_as(written, delivery)


def test_rounding_does_not_carry_a_weight_past_the_final_weight():
    # 99.999999 of 100 MU on a scale of 0.123456789 is 0.12345678777,
    # which seven decimal places round up to 0.1234568, more than the
    # final weight.
    weight = build._cumulative_meterset_weight(  # pylint: disable = protected-access
        [0.0, 99.999999, 100.0], 1, 0.123456789
    )

    assert float(weight) == 0.123456789


def test_a_template_beam_without_a_final_weight_is_given_one():
    delivery = _delivery()

    # As exported before the plan's dose was calculated.
    template = _plan(TEMPLATE)
    for beam in template.BeamSequence:
        del beam.FinalCumulativeMetersetWeight
        for control_point in beam.ControlPointSequence:
            control_point.CumulativeMetersetWeight = None

    written = delivery.to_dicom(template)

    for beam in written.BeamSequence:
        assert float(beam.FinalCumulativeMetersetWeight) == 1.0
        assert float(beam.ControlPointSequence[-1].CumulativeMetersetWeight) == 1.0

    _assert_metersets_are_the_deliverys(written)
    _assert_reads_back_as(written, delivery)


@pytest.mark.parametrize(
    "final_weight", [0.0, -100.0, float("inf"), float("nan"), 1e-320]
)
def test_template_beams_need_a_positive_finite_final_weight(final_weight):
    # A control point's meterset is its weight over the final weight, so
    # no weights on these scales give the delivery's metersets. The last
    # is below the smallest float with full precision.
    template = _plan(TEMPLATE, final_weight=final_weight)

    with pytest.raises(ValueError, match="positive, finite number"):
        _delivery().to_dicom(template)


def test_dose_reference_coefficients_are_not_copied_between_control_points():
    template = _plan(TEMPLATE)

    written = _delivery().to_dicom(template)

    for beam in written.BeamSequence:
        references = [
            [
                (
                    int(reference.ReferencedDoseReferenceNumber),
                    reference.CumulativeDoseReferenceCoefficient,
                )
                for reference in control_point.ReferencedDoseReferenceSequence
            ]
            for control_point in beam.ControlPointSequence
        ]
        # The coefficients come from the dose the planning system
        # calculated for the template, which a Delivery does not record,
        # so they are left empty. PS3.3 C.8.8.14.7 defines the first
        # control point's coefficient as zero.
        assert references == [[(1, 0.0)], [(1, None)], [(1, None)], [(1, None)]]


@pytest.mark.parametrize(
    "device_order, later_devices",
    [
        pytest.param(("ASYMY", "MLCX"), None, id="jaws-listed-first"),
        pytest.param(("MLCX", "ASYMY"), None, id="leaves-listed-first"),
        # After the first control point, PS3.3 C.8.8.14 lists only the
        # devices that move during the beam, and no device when none
        # moves.
        pytest.param(("ASYMY", "MLCX"), ("MLCX",), id="only-leaves-after-first"),
        pytest.param(("ASYMY", "MLCX"), (), id="no-device-after-first"),
    ],
)
def test_positions_are_written_to_the_item_of_their_device_type(
    device_order, later_devices
):
    template = _plan(TEMPLATE, device_order=device_order, later_devices=later_devices)
    delivery = _delivery()

    written = delivery.to_dicom(template)

    _assert_positions_are_the_deliverys(written)
    _assert_metersets_are_the_deliverys(written)
    _assert_reads_back_as(written, delivery)


@pytest.mark.parametrize("defined_devices", [("MLCX",), ()], ids=["no-jaws", "none"])
def test_template_beams_must_define_the_jaws_and_mlc_that_are_written(
    defined_devices,
):
    template = _plan(TEMPLATE)
    for beam in template.BeamSequence:
        beam.BeamLimitingDeviceSequence = [
            device
            for device in beam.BeamLimitingDeviceSequence
            if device.RTBeamLimitingDeviceType in defined_devices
        ]

    with pytest.raises(ValueError, match="one ASYMY and one MLCX"):
        _delivery().to_dicom(template)


def test_template_beams_without_device_definitions_raise_the_same_error():
    template = _plan(TEMPLATE)
    for beam in template.BeamSequence:
        del beam.BeamLimitingDeviceSequence

    with pytest.raises(ValueError, match="one ASYMY and one MLCX"):
        _delivery().to_dicom(template)


# A static AP/PA pair. Delivery.from_dicom reads its beam at 180 degrees as
# 180, so each beam's control points match one beam of the template.
AP_PA = [(1, 0.0), (2, 180.0)]
ONE_BEAM_TEMPLATE = {**TEMPLATE, "metersets": [100.0]}


def _one_beam_delivery(monitor_units, gantry, collimator):
    """Return control points with the leaves and jaws of ``_delivery()``'s first beam."""
    positions = _delivery()
    count = len(monitor_units)

    return pymedphys.Delivery(
        monitor_units, gantry, collimator, positions.mlc[:count], positions.jaw[:count]
    )


def test_a_static_pair_at_0_and_180_keeps_every_monitor_unit():
    # No monitor units are delivered while the gantry turns between the beams.
    delivery = pymedphys.Delivery.from_dicom(_plan(DELIVERED, beam_angles=AP_PA))
    np.testing.assert_allclose(delivery.mu, DELIVERED_MONITOR_UNITS)

    written = delivery.to_dicom(_plan(TEMPLATE, beam_angles=AP_PA))

    _assert_metersets_are_the_deliverys(written)
    assert [
        float(beam.ControlPointSequence[0].GantryAngle) for beam in written.BeamSequence
    ] == [0.0, 180.0]


@pytest.mark.parametrize(
    "monitor_units, gantry",
    [
        # 50 of the 100 MU are delivered while the gantry turns from 0 to 180
        # degrees. Each beam is written from its own control points, so the
        # beams at 0 and 180 degrees would hold 25 MU each.
        ([0.0, 25.0, 75.0, 100.0], [0.0, 0.0, 180.0, 180.0]),
        # Every monitor unit is delivered while the gantry turns.
        ([0.0, 100.0], [0.0, 180.0]),
    ],
)
def test_an_arc_between_two_template_beams_is_refused(monitor_units, gantry):
    delivery = _one_beam_delivery(monitor_units, gantry, [0.0] * len(gantry))

    with pytest.raises(ValueError, match="match different beams of the template"):
        delivery.to_dicom(_plan(TEMPLATE, beam_angles=AP_PA))


@pytest.mark.parametrize(
    "collimator",
    [
        [0.0, 180.0, 180.0, 180.0],
        [180.0, 0.0, 0.0, 0.0],
        [-90.0, 90.0, 90.0, 90.0],
        # As the conversion holds IEC 280.1, less 360 with rounding error.
        [100.1, 280.1 - 360, 280.1 - 360, 280.1 - 360],
    ],
)
def test_a_collimator_half_turn_while_delivering_is_refused(collimator):
    # The direction is written from the change in angle, which cannot tell a
    # clockwise half-turn from an anticlockwise one.
    delivery = _one_beam_delivery([0.0, 19.744, 19.744, 80.0], [0.0] * 4, collimator)

    with pytest.raises(ValueError, match="collimator turns by 180 degrees"):
        delivery.to_dicom(_plan(ONE_BEAM_TEMPLATE, beam_angles=[(1, 0.0)]))


def test_a_collimator_half_turn_with_no_monitor_units_delivered_is_written():
    # The collimator turns between the second and third control points,
    # which have the same meterset.
    delivery = _one_beam_delivery(
        [0.0, 19.744, 19.744, 80.0], [0.0] * 4, [0.0, 0.0, 180.0, 180.0]
    )

    written = delivery.to_dicom(_plan(ONE_BEAM_TEMPLATE, beam_angles=[(1, 0.0)]))

    control_points = written.BeamSequence[0].ControlPointSequence
    assert [float(point.BeamLimitingDeviceAngle) for point in control_points] == [
        0.0,
        0.0,
        180.0,
        180.0,
    ]


def test_monitor_units_that_restart_at_a_beam_are_not_taken_as_delivered():
    # The cumulative monitor units start again from 0 at the second beam, so
    # none are delivered between the beams.
    delivery = _one_beam_delivery(
        [0.0, 50.0, 0.0, 50.0], [0.0, 0.0, 90.0, 90.0], [0.0] * 4
    )

    written = delivery.to_dicom(_plan(TEMPLATE))

    referenced_beams = written.FractionGroupSequence[0].ReferencedBeamSequence
    assert [float(beam.BeamMeterset) for beam in referenced_beams] == [50.0, 50.0]


def test_a_static_collimator_at_180_is_written():
    delivery = _one_beam_delivery([0.0, 19.744, 19.744, 80.0], [0.0] * 4, [180.0] * 4)

    written = delivery.to_dicom(_plan(ONE_BEAM_TEMPLATE, beam_angles=[(1, 0.0)]))

    control_points = written.BeamSequence[0].ControlPointSequence
    assert [float(point.BeamLimitingDeviceAngle) for point in control_points] == [
        180.0
    ] * 4
    assert [point.BeamLimitingDeviceRotationDirection for point in control_points] == [
        "NONE"
    ] * 4


@pytest.mark.parametrize(
    "collimator, written_angles, directions",
    [
        # The source establishes a continuous path in each direction.
        (
            [176.0, 179.0, 181.0, 183.0],
            [176.0, 179.0, 181.0, 183.0],
            ["CC"] * 3 + ["NONE"],
        ),
        (
            [184.0, 181.0, 179.0, 178.0],
            [184.0, 181.0, 179.0, 178.0],
            ["CW"] * 3 + ["NONE"],
        ),
        (
            [174.0, 181.0, 183.0, 183.0],
            [174.0, 181.0, 183.0, 183.0],
            ["CC", "CC", "NONE", "NONE"],
        ),
        # An ordinary move.
        (
            [177.0, 179.0, 179.0, 179.0],
            [177.0, 179.0, 179.0, 179.0],
            ["CC", "NONE", "NONE", "NONE"],
        ),
        # Controls that do not cross 180 degrees.
        (
            [-10.0, 0.0, 10.0, 10.0],
            [350.0, 0.0, 10.0, 10.0],
            ["CC", "CC", "NONE", "NONE"],
        ),
        (
            [170.0, 160.0, 150.0, 150.0],
            [170.0, 160.0, 150.0, 150.0],
            ["CW", "CW", "NONE", "NONE"],
        ),
        (
            [-170.0, -160.0, -150.0, -150.0],
            [190.0, 200.0, 210.0, 210.0],
            ["CC", "CC", "NONE", "NONE"],
        ),
        # An intermediate angle establishes the 190 degree path through zero.
        (
            [-170.0, -75.0, 20.0, 20.0],
            [190.0, 285.0, 20.0, 20.0],
            ["CC", "CC", "NONE", "NONE"],
        ),
    ],
)
def test_the_collimator_direction_follows_the_continuous_angles(
    collimator, written_angles, directions
):
    # PS3.3 C.8.8.14: the direction of rotation of a control point is that
    # in which the device turns to reach the next control point's angle.
    delivery = _one_beam_delivery([0.0, 19.744, 40.0, 80.0], [0.0] * 4, collimator)

    written = delivery.to_dicom(_plan(ONE_BEAM_TEMPLATE, beam_angles=[(1, 0.0)]))

    control_points = written.BeamSequence[0].ControlPointSequence
    assert [
        float(point.BeamLimitingDeviceAngle) for point in control_points
    ] == written_angles
    assert [
        point.BeamLimitingDeviceRotationDirection for point in control_points
    ] == directions
    # The gantry does not turn.
    assert [point.GantryRotationDirection for point in control_points] == ["NONE"] * 4


@pytest.mark.parametrize(
    "gantry, written_angles, directions",
    [
        # The gantry direction is viewed from the isocentre towards the
        # gantry, so an increasing angle is clockwise.
        # Integer angles on one side of 180 degrees.
        (np.array([180, 181, 182, 183], dtype=np.int16), [180, 181, 182, 183], "CW"),
        (np.array([183, 182, 181, 180], dtype=np.int16), [183, 182, 181, 180], "CC"),
    ],
)
def test_the_gantry_direction_follows_its_angle(gantry, written_angles, directions):
    delivery = _one_beam_delivery([0.0, 19.744, 40.0, 80.0], gantry, [0.0] * 4)

    written = delivery.to_dicom(_plan(ONE_BEAM_TEMPLATE, beam_angles=[(1, 180.0)]))

    control_points = written.BeamSequence[0].ControlPointSequence
    assert [float(point.GantryAngle) for point in control_points] == [
        float(angle) for angle in written_angles
    ]
    assert [point.GantryRotationDirection for point in control_points] == [
        directions
    ] * 3 + ["NONE"]


@pytest.mark.parametrize("rotation_direction", ["CW", "CC"])
def test_to_dicom_refuses_to_infer_a_collimator_path_from_signed_endpoints(
    rotation_direction,
):
    # The original tag distinguishes the 353 and 7 degree paths, but both
    # produce the same stored angles. Using the template as a geometry
    # source does not prove it describes the delivery's trajectory.
    source = _two_control_point_plan((0.0, 0.0), (174.0, 181.0))
    points = source.BeamSequence[0].ControlPointSequence
    points[0].BeamLimitingDeviceRotationDirection = rotation_direction
    delivery = pymedphys.Delivery.from_dicom(source)

    np.testing.assert_array_equal(delivery.collimator, [174.0, -179.0])
    with pytest.raises(
        ValueError, match="Cannot determine the collimator rotation direction"
    ):
        delivery.to_dicom(source)


@pytest.mark.parametrize(
    ("collimator", "short_direction", "long_direction"),
    [
        ((177.0, 179.0), "CC", "CW"),
        ((179.0, 177.0), "CW", "CC"),
    ],
)
def test_from_dicom_preserves_a_short_collimator_path_and_refuses_the_long_one(
    collimator, short_direction, long_direction
):
    source = _two_control_point_plan((0.0, 0.0), collimator)
    points = source.BeamSequence[0].ControlPointSequence
    points[0].BeamLimitingDeviceRotationDirection = short_direction

    written = pymedphys.Delivery.from_dicom(source).to_dicom(source)
    written_points = written.BeamSequence[0].ControlPointSequence
    assert [float(point.BeamLimitingDeviceAngle) for point in written_points] == list(
        collimator
    )
    assert [point.BeamLimitingDeviceRotationDirection for point in written_points] == [
        short_direction,
        "NONE",
    ]

    points[0].BeamLimitingDeviceRotationDirection = long_direction
    with pytest.raises(ValueError, match="specifies a long collimator rotation"):
        pymedphys.Delivery.from_dicom(source)


@pytest.mark.parametrize("start", [179.0, -181.0, 539.0])
@pytest.mark.parametrize("direction", ["CW", "CC"])
def test_equivalent_collimator_encodings_use_the_same_directed_path(start, direction):
    source = _two_control_point_plan((0.0, 0.0), (start, 178.0))
    first = source.BeamSequence[0].ControlPointSequence[0]
    first.BeamLimitingDeviceRotationDirection = direction

    if direction == "CC":
        with pytest.raises(ValueError, match="specifies a long collimator rotation"):
            pymedphys.Delivery.from_dicom(source)
        return

    delivery = pymedphys.Delivery.from_dicom(source)
    np.testing.assert_array_equal(delivery.collimator, [179.0, 178.0])
    written = delivery.to_dicom(source)
    points = written.BeamSequence[0].ControlPointSequence
    assert [float(point.BeamLimitingDeviceAngle) for point in points] == [179.0, 178.0]
    assert [point.BeamLimitingDeviceRotationDirection for point in points] == [
        "CW",
        "NONE",
    ]
    assert [float(m) for m in _metersets(written)[0]] == [0.0, 50.0]


def _plan_with_angles(gantry, collimator, weights, beam_angle):
    """Return a one-beam RT Plan of 50 MU with the angles of each control point."""
    plan = _plan({**DELIVERED, "metersets": [50.0]}, beam_angles=[(1, beam_angle)])
    control_points = plan.BeamSequence[0].ControlPointSequence
    for point, gantry_angle, collimator_angle, weight in zip(
        control_points, gantry, collimator, weights, strict=True
    ):
        point.GantryAngle = gantry_angle
        point.BeamLimitingDeviceAngle = collimator_angle
        point.CumulativeMetersetWeight = weight
        point.GantryRotationDirection = "NONE"
        point.BeamLimitingDeviceRotationDirection = "NONE"

    return plan


@pytest.mark.parametrize(
    ("start", "end", "retained_direction"), [(0, 180, "CC"), (180, 0, "CW")]
)
@pytest.mark.parametrize("source_direction", ["CW", "CC"])
def test_dicom_beam_off_half_turn_keeps_its_declared_path_or_raises(
    start, end, retained_direction, source_direction
):
    source = _plan_with_angles([0] * 4, [start, start, end, end], [0, 0.5, 0.5, 1], 0)
    source.FractionGroupSequence[0].ReferencedBeamSequence[0].BeamMeterset = 100
    source_points = source.BeamSequence[0].ControlPointSequence
    source_points[1].BeamLimitingDeviceRotationDirection = source_direction

    if source_direction != retained_direction:
        with pytest.raises(ValueError, match="declared beam-off collimator path"):
            pymedphys.Delivery.from_dicom(source)
        return

    delivery = pymedphys.Delivery.from_dicom(source)
    np.testing.assert_array_equal(delivery.mu, [0, 50, 50, 100])
    written = delivery.to_dicom(source)
    points = written.BeamSequence[0].ControlPointSequence
    assert [float(point.BeamLimitingDeviceAngle) for point in points] == [
        start,
        start,
        end,
        end,
    ]
    assert [point.BeamLimitingDeviceRotationDirection for point in points] == [
        "NONE",
        source_direction,
        "NONE",
        "NONE",
    ]
    assert [float(mu) for mu in _metersets(written)[0]] == [0, 50, 50, 100]


@pytest.mark.parametrize(
    ("intermediate_angles", "source_direction"),
    [((160, 230), "CC"), ((30, 330), "CW")],
)
def test_dicom_beam_off_path_checks_points_removed_during_export(
    intermediate_angles, source_direction
):
    source = _plan_with_angles([0] * 4, [90, 90, 270, 270], [0, 0.5, 0.5, 1], 0)
    beam = source.BeamSequence[0]
    points = beam.ControlPointSequence
    for angle in reversed(intermediate_angles):
        point = deepcopy(points[1])
        point.BeamLimitingDeviceAngle = angle
        points.insert(2, point)
    beam.NumberOfControlPoints = len(points)
    for index, point in enumerate(points):
        point.ControlPointIndex = index
    for point in points[1:4]:
        point.BeamLimitingDeviceRotationDirection = source_direction

    if source_direction == "CC":
        with pytest.raises(ValueError, match="declared beam-off collimator path"):
            pymedphys.Delivery.from_dicom(source)
        return

    written = pymedphys.Delivery.from_dicom(source).to_dicom(source)
    written_points = written.BeamSequence[0].ControlPointSequence
    assert [float(point.BeamLimitingDeviceAngle) for point in written_points] == [
        90,
        90,
        270,
        270,
    ]
    assert [point.BeamLimitingDeviceRotationDirection for point in written_points] == [
        "NONE",
        "CW",
        "NONE",
        "NONE",
    ]
    assert [float(mu) for mu in _metersets(written)[0]] == [0, 25, 25, 50]


@pytest.mark.parametrize(
    "with_excursion", [False, True], ids=["stationary", "excursion"]
)
def test_dicom_beam_off_path_compares_equivalent_retained_endpoints(with_excursion):
    source = _plan_with_angles([0] * 4, [170, 180, 180, 190], [0, 0.5, 0.5, 1], 0)
    source.FractionGroupSequence[0].ReferencedBeamSequence[0].BeamMeterset = 100
    beam = source.BeamSequence[0]
    points = beam.ControlPointSequence
    if with_excursion:
        for angle in (210, 150):
            intermediate = deepcopy(points[1])
            intermediate.BeamLimitingDeviceAngle = angle
            points.insert(2, intermediate)
        directions = ["CC", "CW", "CC", "CW", "CC", "NONE"]
    else:
        directions = ["CC", "NONE", "CC", "NONE"]

    beam.NumberOfControlPoints = len(points)
    for index, (point, direction) in enumerate(zip(points, directions, strict=True)):
        point.ControlPointIndex = index
        point.BeamLimitingDeviceRotationDirection = direction

    if with_excursion:
        with pytest.raises(ValueError, match="declared beam-off collimator path"):
            pymedphys.Delivery.from_dicom(source).to_dicom(source)
        return

    delivery = pymedphys.Delivery.from_dicom(source)
    np.testing.assert_array_equal(delivery.collimator, [170, 180, -180, -170])
    written = delivery.to_dicom(source)
    points = written.BeamSequence[0].ControlPointSequence
    assert [float(point.BeamLimitingDeviceAngle) for point in points] == [
        170,
        180,
        180,
        190,
    ]
    assert [point.BeamLimitingDeviceRotationDirection for point in points] == directions
    assert [float(mu) for mu in _metersets(written)[0]] == [0, 50, 50, 100]


def _two_control_point_plan(gantry, collimator):
    values = {**DELIVERED, "metersets": [50.0]}
    values["control_points"] = [DELIVERED["control_points"][i] for i in (0, -1)]
    plan = _plan(values, beam_angles=[(1, gantry[0])])
    first, last = plan.BeamSequence[0].ControlPointSequence
    first.GantryRotationDirection = "NONE" if gantry[0] == gantry[1] else "CW"
    first.BeamLimitingDeviceAngle, last.BeamLimitingDeviceAngle = collimator
    first.BeamLimitingDeviceRotationDirection = (
        "NONE" if collimator[0] == collimator[1] else "CC"
    )
    last.GantryAngle = gantry[1]
    last.GantryRotationDirection = last.BeamLimitingDeviceRotationDirection = "NONE"
    return plan


def test_half_arc_from_dicom_keeps_its_stop_angle():
    delivery = pymedphys.Delivery.from_dicom(
        _two_control_point_plan((0.0, 180.0), (0.0, 0.0))
    )

    np.testing.assert_array_equal(delivery.gantry, [0.0, 180.0])


def test_collimator_from_dicom_keeps_180():
    delivery = pymedphys.Delivery.from_dicom(
        _two_control_point_plan((90.0, 90.0), (0.0, 180.0))
    )

    np.testing.assert_array_equal(delivery.collimator, [0.0, 180.0])


def test_to_dicom_refuses_a_half_arc_template():
    delivery = pymedphys.Delivery.from_dicom(
        _two_control_point_plan((0.0, 0.0), (0.0, 0.0))
    )

    with pytest.raises(ValueError, match="Only a single gantry angle per beam"):
        delivery.to_dicom(_two_control_point_plan((0.0, 180.0), (0.0, 0.0)))


@pytest.mark.parametrize(
    ("angle_keyword", "direction_keyword"),
    [
        ("GantryAngle", "GantryRotationDirection"),
        ("BeamLimitingDeviceAngle", "BeamLimitingDeviceRotationDirection"),
    ],
)
@pytest.mark.parametrize(
    ("start_angle", "end_angle", "direction"),
    [(180.0, 180.0, "CW"), (180.0, -180.0, "CC"), (177.3, 537.3, "CW")],
)
def test_from_dicom_refuses_an_explicit_full_revolution(
    angle_keyword, direction_keyword, start_angle, end_angle, direction
):
    plan = _two_control_point_plan((180.0, 180.0), (180.0, 180.0))
    first, last = plan.BeamSequence[0].ControlPointSequence
    setattr(first, direction_keyword, direction)
    setattr(first, angle_keyword, start_angle)
    setattr(last, angle_keyword, end_angle)

    with pytest.raises(
        ValueError, match=f"{direction_keyword} specifies a full revolution"
    ):
        pymedphys.Delivery.from_dicom(plan)


@pytest.mark.parametrize("end_angle", [180.0, 900.0])
def test_to_dicom_refuses_an_imported_half_turn_during_irradiation(end_angle):
    source = _two_control_point_plan((0.0, 0.0), (0.0, end_angle))
    delivery = pymedphys.Delivery.from_dicom(source)

    np.testing.assert_array_equal(delivery.mu, [0, 50])
    with pytest.raises(ValueError, match="collimator turns by 180 degrees"):
        delivery.to_dicom(source)


@pytest.mark.parametrize("angles", [(152.2, 872.2), (872.2, 152.2)])
def test_to_dicom_keeps_equivalent_decimal_collimator_angles_stationary(angles):
    source = _two_control_point_plan((0.0, 0.0), angles)
    source_points = source.BeamSequence[0].ControlPointSequence
    source_points[0].BeamLimitingDeviceRotationDirection = "NONE"

    written = pymedphys.Delivery.from_dicom(source).to_dicom(source)

    written_points = written.BeamSequence[0].ControlPointSequence
    np.testing.assert_allclose(
        [float(point.BeamLimitingDeviceAngle) % 360 for point in written_points],
        [152.2, 152.2],
        rtol=0,
        atol=1e-12,
    )
    assert [point.BeamLimitingDeviceRotationDirection for point in written_points] == [
        "NONE",
        "NONE",
    ]
    assert [float(m) for m in _metersets(written)[0]] == [0.0, 50.0]


def test_a_stationary_collimator_at_180_is_not_written_as_a_full_turn():
    # PS3.3 C.8.8.14.5: 50 MU are delivered at a collimator angle of 180
    # degrees, with no rotation. The delivery holds that angle as +180 and
    # -180, whose difference of 360 degrees is no motion, and equal angles
    # with a direction of rotation would be a full turn (C.8.8.14.8).
    source = _plan_with_angles(
        [180.0] * 4, [0.0, 180.0, 180.0, 270.0], [0.0, 0.0, 1.0, 1.0], 180.0
    )
    points = source.BeamSequence[0].ControlPointSequence
    points[0].BeamLimitingDeviceRotationDirection = "CC"
    points[2].BeamLimitingDeviceRotationDirection = "CC"
    delivery = pymedphys.Delivery.from_dicom(source)
    np.testing.assert_array_equal(delivery.collimator, [0.0, 180.0, -180.0, -90.0])

    template = _plan({**TEMPLATE, "metersets": [50.0]}, beam_angles=[(1, 180.0)])
    written = delivery.to_dicom(template)

    control_points = written.BeamSequence[0].ControlPointSequence
    assert [float(point.BeamLimitingDeviceAngle) for point in control_points] == [
        180.0,
        180.0,
    ]
    assert [point.BeamLimitingDeviceRotationDirection for point in control_points] == [
        "NONE",
        "NONE",
    ]
    assert [point.GantryRotationDirection for point in control_points] == [
        "NONE",
        "NONE",
    ]
    assert [float(m) for m in _metersets(written)[0]] == [0.0, 50.0]


def test_a_metersetmap_by_angle_needs_the_angle_as_the_delivery_holds_it():
    # The angles are compared as held, from -180 to 180, without wrapping.
    monitor_units = _delivery().mu
    positions = _delivery()
    jaw = np.tile([-10.0, 10.0], (len(monitor_units), 1))

    def _by_angle(gantry, angles):
        delivery = pymedphys.Delivery(
            monitor_units, gantry, [0.0] * 8, positions.mlc, jaw
        )

        return delivery.metersetmap(gantry_angles=angles, leaf_pair_widths=(10,) * 4)

    # 179 selects the beam held at +180, and not the one held at -180.
    assert len(_by_angle([180.0] * 8, (179,)).shape) == 2
    with pytest.raises(AssertionError):
        _by_angle([-180.0] * 8, (179,))
    assert len(_by_angle([-180.0] * 8, (-180,)).shape) == 2

    # A requested angle with no control points raises ValueError.
    with pytest.raises(ValueError):
        _by_angle([0.0] * 4 + [180.0] * 4, (0, 180, 90))
