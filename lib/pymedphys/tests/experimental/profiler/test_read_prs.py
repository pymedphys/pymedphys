# Copyright (C) 2026 Matthew Jennings
# Copyright (C) 2026 Marchant Van der Walt
# Copyright (C) 2018 Paul King

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

from pymedphys._imports import numpy as np
from pymedphys._imports import pytest

from pymedphys._data import download
from pymedphys.experimental.fileformats import read_prs

# A Profiler file has one column per detector: X1 to X57, then Y1 to Y83.
# The detectors are 0.4 cm apart, and X29 and Y42 are on the central axis.
X_POSITIONS_CM = 0.4 * (np.arange(57) - 28)
Y_POSITIONS_CM = 0.4 * (np.arange(83) - 41)

# A different dose gradient along each axis, 100 cGy on the central axis,
# so that each dose identifies the detector that measured it.
X_DOSES_CGY = 100 + 2 * X_POSITIONS_CM
Y_DOSES_CGY = 100 + 3 * Y_POSITIONS_CM


def test_read_prs():
    data_zip_name = "profiler_test_data.zip"

    file_name = download.get_file_within_data_zip(data_zip_name, "test_varian_open.prs")
    assert np.allclose(read_prs(file_name).cax, 45.50562901780488)
    assert np.allclose(read_prs(file_name).x[0][1], 0.579460838649598)
    assert np.allclose(read_prs(file_name).y[0][1], 0.2910764234184594)

    file_name = download.get_file_within_data_zip(
        data_zip_name, "test_varian_wedge.prs"
    )
    assert np.allclose(read_prs(file_name).cax, 21.863167869662274)
    assert np.allclose(read_prs(file_name).x[0][1], 0.5626051581458927)
    assert np.allclose(read_prs(file_name).y[0][1], 0.260042064635505)

    file_name = download.get_file_within_data_zip(data_zip_name, "test_tomo_50mm.prs")
    assert np.allclose(read_prs(file_name).cax, 784.320114110518)
    assert np.allclose(read_prs(file_name).x[0][1], 563.4064789252321)
    assert np.allclose(read_prs(file_name).y[0][1], 1.8690221773721463)


def _write_prs(
    directory,
    dose_per_count=0.001,
    calibration=("1.0",) * 140,
    centre_y_offset_cgy=0.0,
    omit=(),
    extra_data_rows=(),
):
    """Write a Profiler file with the doses above and unit calibration.

    ``omit`` names header rows to leave out. ``extra_data_rows`` are written
    after the ``Data:`` row.
    """
    doses = np.concatenate([X_DOSES_CGY, Y_DOSES_CGY])
    doses[57 + 41] += centre_y_offset_cgy
    counts = np.round(doses / 0.001).astype(int)
    detectors = [f"X{i}" for i in range(1, 58)] + [f"Y{i}" for i in range(1, 84)]
    data_row = ["Data:", "0", "0", "0", "0"] + [str(count) for count in counts]
    data_row += ["0"] * 4

    rows = [
        ["Calibration File:", "NONE"],
        ["Dose Per Count:", str(dose_per_count)],
        ["TYPE", "UPDATE#", "TIMETIC", "PULSES", "ERRORS"]
        + detectors
        + ["Z0", "Z1", "Z2", "Z3"],
        ["Calibration", "", "", "", ""] + list(calibration),
        data_row,
    ] + [list(row) for row in extra_data_rows]
    rows = [row for row in rows if row[0] not in omit]
    path = directory / "synthetic.prs"
    path.write_text("".join("\t".join(row) + "\n" for row in rows))

    return path


def test_x_profile_pairs_x_doses_with_x_positions(tmp_path):
    profile = read_prs(_write_prs(tmp_path)).x
    assert len(profile) == 57

    positions, doses = np.array(profile).T
    np.testing.assert_allclose(positions, X_POSITIONS_CM, atol=1e-9)
    np.testing.assert_allclose(doses, X_DOSES_CGY)


def test_y_profile_keeps_all_83_y_detectors_at_y_positions(tmp_path):
    profile = read_prs(_write_prs(tmp_path)).y
    assert len(profile) == 83

    positions, doses = np.array(profile).T
    np.testing.assert_allclose(positions, Y_POSITIONS_CM, atol=1e-9)
    np.testing.assert_allclose(doses, Y_DOSES_CGY)


def test_doses_follow_the_files_dose_per_count_and_calibration(tmp_path):
    """Dose is count x Dose Per Count x the detector's calibration factor."""
    # The factors repeat every 70 detectors, so the shared centre detectors X29
    # and Y42 keep equal doses.
    calibration = tuple(str(1.0 + 0.01 * (i % 70)) for i in range(140))
    path = _write_prs(tmp_path, dose_per_count=0.002, calibration=calibration)

    doses = np.concatenate([X_DOSES_CGY, Y_DOSES_CGY])
    # The file's counts are doses / 0.001, so a Dose Per Count of 0.002 doubles
    # them.
    expected = 2 * doses * (1.0 + 0.01 * (np.arange(140) % 70))

    profile = read_prs(path)
    np.testing.assert_allclose(np.array(profile.x).T[1], expected[:57])
    np.testing.assert_allclose(np.array(profile.y).T[1], expected[57:])


def test_last_data_row_is_used(tmp_path):
    later_row = ["Data:", "0", "0", "0", "0"] + ["5"] * 140 + ["0"] * 4
    profile = read_prs(_write_prs(tmp_path, extra_data_rows=[later_row]))

    np.testing.assert_allclose(np.array(profile.x).T[1], 5 * 0.001)


def test_wrong_number_of_calibration_values_is_refused(tmp_path):
    with pytest.raises(ValueError, match="140 calibration factors"):
        read_prs(_write_prs(tmp_path, calibration=("1.0",) * 139))


@pytest.mark.parametrize("dose_per_count", [0.0, -0.001])
def test_dose_per_count_that_is_not_positive_is_refused(tmp_path, dose_per_count):
    with pytest.raises(ValueError, match="Dose Per Count"):
        read_prs(_write_prs(tmp_path, dose_per_count=dose_per_count))


def test_centre_doses_that_disagree_are_refused(tmp_path):
    with pytest.raises(ValueError, match="centre detector"):
        read_prs(_write_prs(tmp_path, centre_y_offset_cgy=1.0))


@pytest.mark.parametrize("omitted", ["Calibration", "Data:", "Dose Per Count:"])
def test_missing_calibration_data_or_dose_per_count_row_is_reported(tmp_path, omitted):
    with pytest.raises(ValueError, match="record missing"):
        read_prs(_write_prs(tmp_path, omit=(omitted,)))


@pytest.mark.parametrize(
    "filename", ["test_varian_open.prs", "test_varian_wedge.prs", "test_tomo_50mm.prs"]
)
def test_both_readers_match_every_native_detector(filename):
    import sys
    from decimal import Decimal
    from pathlib import Path

    from pymedphys._experimental.paulking.profile import Profile

    path = Path(download.get_file_within_data_zip("profiler_test_data.zip", filename))
    rows = [line.split("\t") for line in path.read_text().splitlines()]
    records = {row[0]: row for row in rows}
    scale = Decimal(records["Dose Per Count:"][1])
    result = read_prs(path)
    for label, n, centre, values, axis in (
        ("X", 57, 29, result.x, "tvs"),
        ("Y", 83, 42, result.y, "rad"),
    ):
        profile = Profile().from_snc_profiler(path, axis)
        assert len(values) == len(profile) == n
        for i, (position, dose) in enumerate(values, 1):
            column = records["TYPE"].index(f"{label}{i}")
            expected = (
                scale
                * Decimal(records["Calibration"][column])
                * Decimal(records["Data:"][column])
            )
            # Evaluate the calibration independently in base ten. The binary
            # calculation rounds three conversions and two products.
            np.testing.assert_allclose(
                dose, float(expected), rtol=5 * sys.float_info.epsilon, atol=0
            )
            assert position == 4 * (i - centre) / 10
            assert (profile.x[i - 1], profile.y[i - 1]) == (position, dose)
        assert values[centre - 1] == (0, result.cax)


@pytest.mark.parametrize(
    "header", ["Multi Frame:\ttrue", "Detector Spacing:\t0.5", "Detectors:\t65\t63"]
)
def test_other_detector_layouts_are_refused(tmp_path, header):
    path = _write_prs(tmp_path)
    path.write_text(header + "\n" + path.read_text())
    with pytest.raises(ValueError, match="PROFILER 2 detector layout"):
        read_prs(path)


def test_displaced_detector_columns_are_refused(tmp_path):
    path = _write_prs(tmp_path)
    path.write_text(path.read_text().replace("X1\tX2\t", "X2\tX1\t"))
    with pytest.raises(ValueError, match="PROFILER 2 detector layout"):
        read_prs(path)


def test_space_delimited_profiles_remain_supported(tmp_path):
    path = _write_prs(tmp_path)
    expected = read_prs(path)
    path.write_text(path.read_text().replace("\t", " "))
    assert read_prs(path) == expected


@pytest.mark.parametrize("remove_column", [True, False])
def test_missing_detector_cannot_move_later_columns(tmp_path, remove_column):
    path = _write_prs(tmp_path)
    rows = path.read_text().splitlines()
    counts = rows[-1].split("\t")
    if remove_column:
        # Remove a Y column after the centre. One Z detector would silently
        # move into the Y profile if the count used only a positional slice.
        del counts[135]
    else:
        counts[135] = ""
    rows[-1] = "\t".join(counts)
    path.write_text("\n".join(rows))
    with pytest.raises(ValueError):
        read_prs(path)


@pytest.mark.parametrize("labelled", [True, False])
@pytest.mark.parametrize("tail", [[], [""], ["nan"]])
def test_declared_auxiliary_channels_cannot_replace_a_missing_y_detector(
    tmp_path, labelled, tail
):
    path = _write_prs(tmp_path, omit=() if labelled else ("TYPE",))
    rows = ["Detectors:\t83\t57\t0\t4", *path.read_text().splitlines()]
    fields = rows[-1].split("\t")
    fields[-4] = "99000"
    rows[-1] = "\t".join(fields)
    path.write_text("\n".join(rows))
    np.testing.assert_allclose(np.array(read_prs(path).y)[:, 1], Y_DOSES_CGY)
    del fields[5 + 57 + 75]  # Delete Y76 including its delimiter.
    fields.extend(tail)
    rows[-1] = "\t".join(fields)
    path.write_text("\n".join(rows))
    with pytest.raises(ValueError):
        read_prs(path)


def test_unlabelled_tail_requires_a_detector_count(tmp_path):
    with pytest.raises(ValueError, match="layout"):
        read_prs(_write_prs(tmp_path, omit=("TYPE",)))
