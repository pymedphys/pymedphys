# Copyright (C) 2026 Chen-Yang Su

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Gantry-angle masking across the +/-180 degree wraparound boundary."""

import warnings

from pymedphys._imports import numpy as np
from pymedphys._imports import pydicom, pytest

import pymedphys
from pymedphys._dicom.delivery import utilities


def _simple_beam_delivery(gantry_angles, mu):
    """Build a delivery with a fixed rectangular MLC opening."""
    n_cp = len(gantry_angles)
    collimator = np.zeros(n_cp)
    mlc = np.zeros((n_cp, 80, 2))
    mlc[:, 35:45, 0] = 20.0
    mlc[:, 35:45, 1] = 20.0
    jaw = np.full((n_cp, 2), 50.0)
    return pymedphys.Delivery(mu, gantry_angles, collimator, mlc, jaw)


def _item(**elements):
    item = pydicom.Dataset()
    for keyword, value in elements.items():
        setattr(item, keyword, value)
    return item


def _two_beam_plan(
    metersets,
    gantry_angles=(0.0, 180.0),
    beam_numbers=(1, 2),
    fraction_group_number=1,
    beam_type="STATIC",
):
    """Return a two-beam step-and-shoot RT Plan, by default at gantry 0 and 180 degrees."""
    jaw = [-50.0, 60.0]
    control_point_specs = [
        (0.0, [-5.0, -6.0, -7.0, -8.0, 5.0, 6.0, 7.0, 8.0]),
        (0.5, [-5.0, -6.0, -7.0, -8.0, 5.0, 6.0, 7.0, 8.0]),
        (0.5, [-15.0, -16.0, -17.0, -18.0, 15.0, 16.0, 17.0, 18.0]),
        (1.0, [-15.0, -16.0, -17.0, -18.0, 15.0, 16.0, 17.0, 18.0]),
    ]
    beams = []
    for beam_number, gantry_angle in zip(beam_numbers, gantry_angles, strict=True):
        control_points = []
        for index, (weight, mlc) in enumerate(control_point_specs):
            cp = _item(
                ControlPointIndex=index,
                CumulativeMetersetWeight=weight,
                BeamLimitingDevicePositionSequence=[
                    _item(RTBeamLimitingDeviceType="ASYMY", LeafJawPositions=jaw),
                    _item(RTBeamLimitingDeviceType="MLCX", LeafJawPositions=mlc),
                ],
            )
            if index == 0:
                cp.GantryAngle = gantry_angle
                cp.BeamLimitingDeviceAngle = 0.0
            control_points.append(cp)

        beams.append(
            _item(
                BeamNumber=beam_number,
                BeamType=beam_type,
                FinalCumulativeMetersetWeight=1.0,
                NumberOfControlPoints=len(control_points),
                ControlPointSequence=control_points,
                BeamLimitingDeviceSequence=[
                    _item(RTBeamLimitingDeviceType="ASYMY", NumberOfLeafJawPairs=1),
                    _item(
                        RTBeamLimitingDeviceType="MLCX",
                        NumberOfLeafJawPairs=4,
                        LeafPositionBoundaries=[-20.0, -10.0, 0.0, 10.0, 20.0],
                    ),
                ],
            )
        )

    referenced_beams = [
        _item(ReferencedBeamNumber=beam_number, BeamMeterset=meterset)
        for beam_number, meterset in zip(beam_numbers, metersets, strict=True)
    ]

    return _item(
        BeamSequence=beams,
        FractionGroupSequence=[
            _item(
                FractionGroupNumber=fraction_group_number,
                NumberOfBeams=2,
                ReferencedBeamSequence=referenced_beams,
            )
        ],
    )


def _two_group_plan(first_metersets, second_metersets, gantry_angles):
    template = _two_beam_plan(metersets=first_metersets, gantry_angles=gantry_angles)
    competing = _two_beam_plan(
        metersets=second_metersets,
        gantry_angles=gantry_angles,
        beam_numbers=(3, 4),
        fraction_group_number=2,
    )
    template.BeamSequence = [*template.BeamSequence, *competing.BeamSequence]
    template.FractionGroupSequence = [
        *template.FractionGroupSequence,
        *competing.FractionGroupSequence,
    ]
    return template


def _build_icom_stream(mu_values, gantry_values, collimator_values=None):
    """Build a synthetic iCom byte stream for Delivery.from_icom."""
    if collimator_values is None:
        collimator_values = np.zeros(len(mu_values))

    mlc_items = b"\n".join(
        b"0\x1c\x01DS\x00R\x00\x00\x00\x00" + (b"-2.0" if i % 2 == 0 else b"2.0")
        for i in range(160)
    )
    jaw_items = b"\n".join(
        [
            b"0\x1c\x01DS\x00R\x00\x00\x00\x00-5.0",
            b"0\x1c\x01DS\x00R\x00\x00\x00\x005.0",
        ]
    )
    packets = []
    for index, (mu, gantry, coll) in enumerate(
        zip(mu_values, gantry_values, collimator_values, strict=True)
    ):
        minutes, seconds = divmod(index // 4, 60)
        timestamp = f"2026-11-2912:{minutes:02d}:{seconds:02d}".encode("ascii")
        packet = b"".join(
            [
                b"\x00" * 8,
                timestamp,
                b"\n",
                b"02\x00DS\x00R\x00\x00\x00\x00",
                f"{mu:.4f}".encode("ascii"),
                b"\n",
                b"0\x1e\x01DS\x00R\x00\x00\x00\x00",
                f"{gantry:.4f}".encode("ascii"),
                b"\n",
                b"0 \x01DS\x00R\x00\x00\x00\x00",
                f"{coll:.4f}".encode("ascii"),
                b"\n",
                b"0\xb8\x00DS\x00R\x00\x00\x00\x00MLCX\n",
                mlc_items,
                b"\n",
                b"0\xb8\x00DS\x00R\x00\x00\x00\x00ASYMY\n",
                jaw_items,
                b"\n",
            ]
        )
        packets.append(packet)
    return b"".join(packets)


@pytest.mark.parametrize("pa_target", [180.0, -180.0])
@pytest.mark.parametrize(
    "pa_measured",
    [
        [179.9, -179.9],
        [-179.9, 179.9],
        [179.9, -179.9, 179.9],
    ],
)
def test_metersetmap_handles_gantry_crossing_180_boundary(pa_target, pa_measured):
    n_pa = len(pa_measured)
    mu = np.concatenate(([0.0, 10.0], np.linspace(10.0, 25.0, n_pa)))
    gantry = np.concatenate(([0.0, 0.1], pa_measured))

    delivery = _simple_beam_delivery(gantry, mu)
    reference_pa = _simple_beam_delivery(np.zeros(n_pa), np.linspace(0.0, 15.0, n_pa))

    ap_map, pa_map = delivery.metersetmap(gantry_angles=[0.0, pa_target])
    expected_pa_map = reference_pa.metersetmap(gantry_angles=[0.0])

    np.testing.assert_allclose(pa_map, expected_pa_map)
    assert np.max(ap_map) > 0


@pytest.mark.parametrize(
    ("pa_gantry", "expected_angles", "expected_directions", "expected_beam_type"),
    [
        # Clockwise drift (DICOM 179.9 to 180.1 degrees) between equal-weight
        # control points keeps STATIC; during irradiation (0 -> 20 MU) becomes DYNAMIC.
        (
            [179.9, 179.9, -179.9, -179.9],
            [179.9, 179.9, 180.1, 180.1],
            ["NONE", "CW", "NONE", "NONE"],
            "STATIC",
        ),
        (
            [179.9, -179.9, -179.9, -179.9],
            [179.9, 180.1, 180.1, 180.1],
            ["CW", "NONE", "NONE", "NONE"],
            "DYNAMIC",
        ),
        # Counter-clockwise drift (DICOM 180.1 to 179.9 degrees), likewise.
        (
            [-179.9, -179.9, 179.9, 179.9],
            [180.1, 180.1, 179.9, 179.9],
            ["NONE", "CC", "NONE", "NONE"],
            "STATIC",
        ),
        (
            [-179.9, -179.9, -179.9, 179.9],
            [180.1, 180.1, 180.1, 179.9],
            ["NONE", "NONE", "CC", "NONE"],
            "DYNAMIC",
        ),
    ],
)
def test_to_dicom_writes_short_way_rotation_and_beam_type_across_180_boundary(
    pa_gantry, expected_angles, expected_directions, expected_beam_type
):
    template = _two_beam_plan(metersets=[100.0, 50.0], beam_type="STATIC")
    delivered = pymedphys.Delivery.from_dicom(_two_beam_plan(metersets=[80.0, 40.0]))
    drifted_delivery = pymedphys.Delivery(
        delivered.monitor_units,
        np.concatenate(([0.0, 0.0, 0.1, 0.1], pa_gantry)),
        delivered.collimator,
        delivered.mlc,
        delivered.jaw,
    )

    written = drifted_delivery.to_dicom(template)

    referenced = written.FractionGroupSequence[0].ReferencedBeamSequence
    assert [float(beam.BeamMeterset) for beam in referenced] == [80.0, 40.0]

    ap_beam, pa_beam = written.BeamSequence
    ap_directions = [cp.GantryRotationDirection for cp in ap_beam.ControlPointSequence]
    pa_angles = [float(cp.GantryAngle) for cp in pa_beam.ControlPointSequence]
    pa_directions = [cp.GantryRotationDirection for cp in pa_beam.ControlPointSequence]

    assert ap_directions == ["NONE", "CW", "NONE", "NONE"]
    assert ap_beam.BeamType == "STATIC"
    np.testing.assert_allclose(pa_angles, expected_angles)
    assert pa_directions == expected_directions
    assert pa_beam.BeamType == expected_beam_type


@pytest.mark.parametrize(
    ("pa_gantry", "expected_angles", "expected_directions"),
    [
        # Beam off, the gantry rewinds 354.4 degrees counter-clockwise from
        # IEC 177.2 degrees via 90, 0 and 270 degrees to 182.8 degrees.
        (
            [177.2, 177.2, 90.0, 0.0, -90.0, -177.2, -177.2],
            [177.2, 177.2, 182.8, 182.8],
            ["NONE", "CC", "NONE", "NONE"],
        ),
        # The same rewind clockwise, from 182.8 degrees via 270, 0 and 90.
        (
            [-177.2, -177.2, -90.0, 0.0, 90.0, 177.2, 177.2],
            [182.8, 182.8, 177.2, 177.2],
            ["NONE", "CW", "NONE", "NONE"],
        ),
    ],
)
def test_to_dicom_follows_the_recorded_gantry_path_of_a_beam_off_rewind(
    pa_gantry, expected_angles, expected_directions
):
    template = _two_beam_plan(metersets=[100.0, 50.0], beam_type="STATIC")
    delivered = pymedphys.Delivery.from_dicom(_two_beam_plan(metersets=[80.0, 40.0]))
    # The rewind's three samples repeat the PA beam's second control point,
    # so the meterset does not change and the filter drops them.
    index = [0, 1, 2, 3, 4, 5, 5, 5, 5, 6, 7]
    rewound_delivery = pymedphys.Delivery(
        np.array(delivered.monitor_units)[index],
        np.concatenate(([0.0, 0.0, 0.0, 0.0], pa_gantry)),
        np.array(delivered.collimator)[index],
        np.array(delivered.mlc)[index],
        np.array(delivered.jaw)[index],
    )

    written = rewound_delivery.to_dicom(template)

    pa_beam = written.BeamSequence[1]
    pa_angles = [float(cp.GantryAngle) for cp in pa_beam.ControlPointSequence]
    pa_directions = [cp.GantryRotationDirection for cp in pa_beam.ControlPointSequence]
    np.testing.assert_allclose(pa_angles, expected_angles)
    assert pa_directions == expected_directions
    assert pa_beam.BeamType == "STATIC"


@pytest.mark.parametrize(
    ("rewind_path", "expected_angles", "expected_directions"),
    [
        # 354.4 degree CC rewind from 177.2 via 90, 0, -90 to -177.2 in <= 1 deg steps.
        (
            np.linspace(177.2, -177.2, 356),
            [177.2, 177.2, 182.8, 182.8],
            ["NONE", "CC", "NONE", "NONE"],
        ),
        # 354.4 degree CW rewind from -177.2 via -90, 0, 90 to 177.2 in <= 1 deg steps.
        (
            np.linspace(-177.2, 177.2, 356),
            [182.8, 182.8, 177.2, 177.2],
            ["NONE", "CW", "NONE", "NONE"],
        ),
    ],
)
def test_from_icom_to_dicom_preserves_beam_off_rewind_direction(
    rewind_path, expected_angles, expected_directions
):
    start_angle = float(rewind_path[0])
    end_angle = float(rewind_path[-1])
    mu_samples = np.concatenate(
        (
            [0.0, 40.0, 40.0, 80.0, 80.0, 100.0],
            np.full(len(rewind_path) - 2, 100.0),
            [100.0, 120.0],
        )
    )
    gantry_samples = np.concatenate(
        (
            [0.0, 0.0, 0.0, 0.0, start_angle],
            rewind_path,
            [end_angle],
        )
    )

    icom_stream = _build_icom_stream(mu_samples, gantry_samples)
    delivery = pymedphys.Delivery.from_icom(icom_stream)

    assert len(delivery.mu) == 8
    np.testing.assert_allclose(
        delivery.gantry,
        [0.0, 0.0, 0.0, 0.0, start_angle, start_angle, end_angle, end_angle],
    )

    template = _two_beam_plan(metersets=[100.0, 50.0], beam_type="STATIC")
    written = delivery.to_dicom(template)

    referenced = written.FractionGroupSequence[0].ReferencedBeamSequence
    assert [float(beam.BeamMeterset) for beam in referenced] == [80.0, 40.0]

    pa_beam = written.BeamSequence[1]
    pa_angles = [float(cp.GantryAngle) for cp in pa_beam.ControlPointSequence]
    pa_directions = [cp.GantryRotationDirection for cp in pa_beam.ControlPointSequence]
    np.testing.assert_allclose(pa_angles, expected_angles)
    assert pa_directions == expected_directions
    assert pa_beam.BeamType == "STATIC"


def test_to_dicom_isolates_missing_inter_field_gantry_angle():
    template = _two_beam_plan(
        metersets=[80.0, 40.0], gantry_angles=(0.0, 90.0), beam_type="STATIC"
    )
    delivery = _simple_beam_delivery(
        np.array([0.0, 0.0, np.nan, 90.0, 90.0]),
        np.array([0.0, 80.0, 80.0, 80.0, 120.0]),
    )

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        written = delivery.to_dicom(template)

    assert not caught
    referenced = written.FractionGroupSequence[0].ReferencedBeamSequence
    assert [float(beam.BeamMeterset) for beam in referenced] == [80.0, 40.0]
    for beam, expected_angle in zip(written.BeamSequence, [0.0, 90.0], strict=True):
        angles = [float(cp.GantryAngle) for cp in beam.ControlPointSequence]
        directions = [cp.GantryRotationDirection for cp in beam.ControlPointSequence]
        np.testing.assert_allclose(angles, [expected_angle, expected_angle])
        assert directions == ["NONE", "NONE"]
        assert beam.BeamType == "STATIC"


@pytest.mark.parametrize(
    "pa_gantry",
    [
        # Missing beam-off angle between control points of the same beam.
        [179.9, 179.9, np.nan, -179.9, -179.9],
        # Exact 180-degree single step inside a beam segment has indeterminate CW/CC.
        [179.9, 179.9, -0.1, -179.9, -179.9],
    ],
)
def test_to_dicom_rejects_indeterminate_intra_beam_gantry_direction(pa_gantry):
    template = _two_beam_plan(metersets=[100.0, 50.0], beam_type="STATIC")
    delivered = pymedphys.Delivery.from_dicom(_two_beam_plan(metersets=[80.0, 40.0]))
    index = [0, 1, 2, 3, 4, 5, 5, 6, 7]
    delivery = pymedphys.Delivery(
        np.array(delivered.monitor_units)[index],
        np.concatenate(([0.0, 0.0, 0.0, 0.0], pa_gantry)),
        np.array(delivered.collimator)[index],
        np.array(delivered.mlc)[index],
        np.array(delivered.jaw)[index],
    )

    with pytest.raises(ValueError, match="GantryRotationDirection"):
        delivery.to_dicom(template)


def test_to_dicom_keeps_the_collimator_direction_of_a_move_via_0_degrees():
    template = _two_beam_plan(metersets=[100.0, 50.0])
    delivered = pymedphys.Delivery.from_dicom(_two_beam_plan(metersets=[80.0, 40.0]))
    # Between the AP beam's segments, the collimator turns 200 degrees
    # clockwise from IEC 260 degrees via 0 to 100 degrees.
    rotated_delivery = pymedphys.Delivery(
        delivered.monitor_units,
        delivered.gantry,
        [-100.0, -100.0, 100.0, 100.0, 0.0, 0.0, 0.0, 0.0],
        delivered.mlc,
        delivered.jaw,
    )

    written = rotated_delivery.to_dicom(template)

    ap_control_points = written.BeamSequence[0].ControlPointSequence
    ap_angles = [float(cp.BeamLimitingDeviceAngle) for cp in ap_control_points]
    ap_directions = [cp.BeamLimitingDeviceRotationDirection for cp in ap_control_points]
    assert ap_angles == [260.0, 260.0, 100.0, 100.0]
    assert ap_directions == ["NONE", "CW", "NONE", "NONE"]


def test_to_dicom_keeps_neighbouring_beams_across_180_boundary_separate():
    template = _two_beam_plan(metersets=[100.0, 50.0], gantry_angles=(179.0, 181.0))
    delivered = pymedphys.Delivery.from_dicom(
        _two_beam_plan(metersets=[80.0, 40.0], gantry_angles=(179.0, 181.0))
    )

    written = delivered.to_dicom(template)

    referenced = written.FractionGroupSequence[0].ReferencedBeamSequence
    assert [float(beam.BeamMeterset) for beam in referenced] == [80.0, 40.0]
    for beam, gantry_angle in zip(written.BeamSequence, [179.0, 181.0], strict=True):
        control_points = beam.ControlPointSequence
        assert [float(cp.GantryAngle) for cp in control_points] == [gantry_angle] * 4
        assert [float(cp.CumulativeMetersetWeight) for cp in control_points] == [
            0.0,
            0.5,
            0.5,
            1.0,
        ]


def test_metersetmap_keeps_neighbouring_beams_across_180_boundary_separate():
    # Fixed beams at IEC 179 and 181 degrees (bipolar 179 and -179 degrees),
    # 80 MU then 40 MU, selected at the default 3 degree tolerance.
    delivery = _simple_beam_delivery(
        np.array([179.0, 179.0, -179.0, -179.0]), np.array([0.0, 80.0, 80.0, 120.0])
    )

    first_map, second_map = delivery.metersetmap(gantry_angles=[179.0, -179.0])

    expected_first = _simple_beam_delivery(np.zeros(2), np.array([0.0, 80.0]))
    expected_second = _simple_beam_delivery(np.zeros(2), np.array([0.0, 40.0]))
    np.testing.assert_allclose(first_map, expected_first.metersetmap())
    np.testing.assert_allclose(second_map, expected_second.metersetmap())


def test_to_dicom_selects_the_fraction_group_of_neighbouring_beams_across_180():
    delivered = pymedphys.Delivery.from_dicom(
        _two_beam_plan(metersets=[80.0, 40.0], gantry_angles=(179.0, 181.0))
    )
    template = _two_group_plan(
        first_metersets=[80.0, 40.0],
        second_metersets=[40.0, 20.0],
        gantry_angles=(179.0, 181.0),
    )

    written = delivered.to_dicom(template)

    (fraction_group,) = written.FractionGroupSequence
    assert fraction_group.FractionGroupNumber == 1
    assert [beam.BeamNumber for beam in written.BeamSequence] == [1, 2]
    referenced = fraction_group.ReferencedBeamSequence
    assert [float(beam.BeamMeterset) for beam in referenced] == [80.0, 40.0]


def test_metersetmap_keeps_irradiated_interval_together_for_off_centre_sample():
    # IEC 177 and 181 degrees (bipolar 177 and -179). The 179.5 degree sample
    # ends the 40 -> 80 MU irradiated interval started at 177 degrees, so both
    # endpoints remain in the 177 degree field and total MU stays 80 + 40 = 120.
    delivery = _simple_beam_delivery(
        np.array([177.0, 177.0, 179.5, -179.0, -179.0]),
        np.array([0.0, 40.0, 80.0, 80.0, 120.0]),
    )

    first_map, second_map = delivery.metersetmap(gantry_angles=[177.0, -179.0])

    assert np.max(first_map) == pytest.approx(80.0)
    assert np.max(second_map) == pytest.approx(40.0)
    assert np.max(first_map) + np.max(second_map) == pytest.approx(120.0)


def test_to_dicom_rejects_off_centre_irradiated_interval_beyond_beam_tolerance():
    # Beams at 177 and 181 degrees have circular spacing 4 degrees -> 1.9 deg
    # export tolerance. The 179.5 degree sample is 2.5 deg from 177 degrees,
    # so export must reject the delivery rather than split the 40 -> 80 MU
    # interval or choose a competing 40/40 fraction group.
    delivery = _simple_beam_delivery(
        np.array([177.0, 177.0, 179.5, -179.0, -179.0]),
        np.array([0.0, 40.0, 80.0, 80.0, 120.0]),
    )
    template = _two_group_plan(
        first_metersets=[80.0, 40.0],
        second_metersets=[40.0, 40.0],
        gantry_angles=(177.0, 181.0),
    )

    with pytest.raises(ValueError, match="fraction group"):
        delivery.to_dicom(template)

    with pytest.raises(AssertionError, match="gantry tolerance"):
        delivery.to_dicom(template, fraction_group_number=1)


def test_to_dicom_selects_fraction_group_for_off_centre_sample_within_tolerance():
    # With 178.5 degrees (1.5 deg from 177 deg, within the 1.9 deg tolerance),
    # automatic selection picks the 80/40 group over the competing 40/40 group
    # and exports all 120 MU.
    delivery = _simple_beam_delivery(
        np.array([177.0, 177.0, 178.5, -179.0, -179.0]),
        np.array([0.0, 40.0, 80.0, 80.0, 120.0]),
    )
    template = _two_group_plan(
        first_metersets=[80.0, 40.0],
        second_metersets=[40.0, 40.0],
        gantry_angles=(177.0, 181.0),
    )

    written = delivery.to_dicom(template)

    (fraction_group,) = written.FractionGroupSequence
    assert fraction_group.FractionGroupNumber == 1
    assert [beam.BeamNumber for beam in written.BeamSequence] == [1, 2]
    referenced = fraction_group.ReferencedBeamSequence
    metersets = [float(beam.BeamMeterset) for beam in referenced]
    assert metersets == [80.0, 40.0]
    assert sum(metersets) == pytest.approx(120.0)
    assert written.BeamSequence[0].BeamType == "DYNAMIC"
    assert written.BeamSequence[1].BeamType == "STATIC"


@pytest.mark.parametrize(
    ("gantry", "mu"),
    [
        # Exact tie at 180.0 degrees between 179 and 181 degrees.
        ([180.0, 180.0], [0.0, 40.0]),
        # Single irradiated interval whose endpoints favour different beams.
        ([179.0, -179.5], [0.0, 40.0]),
    ],
)
def test_metersetmap_rejects_ambiguous_gantry_assignment(gantry, mu):
    delivery = _simple_beam_delivery(np.array(gantry), np.array(mu))

    with pytest.raises(ValueError, match="ambiguous"):
        delivery.metersetmap(gantry_angles=[179.0, -179.0])


@pytest.mark.parametrize(
    ("gantry_angles", "expected"),
    [
        # Half the spacing on the circle, less 0.1 degrees, capped at 3.
        ((90.0,), 3.0),
        ((179.0, -179.0), 0.9),
        ((-179.0, 180.0), 0.4),
        ((0.0, 2.0), 0.9),
        ((0.0, 180.0), 3.0),
    ],
)
def test_gantry_tolerance_uses_circular_beam_spacing(gantry_angles, expected):
    tolerance = utilities.gantry_tol_from_gantry_angles(gantry_angles)

    assert tolerance == pytest.approx(expected)


@pytest.mark.parametrize(
    ("target", "measured", "tol", "expected"),
    [
        (180.0, -177.0, 3.0, True),
        (180.0, -176.9, 3.0, False),
        (-180.0, 177.0, 3.0, True),
        (-180.0, 176.9, 3.0, False),
        (0.3, 0.0, 0.3, True),
    ],
)
def test_gantry_angle_mask_exact_tolerance_boundaries(target, measured, tol, expected):
    delivery = _simple_beam_delivery(
        np.array([measured, measured]), np.array([0.0, 5.0])
    )
    mask = delivery._gantry_angle_mask(target, tol)  # pylint: disable=protected-access
    assert bool(np.all(mask)) is expected
