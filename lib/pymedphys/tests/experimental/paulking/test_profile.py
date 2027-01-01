# Copyright (C) 2026 Matthew Jennings
# Copyright (C) 2026 Marchant Van der Walt
# Copyright (C) 2019 Paul King, Simon Biggs
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.


# The following needs to be removed before leaving the experimental module
# pylint: skip-file


"""Test profile."""

import pytest
from pymedphys._imports import numpy as np

from pymedphys._data import download
from pymedphys._experimental.paulking.profile import Profile

PROFILER = [
    (-16.4, 0.22),
    (-16, 0.3),
    (-15.6, 0.28),
    (-15.2, 0.3),
    (-14.8, 0.36),
    (-14.4, 0.38),
    (-14, 0.41),
    (-13.6, 0.45),
    (-13.2, 0.47),
    (-12.8, 0.51),
    (-12.4, 0.55),
    (-12, 0.62),
    (-11.6, 0.67),
    (-11.2, 0.74),
    (-10.8, 0.81),
    (-10.4, 0.91),
    (-10, 0.97),
    (-9.6, 1.12),
    (-9.2, 1.24),
    (-8.8, 1.4),
    (-8.4, 1.56),
    (-8, 1.75),
    (-7.6, 2.06),
    (-7.2, 2.31),
    (-6.8, 2.56),
    (-6.4, 3.14),
    (-6, 3.83),
    (-5.6, 4.98),
    (-5.2, 8.17),
    (-4.8, 40.6),
    (-4.4, 43.34),
    (-4, 44.17),
    (-3.6, 44.44),
    (-3.2, 44.96),
    (-2.8, 44.18),
    (-2.4, 45.16),
    (-2, 45.54),
    (-1.6, 45.07),
    (-1.2, 45.28),
    (-0.8, 45.27),
    (-0.4, 44.57),
    (0, 45.23),
    (0.4, 45.19),
    (0.8, 45.18),
    (1.2, 45.37),
    (1.6, 45.34),
    (2, 45.39),
    (2.4, 45.32),
    (2.8, 45.25),
    (3.2, 44.84),
    (3.6, 44.76),
    (4, 44.23),
    (4.4, 43.22),
    (4.8, 39.14),
    (5.2, 7.98),
    (5.6, 4.89),
    (6, 3.71),
    (6.4, 3.11),
    (6.8, 2.59),
    (7.2, 2.27),
    (7.6, 1.95),
    (8, 1.71),
    (8.4, 1.46),
    (8.8, 1.35),
    (9.2, 1.18),
    (9.6, 1.11),
    (10, 0.93),
    (10.4, 0.87),
    (10.8, 0.78),
    (11.2, 0.7),
    (11.6, 0.64),
    (12, 0.6),
    (12.4, 0.54),
    (12.8, 0.49),
    (13.2, 0.47),
    (13.6, 0.43),
    (14, 0.4),
    (14.4, 0.39),
    (14.8, 0.34),
    (15.2, 0.33),
    (15.6, 0.32),
    (16, 0.3),
    (16.4, 0.3),
]

WEDGED = [
    (-16.4, 0.27),
    (-16, 0.31),
    (-15.6, 0.29),
    (-15.2, 0.29),
    (-14.8, 0.32),
    (-14.4, 0.33),
    (-14, 0.35),
    (-13.6, 0.38),
    (-13.2, 0.4),
    (-12.8, 0.44),
    (-12.4, 0.46),
    (-12, 0.51),
    (-11.6, 0.55),
    (-11.2, 0.6),
    (-10.8, 0.65),
    (-10.4, 0.7),
    (-10, 0.74),
    (-9.6, 0.84),
    (-9.2, 0.94),
    (-8.8, 1.04),
    (-8.4, 1.14),
    (-8, 1.25),
    (-7.6, 1.45),
    (-7.2, 1.6),
    (-6.8, 1.78),
    (-6.4, 2.14),
    (-6, 2.66),
    (-5.6, 3.62),
    (-5.2, 6.54),
    (-4.8, 17.55),
    (-4.4, 20.07),
    (-4, 21.37),
    (-3.6, 22.19),
    (-3.2, 23.1),
    (-2.8, 23.74),
    (-2.4, 24.56),
    (-2, 25.49),
    (-1.6, 26.35),
    (-1.2, 27),
    (-0.8, 28.06),
    (-0.4, 28.89),
    (0, 29.8),
    (0.4, 30.61),
    (0.8, 31.4),
    (1.2, 32.53),
    (1.6, 33.06),
    (2, 34.15),
    (2.4, 34.85),
    (2.8, 35.65),
    (3.2, 36.6),
    (3.6, 37.04),
    (4, 37.45),
    (4.4, 36.72),
    (4.8, 30.93),
    (5.2, 10.06),
    (5.6, 5.43),
    (6, 3.71),
    (6.4, 3.01),
    (6.8, 2.52),
    (7.2, 2.19),
    (7.6, 1.9),
    (8, 1.7),
    (8.4, 1.48),
    (8.8, 1.35),
    (9.2, 1.19),
    (9.6, 1.09),
    (10, 0.93),
    (10.4, 0.89),
    (10.8, 0.78),
    (11.2, 0.72),
    (11.6, 0.65),
    (12, 0.6),
    (12.4, 0.55),
    (12.8, 0.5),
    (13.2, 0.48),
    (13.6, 0.45),
    (14, 0.41),
    (14.4, 0.4),
    (14.8, 0.35),
    (15.2, 0.33),
    (15.6, 0.32),
    (16, 0.31),
    (16.4, 0.3),
]

# 0.1 cm steps, rounded so that each point is the float nearest its decimal
# value and the central 80% of the fields below ends exactly on a point.
X_CM = np.round(np.arange(-15, 15.001, 0.1), 10)

# 10 cm fields: centred, measured 5 mm off-axis, a half-beam field with one
# edge on the axis, and a field wholly on one side of the axis.
FIELD_EDGES = [(-5, 5), (-4.5, 5.5), (0, 10), (-12, -2)]
FIELD_IDS = ["centred", "off-axis-5mm", "half-beam", "one-side"]


def flat_field(x, left, right):
    """Flat field with logistic edges at left and right, in cm.

    The field is symmetric about (left + right) / 2, and its gradient is
    steepest at the edges. The edges have a scale of 0.25 cm.
    """
    return 1 / (1 + np.exp(-(x - left) / 0.25)) / (1 + np.exp((x - right) / 0.25))


def central_80_percent(x, left, right):
    """Points of x within the central 80% of the distance between the edges."""
    centre, half_width = (left + right) / 2, (right - left) / 2
    return x[np.abs(x - centre) <= 0.8 * half_width + 1e-9]


def get_data_file(filename):
    return download.get_file_within_data_zip("paulking_test_data.zip", filename)


def test_init():
    assert np.allclose(Profile(x=[0], y=[0]).x, [0])


def test_interp():
    assert Profile().interp is None
    assert np.isclose(Profile(x=[0, 1], y=[0, 1]).interp(0.5), 0.5)


def test_magic_methods():
    assert not Profile()
    # __len__
    assert len(Profile().from_tuples(PROFILER)) == 83
    # __eq__
    assert Profile() == Profile()
    assert Profile(x=[], y=[]) == Profile()
    assert Profile(x=[0], y=[0]) != Profile()
    # __copy__
    original = Profile()
    same = original
    assert same == original
    # __str__
    empty_profile = Profile()
    print(empty_profile)
    profiler = Profile().from_tuples(PROFILER)
    assert profiler.__str__()
    # __add__, __radd__, __iadd__
    profiler = Profile().from_tuples(PROFILER)
    assert np.isclose(profiler.get_y(0), (profiler + 2).get_y(2))
    # __sub__, __rsub__, __isub__
    profiler = Profile().from_tuples(PROFILER)
    assert np.isclose(profiler.get_y(0), (profiler - 2).get_y(-2))
    # __mul__, __rmul__, __imul__
    profiler = Profile().from_tuples(PROFILER)
    assert np.isclose(4 * sum(profiler.y), sum((4 * profiler).y))
    assert np.isclose(4 * sum(profiler.y), sum((profiler * 4).y))
    ref = 4 * sum(profiler.y)
    profiler *= 4
    assert np.isclose(sum(profiler.y), ref)


def test_from_lists():
    empty = Profile()
    also_empty = empty
    also_empty.from_lists([], [])
    assert empty == also_empty


def test_from_tuples():
    empty = Profile()
    profiler = empty.from_tuples(PROFILER)
    assert len(profiler.x) == len(PROFILER)
    assert profiler.x[0] == PROFILER[0][0]


def test_from_pulse():
    pulse = 4 * Profile().from_pulse(0.0, 1, (-5, 5), 0.1)
    assert np.isclose(sum(pulse.y), 40)


def test_from_snc_profiler():
    file_name = get_data_file("test_varian_open.prs")

    x_profile = Profile().from_snc_profiler(file_name, "tvs")
    y_profile = Profile().from_snc_profiler(file_name, "rad")
    assert np.isclose(x_profile.get_y(0), 45.50562901780488)
    assert np.isclose(y_profile.get_y(0), 45.50562901780488)
    assert x_profile.meta["SSD"] == y_profile.meta["SSD"]


def test_from_narrow_png():
    file_name = get_data_file("FilmCalib_EBT_vert_strip.png")

    png = Profile().from_narrow_png(file_name)
    assert np.isclose(png.get_y(0), 0.609074819347117)


def test_get_y():
    profiler = Profile().from_tuples(PROFILER)
    assert np.isclose(profiler.get_y(0), 45.23)


def test_get_x():
    profiler = Profile().from_tuples(PROFILER)
    assert np.allclose(profiler.get_x(10), (-5.17742830712, 5.1740693196))


def test_get_increment():
    profiler = Profile().from_tuples(PROFILER)
    assert np.isclose(profiler.get_increment(), 0.4)


def test_slice_segment():
    profiler = Profile().from_tuples(PROFILER)
    # NO POINTS
    no_points = profiler.slice_segment(start=1, stop=0)
    assert np.array_equal(no_points.x, [])
    assert np.array_equal(no_points.y, [])
    # ONE POINT
    profiler = Profile().from_tuples(PROFILER)
    one_point = profiler.slice_segment(start=0, stop=0)
    assert np.array_equal(one_point.x, [0])
    assert np.array_equal(one_point.y, [45.23])
    # ALL POINTS
    profiler = Profile().from_tuples(PROFILER)
    all_points = profiler.slice_segment()
    assert np.array_equal(all_points.x, profiler.x)
    assert np.array_equal(all_points.y, profiler.y)


def test_resample_x():
    profiler = Profile().from_tuples(PROFILER, meta={"depth": 10})
    assert profiler.meta["depth"] == 10
    assert np.isclose(profiler.interp(0), profiler.resample_x(0.1).interp(0))
    assert np.isclose(profiler.interp(6.372), profiler.resample_x(0.1).interp(6.372))
    resampled = profiler.resample_x(0.1)
    increments = np.diff([i for i in resampled.x])
    assert np.allclose(increments, 0.1)
    assert np.isclose(resampled.y[0], profiler.y[0])


def test_resample_y():
    profiler = Profile().from_tuples(PROFILER)
    assert len(profiler.resample_y(0.5)) > len(profiler.resample_y(1))


def test_make_normal_y():
    profiler = Profile().from_tuples(PROFILER)
    assert np.isclose(profiler.make_normal_y(x=0).get_y(0), 1.0)


def test_get_edges():
    profiler = Profile().from_tuples(PROFILER)
    assert np.allclose(profiler.get_edges(), (-5.2, 4.8))
    assert len(profiler) == len(PROFILER)


def test_make_normal_x():
    profiler = Profile().from_tuples(PROFILER)
    assert np.isclose(profiler.make_normal_x().x[0], -3.1538461538461533)
    profiler = Profile().from_tuples(PROFILER)
    assert len(PROFILER) == len(profiler.make_normal_x().x)


def test_slice_umbra():
    profiler = Profile().from_tuples(PROFILER).resample_x(0.1)
    profiler_length = len(profiler)
    umbra = profiler.slice_umbra()
    assert len(umbra) < profiler_length


@pytest.mark.parametrize("left, right", FIELD_EDGES, ids=FIELD_IDS)
def test_slice_umbra_off_axis(left, right):
    profile = Profile(x=X_CM, y=flat_field(X_CM, left, right))
    assert np.allclose(profile.get_edges(), (left, right))
    np.testing.assert_allclose(
        profile.slice_umbra().x, central_80_percent(X_CM, left, right)
    )


def test_slice_penumbra():
    profiler = Profile().from_tuples(PROFILER).resample_x(0.1)
    lt_penum, rt_penum = profiler.slice_penumbra()
    assert np.all(lt_penum.x < 0)
    assert np.all(rt_penum.x > 0)
    assert np.all(lt_penum.y < profiler.get_y(0))
    assert np.all(rt_penum.y < profiler.get_y(0))


def test_slice_penumbra_off_axis():
    # Half-beam field with edges at 0 and 10 cm. The umbra ends 1 cm inside
    # each edge, at dose d, and each penumbra runs from 20% to 80% of d. A
    # logistic edge reaches the fraction f of d at edge + 0.25 * logit(f * d),
    # so 0.35 cm outside the edge for 20% and 0.32 cm inside it for 80%.
    profile = Profile(x=X_CM, y=flat_field(X_CM, 0, 10))
    d = flat_field(1.0, 0, 10)
    outside, inside = 0.25 * np.log([0.2 * d / (1 - 0.2 * d), 0.8 * d / (1 - 0.8 * d)])

    lt_penum, rt_penum = profile.slice_penumbra()
    np.testing.assert_allclose(lt_penum.x, X_CM[(X_CM >= outside) & (X_CM <= inside)])
    np.testing.assert_allclose(
        rt_penum.x, X_CM[(X_CM >= 10 - inside) & (X_CM <= 10 - outside)]
    )


def test_slice_shoulders():
    profiler = Profile().from_tuples(PROFILER).resample_x(0.1)
    lt_should, rt_should = profiler.slice_shoulders()
    assert np.all(lt_should.x < min(rt_should.x))
    assert np.all(rt_should.x > max(lt_should.x))


def test_slice_tails():
    profiler = Profile().from_tuples(PROFILER).resample_x(0.1)
    lt_tail, rt_tail = profiler.slice_tails()
    assert np.all(lt_tail.x < min(rt_tail.x))
    assert np.all(rt_tail.x > max(lt_tail.x))


def test_get_flatness():
    profiler = Profile().from_tuples(PROFILER)
    profiler = profiler.resample_x(0.1)
    # The edges are at -5.1 and 4.9 cm, so the central 80% runs from -4.1 to
    # 3.9 cm, about the field centre at -0.1 cm.
    assert np.allclose(profiler.get_edges(), (-5.1, 4.9))
    x, y = np.array(PROFILER).T
    dose = np.interp(np.linspace(-4.1, 3.9, 81), x, y)
    flatness = (dose.max() - dose.min()) / dose.mean()
    assert np.isclose(profiler.get_flatness(), flatness)


def test_get_symmetry():
    profiler = Profile().from_tuples(PROFILER)
    profiler = profiler.resample_x(0.1)
    # Compare points at equal distances either side of the field centre at
    # -0.1 cm, across the central 80% from -4.1 to 3.9 cm.
    x, y = np.array(PROFILER).T
    dose = np.interp(np.linspace(-4.1, 3.9, 81), x, y)
    symmetry = np.max(np.abs(dose - dose[::-1])) / dose.mean()
    assert np.isclose(profiler.get_symmetry(), symmetry)


@pytest.mark.parametrize("left, right", FIELD_EDGES, ids=FIELD_IDS)
def test_flatness_and_symmetry_off_axis(left, right):
    profile = Profile(x=X_CM, y=flat_field(X_CM, left, right))
    dose = flat_field(central_80_percent(X_CM, left, right), left, right)
    flatness = (dose.max() - dose.min()) / dose.mean()  # 1.8% for these fields
    assert np.isclose(profile.get_flatness(), flatness)
    assert np.isclose(profile.get_symmetry(), 0, atol=1e-9)


@pytest.mark.parametrize("shift", [0, 5, -6])
def test_flatness_and_symmetry_of_moved_wedged_profile(shift):
    wedged = Profile().from_tuples(WEDGED) + shift
    # Before the shift, the edges are at -5.2 and 4.8 cm, so the central 80%
    # runs from -4.2 to 3.8 cm. Its points, -4.0 to 3.6 cm, are symmetric
    # about the field centre at -0.2 cm.
    x, y = np.array(WEDGED).T
    dose = y[(x >= -4.2) & (x <= 3.8)]
    flatness = (dose.max() - dose.min()) / dose.mean()
    symmetry = np.max(np.abs(dose - dose[::-1])) / dose.mean()
    assert np.isclose(wedged.get_flatness(), flatness)
    assert np.isclose(wedged.get_symmetry(), symmetry)


def test_symmetry_pairs_points_about_field_centre():
    # A symmetric 10 cm field, 5 mm off-axis, on an unrounded np.arange grid.
    # Rounding error leaves a point at one end of the central 80% inside it
    # and the matching point at the other end outside, so the points of the
    # umbra are not symmetric, yet the field's symmetry must still be zero.
    x = np.arange(-15, 15.001, 0.1)
    profile = Profile(x=x, y=flat_field(x, -5.5, 4.5))
    assert np.isclose(profile.get_symmetry(), 0, atol=1e-9)


@pytest.mark.parametrize("tilt", [0, 0.1], ids=["symmetric", "tilted"])
def test_symmetry_is_unchanged_by_scaling_the_dose(tilt):
    # Scaling changes the dose but not the shape, so a symmetric field stays
    # symmetric and a tilted one keeps its symmetry, which is not zero.
    profile = Profile(x=X_CM, y=flat_field(X_CM, -2, 2) * (1 + tilt * X_CM))
    before = profile.get_symmetry()
    profile *= 2
    assert np.isclose(profile.get_symmetry(), before, rtol=1e-9, atol=1e-9)
    if tilt:
        assert before > 0.05


def test_symmetry_of_a_profile_kept_after_make_centered():
    # make_centered returns a shifted profile. Both it and the original must
    # compare mirrored points.
    profile = Profile(x=X_CM, y=flat_field(X_CM, -4.5, 5.5))
    centred = profile.make_centered()
    assert np.isclose(centred.get_symmetry(), 0, atol=1e-9)
    assert np.isclose(profile.get_symmetry(), 0, atol=1e-9)


def test_scaling_and_shifting_leave_the_source_unchanged():
    source = Profile(x=[0.0, 1.0, 2.0], y=[0.0, 10.0, 30.0])
    scaled, shifted = source * 2, source - 1

    # Halfway between 10 and 30 the dose is 20, and doubling gives 40.
    assert np.isclose(scaled.get_y(1.5), 40)
    np.testing.assert_allclose(scaled.make_normal_y(x=1).y, [0, 1, 3])
    np.testing.assert_allclose(shifted.x, [-1, 0, 1])
    assert np.isclose(shifted.get_y(0.5), 20)

    np.testing.assert_allclose(source.x, [0, 1, 2])
    np.testing.assert_allclose(source.slice_segment().y, [0, 10, 30])
    assert np.isclose(source.get_y(1.5), 20)


def test_interpolation_follows_assigned_doses():
    profile = Profile(x=[0.0, 1.0, 2.0], y=[0.0, 10.0, 30.0])
    profile.y = np.array([0.0, 20.0, 60.0])
    assert np.isclose(profile.get_y(1.5), 40)


@pytest.mark.parametrize("method", ["slice_penumbra", "slice_shoulders", "slice_tails"])
def test_edge_slices_after_scaling_and_centring(method):
    x, y = X_CM, flat_field(X_CM, -4.5, 5.5)
    source = Profile(x=x, y=y)
    centred = (source * 2).make_centered()
    # The edges are at -4.5 and 5.5 cm, so centring shifts x by 0.5 cm.
    for profile, new_x, new_y in ((centred, x - 0.5, 2 * y), (source, x, y)):
        expected = getattr(Profile(x=new_x, y=new_y), method)()
        for actual, side in zip(getattr(profile, method)(), expected):
            assert len(actual) > 0
            np.testing.assert_allclose(actual.x, side.x, atol=1e-9)
            np.testing.assert_allclose(actual.y, side.y, atol=1e-9)


@pytest.mark.parametrize(
    "left, right, step", [(62, 66, 1), (-100, 100, 5)], ids=["narrow", "wide"]
)
def test_integer_positions_give_the_same_umbra_and_symmetry_as_floats(
    left, right, step
):
    # The sum 62 + 66 wraps in int8 (128 -> -128), and so does the difference
    # 100 - (-100) (200 -> -56).
    x = np.arange(left - 4 * step, right + 4 * step + 1, step)
    y = flat_field(x.astype(float), left, right)
    centre, half_width = (left + right) / 2, (right - left) / 2

    expected_x = x[np.abs(x - centre) <= 0.8 * half_width]
    for dtype in (np.int8, np.int16, np.int64, np.float64):
        profile = Profile(x=x.astype(dtype), y=y)
        np.testing.assert_array_equal(profile.slice_umbra().x, expected_x)
        assert np.isclose(profile.get_symmetry(), 0, atol=1e-9)


@pytest.mark.parametrize("step", [1, -1], ids=["ascending", "descending"])
@pytest.mark.parametrize("dtype", [np.int8, np.int16, np.float64, np.longdouble])
def test_wide_gap_between_integer_positions_does_not_wrap(dtype, step):
    # The gap from -64 to 64 is 128, which wraps to -128 in int8. Every dose
    # in the central 80% (-80 to 80) is 100, so the symmetry is zero.
    x = [-110, -105, -100, -95, -75, -70, -64, 64, 70, 75, 95, 100, 105, 110]
    y = [0, 0, 50, 100, 100, 100, 100, 100, 100, 100, 100, 50, 0, 0]
    profile = Profile(x=np.array(x, dtype=dtype)[::step], y=np.array(y)[::step])
    assert sorted(profile.get_edges()) == [-100, 100]
    assert profile.get_symmetry() == pytest.approx(0)
    assert profile.get_y(0) == pytest.approx(100)
    np.testing.assert_array_equal(profile.slice_segment().y, profile.y)


def test_extended_precision_positions_keep_their_type_and_doses():
    # On some platforms longdouble is wider than float64.
    dose = np.array([0, 0, 50, *range(96, 105), 50, 0, 0])
    profile = Profile(x=np.arange(-7, 8, dtype=np.longdouble), y=dose)
    assert profile.x.dtype == np.longdouble
    np.testing.assert_array_equal(profile.slice_segment().y, dose)
    assert profile.get_symmetry() == pytest.approx(8 / 100)


def test_directly_assigned_integer_positions_interpolate_without_wrapping():
    profile = Profile(x=[0, 1], y=[100, 100])
    profile.x = np.array([-64, 64], dtype=np.int8)
    assert profile.get_y(0) == pytest.approx(100)


def test_directly_assigned_integer_positions_match_floats():
    positions = np.arange(-50, 51, 10)
    dose = [0, 0, 50, 100, 101, 102, 103, 100, 50, 0, 0]
    wide = Profile(x=positions.astype(float), y=dose)
    narrow = Profile(x=np.arange(11), y=dose)
    given = positions.astype(np.int8)
    narrow.x = given
    given[:] = 0  # the profile keeps its own copy
    np.testing.assert_array_equal(narrow.x, positions)
    np.testing.assert_array_equal((narrow - 100).x, positions - 100.0)
    assert narrow.get_increment() == 10
    for method in ("make_flipped", "make_normal_x", "make_symmetric", "make_centered"):
        np.testing.assert_array_equal(
            getattr(narrow, method)().x, getattr(wide, method)().x
        )
    target = wide - 10
    np.testing.assert_array_equal(narrow.align_to(target).x, target.x)


def test_narrow_integer_positions_shift_and_step_like_floats():
    dose = [0, 0, 50, 100, 100, 100, 100, 100, 100, 100, 100, 50, 0, 0]
    x = [-110, -105, -100, -95, -75, -70, -64, 64, 70, 75, 95, 100, 105, 110]
    profile = Profile(x=np.array(x, dtype=np.int8), y=dose)
    # In int8 the gap of 128 is -128, and 110 + 100 is -46.
    assert profile.get_increment() == 5
    np.testing.assert_array_equal((profile + 100).x, np.array(x) + 100.0)
    np.testing.assert_array_equal(
        profile.make_symmetric().x, np.arange(-110.0, 110.0, 5)
    )
    assert sum(profile.make_centered().get_edges()) == 0

    unsigned = Profile(x=np.arange(3, dtype=np.uint8), y=[0, 10, 30])
    np.testing.assert_array_equal((unsigned - 1).x, [-1, 0, 1])


def test_narrow_integer_positions_normalise_like_floats():
    x = np.arange(60, 111, 5)
    dose = [0, 0, 50, 100, 101, 102, 103, 100, 50, 0, 0]
    narrow, wide = (Profile(x=x.astype(dtype), y=dose) for dtype in (np.int8, float))
    np.testing.assert_array_equal(narrow.make_normal_x().x, wide.make_normal_x().x)


def test_narrow_integer_positions_align_to_the_shifted_target():
    x = np.arange(-50, 51, 10)
    dose = [0, 0, 50, 100, 101, 102, 103, 100, 50, 0, 0]
    target = Profile(x=x - 10.0, y=dose)
    aligned = Profile(x=x.astype(np.int8), y=dose).align_to(target)
    # The search reaches 3 * 50, which is -106 in int8. The best match is
    # the sum of the squared doses, without flipping.
    assert np.dot(dose, dose) == 56214
    np.testing.assert_array_equal(aligned.x, target.x)
    np.testing.assert_array_equal(aligned.y, dose)


@pytest.mark.parametrize("shift_cm", [0, -5], ids=["half-beam", "centred"])
@pytest.mark.parametrize("step", [1, -1], ids=["ascending", "descending"])
def test_mirror_dose_between_samples(shift_cm, step):
    # The gradients peak at 0 and 10 cm before translation. The eight
    # samples from 1 to 9 cm sum to 795 and range from 93 to 102.
    x_cm = np.array([-2, -1, 0, 1, 2, 3, 4, 5, 6, 7, 9, 10, 11, 12]) + shift_cm
    dose = np.array([0, 0, 50, 100, 93, 100, 100, 100, 100, 100, 102, 50, 0, 0])
    profile = Profile(x=x_cm[::step], y=dose[::step])
    np.testing.assert_array_equal(profile.get_edges(), [shift_cm, 10 + shift_cm])
    assert profile.get_flatness() == pytest.approx(9 / (795 / 8))

    # Across from 2 cm the dose at 8 cm is halfway between 100 and
    # 102. The difference from 93 is 8. Reversing the samples gives 7.
    assert profile.get_symmetry() == pytest.approx(8 / (795 / 8))


def test_symmetry_of_unsigned_doses_uses_signed_differences():
    # The central nine doses have mean 100. Subtracting 101 from 99
    # as unsigned bytes wraps to 254, larger than the true range of 8.
    dose = np.array([0, 0, 50, *range(96, 105), 50, 0, 0], dtype=np.uint8)
    profile = Profile(x=np.arange(-7, 8), y=dose)
    assert profile.get_symmetry() == pytest.approx(8 / 100)


def test_make_symmetric():
    profiler = Profile().from_tuples(PROFILER)
    assert np.isclose(profiler.make_symmetric().get_symmetry(), 0.0)


def test_make_centered():
    profiler = Profile().from_tuples(PROFILER)
    assert np.isclose(np.sum(profiler.make_centered().get_edges()), 0.0)


def test_make_flipped():
    profiler = Profile().from_tuples(PROFILER)
    assert np.isclose(profiler.get_y(3), profiler.make_flipped().get_y(-3))


def test_align_to():
    profiler = Profile().from_tuples(PROFILER)
    assert np.isclose(profiler.align_to(profiler + (2)).x[0], profiler.x[0] + 2)


def test_cross_calibrate():
    reference_file_name = get_data_file("FilmCalib.prs")
    measured_file_name = get_data_file("FilmCalib_EBT_vert_strip.png")

    cal_curve = Profile().cross_calibrate(reference_file_name, measured_file_name)
    assert min(cal_curve.x) <= 1
    assert max(cal_curve.x) >= 0
