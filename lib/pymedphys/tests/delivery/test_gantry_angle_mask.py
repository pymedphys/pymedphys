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

import subprocess
import sys
import textwrap
import warnings

from pymedphys._imports import numpy as np
from pymedphys._imports import pydicom, pytest

import pymedphys


def _simple_beam_delivery(gantry_angles, mu):
    """Build an 80-leaf-pair delivery with a fixed rectangular MLC opening."""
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


def _plan_for_beams(
    metersets,
    gantry_angles=(0.0, 180.0),
    beam_numbers=None,
    fraction_group_number=1,
    beam_type="STATIC",
    n_leaf_pairs=4,
):
    """Return a step-and-shoot RT Plan with matching leaf-pair geometry."""
    if beam_numbers is None:
        beam_numbers = tuple(range(1, len(gantry_angles) + 1))

    jaw = [-50.0, 60.0]
    if n_leaf_pairs == 4:
        first_mlc = [-5.0, -6.0, -7.0, -8.0, 5.0, 6.0, 7.0, 8.0]
        second_mlc = [-15.0, -16.0, -17.0, -18.0, 15.0, 16.0, 17.0, 18.0]
        leaf_boundaries = [-20.0, -10.0, 0.0, 10.0, 20.0]
    else:
        first_mlc = [-10.0] * n_leaf_pairs + [10.0] * n_leaf_pairs
        second_mlc = [-20.0] * n_leaf_pairs + [20.0] * n_leaf_pairs
        leaf_boundaries = np.linspace(
            -2.5 * n_leaf_pairs, 2.5 * n_leaf_pairs, n_leaf_pairs + 1
        ).tolist()

    control_point_specs = [
        (0.0, first_mlc),
        (0.5, first_mlc),
        (0.5, second_mlc),
        (1.0, second_mlc),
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
                        NumberOfLeafJawPairs=n_leaf_pairs,
                        LeafPositionBoundaries=leaf_boundaries,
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
                NumberOfBeams=len(beams),
                ReferencedBeamSequence=referenced_beams,
            )
        ],
    )


def _multi_group_plan(groups, n_leaf_pairs=4):
    """Build a template containing multiple fraction groups.

    Each entry in ``groups`` is ``(metersets, gantry_angles)``.
    """
    beam_sequence = []
    fraction_groups = []
    next_beam_number = 1
    for fg_number, (metersets, gantry_angles) in enumerate(groups, start=1):
        beam_numbers = tuple(
            range(next_beam_number, next_beam_number + len(gantry_angles))
        )
        next_beam_number += len(gantry_angles)
        plan = _plan_for_beams(
            metersets=metersets,
            gantry_angles=gantry_angles,
            beam_numbers=beam_numbers,
            fraction_group_number=fg_number,
            n_leaf_pairs=n_leaf_pairs,
        )
        beam_sequence.extend(plan.BeamSequence)
        fraction_groups.extend(plan.FractionGroupSequence)

    return _item(BeamSequence=beam_sequence, FractionGroupSequence=fraction_groups)


def _encoded_segment_travels(beam):
    """Return signed DICOM gantry travel (degrees) per segment of a written beam."""
    cps = beam.ControlPointSequence
    travels = []
    for current_cp, next_cp in zip(cps[:-1], cps[1:]):
        start = float(current_cp.GantryAngle)
        end = float(next_cp.GantryAngle)
        direction = current_cp.GantryRotationDirection
        if direction == "NONE":
            travels.append(0.0)
        elif direction == "CW":
            travels.append((end - start) % 360.0)
        elif direction == "CC":
            travels.append(-((start - end) % 360.0))
        else:
            raise AssertionError(f"Unexpected direction: {direction}")
    return travels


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
    template = _plan_for_beams(metersets=[100.0, 50.0], beam_type="STATIC")
    delivered = pymedphys.Delivery.from_dicom(_plan_for_beams(metersets=[80.0, 40.0]))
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
    ("moving_part", "expected_beam_type"),
    [
        ("none", "STATIC"),
        ("mlc", "DYNAMIC"),
        ("jaw", "DYNAMIC"),
        ("collimator", "DYNAMIC"),
    ],
)
def test_to_dicom_classifies_moving_aperture_on_stationary_180_gantry(
    moving_part, expected_beam_type
):
    # Bipolar +180 and -180 represent a stationary gantry at IEC 180 degrees.
    # Moving MLC leaves, jaws, or collimator across weights 0 -> 1 makes the
    # exported beam DYNAMIC under PS3.3 Table C.8-50 and C.8.8.14.5.
    template = _plan_for_beams(
        metersets=[50.0],
        gantry_angles=(180.0,),
        beam_type="STATIC",
        n_leaf_pairs=80,
    )
    mlc = np.zeros((2, 80, 2))
    mlc[:, 35:45, 0] = 12.5
    mlc[:, 35:45, 1] = 20.0
    jaw = np.full((2, 2), 50.0)
    collimator = np.array([0.0, 0.0])

    if moving_part == "mlc":
        mlc[1, 35:45, 0] = 17.5
    elif moving_part == "jaw":
        jaw[1, 0] = 55.0
    elif moving_part == "collimator":
        collimator[1] = 5.0

    delivery = pymedphys.Delivery(
        np.array([0.0, 40.0]),
        np.array([180.0, -180.0]),
        collimator,
        mlc,
        jaw,
    )

    written = delivery.to_dicom(template)

    (beam,) = written.BeamSequence
    cps = beam.ControlPointSequence
    np.testing.assert_allclose([float(cp.GantryAngle) for cp in cps], [180.0, 180.0])
    assert [cp.GantryRotationDirection for cp in cps] == ["NONE", "NONE"]
    assert [float(cp.CumulativeMetersetWeight) for cp in cps] == [0.0, 1.0]
    assert beam.BeamType == expected_beam_type


@pytest.mark.parametrize(
    ("pa_gantry", "expected_angles", "expected_directions", "expected_travels"),
    [
        # Beam off, the gantry rewinds 354.4 degrees counter-clockwise from
        # IEC 177.2 degrees via 90, 0 and 270 degrees to 182.8 degrees.
        (
            [177.2, 177.2, 90.0, 0.0, -90.0, -177.2, -177.2],
            [177.2, 177.2, 182.8, 182.8],
            ["NONE", "CC", "NONE", "NONE"],
            [0.0, -354.4, 0.0],
        ),
        # The same rewind clockwise, from 182.8 degrees via 270, 0 and 90.
        (
            [-177.2, -177.2, -90.0, 0.0, 90.0, 177.2, 177.2],
            [182.8, 182.8, 177.2, 177.2],
            ["NONE", "CW", "NONE", "NONE"],
            [0.0, 354.4, 0.0],
        ),
    ],
)
def test_to_dicom_follows_the_recorded_gantry_path_of_a_beam_off_rewind(
    pa_gantry, expected_angles, expected_directions, expected_travels
):
    template = _plan_for_beams(metersets=[100.0, 50.0], beam_type="STATIC")
    delivered = pymedphys.Delivery.from_dicom(_plan_for_beams(metersets=[80.0, 40.0]))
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
    np.testing.assert_allclose(_encoded_segment_travels(pa_beam), expected_travels)
    assert pa_beam.BeamType == "STATIC"


@pytest.mark.parametrize(
    ("rewind_spec", "expected_angles", "expected_directions", "expected_travels"),
    [
        # 354.4 degree CC rewind from 177.2 via 90, 0, -90 to -177.2 in <= 1 deg steps.
        (
            (177.2, -177.2, 356),
            [177.2, 177.2, 182.8, 182.8],
            ["NONE", "CC", "NONE", "NONE"],
            [0.0, -354.4, 0.0],
        ),
        # 354.4 degree CW rewind from -177.2 via -90, 0, 90 to 177.2 in <= 1 deg steps.
        (
            (-177.2, 177.2, 356),
            [182.8, 182.8, 177.2, 177.2],
            ["NONE", "CW", "NONE", "NONE"],
            [0.0, 354.4, 0.0],
        ),
    ],
)
@pytest.mark.parametrize(
    "combine_mode", ["direct", "combine_single", "combine_first", "combine_second"]
)
def test_from_icom_and_combine_preserve_beam_off_rewind_direction(
    rewind_spec, expected_angles, expected_directions, expected_travels, combine_mode
):
    rewind_path = np.linspace(*rewind_spec)
    start_angle = float(rewind_path[0])
    end_angle = float(rewind_path[-1])
    pa_mu = np.concatenate(
        ([0.0, 20.0], np.full(len(rewind_path) - 2, 20.0), [20.0, 40.0])
    )
    pa_gantry = np.concatenate(([start_angle], rewind_path, [end_angle]))

    pa_icom = pymedphys.Delivery.from_icom(_build_icom_stream(pa_mu, pa_gantry))
    assert len(pa_icom.mu) == 4

    ap_delivery = _simple_beam_delivery(
        np.array([0.0, 0.0, 0.0, 0.0]), np.array([0.0, 40.0, 40.0, 80.0])
    )

    if combine_mode == "direct":
        delivery = pa_icom
        template = _plan_for_beams(
            metersets=[50.0],
            gantry_angles=(180.0,),
            beam_type="STATIC",
            n_leaf_pairs=80,
        )
        pa_beam_index = 0
        expected_metersets = [40.0]
    elif combine_mode == "combine_single":
        delivery = pymedphys.Delivery.combine(pa_icom)
        template = _plan_for_beams(
            metersets=[50.0],
            gantry_angles=(180.0,),
            beam_type="STATIC",
            n_leaf_pairs=80,
        )
        pa_beam_index = 0
        expected_metersets = [40.0]
    elif combine_mode == "combine_first":
        delivery = pymedphys.Delivery.combine(pa_icom, ap_delivery)
        template = _plan_for_beams(
            metersets=[50.0, 100.0],
            gantry_angles=(180.0, 0.0),
            beam_type="STATIC",
            n_leaf_pairs=80,
        )
        pa_beam_index = 0
        expected_metersets = [40.0, 80.0]
    else:
        delivery = pymedphys.Delivery.combine(ap_delivery, pa_icom)
        template = _plan_for_beams(
            metersets=[100.0, 50.0],
            gantry_angles=(0.0, 180.0),
            beam_type="STATIC",
            n_leaf_pairs=80,
        )
        pa_beam_index = 1
        expected_metersets = [80.0, 40.0]

    written = delivery.to_dicom(template)

    referenced = written.FractionGroupSequence[0].ReferencedBeamSequence
    assert [float(beam.BeamMeterset) for beam in referenced] == expected_metersets

    pa_beam = written.BeamSequence[pa_beam_index]
    pa_angles = [float(cp.GantryAngle) for cp in pa_beam.ControlPointSequence]
    pa_directions = [cp.GantryRotationDirection for cp in pa_beam.ControlPointSequence]
    np.testing.assert_allclose(pa_angles, expected_angles)
    assert pa_directions == expected_directions
    np.testing.assert_allclose(_encoded_segment_travels(pa_beam), expected_travels)
    assert pa_beam.BeamType == "STATIC"


@pytest.mark.parametrize(
    "rewind_spec",
    [
        # 364-degree CC rewind from physical +182 through 0 to -182 (IEC 182 -> 178).
        (182.0, -182.0, 365),
        # 364-degree CW rewind from physical -182 through 0 to +182 (IEC 178 -> 182).
        (-182.0, 182.0, 365),
        # Full 360-degree CC rotation from +180 through 0 to -180.
        (180.0, -180.0, 361),
    ],
)
@pytest.mark.parametrize("via_icom", [False, True])
def test_to_dicom_rejects_unrepresentable_long_gantry_rewind(rewind_spec, via_icom):
    rewind_path = np.linspace(*rewind_spec)
    start_angle = float(rewind_path[0])
    end_angle = float(rewind_path[-1])
    mu_samples = np.concatenate(
        ([0.0, 20.0], np.full(len(rewind_path) - 2, 20.0), [20.0, 40.0])
    )
    gantry_samples = np.concatenate(([start_angle], rewind_path, [end_angle]))

    if via_icom:
        delivery = pymedphys.Delivery.from_icom(
            _build_icom_stream(mu_samples, gantry_samples)
        )
    else:
        delivery = _simple_beam_delivery(gantry_samples, mu_samples)

    template = _plan_for_beams(
        metersets=[50.0],
        gantry_angles=(180.0,),
        beam_type="STATIC",
        n_leaf_pairs=80,
    )

    with pytest.raises(ValueError, match="360 degrees or more"):
        delivery.to_dicom(template)


def test_to_dicom_isolates_missing_inter_field_gantry_angle():
    template = _plan_for_beams(
        metersets=[80.0, 40.0],
        gantry_angles=(0.0, 90.0),
        beam_type="STATIC",
        n_leaf_pairs=80,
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
        [179.9, 179.9, float("nan"), -179.9, -179.9],
        # Exact 180-degree single step inside a beam segment has indeterminate CW/CC.
        [179.9, 179.9, -0.1, -179.9, -179.9],
    ],
)
def test_to_dicom_rejects_indeterminate_intra_beam_gantry_direction(pa_gantry):
    template = _plan_for_beams(metersets=[100.0, 50.0], beam_type="STATIC")
    delivered = pymedphys.Delivery.from_dicom(_plan_for_beams(metersets=[80.0, 40.0]))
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
    template = _plan_for_beams(metersets=[100.0, 50.0])
    delivered = pymedphys.Delivery.from_dicom(_plan_for_beams(metersets=[80.0, 40.0]))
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


def test_to_dicom_selects_and_exports_neighbouring_beams_across_180_boundary():
    delivered = pymedphys.Delivery.from_dicom(
        _plan_for_beams(metersets=[80.0, 40.0], gantry_angles=(179.0, 181.0))
    )
    template = _multi_group_plan(
        [
            ([80.0, 40.0], (179.0, 181.0)),
            ([40.0, 20.0], (179.0, 181.0)),
        ]
    )

    written = delivered.to_dicom(template)

    (fraction_group,) = written.FractionGroupSequence
    assert fraction_group.FractionGroupNumber == 1
    assert [beam.BeamNumber for beam in written.BeamSequence] == [1, 2]
    referenced = fraction_group.ReferencedBeamSequence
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


def test_to_dicom_rejects_competing_subset_fraction_group():
    # Delivery has three beams at IEC 0, 90, and 179 degrees (40, 25, 20 MU).
    # Candidate group 2 (0 and 181 degrees expecting 40 and 20 MU) covers only
    # a subset of the delivery and must be rejected so group 1 is selected.
    delivery = _simple_beam_delivery(
        np.array([0.0, 0.0, 90.0, 90.0, 179.0, 179.0]),
        np.array([0.0, 40.0, 40.0, 65.0, 65.0, 85.0]),
    )
    template = _multi_group_plan(
        [
            ([40.0, 25.0, 20.0], (0.0, 90.0, 179.0)),
            ([40.0, 20.0], (0.0, 181.0)),
        ],
        n_leaf_pairs=80,
    )

    written = delivery.to_dicom(template)

    (fraction_group,) = written.FractionGroupSequence
    assert fraction_group.FractionGroupNumber == 1
    assert [beam.BeamNumber for beam in written.BeamSequence] == [1, 2, 3]
    referenced = fraction_group.ReferencedBeamSequence
    assert [float(beam.BeamMeterset) for beam in referenced] == [40.0, 25.0, 20.0]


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


def test_reassignment_of_separate_irradiated_run_across_180_boundary():
    # Consecutive 40 MU open-aperture runs at 177, 179.5, and 181 degrees
    # separated by equal-MU pauses: the 179.5-degree run is 1.5 degrees from
    # 181 degrees across +/-180 (versus 2.5 degrees from 177 degrees), so it
    # assigns to 181 degrees, giving 40/80 MU in metersetmap and to_dicom.
    delivery = _simple_beam_delivery(
        np.array([177.0, 177.0, 179.5, 179.5, -179.0, -179.0]),
        np.array([0.0, 40.0, 40.0, 80.0, 80.0, 120.0]),
    )

    first_map, second_map = delivery.metersetmap(gantry_angles=[177.0, -179.0])
    assert np.max(first_map) == pytest.approx(40.0)
    assert np.max(second_map) == pytest.approx(80.0)

    template = _multi_group_plan(
        [
            ([80.0, 40.0], (177.0, 181.0)),
            ([40.0, 80.0], (177.0, 181.0)),
        ],
        n_leaf_pairs=80,
    )
    written = delivery.to_dicom(template)

    (fraction_group,) = written.FractionGroupSequence
    assert fraction_group.FractionGroupNumber == 2
    referenced = fraction_group.ReferencedBeamSequence
    assert [float(beam.BeamMeterset) for beam in referenced] == [40.0, 80.0]


def test_to_dicom_rejects_unassigned_run_even_when_beam_has_another_run():
    # First 40 MU run [177, 179.5] exceeds the 1.9 degree tolerance of a
    # 177/181 template, while the second 40 MU run [177, 177] fits 177 and
    # the third fits 181. Export must reject both automatic and explicit
    # selection rather than dropping the first 40 MU run (including under -O).
    delivery = _simple_beam_delivery(
        np.array([177.0, 179.5, 177.0, 177.0, -179.0, -179.0]),
        np.array([0.0, 40.0, 40.0, 80.0, 80.0, 120.0]),
    )
    template = _multi_group_plan(
        [
            ([80.0, 40.0], (177.0, 181.0)),
            ([40.0, 40.0], (177.0, 181.0)),
        ],
        n_leaf_pairs=80,
    )

    with pytest.raises(ValueError, match="fraction group"):
        delivery.to_dicom(template)

    with pytest.raises(ValueError, match="gantry tolerance"):
        delivery.to_dicom(template, fraction_group_number=1)

    with pytest.raises(ValueError, match="gantry tolerance"):
        delivery.to_dicom(template, fraction_group_number=2)

    # Verify the same rejection holds when Python runs with -O (asserts stripped).
    probe = textwrap.dedent(
        """
        import numpy as np
        import pymedphys
        from pymedphys.tests.delivery.test_gantry_angle_mask import (
            _multi_group_plan,
            _simple_beam_delivery,
        )

        delivery = _simple_beam_delivery(
            np.array([177.0, 179.5, 177.0, 177.0, -179.0, -179.0]),
            np.array([0.0, 40.0, 40.0, 80.0, 80.0, 120.0]),
        )
        template = _multi_group_plan(
            [([80.0, 40.0], (177.0, 181.0)), ([40.0, 40.0], (177.0, 181.0))],
            n_leaf_pairs=80,
        )
        for fg in (None, 1, 2):
            try:
                delivery.to_dicom(template, fraction_group_number=fg)
            except ValueError:
                continue
            raise SystemExit(f"Expected ValueError for fraction_group_number={fg}")
        """
    )
    result = subprocess.run(
        [sys.executable, "-O", "-c", probe],
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr


def test_empty_requested_field_raises_value_error_in_metersetmap_and_to_dicom():
    # Both runs (179.5 and 181 degrees) assign to 181 degrees, leaving 177
    # degrees empty. Both metersetmap and to_dicom must raise ValueError
    # cleanly rather than crashing with a NumPy reduction error or IndexError.
    delivery = _simple_beam_delivery(
        np.array([179.5, 179.5, -179.0, -179.0]),
        np.array([0.0, 80.0, 80.0, 120.0]),
    )
    template = _plan_for_beams(
        metersets=[80.0, 40.0],
        gantry_angles=(177.0, 181.0),
        n_leaf_pairs=80,
    )

    with pytest.raises(ValueError, match="No control points were captured"):
        delivery.metersetmap(gantry_angles=[177.0, -179.0])

    with pytest.raises(ValueError, match="No control points were captured"):
        delivery.to_dicom(template, fraction_group_number=1)


def test_to_dicom_rejects_off_centre_irradiated_interval_beyond_beam_tolerance():
    # Beams at 177 and 181 degrees have circular spacing 4 degrees -> 1.9 deg
    # export tolerance. The 179.5 degree sample is 2.5 deg from 177 degrees,
    # so export must reject the delivery rather than split the 40 -> 80 MU
    # interval or choose a competing 40/40 fraction group.
    delivery = _simple_beam_delivery(
        np.array([177.0, 177.0, 179.5, -179.0, -179.0]),
        np.array([0.0, 40.0, 80.0, 80.0, 120.0]),
    )
    template = _multi_group_plan(
        [
            ([80.0, 40.0], (177.0, 181.0)),
            ([40.0, 40.0], (177.0, 181.0)),
        ],
        n_leaf_pairs=80,
    )

    with pytest.raises(ValueError, match="fraction group"):
        delivery.to_dicom(template)

    with pytest.raises(ValueError, match="gantry tolerance"):
        delivery.to_dicom(template, fraction_group_number=1)


def test_to_dicom_selects_fraction_group_for_off_centre_sample_within_tolerance():
    # With 178.5 degrees (1.5 deg from 177 deg, within the 1.9 deg tolerance),
    # automatic selection picks the 80/40 group over the competing 40/40 group
    # and exports all 120 MU.
    delivery = _simple_beam_delivery(
        np.array([177.0, 177.0, 178.5, -179.0, -179.0]),
        np.array([0.0, 40.0, 80.0, 80.0, 120.0]),
    )
    template = _multi_group_plan(
        [
            ([80.0, 40.0], (177.0, 181.0)),
            ([40.0, 40.0], (177.0, 181.0)),
        ],
        n_leaf_pairs=80,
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


def test_to_dicom_accepts_documented_inclusive_decimal_angle_boundaries():
    # 1. Exact 0.2 degree beam spacing across +/-180 (179.9 / 180.1) yields
    #    0.0 degree tolerance and accepts an exact-centred delivery.
    tight_template = _plan_for_beams(
        metersets=[80.0, 40.0],
        gantry_angles=(179.9, 180.1),
        n_leaf_pairs=80,
    )
    centred = _simple_beam_delivery(
        np.array([179.9, 179.9, -179.9, -179.9]),
        np.array([0.0, 80.0, 80.0, 120.0]),
    )
    written_tight = centred.to_dicom(tight_template)
    referenced_tight = written_tight.FractionGroupSequence[0].ReferencedBeamSequence
    assert [float(beam.BeamMeterset) for beam in referenced_tight] == [80.0, 40.0]

    # A delivery shifted 0.01 degrees off-centre fails the 0.0 degree tolerance.
    off_centred = _simple_beam_delivery(
        np.array([179.91, 179.91, -179.9, -179.9]),
        np.array([0.0, 80.0, 80.0, 120.0]),
    )
    with pytest.raises(ValueError, match="gantry tolerance"):
        off_centred.to_dicom(tight_template)

    # A template narrower than 0.2 degrees (179.9 / 180.09) rejects even an
    # exact-centred delivery.
    too_close_template = _plan_for_beams(
        metersets=[80.0, 40.0],
        gantry_angles=(179.9, 180.09),
        n_leaf_pairs=80,
    )
    too_close_delivery = _simple_beam_delivery(
        np.array([179.9, 179.9, -179.91, -179.91]),
        np.array([0.0, 80.0, 80.0, 120.0]),
    )
    with pytest.raises(ValueError, match="gantry tolerance"):
        too_close_delivery.to_dicom(too_close_template)

    # 2. Exact 0.9 degree boundary for a 179 / 181 template accepts 179.9 and
    #    -179.9 (180.1), while rejecting 179.91 (0.91 degrees from 179).
    boundary_template = _plan_for_beams(
        metersets=[80.0, 40.0],
        gantry_angles=(179.0, 181.0),
        n_leaf_pairs=80,
    )
    at_boundary = _simple_beam_delivery(
        np.array([179.9, 179.9, -179.9, -179.9]),
        np.array([0.0, 80.0, 80.0, 120.0]),
    )
    written_boundary = at_boundary.to_dicom(boundary_template)
    referenced_boundary = written_boundary.FractionGroupSequence[
        0
    ].ReferencedBeamSequence
    assert [float(beam.BeamMeterset) for beam in referenced_boundary] == [80.0, 40.0]

    past_boundary = _simple_beam_delivery(
        np.array([179.91, 179.91, -179.9, -179.9]),
        np.array([0.0, 80.0, 80.0, 120.0]),
    )
    with pytest.raises(ValueError, match="gantry tolerance"):
        past_boundary.to_dicom(boundary_template)


@pytest.mark.parametrize(
    ("gantry_angles", "gantry", "mu"),
    [
        # Exact tie at 180.0 degrees between 179 and 181 degrees.
        ([179.0, -179.0], [180.0, 180.0], [0.0, 40.0]),
        # Exact decimal midpoint at 180.0 between 179.9 and -179.9 despite
        # binary float round-off in circular distances.
        ([179.9, -179.9], [180.0, 180.0], [0.0, 40.0]),
        # Single irradiated interval whose endpoints favour different beams.
        ([179.0, -179.0], [179.0, -179.5], [0.0, 40.0]),
    ],
)
def test_metersetmap_rejects_ambiguous_gantry_assignment(gantry_angles, gantry, mu):
    delivery = _simple_beam_delivery(np.array(gantry), np.array(mu))

    with pytest.raises(ValueError, match="ambiguous"):
        delivery.metersetmap(gantry_angles=gantry_angles)


@pytest.mark.parametrize(
    ("target", "measured", "tol", "expected"),
    [
        (180.0, -177.0, 3.0, True),
        (180.0, -176.9, 3.0, False),
        (-180.0, 177.0, 3.0, True),
        (-180.0, 176.9, 3.0, False),
        (179.0, 179.9, 0.9, True),
        (179.0, 179.91, 0.9, False),
        (180.0, -179.9, 0.1, True),
        (0.3, 0.0, 0.3, True),
    ],
)
def test_gantry_angle_mask_exact_tolerance_boundaries(target, measured, tol, expected):
    delivery = _simple_beam_delivery(
        np.array([measured, measured]), np.array([0.0, 5.0])
    )
    mask = delivery._gantry_angle_mask(target, tol)  # pylint: disable=protected-access
    assert bool(np.all(mask)) is expected
