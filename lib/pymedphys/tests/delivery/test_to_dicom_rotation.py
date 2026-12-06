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
from pymedphys._imports import pytest

import pymedphys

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
