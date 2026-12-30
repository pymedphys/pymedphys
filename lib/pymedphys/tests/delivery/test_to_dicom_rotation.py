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

"""DICOM gantry and collimator rotation paths through import and export."""

from copy import deepcopy

from pymedphys._imports import numpy as np
from pymedphys._imports import pytest, pydicom

import pymedphys
from pymedphys._icom import delivery as icom

from .test_from_dicom import _field, _plan_referencing
from .test_to_dicom_gantry_assignment import _write_synthetic_rt_plan
from .test_to_dicom import (
    ONE_BEAM_TEMPLATE,
    _metersets,
    _one_beam_delivery,
    _plan,
    _plan_with_angles,
    _two_control_point_plan,
)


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
def test_the_gantry_direction_follows_its_angle(
    tmp_path, gantry, written_angles, directions
):
    delivery = _one_beam_delivery([0.0, 19.744, 40.0, 80.0], gantry, [0.0] * 4)

    written = delivery.to_dicom(_plan(ONE_BEAM_TEMPLATE, beam_angles=[(1, 180.0)]))

    _write_synthetic_rt_plan(written, tmp_path / "gantry.dcm")
    reread = pydicom.dcmread(tmp_path / "gantry.dcm")
    assert reread.BeamSequence[0].BeamType == "DYNAMIC"
    control_points = reread.BeamSequence[0].ControlPointSequence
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


@pytest.mark.parametrize(
    ("angles", "direction"),
    [((179, 180), "CC"), ((180, 179), "CW"), ((181, 180), "CW"), ((180, 181), "CC")],
)
def test_saved_collimator_direction_and_beam_type(tmp_path, angles, direction):
    # DICOM views the collimator from the source. A 1-degree increase is
    # CC here. Its complement would be a 359-degree CW turn.
    plan = _two_control_point_plan((90, 90), angles)
    plan.BeamSequence[0].ControlPointSequence[
        0
    ].BeamLimitingDeviceRotationDirection = direction
    _write_synthetic_rt_plan(plan, tmp_path / "plan.dcm")
    source = pydicom.dcmread(tmp_path / "plan.dcm")
    delivery = pymedphys.Delivery.from_dicom(source)
    template = _two_control_point_plan((90, 90), (0, 0))
    template.BeamSequence[0].BeamType = "STATIC"
    written = delivery.to_dicom(template)
    _write_synthetic_rt_plan(written, tmp_path / "roundtrip.dcm")
    reread = pydicom.dcmread(tmp_path / "roundtrip.dcm")
    beam = reread.BeamSequence[0]
    assert beam.BeamType == "DYNAMIC"
    assert [cp.BeamLimitingDeviceAngle for cp in beam.ControlPointSequence] == list(
        angles
    )
    assert [
        cp.BeamLimitingDeviceRotationDirection for cp in beam.ControlPointSequence
    ] == [direction, "NONE"]
    assert [cp.GantryRotationDirection for cp in beam.ControlPointSequence] == [
        "NONE",
        "NONE",
    ]
    assert _metersets(reread) == [[0, 50]]


@pytest.mark.parametrize(
    ("gantry", "weights", "beam_type"),
    [
        ([180.1, 180.2, 180.2, 180.2], [0, 0.5, 0.5, 1], "DYNAMIC"),
        ([180.1, 180.1, 180.2, 180.2], [0, 0.5, 0.5, 1], "STATIC"),
        ([180, 180, 180, 180], [0, 0.25, 0.75, 1], "DYNAMIC"),
    ],
)
def test_beam_type_tracks_only_motion_during_irradiation(gantry, weights, beam_type):
    source = _plan_with_angles(gantry, [0] * 4, weights, 180)
    template = _plan(ONE_BEAM_TEMPLATE, beam_angles=[(1, 180)])
    template.BeamSequence[0].BeamType = "STATIC"
    written = pymedphys.Delivery.from_dicom(source).to_dicom(template)
    assert written.BeamSequence[0].BeamType == beam_type


def test_gantry_direction_cannot_be_reversed_by_export():
    # Signed endpoints would imply 1 degree CW instead of 359 degrees CC.
    source = _two_control_point_plan((177, 178), (0, 0))
    source.BeamSequence[0].ControlPointSequence[0].GantryRotationDirection = "CC"
    with pytest.raises(ValueError, match="long gantry rotation"):
        pymedphys.Delivery.from_dicom(source)


def test_beam_off_gantry_reversal_cannot_disappear_from_an_rt_plan():
    source = _plan_with_angles([180] * 4, [0] * 4, [0, 0.5, 0.5, 1], 180)
    beam = source.BeamSequence[0]
    points = beam.ControlPointSequence
    points[1].GantryRotationDirection = "CC"
    point = deepcopy(points[1])
    point.GantryAngle = 178
    point.GantryRotationDirection = "CW"
    points.insert(2, point)
    beam.NumberOfControlPoints = 5
    for index, point in enumerate(points):
        point.ControlPointIndex = index
    with pytest.raises(ValueError, match="declared beam-off gantry path"):
        pymedphys.Delivery.from_dicom(source)


@pytest.mark.parametrize("aliases", [(180, -180), (540, 540), (180, 540)])
def test_whole_turn_aliases_in_a_template_do_not_imply_zero_motion(aliases):
    source = _two_control_point_plan((180, 180), (0, 0))
    delivery = pymedphys.Delivery.from_dicom(source)
    template = _two_control_point_plan(aliases, (0, 0))
    first = template.BeamSequence[0].ControlPointSequence[0]
    first.GantryRotationDirection = "CW"
    with pytest.raises(ValueError, match="single gantry angle"):
        delivery.to_dicom(template)

    first.GantryRotationDirection = "NONE"
    written = delivery.to_dicom(template)
    assert _metersets(written) == [[0, 50]]
    assert [
        point.GantryAngle for point in written.BeamSequence[0].ControlPointSequence
    ] == [180, 180]


@pytest.mark.parametrize("mu", [1e-8, 1e12])
def test_written_meterset_preserves_nonzero_mu_and_fits_a_decimal_string(tmp_path, mu):
    delivery = _one_beam_delivery([0, mu], [0, 0], [0, 0])
    template = _two_control_point_plan((0, 0), (0, 0))
    written = delivery.to_dicom(template)
    _write_synthetic_rt_plan(written, tmp_path / "mu.dcm")
    reread = pydicom.dcmread(tmp_path / "mu.dcm")
    meterset = reread.FractionGroupSequence[0].ReferencedBeamSequence[0].BeamMeterset
    assert len(str(meterset)) <= 16
    assert float(meterset) == mu
    np.testing.assert_array_equal(pymedphys.Delivery.from_dicom(reread).mu, [0, mu])


def test_leaf_count_must_match_the_template():
    delivery = _one_beam_delivery([0, 1], [0, 0], [0, 0])
    template = _two_control_point_plan((0, 0), (0, 0))
    template.BeamSequence[0].BeamLimitingDeviceSequence[1].NumberOfLeafJawPairs = 5
    with pytest.raises(ValueError, match="same number of leaf and jaw pairs"):
        delivery.to_dicom(template)


@pytest.mark.parametrize("device", ["gantry", "collimator"])
@pytest.mark.parametrize(
    "angles",
    [
        [180, 178, -180],
        [177.2, 90, 0, 270, 182.8],
        [182, 90, 0, 270, 178],
    ],
)
def test_icom_beam_hold_waypoints_survive_combination_and_caching(
    monkeypatch, angles, device
):
    readings = [angles[0], *angles, angles[-1]]
    original = _one_beam_delivery([0, 20, 20, 40], [180] * 4, [180] * 4)
    template = _two_control_point_plan((180, 180), (0, 0))

    def stream(values):
        size = len(values)
        arrays = (
            np.array([0, *([20] * (size - 2)), 40]),
            np.array(values if device == "gantry" else [180] * size),
            np.array(values if device == "collimator" else [180] * size),
            np.repeat([original.mlc[0]], size, axis=0),
            np.repeat([original.jaw[0]], size, axis=0),
        )
        monkeypatch.setattr(icom, "delivery_from_icom_stream", lambda _: arrays)
        return pymedphys.Delivery.from_icom(b"synthetic")

    rewind = stream(readings)
    direct = stream([readings[0]] * 2 + [readings[-1]] * 2)
    assert getattr(rewind, device) == tuple(readings)
    for delivery in (rewind, pymedphys.Delivery.combine(rewind)):
        with pytest.raises(ValueError, match=f"recorded beam-off {device} path"):
            delivery.to_dicom(template)
        written = direct.to_dicom(template)
        assert _metersets(written) == [[0, 20, 20, 40]]


def test_missing_interfield_angles_do_not_propagate_into_a_later_field():
    delivery = _one_beam_delivery([0, 80, 80, 80, 120], [0, 0, np.nan, 90, 90], [0] * 5)
    written = delivery.to_dicom(_plan({**ONE_BEAM_TEMPLATE, "metersets": [80, 40]}))
    assert _metersets(written) == [[0, 80], [0, 40]]
    for beam in written.BeamSequence:
        assert all(
            cp.GantryRotationDirection == "NONE" for cp in beam.ControlPointSequence
        )


@pytest.mark.parametrize("restart", [1, -1])
def test_partial_reset_is_not_a_beam_off_boundary(restart):
    delivery = _one_beam_delivery([0, 80, restart, 40], [0, 0, 90, 90], [0] * 4)
    template = _plan({**ONE_BEAM_TEMPLATE, "metersets": [80, 40]})
    with pytest.raises(ValueError, match="must not decrease"):
        delivery.to_dicom(template)


def test_signed_crossing_through_180_needs_a_known_direction():
    delivery = _one_beam_delivery([0, 20, 40], [179.9, 180, -179.9], [0] * 3)
    template = _two_control_point_plan((180, 180), (0, 0))
    with pytest.raises(
        ValueError, match="Cannot determine the gantry rotation direction"
    ):
        delivery.to_dicom(template)


@pytest.mark.parametrize("device", ["gantry", "collimator"])
@pytest.mark.parametrize("start,end", [(359.9, 0.1), (0.1, 359.9), (-0.1, 359.8)])
@pytest.mark.parametrize("hold", [False, True])
def test_crossing_zero_requires_a_known_direction(device, start, end, hold):
    angles = [start, start, end, end] if hold else [start, end]
    mu = [0, 10, 10, 20] if hold else [0, 20]
    fixed = [0] * len(mu)
    delivery = _one_beam_delivery(
        mu,
        angles if device == "gantry" else fixed,
        angles if device == "collimator" else fixed,
    )
    with pytest.raises(ValueError, match=f"Cannot determine the {device} rotation"):
        delivery.to_dicom(_two_control_point_plan((0, 0), (0, 0)))


@pytest.mark.parametrize("angles", [(-0.1, 0.1), (359.9, 360.1)])
def test_continuous_crossing_preserves_the_recorded_motion(tmp_path, angles):
    delivery = _one_beam_delivery([0, 20], angles, angles)
    plan = delivery.to_dicom(_two_control_point_plan((0, 0), (0, 0)))
    _write_synthetic_rt_plan(plan, tmp_path / "continuous.dcm")
    first, last = (
        pydicom.dcmread(tmp_path / "continuous.dcm")
        .BeamSequence[0]
        .ControlPointSequence
    )
    assert first.GantryRotationDirection == "CW"
    assert first.BeamLimitingDeviceRotationDirection == "CC"
    for keyword in ("GantryAngle", "BeamLimitingDeviceAngle"):
        assert (last.get(keyword) - first.get(keyword)) % 360 == pytest.approx(0.2)


@pytest.mark.parametrize("device", ["gantry", "collimator"])
@pytest.mark.parametrize(
    "centre, path",
    [
        (0, [-0.1, 359.95, 0.1]),  # Mixed signed and unsigned readings.
        (0, [0, 360, 1]),  # The alias of zero precedes a 359-degree jump.
        (180, [179.9, -180, 180.1]),
        (0, [361, 2, 362]),  # A 359-degree rewind followed by a stationary alias.
    ],
)
def test_hold_cannot_hide_a_rotation_step(device, centre, path):
    moving = [path[0], *path, path[-1]]
    delivery = _one_beam_delivery(
        [0, 10, 10, 10, 20],
        moving if device == "gantry" else [centre] * 5,
        moving if device == "collimator" else [0] * 5,
    )
    template = _two_control_point_plan((centre, centre), (0, 0))
    with pytest.raises(ValueError, match=f"recorded beam-off {device} path"):
        delivery.to_dicom(template)


@pytest.mark.parametrize(
    "path, gantry, collimator",
    [
        ([-0.1, 0, 0.1], "CW", "CC"),
        ([360.1, 360, 359.9], "CC", "CW"),
        ([0, 360, 0, 1], "CW", "CC"),
        ([0, 360, 0], "NONE", "NONE"),
    ],
)
def test_continuous_hold_and_stationary_aliases_survive_export(
    tmp_path, path, gantry, collimator
):
    angles = [path[0], *path, path[-1]]
    mu = [0, *([10] * len(path)), 20]
    delivery = _one_beam_delivery(mu, angles, angles)
    written = delivery.to_dicom(_two_control_point_plan((0, 0), (0, 0)))
    _write_synthetic_rt_plan(written, tmp_path / "hold.dcm")
    saved = pydicom.dcmread(tmp_path / "hold.dcm")
    assert _metersets(saved) == [[0, 10, 10, 20]]
    points = saved.BeamSequence[0].ControlPointSequence
    assert points[1].GantryRotationDirection == gantry
    assert points[1].BeamLimitingDeviceRotationDirection == collimator


def test_no_rotation_segment_is_written_between_distinct_beams():
    delivery = _one_beam_delivery(
        [0, 10, 10, 10, 20], [0, 0, 360, 90, 90], [0, 0, 360, 1, 1]
    )
    written = delivery.to_dicom(_plan({**ONE_BEAM_TEMPLATE, "metersets": [10, 10]}))
    assert _metersets(written) == [[0, 10], [0, 10]]
    for beam in written.BeamSequence:
        for point in beam.ControlPointSequence:
            assert point.GantryRotationDirection == "NONE"
            assert point.BeamLimitingDeviceRotationDirection == "NONE"


def _icom_sample(mu, gantry, collimator):
    def field(tag, value):
        data = str(value).encode("ascii")
        return b"0" + tag + b"DS\x00R" + len(data).to_bytes(4, "little") + data + b"\n"

    leaf = field(b"\x1c\x01", "1.0")
    return (
        b"\x00" * 8
        + b"2026-01-0100:00:00\n"
        + field(b"2\x00", mu)
        + field(b"\x1e\x01", gantry)
        + field(b" \x01", collimator)
        + field(b"\xb8\x00", "MLCX")
        + leaf * 160
        + field(b"\xb8\x00", "ASYMY")
        + leaf * 2
    )


@pytest.mark.parametrize("device", ["gantry", "collimator"])
def test_icom_ambiguous_step_is_refused_even_with_an_extra_hold_sample(device):
    template = _plan_referencing((_field(1, 0, 6, 10), 20))
    for angles, mu in (
        ([0, 360, 1, 1], [0, 10, 10, 20]),
        ([0, 0, 360, 1, 1], [0, 10, 10, 10, 20]),
    ):
        stream = b"".join(
            _icom_sample(
                reading,
                angle if device == "gantry" else 0,
                angle if device == "collimator" else 0,
            )
            for reading, angle in zip(mu, angles, strict=True)
        )
        delivery = pymedphys.Delivery.from_icom(stream)
        assert getattr(delivery, device) == tuple(angles)
        assert delivery.mu == tuple(mu)
        with pytest.raises(ValueError, match=f"Cannot determine the {device} rotation"):
            delivery.to_dicom(template)
