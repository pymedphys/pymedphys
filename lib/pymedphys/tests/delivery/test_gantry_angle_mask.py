# Copyright (C) 2026 Matthew Jennings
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

"""Angle-selected meterset maps across the +/-180 degree boundary."""

import subprocess
import sys
import textwrap

from pymedphys._imports import numpy as np
from pymedphys._imports import pytest

import pymedphys


# The default 3 degree tolerance as a Python int, a Python float, and NumPy
# scalars. np.float32 cannot hold the 1e-12 degree round-off allowance, so the
# tolerance is converted to a Python float before the allowance is added.
_DEFAULT_TOLERANCES = [3, 3.0, np.float64(3.0), np.float32(3.0)]


def _simple_beam_delivery(gantry_angles, mu):
    """Build an 80-leaf-pair delivery with a fixed rectangular MLC opening."""
    n_cp = len(gantry_angles)
    collimator = np.zeros(n_cp)
    mlc = np.zeros((n_cp, 80, 2))
    mlc[:, 35:45, 0] = 20.0
    mlc[:, 35:45, 1] = 20.0
    jaw = np.full((n_cp, 2), 50.0)
    return pymedphys.Delivery(mu, gantry_angles, collimator, mlc, jaw)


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


def test_metersetmap_keeps_irradiated_interval_together_for_off_centre_sample():
    # IEC 177 and 181 degrees (bipolar 177 and -179). The 179.5 degree sample
    # ends the 40 -> 80 MU irradiated interval started at 177 degrees. Only
    # 177 degrees covers the whole run, so the run stays there although 179.5
    # is closer to 181, and total MU stays 80 + 40 = 120.
    delivery = _simple_beam_delivery(
        np.array([177.0, 177.0, 179.5, -179.0, -179.0]),
        np.array([0.0, 40.0, 80.0, 80.0, 120.0]),
    )

    first_map, second_map = delivery.metersetmap(gantry_angles=[177.0, -179.0])

    assert np.max(first_map) == pytest.approx(80.0)
    assert np.max(second_map) == pytest.approx(40.0)


def test_metersetmap_reassigns_separate_run_across_180_boundary():
    # Three separate 40 MU open-aperture runs at 177, 179.5, and -179 (IEC 181)
    # degrees, separated by equal-MU readings. Both tolerances cover the
    # 179.5 degree run, which is 1.5 degrees from 181 across +/-180 and 2.5
    # degrees from 177, so it goes to 181 degrees: 40/80 MU, where main gave
    # 80/40 MU.
    delivery = _simple_beam_delivery(
        np.array([177.0, 177.0, 179.5, 179.5, -179.0, -179.0]),
        np.array([0.0, 40.0, 40.0, 80.0, 80.0, 120.0]),
    )

    first_map, second_map = delivery.metersetmap(gantry_angles=[177.0, -179.0])

    assert np.max(first_map) == pytest.approx(40.0)
    assert np.max(second_map) == pytest.approx(80.0)


@pytest.mark.parametrize(
    ("gantry", "gantry_angles"),
    [
        # Requests at 2 and 358.5 degrees on a 0 to 360 degree scale. The
        # 0 degree run is 1.5 degrees from 358.5 across 0/360 and 2 degrees
        # from 2, so it goes to 358.5 degrees: 40/80 MU, where main gave
        # 80/40 MU.
        ([2.0, 2.0, 0.0, 0.0, 358.5, 358.5], [2.0, 358.5]),
        # Requests at +/-177 degrees are exactly twice the tolerance apart,
        # so their tolerances touch at 180 degrees. Only -177 covers the
        # 180 -> -177 degree run, so it goes there: 40/80 MU, where main split
        # the run and gave 40/40 MU.
        ([177.0, 177.0, 180.0, -177.0, -177.0, -177.0], [177.0, -177.0]),
    ],
)
def test_metersetmap_assigns_runs_across_the_wrap_of_the_supplied_scale(
    gantry, gantry_angles
):
    delivery = _simple_beam_delivery(
        np.array(gantry), np.array([0.0, 40.0, 40.0, 80.0, 80.0, 120.0])
    )

    first_map, second_map = delivery.metersetmap(gantry_angles=gantry_angles)

    assert np.max(first_map) == pytest.approx(40.0)
    assert np.max(second_map) == pytest.approx(80.0)


_OUT_OF_TOLERANCE_RUN = (
    # The 40 -> 80 MU run at 10 degrees is outside the 3 degree tolerance of
    # 0 degrees. main raised AssertionError, and under python -O left the run
    # out without an error.
    [0.0, 0.0, 10.0, 10.0],
    [0.0, 40.0, 40.0, 80.0],
    [0.0],
    3.0,
)


@pytest.mark.parametrize(
    ("gantry", "mu", "gantry_angles", "gantry_tolerance", "expected_indices"),
    [
        (*_OUT_OF_TOLERANCE_RUN, (2, 3)),
        # The 0 -> 40 MU run from 177 to 179.5 degrees is outside the 1.9
        # degree tolerance of 177 and of 181 (-179) degrees.
        (
            [177.0, 179.5, 177.0, 177.0, -179.0, -179.0],
            [0.0, 40.0, 40.0, 80.0, 80.0, 120.0],
            [177.0, -179.0],
            1.9,
            (0, 1),
        ),
        # The 0 -> 40 MU run from 0 to 3.5 degrees has one end in each
        # tolerance: 0 is inside 0 +/- 3 and 3.5 is inside 5 +/- 3, but no
        # single request covers the whole run. main split it between the maps
        # and lost its 40 MU.
        (
            [0.0, 3.5, 5.0, 5.0],
            [0.0, 40.0, 40.0, 80.0],
            [0.0, 5.0],
            3.0,
            (0, 1),
        ),
    ],
)
def test_metersetmap_rejects_run_outside_every_tolerance(
    gantry, mu, gantry_angles, gantry_tolerance, expected_indices
):
    delivery = _simple_beam_delivery(np.array(gantry), np.array(mu))

    start, end = expected_indices
    with pytest.raises(
        ValueError,
        match=f"whole positive-MU run at retained control points {start} to {end}",
    ):
        delivery.metersetmap(
            gantry_angles=gantry_angles, gantry_tolerance=gantry_tolerance
        )


@pytest.mark.parametrize("gantry_tolerance", _DEFAULT_TOLERANCES)
def test_metersetmap_keeps_run_reaching_binary_float_tolerance_boundary(
    gantry_tolerance,
):
    # abs(9.8 - 6.8) is slightly above 3.0 in IEEE-754 binary floating point.
    # main split the first run at 9.8 degrees and returned 40/40 MU; the
    # round-off allowance keeps the whole 0 -> 80 MU run with 6.8 degrees.
    delivery = _simple_beam_delivery(
        np.array([6.8, 6.8, 9.8, 12.0, 12.0]),
        np.array([0.0, 40.0, 80.0, 80.0, 120.0]),
    )

    first_map, second_map = delivery.metersetmap(
        gantry_angles=[6.8, 12.0], gantry_tolerance=gantry_tolerance
    )

    assert np.max(first_map) == pytest.approx(80.0)
    assert np.max(second_map) == pytest.approx(40.0)


@pytest.mark.parametrize("angle", [180.0, 540.0, -540.0])
def test_integrated_map_keeps_both_fields_without_an_angular_window(angle):
    _check_integrated_map(angle)


def _check_integrated_map(angle):
    delivery = _simple_beam_delivery([0, 0, angle, angle], [0, 40, 40, 80])
    # Each field irradiates 40 mm x 50 mm at 40 MU. A map with a surviving
    # 40 MU field but the other field missing can look plausible.
    selected = delivery.metersetmap(gantry_angles=[0, 180])
    for field in selected:
        np.testing.assert_equal(field.max(), 40)
        np.testing.assert_equal(field.sum(), 80000)
    for integrated in (delivery.metersetmap(), delivery.metersetmap_grid().values):
        np.testing.assert_equal(integrated.max(), 80)
        np.testing.assert_equal(integrated.sum(), 160000)
        np.testing.assert_array_equal(integrated, selected[0] + selected[1])


def test_integrated_map_keeps_both_fields_under_python_optimise():
    # np.testing checks still run with assertions disabled.
    probe = textwrap.dedent(
        """
        from pymedphys.tests.delivery.test_gantry_angle_mask import _check_integrated_map

        for angle in (180., 540., -540.):
            _check_integrated_map(angle)
        """
    )
    result = subprocess.run(
        [sys.executable, "-O", "-c", probe],
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr


def test_metersetmap_keeps_overlapping_runs_separate_under_python_optimise():
    # Under python -O, main skipped its overlap assert and counted both 40 MU
    # runs in both masks (80/80 MU).
    probe = textwrap.dedent(
        """
        import numpy as np
        from pymedphys.tests.delivery.test_gantry_angle_mask import (
            _simple_beam_delivery,
        )

        delivery = _simple_beam_delivery(
            np.array([10.0, 10.0, 12.0, 12.0]),
            np.array([0.0, 40.0, 40.0, 80.0]),
        )
        first_map, second_map = delivery.metersetmap(gantry_angles=[10.0, 12.0])
        if not (
            np.isclose(np.max(first_map), 40.0)
            and np.isclose(np.max(second_map), 40.0)
        ):
            raise SystemExit(
                f"Unexpected maxima: {np.max(first_map)}, {np.max(second_map)}"
            )
        """
    )
    result = subprocess.run(
        [sys.executable, "-O", "-c", probe],
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr


def test_metersetmap_rejects_run_outside_every_tolerance_under_python_optimise():
    # The check does not rely on assert, so it still raises under python -O.
    probe = textwrap.dedent(
        f"""
        import numpy as np
        from pymedphys.tests.delivery.test_gantry_angle_mask import (
            _simple_beam_delivery,
        )

        gantry, mu, gantry_angles, gantry_tolerance = {_OUT_OF_TOLERANCE_RUN!r}
        delivery = _simple_beam_delivery(np.array(gantry), np.array(mu))
        try:
            delivery.metersetmap(
                gantry_angles=gantry_angles, gantry_tolerance=gantry_tolerance
            )
        except ValueError:
            raise SystemExit(0)
        raise SystemExit("Expected ValueError")
        """
    )
    result = subprocess.run(
        [sys.executable, "-O", "-c", probe],
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr


def test_metersetmap_raises_for_requested_angle_without_control_points():
    # Both runs (179.5 and 181 degrees) go to 181 degrees, leaving 177 empty.
    delivery = _simple_beam_delivery(
        np.array([179.5, 179.5, -179.0, -179.0]),
        np.array([0.0, 80.0, 80.0, 120.0]),
    )

    with pytest.raises(ValueError, match="No control points were captured"):
        delivery.metersetmap(gantry_angles=[177.0, -179.0])


@pytest.mark.parametrize(
    ("gantry_angles", "gantry", "mu"),
    [
        # Exact tie at 180.0 degrees between 179 and 181 degrees.
        ([179.0, -179.0], [180.0, 180.0], [0.0, 40.0]),
        # Exact decimal midpoint at 180.0 between 179.9 and -179.9 despite
        # binary float round-off in circular distances.
        ([179.9, -179.9], [180.0, 180.0], [0.0, 40.0]),
        # Both tolerances cover the run, and its ends are closest to
        # different requested angles.
        ([179.0, -179.0], [179.0, -179.5], [0.0, 40.0]),
        # Both tolerances cover the 9.2 -> 9.8 degree run only with the
        # round-off allowance (abs(9.8 - 6.8) is slightly above 3.0), and its
        # ends are closest to different requested angles.
        ([6.8, 12.0], [6.8, 6.8, 9.2, 9.8], [0.0, 40.0, 40.0, 80.0]),
    ],
)
@pytest.mark.parametrize("gantry_tolerance", _DEFAULT_TOLERANCES)
def test_metersetmap_rejects_ambiguous_gantry_assignment(
    gantry_angles, gantry, mu, gantry_tolerance
):
    delivery = _simple_beam_delivery(np.array(gantry), np.array(mu))

    with pytest.raises(ValueError, match="ambiguous"):
        delivery.metersetmap(
            gantry_angles=gantry_angles, gantry_tolerance=gantry_tolerance
        )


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
        # An IEC request matches the same bipolar angle.
        (181.0, -179.0, 0.0, True),
    ],
)
def test_metersetmap_exact_tolerance_boundaries(target, measured, tol, expected):
    delivery = _simple_beam_delivery(
        np.array([measured, measured]), np.array([0.0, 5.0])
    )

    if expected:
        delivery.metersetmap(gantry_angles=[target], gantry_tolerance=tol)
    else:
        with pytest.raises(ValueError, match="gantry tolerance"):
            delivery.metersetmap(gantry_angles=[target], gantry_tolerance=tol)


@pytest.mark.parametrize("method", ["metersetmap", "metersetmap_grid"])
def test_integrated_map_has_no_angular_window(method):
    delivery = _simple_beam_delivery([540, 540], [0, 40])
    calculate = getattr(delivery, method)
    integrated = calculate()
    selected = calculate(gantry_angles=[180])
    if method == "metersetmap_grid":
        integrated = integrated.values
        selected = selected[0].values
    np.testing.assert_array_equal(selected, integrated)
    assert np.max(integrated) == 40


@pytest.mark.parametrize("method", ["metersetmap", "metersetmap_grid"])
@pytest.mark.parametrize("angles", [(180, -180), (0, 360), (90, 810)])
def test_selection_rejects_duplicate_aliases(method, angles):
    delivery = _simple_beam_delivery([angles[0]] * 2, [0, 40])
    with pytest.raises(ValueError, match="Duplicate gantry angles"):
        getattr(delivery, method)(gantry_angles=angles)


@pytest.mark.parametrize(
    ("gantry", "mu", "expected"),
    [
        ([177, 177, 179.5, -179, -179], [0, 40, 80, 80, 120], [80, 40]),
        ([177, 177, 179.5, 179.5, -179, -179], [0, 40, 40, 80, 80, 120], [40, 80]),
    ],
)
def test_zero_mu_boundary_is_required_to_separate_fields(gantry, mu, expected):
    delivery = _simple_beam_delivery(gantry, mu)
    maps = delivery.metersetmap(gantry_angles=[177, 181])
    grids = delivery.metersetmap_grid(gantry_angles=[177, 181])
    for values, grid, peak in zip(maps, grids, expected, strict=True):
        np.testing.assert_array_equal(values, grid.values)
        assert np.max(values) == peak
    np.testing.assert_array_equal(maps[0] + maps[1], delivery.metersetmap())


def test_selected_fields_preserve_small_irradiating_intervals():
    delivery = _simple_beam_delivery([0, 0, 90, 90], [0, 1e-8, 1e-8, 2e-8])
    fields = delivery.metersetmap(gantry_angles=[0, 90])
    assert [np.max(field) for field in fields] == [1e-8, 1e-8]
    np.testing.assert_array_equal(sum(fields), delivery.metersetmap())
