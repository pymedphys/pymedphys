# Copyright (C) 2026 Matthew Jennings
# Copyright (C) 2026 Marchant Van der Walt
# Copyright (C) 2019 Cancer Care Associates and Simon Biggs

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

import itertools

from pymedphys._imports import numpy as np
from pymedphys._imports import pydicom, pytest

import pymedphys

DIRS_TO_SKIP = (
    "10x10",  #  3DCRT fields not yet implemented within Delivery.from_monaco
)


@pytest.mark.pydicom
def test_delivery_from_monaco():
    data_paths = pymedphys.zip_data_paths("tel-dicom-pairs.zip")
    directories = {path.parent for path in data_paths if path.suffix == ".dcm"}

    assert len(directories) >= 2

    for directory in directories:
        if directory.name in DIRS_TO_SKIP:
            continue

        current_paths = [path for path in data_paths if directory in path.parents]
        tel_paths = [path for path in current_paths if path.name.endswith("tel.1")]
        dcm_paths = [path for path in current_paths if path.suffix == ".dcm"]

        for tel_path, dcm_path in itertools.product(tel_paths, dcm_paths):
            _compare_tel_to_dicom(tel_path, dcm_path)


def _compare_tel_to_dicom(tel_path, dcm_path):
    if tel_path.name.startswith("rxB"):
        fraction_group_number = 2
    else:
        fraction_group_number = 1

    delivery_dcm = pymedphys.Delivery.from_dicom(
        pydicom.dcmread(str(dcm_path), force=True),
        fraction_group_number=fraction_group_number,
    )
    delivery_monaco = pymedphys.Delivery.from_monaco(tel_path)

    assert np.allclose(delivery_monaco.mu, delivery_dcm.mu, atol=0.01)
    assert np.allclose(delivery_monaco.gantry, delivery_dcm.gantry, atol=0.01)
    assert np.allclose(delivery_monaco.collimator, delivery_dcm.collimator, atol=0.01)
    assert np.allclose(delivery_monaco.mlc, delivery_dcm.mlc, atol=0.1)
    assert np.allclose(delivery_monaco.jaw, delivery_dcm.jaw, atol=0.01)


def _tel_record(gantry, monitor_units, collimator=0.0, static=True):
    leaf_rows = "\n".join([",".join(["0.00"] * 10)] * 16)
    flag_rows = "\n".join([",".join(["2"] * 6)] * 13)

    return "\n".join(
        [
            leaf_rows,
            flag_rows,
            "2,2" if static else "1,1",
            f"0.0,{gantry:.1f}",
            f"{collimator:.1f}",
            "0.0,0.0,0.0,0.0",
            f"{monitor_units:.1f},0.0,0.0,0.0",
            "0.0,10.0,0.0,0.0",
        ]
    )


def _delivery_from_records(tmp_path, records):
    tel_path = tmp_path / "tel.1"
    tel_path.write_text("\n".join(records), encoding="utf-8")

    return pymedphys.Delivery.from_monaco(tel_path)


def test_static_four_field_box(tmp_path):
    # A single static segment at 180 between beams on either side used to
    # raise, as its neighbours disagreed on the sign.
    delivery = _delivery_from_records(
        tmp_path, [_tel_record(angle, 50.0) for angle in (0.0, 90.0, 180.0, 270.0)]
    )

    assert np.array_equal(
        delivery.gantry, [0.0, 0.0, 90.0, 90.0, 180.0, 180.0, -90.0, -90.0]
    )


def test_static_two_segment_beam_at_180_between_90_and_270(tmp_path):
    # Both segments of the beam at 180 used to read 180 then -180.
    delivery = _delivery_from_records(
        tmp_path,
        [
            _tel_record(90.0, 50.0),
            _tel_record(180.0, 25.0),
            _tel_record(180.0, 25.0),
            _tel_record(270.0, 50.0),
        ],
    )

    assert np.array_equal(
        delivery.gantry, [90.0, 90.0, 180.0, 180.0, 180.0, 180.0, -90.0, -90.0]
    )


def test_static_three_segment_beam_at_180_between_90_and_270(tmp_path):
    # The middle segment is as near the beam at 90 as the one at 270, so the
    # conversion used to raise.
    delivery = _delivery_from_records(
        tmp_path,
        [
            _tel_record(90.0, 50.0),
            _tel_record(180.0, 20.0),
            _tel_record(180.0, 20.0),
            _tel_record(180.0, 20.0),
            _tel_record(270.0, 50.0),
        ],
    )

    assert np.array_equal(
        delivery.gantry,
        [90.0, 90.0, 180.0, 180.0, 180.0, 180.0, 180.0, 180.0, -90.0, -90.0],
    )


def test_dynamic_beam_at_gantry_180_before_a_static_beam(tmp_path):
    # The dynamic beam used to share a run with the static beam after it and
    # read -180.
    records = [_tel_record(180.0, 10.0 * number, static=False) for number in (1, 2, 3)]
    records.append(_tel_record(270.0, 50.0))
    delivery = _delivery_from_records(tmp_path, records)

    assert np.array_equal(delivery.gantry, [180.0, 180.0, 180.0, -90.0, -90.0])


def test_dynamic_beam_at_collimator_180_before_a_static_beam(tmp_path):
    records = [
        _tel_record(0.0, 10.0 * number, collimator=180.0, static=False)
        for number in (1, 2, 3)
    ]
    records.append(_tel_record(0.0, 50.0, collimator=270.0))
    delivery = _delivery_from_records(tmp_path, records)

    assert np.array_equal(delivery.collimator, [180.0, 180.0, 180.0, -90.0, -90.0])


def test_static_collimator_at_180_between_90_and_270(tmp_path):
    delivery = _delivery_from_records(
        tmp_path,
        [_tel_record(0.0, 50.0, collimator=angle) for angle in (90.0, 180.0, 270.0)],
    )

    assert np.array_equal(delivery.collimator, [90.0, 90.0, 180.0, 180.0, -90.0, -90.0])


def test_static_beam_at_180_alone(tmp_path):
    # Control, unchanged.
    delivery = _delivery_from_records(tmp_path, [_tel_record(180.0, 50.0)])

    assert np.array_equal(delivery.gantry, [180.0, 180.0])


def test_arc_through_zero_stays_continuous(tmp_path):
    # Control, unchanged: dynamic records are converted as one run.
    delivery = _delivery_from_records(
        tmp_path,
        [
            _tel_record(angle, 10.0 * number, static=False)
            for number, angle in enumerate((350.0, 355.0, 0.0, 5.0, 10.0))
        ],
    )

    assert np.array_equal(delivery.gantry, [-10.0, -5.0, 0.0, 5.0, 10.0])


def test_static_beam_at_180_after_an_arc(tmp_path):
    # The arc is converted on its own, and the static beam at 180 after it
    # reads 180, not -180 from the arc's last angle.
    records = [
        _tel_record(angle, 10.0 * number, static=False)
        for number, angle in enumerate((190.0, 200.0, 210.0), start=1)
    ]
    records.append(_tel_record(180.0, 50.0))
    delivery = _delivery_from_records(tmp_path, records)

    assert np.array_equal(delivery.gantry, [-170.0, -160.0, -150.0, 180.0, 180.0])


def test_static_beam_at_180_after_one_at_0(tmp_path):
    # The two beams of an AP/PA pair: the segment at 180 degrees has no
    # neighbour at another angle but 0, which gives no sign, and reads 180.
    delivery = _delivery_from_records(
        tmp_path, [_tel_record(0.0, 50.0), _tel_record(180.0, 50.0)]
    )

    assert np.array_equal(delivery.gantry, [0.0, 0.0, 180.0, 180.0])


def test_dynamic_run_ending_at_180_then_a_static_beam_at_180(tmp_path):
    # Within the dynamic run 180 takes the sign of 190, and the static record
    # after it is converted on its own.
    records = [
        _tel_record(angle, 10.0 * number, static=False)
        for number, angle in ((1, 190.0), (2, 180.0))
    ]
    records.append(_tel_record(180.0, 50.0))
    delivery = _delivery_from_records(tmp_path, records)

    assert np.array_equal(delivery.gantry, [-170.0, -180.0, 180.0, 180.0])


def test_dynamic_run_with_180_between_170_and_190_is_ambiguous(tmp_path):
    # The sign of 180 is not defined by two equally near neighbours of
    # opposite signs.
    records = [
        _tel_record(angle, 10.0 * number, static=False)
        for number, angle in ((1, 170.0), (2, 180.0), (3, 190.0))
    ]

    with pytest.raises(ValueError):
        _delivery_from_records(tmp_path, records)


def _template_plan(gantry_angle):
    """Return a one-beam RT Plan template for an 80 leaf pair MLCX."""

    def item(**elements):
        dataset = pydicom.Dataset()
        for keyword, value in elements.items():
            setattr(dataset, keyword, value)

        return dataset

    points = []
    for index in range(4):
        point = item(
            ControlPointIndex=index,
            CumulativeMetersetWeight=index / 3,
            BeamLimitingDevicePositionSequence=[
                item(RTBeamLimitingDeviceType="ASYMY", LeafJawPositions=[0.0, 0.0]),
                item(RTBeamLimitingDeviceType="MLCX", LeafJawPositions=[0.0] * 160),
            ],
        )
        if index == 0:
            point.GantryAngle = gantry_angle
            point.BeamLimitingDeviceAngle = 0.0
        points.append(point)

    beam = item(
        BeamNumber=1,
        FinalCumulativeMetersetWeight=1.0,
        NumberOfControlPoints=4,
        ControlPointSequence=points,
        BeamLimitingDeviceSequence=[
            item(RTBeamLimitingDeviceType="ASYMY", NumberOfLeafJawPairs=1),
            item(
                RTBeamLimitingDeviceType="MLCX",
                NumberOfLeafJawPairs=80,
                LeafPositionBoundaries=[float(row) for row in range(-400, 401, 10)],
            ),
        ],
    )

    return item(
        BeamSequence=[beam],
        FractionGroupSequence=[
            item(
                FractionGroupNumber=1,
                NumberOfBeams=1,
                ReferencedBeamSequence=[
                    # Deliberately different from the 80 MU in the TEL file.
                    item(ReferencedBeamNumber=1, BeamMeterset=71.0)
                ],
            )
        ],
    )


@pytest.mark.pydicom
def test_a_collimator_held_at_180_after_a_dynamic_run_is_written_without_rotation(
    tmp_path,
):
    # A dynamic run that turns the collimator from 190 to 180 degrees is
    # converted as one run, so it ends at -180, and the static record at 180
    # after it reads +180: the same orientation in two signed forms (+180 and
    # -180 are one orientation, PS3.3 C.8.8.14.5). Equal orientations with a
    # direction of rotation would be a full turn (C.8.8.14.8), so the zero-MU
    # gap between the two and the static interval must have no rotation. The
    # dynamic samples deliver 0 and 30 MU and the static record 50 MU, so the
    # cumulative MU is [0, 30, 30, 80].
    records = [
        _tel_record(0.0, units, collimator=angle, static=False)
        for units, angle in ((0.0, 190.0), (30.0, 180.0))
    ]
    records.append(_tel_record(0.0, 50.0, collimator=180.0))
    delivery = _delivery_from_records(tmp_path, records)

    assert np.array_equal(delivery.mu, [0.0, 30.0, 30.0, 80.0])
    assert np.array_equal(delivery.collimator, [-170.0, -180.0, 180.0, 180.0])

    written = delivery.to_dicom(_template_plan(0.0))

    control_points = written.BeamSequence[0].ControlPointSequence
    assert [float(point.BeamLimitingDeviceAngle) for point in control_points] == [
        190.0,
        180.0,
        180.0,
        180.0,
    ]
    directions = [point.BeamLimitingDeviceRotationDirection for point in control_points]
    assert directions == ["CW", "NONE", "NONE", "NONE"]

    referenced = written.FractionGroupSequence[0].ReferencedBeamSequence[0]
    assert float(referenced.BeamMeterset) == 80.0
    # With a final weight of one, the 30 MU hold is at 30 / 80.
    assert [float(point.CumulativeMetersetWeight) for point in control_points] == [
        0.0,
        0.375,
        0.375,
        1.0,
    ]


@pytest.mark.pydicom
@pytest.mark.parametrize(
    "start, end, direction", [(170.0, 180.0, "CC"), (180.0, 0.0, "CW")]
)
def test_static_collimator_direction_during_hold(tmp_path, start, end, direction):
    # DICOM views the collimator from the source. The direction for an
    # exact half-turn records the writer's convention during a hold.
    delivery = _delivery_from_records(
        tmp_path, [_tel_record(0.0, 40.0, collimator=a) for a in (start, end)]
    )
    written = delivery.to_dicom(_template_plan(0.0))
    points = written.BeamSequence[0].ControlPointSequence
    assert [float(p.CumulativeMetersetWeight) for p in points] == [0, 0.5, 0.5, 1]
    assert [p.BeamLimitingDeviceRotationDirection for p in points] == [
        "NONE",
        direction,
        "NONE",
        "NONE",
    ]


@pytest.mark.pydicom
def test_two_static_collimator_settings_190_and_180_are_refused_in_one_beam(tmp_path):
    # Two separate static records at collimator 190 and 180 read -170 and 180.
    # Written into one template beam, the collimator would turn by 350 degrees
    # across a zero-MU gap, and the delivery does not say which way. The
    # writer refuses that input rather than giving it a direction.
    records = [
        _tel_record(0.0, 30.0, collimator=190.0),
        _tel_record(0.0, 50.0, collimator=180.0),
    ]
    delivery = _delivery_from_records(tmp_path, records)

    assert np.array_equal(delivery.collimator, [-170.0, -170.0, 180.0, 180.0])

    with pytest.raises(ValueError, match="step of more than 180 degrees"):
        delivery.to_dicom(_template_plan(0.0))


@pytest.mark.parametrize(
    "gantry_angles", [(90.0, 180.0, 0.0), (0.0, 180.0, 90.0), (170.0, 180.0, 0.0)]
)
def test_static_segments_through_a_half_turn_are_converted_one_by_one(
    tmp_path, gantry_angles
):
    # The segment at 180 lies between segments on opposite sides, so a
    # conversion over all three would find no sign for it. Each static
    # segment is converted on its own and reads 180, with no error.
    delivery = _delivery_from_records(
        tmp_path, [_tel_record(angle, 50.0) for angle in gantry_angles]
    )

    expected = [angle for angle in gantry_angles for _ in range(2)]
    assert np.array_equal(delivery.gantry, expected)
    assert delivery.gantry[2] == delivery.gantry[3] == 180.0
