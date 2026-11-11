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


def _write_prs(directory):
    """Write a Profiler file with the doses above and unit calibration."""
    dose_per_count = 0.001
    doses = np.concatenate([X_DOSES_CGY, Y_DOSES_CGY])
    counts = np.round(doses / dose_per_count).astype(int)
    detectors = [f"X{i}" for i in range(1, 58)] + [f"Y{i}" for i in range(1, 84)]

    rows = [
        ["Calibration File:", "NONE"],
        ["Dose Per Count:", str(dose_per_count)],
        ["TYPE", "UPDATE#", "TIMETIC", "PULSES", "ERRORS"]
        + detectors
        + ["Z0", "Z1", "Z2", "Z3"],
        ["Calibration", "", "", "", ""] + ["1.0"] * 140,
        ["Data:", "0", "0", "0", "0"] + [str(count) for count in counts] + ["0"] * 4,
    ]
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
