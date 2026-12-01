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

"""Conversions of points between "DICOM patient", "IEC patient", and "IEC fixed".

Every expected value is written from the definitions in DICOM PS3.3 (2026e),
never from the module's output:

- C.7.6.2.1.1: DICOM patient x increases toward the patient's left, y toward
  the posterior, and z toward the head. The system is right-handed.
- C.8.8, note: (X, Y, Z) of DICOM patient equals (X, -Z, Y) of IEC patient.
- C.8.8.25.6.1: IEC fixed y points toward the gantry and z upwards. That x
  then points to the right of an observer facing the gantry assumes IEC fixed
  is right-handed, which is IEC 61217's and not verified here.
- C.7.3.1.1.2: the Patient Position terms. Head first is read as the head
  toward the gantry, where DICOM's words are "toward the front of the imaging
  equipment" (not verified against IEC 61217).
- C.8.8.14.8 and the Patient Support Rotation Direction (300A,0123): the
  table angle increases counter-clockwise, seen from above.
- C.8.8.14.12: pitch and roll each increase clockwise as seen from the table
  top's origin looking along its positive x and y axes, and pitch is applied
  before roll.
- Isocenter Position (300A,012C) is in DICOM patient coordinates, and the
  isocentre is the origin of IEC fixed (IEC 61217's, not verified here).
"""

import collections
import itertools
import math
import sys
import warnings

from pymedphys._imports import numpy as np
from pymedphys._imports import pytest

import pymedphys
from pymedphys import coordinate_systems
from pymedphys.coordinate_systems import (
    DICOM_PATIENT,
    IEC_FIXED,
    IEC_PATIENT,
    PatientSetup,
    convert_points,
    transform,
)

SYSTEMS = (DICOM_PATIENT, IEC_PATIENT, IEC_FIXED)
POSITIONS = ("HFS", "HFP", "FFS", "FFP", "HFDR", "HFDL", "FFDR", "FFDL")

# The DICOM patient axes (C.7.6.2.1.1).
LEFT = np.array([1.0, 0.0, 0.0])
POSTERIOR = np.array([0.0, 1.0, 0.0])
HEAD = np.array([0.0, 0.0, 1.0])

# Directions in the treatment room, as IEC fixed (x, y, z) vectors.
TOWARD_GANTRY = np.array([0.0, 1.0, 0.0])
UP = np.array([0.0, 0.0, 1.0])
# Right of an observer who faces the gantry, if IEC fixed is right-handed.
OBSERVER_RIGHT = np.cross(TOWARD_GANTRY, UP)

# Off-centre, with a different value along every axis.
ISOCENTRE = (12.5, -40.0, 87.25)


def _room_directions(position):
    """Where the patient's left, posterior, and head point, from the words.

    The defined terms of C.7.3.1.1.2 say where the head points (HF, toward
    the gantry; FF, away from it) and which way one side faces (S, face up;
    P, face down; DR, right side down; DL, left side down). The third
    direction follows from DICOM patient being right-handed:
    left x posterior = head, so posterior x head = left and
    head x left = posterior.
    """
    head = TOWARD_GANTRY if position.startswith("HF") else -TOWARD_GANTRY
    recumbency = position[2:]
    if recumbency in ("S", "P"):
        anterior = UP if recumbency == "S" else -UP
        posterior = -anterior
        left = np.cross(posterior, head)
    else:
        right = -UP if recumbency == "DR" else UP
        left = -right
        posterior = np.cross(head, left)
    return left, posterior, head


def _setup(position="HFS", isocentre=(0.0, 0.0, 0.0), **angles):
    return PatientSetup(patient_position=position, isocentre=isocentre, **angles)


def _right_handed(axis, degrees):
    """A right-handed rotation about one axis, written out for the tests."""
    c, s = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
    return {
        "x": np.array([[1.0, 0.0, 0.0], [0.0, c, -s], [0.0, s, c]]),
        "y": np.array([[c, 0.0, s], [0.0, 1.0, 0.0], [-s, 0.0, c]]),
        "z": np.array([[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]]),
    }[axis]


def _rotation_of(matrix):
    return matrix[:3, :3]


def _points(seed, shape=(50, 3)):
    return np.random.default_rng(seed).uniform(-200.0, 200.0, size=shape)


class _BoolArrayLike:
    """An array-like, not an ndarray, whose values are bools."""

    def __array__(self, dtype=None, copy=None):
        del copy  # NumPy may pass it; a new array is made either way.
        return np.array([True, False, True], dtype=dtype)


def _longdouble_is_wider_than_float64():
    with np.errstate(over="ignore"):
        return bool(np.isfinite(np.longdouble(sys.float_info.max) * 4))


class TestPublicInterface:
    def test_the_module_is_reached_from_the_package(self):
        assert pymedphys.coordinate_systems is coordinate_systems

    def test_the_names_of_the_three_systems(self):
        assert DICOM_PATIENT == "DICOM patient"
        assert IEC_PATIENT == "IEC patient"
        assert IEC_FIXED == "IEC fixed"

    def test_public_names(self):
        assert set(coordinate_systems.__all__) == {
            "DICOM_PATIENT",
            "IEC_PATIENT",
            "IEC_FIXED",
            "PatientPosition",
            "PatientSetup",
            "transform",
            "convert_points",
        }


class TestPatientPositions:
    """Each of the eight positions, against the words of its defined term."""

    @pytest.mark.parametrize("position", POSITIONS)
    def test_the_patient_axes_point_where_the_term_says(self, position):
        setup = _setup(position)
        left, posterior, head = _room_directions(position)

        for axis, expected in ((LEFT, left), (POSTERIOR, posterior), (HEAD, head)):
            moved = convert_points(10.0 * axis, DICOM_PATIENT, IEC_FIXED, setup=setup)
            np.testing.assert_array_equal(moved, 10.0 * expected)

    @pytest.mark.parametrize(
        ("position", "left"),
        [
            # An observer at the foot of the couch faces the gantry.
            # Supine, head first: the observer looks at the patient's face
            # from the feet, so the patient's left is on the observer's right.
            ("HFS", OBSERVER_RIGHT),
            # Prone, head first: the observer sees the patient's back, so
            # the patient's left is on the observer's left.
            ("HFP", -OBSERVER_RIGHT),
            # Supine, feet first: the observer stands at the head and looks
            # along the body toward the feet; the left is on the observer's left.
            ("FFS", -OBSERVER_RIGHT),
            # Prone, feet first: as feet first supine, turned face down.
            ("FFP", OBSERVER_RIGHT),
            # Right side down: the left side faces up.
            ("HFDR", UP),
            ("FFDR", UP),
            # Left side down.
            ("HFDL", -UP),
            ("FFDL", -UP),
        ],
    )
    def test_the_patient_left_by_an_observer_at_the_foot_of_the_couch(
        self, position, left
    ):
        moved = convert_points(
            10.0 * LEFT, DICOM_PATIENT, IEC_FIXED, setup=_setup(position)
        )
        np.testing.assert_array_equal(moved, 10.0 * left)

    @pytest.mark.parametrize("position", POSITIONS)
    def test_each_position_is_a_proper_rotation(self, position):
        rotation = _rotation_of(
            transform(DICOM_PATIENT, IEC_FIXED, setup=_setup(position))
        )
        np.testing.assert_array_equal(rotation.T @ rotation, np.eye(3))
        assert np.linalg.det(rotation) == pytest.approx(1.0, abs=1e-15)


class TestDicomPatientAndIecPatient:
    """PS3.3 C.8.8, note: (X, Y, Z) of DICOM equals (X, -Z, Y) of IEC patient."""

    def test_the_equation_of_the_note(self):
        dicom = _points(5)
        iec = convert_points(dicom, DICOM_PATIENT, IEC_PATIENT)
        np.testing.assert_array_equal(
            dicom, np.column_stack((iec[:, 0], -iec[:, 2], iec[:, 1]))
        )

    def test_the_equation_of_the_note_from_iec_patient(self):
        iec = _points(6)
        dicom = convert_points(iec, IEC_PATIENT, DICOM_PATIENT)
        np.testing.assert_array_equal(
            dicom, np.column_stack((iec[:, 0], -iec[:, 2], iec[:, 1]))
        )

    def test_the_patient_axes_in_iec_patient(self):
        # From the note: x is the patient's left in both, IEC patient y is
        # DICOM z (toward the head), and IEC patient z is DICOM -y (anterior).
        np.testing.assert_array_equal(
            convert_points(np.eye(3), DICOM_PATIENT, IEC_PATIENT),
            [[1.0, 0.0, 0.0], [0.0, 0.0, -1.0], [0.0, 1.0, 0.0]],
        )

    def test_the_relation_has_no_offset(self):
        np.testing.assert_array_equal(
            transform(DICOM_PATIENT, IEC_PATIENT)[:3, 3], np.zeros(3)
        )


class TestIecFixed:
    @pytest.mark.parametrize("position", POSITIONS)
    def test_the_isocentre_is_the_origin(self, position):
        for support, pitch, roll in itertools.product(
            (0.0, 90.0, 270.0, 33.0), (0.0, 2.0), (0.0, -1.5)
        ):
            setup = _setup(
                position,
                ISOCENTRE,
                patient_support_angle=support,
                table_top_pitch_angle=pitch,
                table_top_roll_angle=roll,
            )
            moved = convert_points(
                np.array(ISOCENTRE), DICOM_PATIENT, IEC_FIXED, setup=setup
            )
            np.testing.assert_allclose(moved, np.zeros(3), rtol=0, atol=1e-12)

    @pytest.mark.parametrize("position", POSITIONS)
    def test_a_displacement_from_the_isocentre_turns_as_the_patient_lies(
        self, position
    ):
        setup = _setup(position, ISOCENTRE)
        left, posterior, head = _room_directions(position)
        displacement = np.array([3.0, -7.0, 11.0])  # left, posterior, head, in mm
        point = np.array(ISOCENTRE) + displacement

        moved = convert_points(point, DICOM_PATIENT, IEC_FIXED, setup=setup)

        expected = 3.0 * left - 7.0 * posterior + 11.0 * head
        np.testing.assert_array_equal(moved, expected)

    def test_head_first_supine_at_table_zero_differs_from_iec_patient_by_the_isocentre(
        self,
    ):
        matrix = transform(IEC_PATIENT, IEC_FIXED, setup=_setup("HFS", ISOCENTRE))

        np.testing.assert_array_equal(_rotation_of(matrix), np.eye(3))
        # The isocentre in IEC patient, from the note: (x, z, -y) of DICOM.
        x, y, z = ISOCENTRE
        np.testing.assert_array_equal(matrix[:3, 3], [-x, -z, y])


class TestTableAngles:
    """The sense of each angle, from DICOM's own words and examples."""

    def test_the_support_angle_turns_counter_clockwise_seen_from_above(self):
        # Seen from above, with +x to the right and +y (toward the gantry)
        # up the page, a counter-clockwise quarter turn carries "up the page"
        # to "left", so the head end of a head first patient points to -x.
        head_end = 100.0 * HEAD
        for angle, expected in (
            (90.0, [-100.0, 0.0, 0.0]),
            (180.0, [0.0, -100.0, 0.0]),
            (270.0, [100.0, 0.0, 0.0]),
        ):
            moved = convert_points(
                head_end,
                DICOM_PATIENT,
                IEC_FIXED,
                setup=_setup(patient_support_angle=angle),
            )
            np.testing.assert_array_equal(moved, expected)

    def test_the_support_angle_away_from_a_quarter_turn(self):
        angle = 10.0
        moved = convert_points(
            100.0 * HEAD,
            DICOM_PATIENT,
            IEC_FIXED,
            setup=_setup(patient_support_angle=angle),
        )
        radians = math.radians(angle)
        np.testing.assert_allclose(
            moved,
            [-100.0 * math.sin(radians), 100.0 * math.cos(radians), 0.0],
            rtol=0,
            atol=1e-12,
        )

    def test_a_positive_pitch_raises_the_head_end(self):
        # Seen from the origin looking along +x, a right-handed system has
        # +y to the left and +z up. Clockwise carries left to up, so +y
        # (toward the gantry) turns toward +z.
        moved = convert_points(
            100.0 * HEAD,
            DICOM_PATIENT,
            IEC_FIXED,
            setup=_setup(table_top_pitch_angle=90.0),
        )
        np.testing.assert_array_equal(moved, [0.0, 0.0, 100.0])

        angle = 3.0
        moved = convert_points(
            100.0 * HEAD,
            DICOM_PATIENT,
            IEC_FIXED,
            setup=_setup(table_top_pitch_angle=angle),
        )
        radians = math.radians(angle)
        np.testing.assert_allclose(
            moved,
            [0.0, 100.0 * math.cos(radians), 100.0 * math.sin(radians)],
            rtol=0,
            atol=1e-12,
        )

    def test_a_positive_roll_lowers_the_positive_x_side(self):
        # Seen from the origin looking along +y, a right-handed system has
        # +x to the right and +z up. Clockwise carries up to right and right
        # to down, so +x (the left of a head first supine patient) goes down.
        moved = convert_points(
            100.0 * LEFT,
            DICOM_PATIENT,
            IEC_FIXED,
            setup=_setup(table_top_roll_angle=90.0),
        )
        np.testing.assert_array_equal(moved, [0.0, 0.0, -100.0])

        angle = 3.0
        moved = convert_points(
            100.0 * LEFT,
            DICOM_PATIENT,
            IEC_FIXED,
            setup=_setup(table_top_roll_angle=angle),
        )
        radians = math.radians(angle)
        np.testing.assert_allclose(
            moved,
            [100.0 * math.cos(radians), 0.0, -100.0 * math.sin(radians)],
            rtol=0,
            atol=1e-12,
        )

    def test_pitch_and_roll_turn_with_the_patient_support(self):
        # The table top's axes turn with the patient support (C.8.8.14.12).
        # At a support angle of 90 degrees the table top's +x points to +y of
        # the room, and pitch still raises the head end of the table top.
        setup = _setup(patient_support_angle=90.0, table_top_pitch_angle=90.0)
        np.testing.assert_array_equal(
            convert_points(100.0 * HEAD, DICOM_PATIENT, IEC_FIXED, setup=setup),
            [0.0, 0.0, 100.0],
        )
        np.testing.assert_array_equal(
            convert_points(100.0 * LEFT, DICOM_PATIENT, IEC_FIXED, setup=setup),
            [0.0, 100.0, 0.0],
        )

    def test_roll_turns_about_the_pitched_table_top(self):
        # Pitch is applied before roll, and roll turns about the table top's
        # own y axis, which a quarter turn of pitch has pointed up. Seen from
        # the origin looking along that axis (upward), the table top's +x is
        # the room's +x and its +z the room's -y, so a clockwise quarter turn
        # carries +x to the table top's -z: the room's +y. This reading of
        # "applied before" is an inference from DICOM's text.
        setup = _setup(table_top_pitch_angle=90.0, table_top_roll_angle=90.0)
        np.testing.assert_array_equal(
            convert_points(100.0 * LEFT, DICOM_PATIENT, IEC_FIXED, setup=setup),
            [0.0, 100.0, 0.0],
        )

    @pytest.mark.parametrize("position", POSITIONS)
    @pytest.mark.parametrize(
        ("support", "pitch", "roll"),
        [
            (90.0, 0.0, 0.0),
            (270.0, 0.0, 0.0),
            (0.0, 90.0, 0.0),
            (0.0, 0.0, 90.0),
            (90.0, 90.0, 90.0),
            (33.0, 2.0, -1.5),
        ],
    )
    def test_the_table_turns_the_patient_as_they_lie_on_it(
        self, position, support, pitch, roll
    ):
        # The position says where the patient's axes point on the table top;
        # the angles then turn the table top, so they act on those directions:
        # the support about the vertical, then pitch about the table top's x
        # axis, then roll about its pitched y axis, each right-handed.
        setup = _setup(
            position,
            ISOCENTRE,
            patient_support_angle=support,
            table_top_pitch_angle=pitch,
            table_top_roll_angle=roll,
        )
        table = (
            _right_handed("z", support)
            @ _right_handed("x", pitch)
            @ _right_handed("y", roll)
        )
        for axis, direction in zip(
            (LEFT, POSTERIOR, HEAD), _room_directions(position), strict=True
        ):
            moved = convert_points(
                np.array(ISOCENTRE) + 10.0 * axis, DICOM_PATIENT, IEC_FIXED, setup=setup
            )
            np.testing.assert_allclose(
                moved, 10.0 * table @ direction, rtol=0, atol=1e-12
            )

    @pytest.mark.parametrize(
        ("position", "angles", "axis", "expected"),
        [
            # Head first prone, the left is on the table top's -x, which a
            # counter-clockwise quarter turn seen from above carries to -y.
            ("HFP", {"patient_support_angle": 90.0}, LEFT, [0.0, -10.0, 0.0]),
            # Head first, right side down, the posterior faces the table top's
            # +x, which the same quarter turn carries to +y.
            ("HFDR", {"patient_support_angle": 90.0}, POSTERIOR, [0.0, 10.0, 0.0]),
            # A positive pitch raises the table top's +y end, where the feet of
            # a feet first patient lie, so the head goes down.
            ("FFS", {"table_top_pitch_angle": 90.0}, HEAD, [0.0, 0.0, -10.0]),
            # A positive roll lowers the table top's +x side, where the
            # posterior of a feet first left side down patient faces.
            ("FFDL", {"table_top_roll_angle": 90.0}, POSTERIOR, [0.0, 0.0, -10.0]),
        ],
    )
    def test_worked_cases_away_from_head_first_supine(
        self, position, angles, axis, expected
    ):
        np.testing.assert_array_equal(
            convert_points(
                10.0 * axis, DICOM_PATIENT, IEC_FIXED, setup=_setup(position, **angles)
            ),
            expected,
        )

    @pytest.mark.parametrize(
        "name",
        ["patient_support_angle", "table_top_pitch_angle", "table_top_roll_angle"],
    )
    @pytest.mark.parametrize("angle", [0.3 - 0.1 - 0.2, -1e-15, -5e-324])
    def test_a_tiny_negative_angle_is_no_turn(self, name, angle):
        # Such an angle modulo 360 rounds to 360.0 exactly.
        assert angle % 360.0 == 360.0
        np.testing.assert_array_equal(
            transform(DICOM_PATIENT, IEC_FIXED, setup=_setup(**{name: angle})),
            transform(DICOM_PATIENT, IEC_FIXED, setup=_setup()),
        )

    @pytest.mark.parametrize(
        ("angle", "equivalent"), [(450.0, 90.0), (-90.0, 270.0), (720.0, 0.0)]
    )
    def test_angles_are_periodic(self, angle, equivalent):
        for name in (
            "patient_support_angle",
            "table_top_pitch_angle",
            "table_top_roll_angle",
        ):
            np.testing.assert_array_equal(
                transform(DICOM_PATIENT, IEC_FIXED, setup=_setup(**{name: angle})),
                transform(DICOM_PATIENT, IEC_FIXED, setup=_setup(**{name: equivalent})),
            )

    def test_an_angle_beyond_a_turn_away_from_a_quarter_turn(self):
        np.testing.assert_allclose(
            transform(
                DICOM_PATIENT, IEC_FIXED, setup=_setup(patient_support_angle=370.0)
            ),
            transform(
                DICOM_PATIENT, IEC_FIXED, setup=_setup(patient_support_angle=10.0)
            ),
            rtol=0,
            atol=1e-15,
        )

    @pytest.mark.parametrize("position", POSITIONS)
    def test_quarter_turns_keep_the_axes_exactly(self, position):
        for support, pitch, roll in itertools.product(
            (0.0, 90.0, 180.0, 270.0), (0.0, 90.0, -90.0), (0.0, 180.0, 270.0)
        ):
            rotation = _rotation_of(
                transform(
                    DICOM_PATIENT,
                    IEC_FIXED,
                    setup=_setup(
                        position,
                        patient_support_angle=support,
                        table_top_pitch_angle=pitch,
                        table_top_roll_angle=roll,
                    ),
                )
            )
            assert set(np.unique(rotation)) <= {-1.0, 0.0, 1.0}
            np.testing.assert_array_equal(np.abs(rotation).sum(axis=0), np.ones(3))
            np.testing.assert_array_equal(np.abs(rotation).sum(axis=1), np.ones(3))


class TestTransform:
    def _setups(self):
        for position in POSITIONS:
            for support, pitch, roll in itertools.product(
                (0.0, 90.0, 33.0), (0.0, 2.0), (0.0, -1.5)
            ):
                yield _setup(
                    position,
                    ISOCENTRE,
                    patient_support_angle=support,
                    table_top_pitch_angle=pitch,
                    table_top_roll_angle=roll,
                )

    @staticmethod
    def _needs_setup(source, target):
        return (source == IEC_FIXED) != (target == IEC_FIXED)

    def test_a_homogeneous_rigid_matrix(self):
        for setup in self._setups():
            for source, target in itertools.permutations(SYSTEMS, 2):
                matrix = transform(
                    source,
                    target,
                    setup=setup if self._needs_setup(source, target) else None,
                )
                assert matrix.shape == (4, 4)
                assert matrix.dtype == np.float64
                np.testing.assert_array_equal(matrix[3], [0.0, 0.0, 0.0, 1.0])
                rotation = _rotation_of(matrix)
                np.testing.assert_allclose(
                    rotation.T @ rotation, np.eye(3), rtol=0, atol=1e-14
                )
                assert np.linalg.det(rotation) == pytest.approx(1.0, abs=1e-14)

    def test_a_system_to_itself_is_the_identity(self):
        for system in SYSTEMS:
            np.testing.assert_array_equal(transform(system, system), np.eye(4))

    def test_round_trips(self):
        points = _points(7)
        for setup in self._setups():
            for source, target in itertools.permutations(SYSTEMS, 2):
                needed = setup if self._needs_setup(source, target) else None
                there = convert_points(points, source, target, setup=needed)
                back = convert_points(there, target, source, setup=needed)
                np.testing.assert_allclose(back, points, rtol=0, atol=1e-10)

    def test_round_trips_are_exact_for_quarter_turns(self):
        # On a quarter millimetre grid, so that subtracting and adding the
        # isocentre are exact and any difference would come from the rotation.
        points = np.round(_points(8) * 4.0) / 4.0
        for position in POSITIONS:
            setup = _setup(position, ISOCENTRE, patient_support_angle=270.0)
            there = convert_points(points, DICOM_PATIENT, IEC_FIXED, setup=setup)
            back = convert_points(there, IEC_FIXED, DICOM_PATIENT, setup=setup)
            np.testing.assert_array_equal(back, points)

    def test_conversions_compose(self):
        for setup in self._setups():
            for first, second, third in itertools.permutations(SYSTEMS, 3):
                one_step = transform(
                    first,
                    third,
                    setup=setup if self._needs_setup(first, third) else None,
                )
                two_steps = transform(
                    second,
                    third,
                    setup=setup if self._needs_setup(second, third) else None,
                ) @ transform(
                    first,
                    second,
                    setup=setup if self._needs_setup(first, second) else None,
                )
                np.testing.assert_allclose(one_step, two_steps, rtol=0, atol=1e-12)

    def test_the_matrix_converts_points_as_convert_points_does(self):
        points = _points(9)
        setup = _setup("FFDL", ISOCENTRE, patient_support_angle=33.0)
        matrix = transform(IEC_PATIENT, IEC_FIXED, setup=setup)
        homogeneous = np.column_stack((points, np.ones(len(points))))
        np.testing.assert_allclose(
            (homogeneous @ matrix.T)[:, :3],
            convert_points(points, IEC_PATIENT, IEC_FIXED, setup=setup),
            rtol=0,
            atol=1e-12,
        )

    def test_a_new_matrix_each_call(self):
        first = transform(DICOM_PATIENT, IEC_PATIENT)
        first[0, 0] = 5.0
        assert transform(DICOM_PATIENT, IEC_PATIENT)[0, 0] == 1.0


class TestConvertPoints:
    @pytest.mark.parametrize("shape", [(3,), (4, 3), (2, 5, 3), (0, 3)])
    def test_the_shape_is_kept(self, shape):
        points = _points(10, shape)
        converted = convert_points(points, DICOM_PATIENT, IEC_PATIENT)
        assert converted.shape == shape
        assert converted.dtype == np.float64

    def test_a_list_and_integers_are_accepted(self):
        converted = convert_points([[1, 2, 3], [4, 5, 6]], DICOM_PATIENT, IEC_PATIENT)
        np.testing.assert_array_equal(converted, [[1.0, 3.0, -2.0], [4.0, 6.0, -5.0]])
        assert converted.dtype == np.float64

    def test_float32_points_are_converted_in_float64(self):
        points = np.array([[0.1, 0.2, 0.3]], dtype=np.float32)
        converted = convert_points(points, DICOM_PATIENT, IEC_PATIENT)
        assert converted.dtype == np.float64
        np.testing.assert_array_equal(
            converted, points.astype(np.float64)[:, [0, 2, 1]] * [1.0, 1.0, -1.0]
        )

    def test_the_input_is_neither_changed_nor_shared(self):
        points = _points(11)
        original = points.copy()
        converted = convert_points(points, DICOM_PATIENT, DICOM_PATIENT)
        np.testing.assert_array_equal(converted, original)
        assert not np.shares_memory(converted, points)
        converted[0, 0] = 1e6
        np.testing.assert_array_equal(points, original)

    @pytest.mark.parametrize("shape", [(), (2,), (4,), (3, 2), (3, 4)])
    def test_the_last_dimension_must_be_three(self, shape):
        with pytest.raises(ValueError, match=r"\(x, y, z\)"):
            convert_points(np.zeros(shape), DICOM_PATIENT, IEC_PATIENT)

    @pytest.mark.parametrize("value", [math.nan, math.inf, -math.inf])
    def test_non_finite_points_are_refused(self, value):
        points = np.zeros((2, 3))
        points[1, 2] = value
        with pytest.raises(ValueError, match="finite"):
            convert_points(points, DICOM_PATIENT, IEC_PATIENT)

    @pytest.mark.parametrize(
        "points",
        [
            np.zeros(3, dtype=bool),
            np.zeros(3, dtype=complex),
            np.array(["1", "2", "3"]),
            np.array([1.0, 2.0, None], dtype=object),
            # NumPy counts timedelta64 among its integer types.
            np.array([1, 2, 3], dtype="m8[ns]"),
            np.array([1, "NaT", 3], dtype="m8[ns]"),
            np.array([1, 2, 3], dtype="M8[ns]"),
            [np.timedelta64(1, "ns")] * 3,
        ],
        ids=["bool", "complex", "str", "object", "duration", "NaT", "date", "list"],
    )
    def test_points_must_be_real_numbers(self, points):
        with pytest.raises(TypeError, match="real numbers"):
            convert_points(points, DICOM_PATIENT, IEC_PATIENT)

    @pytest.mark.parametrize(
        "points",
        [
            [True, 2.0, 3.0],
            [[1.0, 2.0, 3.0], [0.0, False, 0.0]],
            (np.True_, 2, 3),
            [np.array([1.0, 2.0, 3.0]), np.array([True, False, True])],
            # A 0-d bool array, such as np.squeeze(np.array([True])) gives.
            [np.array(True), 2.0, 3.0],
            [[1.0, 2.0, 3.0], [np.array(False), 5.0, 6.0]],
            [_BoolArrayLike(), np.array([1.0, 2.0, 3.0])],
        ],
        ids=[
            "in-a-list",
            "in-a-nested-list",
            "numpy-bool-in-a-tuple",
            "bool-array",
            "0d-bool-array",
            "0d-bool-array-nested",
            "bool-array-like",
        ],
    )
    def test_a_bool_among_numbers_is_refused(self, points):
        # NumPy reads a bool among numbers as 0 or 1, which would give a
        # plausible but wrong point.
        with pytest.raises(TypeError, match="bool"):
            convert_points(points, DICOM_PATIENT, IEC_PATIENT)

    @pytest.mark.parametrize("dtype", [np.uint8, np.uint16, np.uint64, np.int8])
    def test_integers_of_any_width_are_accepted(self, dtype):
        converted = convert_points(
            np.array([[1, 2, 3]], dtype=dtype), DICOM_PATIENT, IEC_PATIENT
        )
        np.testing.assert_array_equal(converted, [[1.0, 3.0, -2.0]])

    @pytest.mark.parametrize(
        "points",
        [bytearray(b"123"), [bytearray(b"123")], (b"123",)],
        ids=["bytearray", "bytearray-in-a-list", "bytes-in-a-tuple"],
    )
    def test_bytes_are_refused(self, points):
        # NumPy reads a bytearray as its character codes: b"123" would be the
        # point (49, 50, 51).
        with pytest.raises(TypeError, match="bytes"):
            convert_points(points, DICOM_PATIENT, IEC_PATIENT)

    def test_a_list_that_holds_itself_is_refused(self):
        points: list[object] = [1.0, 2.0]
        points.append(points)
        points.append(points)
        with pytest.raises(ValueError):
            convert_points(points, DICOM_PATIENT, IEC_PATIENT)

    @pytest.mark.skipif(
        not _longdouble_is_wider_than_float64(),
        reason="longdouble is no wider than float64 here",
    )
    def test_a_finite_value_beyond_float64_is_named_as_such(self):
        points = np.array([1.0, 2.0, 3.0], dtype=np.longdouble)
        points[1] = np.longdouble(sys.float_info.max) * 4
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            with pytest.raises(ValueError, match="range of a float64"):
                convert_points(points, DICOM_PATIENT, IEC_PATIENT)

    def test_a_structured_array_is_refused_by_its_dtype(self):
        dtype = [("x", float), ("y", float), ("z", float)]
        masked = np.ma.array(np.zeros(2, dtype=dtype))
        with pytest.raises(TypeError, match="real numbers.*not an array of dtype"):
            convert_points(masked, DICOM_PATIENT, IEC_PATIENT)

    def test_a_sequence_of_numbers_is_accepted(self):
        converted = convert_points(
            [[1, 2.0, np.float32(3.0)], (np.int64(4), 5, 6.0)],
            DICOM_PATIENT,
            IEC_PATIENT,
        )
        np.testing.assert_array_equal(converted, [[1.0, 3.0, -2.0], [4.0, 6.0, -5.0]])

    @pytest.mark.parametrize(
        "points",
        [
            np.ma.array([1.0, 2.0, 3.0], mask=[False, True, False]),
            np.ma.array([[1, 2, 3], [4, 5, 6]], mask=[[0, 0, 0], [0, 0, 1]]),
            [np.ma.array([1.0, 2.0, 3.0], mask=[False, True, False])],
            [[np.ma.array([1.0, 2.0, 3.0], mask=[True, False, False])]],
            [1.0, np.ma.masked, 3.0],
            (np.ma.array([1.0, 2.0, 3.0], mask=[False, True, False]),),
            (1.0, np.ma.masked, 3.0),
            collections.deque([np.ma.array([1.0, 2.0, 3.0], mask=[0, 1, 0])]),
            collections.UserList([np.ma.array([1.0, 2.0, 3.0], mask=[0, 1, 0])]),
            [collections.deque([np.ma.array([1.0, 2.0, 3.0], mask=[1, 0, 0])])],
        ],
        ids=[
            "array",
            "2d-array",
            "in-a-list",
            "in-a-nested-list",
            "masked-constant",
            "in-a-tuple",
            "masked-constant-in-a-tuple",
            "in-a-deque",
            "in-a-user-list",
            "in-a-deque-in-a-list",
        ],
    )
    def test_masked_values_are_refused(self, points):
        # NumPy gives the data beneath a masked array's mask, a plausible but
        # wrong coordinate, and turns the masked constant into NaN with a
        # warning. Either way the error should name the mask.
        with pytest.raises(ValueError, match="masked"):
            convert_points(points, DICOM_PATIENT, IEC_PATIENT)

    @pytest.mark.parametrize(
        "points",
        [
            np.ma.array([[1.0, 2.0, 3.0], [4.0, 5.0, 6.0]]),
            # An explicit mask that masks nothing, as masked_invalid gives.
            np.ma.masked_invalid(np.array([[1.0, 2.0, 3.0], [4.0, 5.0, 6.0]])),
            [np.ma.array([1.0, 2.0, 3.0], mask=[0, 0, 0]), (4.0, 5.0, 6.0)],
        ],
        ids=["no-mask", "all-false-mask", "in-a-list"],
    )
    def test_masked_values_with_nothing_masked_are_accepted(self, points):
        converted = convert_points(points, DICOM_PATIENT, IEC_PATIENT)
        # Exactly an ndarray: a MaskedArray is a subclass, so isinstance
        # would not show that the mask was dropped.
        # pylint: disable-next = unidiomatic-typecheck
        assert type(converted) is np.ndarray
        np.testing.assert_array_equal(converted, [[1.0, 3.0, -2.0], [4.0, 6.0, -5.0]])

    def test_an_integer_too_large_for_numpy_is_refused(self):
        # Python integers beyond the range of NumPy's integer types make an
        # object array, as no coordinate in millimetres needs them.
        with pytest.raises(TypeError, match="object"):
            convert_points([10**20, 0, 0], DICOM_PATIENT, IEC_PATIENT)


class TestOrigins:
    # The note to PS3.3 C.8.8 relates the two patient systems by a rotation
    # alone, so they share an origin. For a frame whose origin is elsewhere,
    # the documented recipe subtracts that origin, converted as a point.
    FRAME_ORIGIN = (10.0, -20.0, 30.0)

    def test_the_patient_systems_share_the_dicom_origin(self):
        converted = convert_points([0.0, 0.0, 0.0], DICOM_PATIENT, IEC_PATIENT)
        np.testing.assert_array_equal(converted, [0.0, 0.0, 0.0])

    def test_a_frame_with_its_own_origin_by_subtracting_that_origin(self):
        points = np.array([self.FRAME_ORIGIN, [11.0, -22.0, 33.0]])
        shift = convert_points(self.FRAME_ORIGIN, DICOM_PATIENT, IEC_PATIENT)
        in_frame = convert_points(points, DICOM_PATIENT, IEC_PATIENT) - shift
        # From (X, Y, Z) DICOM = (X, -Z, Y) IEC, measured from the frame's
        # origin: the origin is (0, 0, 0), and 1 mm left, 2 mm anterior, and
        # 3 mm toward the head of it is (1, 3, 2).
        np.testing.assert_array_equal(in_frame, [[0.0, 0.0, 0.0], [1.0, 3.0, 2.0]])
        back = convert_points(in_frame + shift, IEC_PATIENT, DICOM_PATIENT)
        np.testing.assert_array_equal(back, points)


class TestRefusals:
    @pytest.mark.parametrize(
        "name", ["DICOM", "IEC Fixed", "iec patient", "IEC FIXED", "fixed", ""]
    )
    def test_an_unknown_system_lists_the_three(self, name):
        for source, target in ((name, DICOM_PATIENT), (DICOM_PATIENT, name)):
            with pytest.raises(ValueError) as raised:
                transform(source, target)
            message = str(raised.value)
            assert repr(name) in message
            for system in SYSTEMS:
                assert repr(system) in message

    def test_a_name_that_differs_only_in_case_is_named(self):
        with pytest.raises(ValueError, match="Did you mean 'IEC fixed'"):
            transform("IEC Fixed", DICOM_PATIENT)

    def test_convert_points_refuses_an_unknown_system(self):
        with pytest.raises(ValueError, match="'DICOM patient', 'IEC patient'"):
            convert_points(np.zeros(3), "patient", DICOM_PATIENT)

    @pytest.mark.parametrize("name", [None, 1, b"IEC fixed"])
    def test_a_system_must_be_a_string(self, name):
        with pytest.raises(TypeError, match="string"):
            transform(name, DICOM_PATIENT)

    @pytest.mark.parametrize(
        ("source", "target"),
        [
            (DICOM_PATIENT, IEC_FIXED),
            (IEC_FIXED, DICOM_PATIENT),
            (IEC_PATIENT, IEC_FIXED),
            (IEC_FIXED, IEC_PATIENT),
        ],
    )
    def test_iec_fixed_needs_a_setup(self, source, target):
        with pytest.raises(ValueError, match="PatientSetup"):
            transform(source, target)
        with pytest.raises(ValueError, match="PatientSetup"):
            convert_points(np.zeros(3), source, target)

    @pytest.mark.parametrize(
        ("source", "target"),
        [
            (DICOM_PATIENT, IEC_PATIENT),
            (IEC_PATIENT, DICOM_PATIENT),
            (DICOM_PATIENT, DICOM_PATIENT),
            (IEC_PATIENT, IEC_PATIENT),
            (IEC_FIXED, IEC_FIXED),
        ],
    )
    def test_a_setup_the_conversion_does_not_use_is_refused(self, source, target):
        with pytest.raises(ValueError, match="does not use a patient setup"):
            transform(source, target, setup=_setup())
        with pytest.raises(ValueError, match="does not use a patient setup"):
            convert_points(np.zeros(3), source, target, setup=_setup())

    @pytest.mark.parametrize("setup", [{"patient_position": "HFS"}, "HFS"])
    def test_a_setup_must_be_a_patient_setup(self, setup):
        with pytest.raises(TypeError, match="PatientSetup"):
            transform(DICOM_PATIENT, IEC_FIXED, setup=setup)

    @pytest.mark.parametrize(
        ("source", "target"),
        [
            (DICOM_PATIENT, IEC_FIXED),
            (IEC_FIXED, DICOM_PATIENT),
            (IEC_PATIENT, IEC_FIXED),
            (IEC_FIXED, IEC_PATIENT),
        ],
    )
    @pytest.mark.parametrize("angle", [0.5, 90.0, -10.0, 180.0])
    def test_a_non_zero_eccentric_angle_is_refused(self, source, target, angle):
        setup = _setup(table_top_eccentric_angle=angle)
        with pytest.raises(ValueError, match="Table Top Eccentric Angle"):
            transform(source, target, setup=setup)
        with pytest.raises(ValueError, match="Table Top Eccentric Angle"):
            convert_points(np.zeros(3), source, target, setup=setup)

    @pytest.mark.parametrize("angle", [359.9999999, 720.00001])
    def test_the_refused_eccentric_angle_is_reported_exactly(self, angle):
        setup = _setup(table_top_eccentric_angle=angle)
        with pytest.raises(ValueError, match=f"is {angle!r} degrees"):
            transform(DICOM_PATIENT, IEC_FIXED, setup=setup)

    @pytest.mark.parametrize("angle", [0.0, -0.0, 360.0, -720.0])
    def test_an_eccentric_angle_of_whole_turns_is_accepted(self, angle):
        np.testing.assert_array_equal(
            transform(
                DICOM_PATIENT, IEC_FIXED, setup=_setup(table_top_eccentric_angle=angle)
            ),
            transform(DICOM_PATIENT, IEC_FIXED, setup=_setup()),
        )
