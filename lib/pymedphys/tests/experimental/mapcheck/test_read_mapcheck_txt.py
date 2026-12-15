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

import os

from pymedphys._imports import numpy as np
from pymedphys._imports import pytest

import pymedphys
from pymedphys.experimental.fileformats import read_mapcheck

DATA_DIRECTORY = os.path.abspath(os.path.join(os.path.dirname(__file__), "data"))


def test_read_mapcheck_txt():
    """Test for successful read of mapcheck file with consistent results."""

    file_path = pymedphys.data_path("tomo_mapcheck_test.txt")

    result = read_mapcheck(file_path)
    assert result.dose.shape == (len(result.x), len(result.y))  # x,y -> (x,y)
    assert result.x[0] < result.x[-1]  # x ascending
    assert result.y[0] < result.y[-1]  # y ascending
    assert len(set(result.x)) == len(result.x)  # x vals unique
    assert len(set(result.y)) == len(result.y)  # y vals unique
    assert np.all([i >= 0 for i in result.dose.flatten()])  # doses >= 0
    # The file's line for y = 1.0 cm gives this dose in its column for x = -1.0 cm
    assert (result.x[20], result.y[24]) == (-1.0, 1.0)
    assert np.allclose(result.dose[20][24], 92.03876716076289)
    # Independently label all native samples without reshaping the table.
    lines = file_path.read_text().split("Dose Interpolated")[-1].splitlines()
    labels = next(line.split() for line in lines if "Xcm" in line)[1:]
    positions = {}
    for line in lines:
        fields = line.split()
        if len(fields) == len(labels) + 2 and fields[1].isdigit():
            for x, value in zip(labels, fields[2:], strict=True):
                positions[float(x), float(fields[0])] = float(value)
    assert len(positions) == result.dose.size == 2025
    for (i, j), value in np.ndenumerate(result.dose):
        assert value == positions[result.x[i], result.y[j]]


def _dose_at(x, y):
    """Dose for the synthetic exports, different at every point of their grids."""
    return 100 + 10 * x + y


@pytest.mark.parametrize(
    "x_values, y_values_from_top",
    [
        ([-1.0, -0.5, 0.0], [3.0, 2.0, 1.0, 0.0]),
        ([-1.0, -0.5, 0.0, 0.5], [2.0, 1.0, 0.0]),
        ([-1.0, -0.5, 0.0], [2.0, 1.0, 0.0]),
        ([0.0, -0.5, -1.0], [0.0, 1.0, 2.0]),
    ],
    ids=[
        "more-lines-than-columns",
        "more-columns-than-lines",
        "square",
        "both-reversed",
    ],
)
def test_read_mapcheck_dose_is_indexed_by_x_then_y(
    tmp_path, x_values, y_values_from_top
):
    """dose[i, j] is the dose at (x[i], y[j]), for square and non-square grids.

    The synthetic export has the layout of the Dose Interpolated table in the
    MapCHECK file read above: one line per y, from the largest y down, giving
    y, the row number and the dose in each x column, then the COL and Xcm
    lines. The grids are off-centre, with different spacings in x and y, and
    each point has a different dose, so a transposed, flipped or scrambled
    array cannot pass.
    """
    lines = ["Dose Interpolated", "Ycm\tROW"]
    for line_index, y in enumerate(y_values_from_top):
        row_number = len(y_values_from_top) - line_index
        doses = [f"{_dose_at(x, y):.3f}" for x in x_values]
        lines.append("\t".join([f"{y:.1f}", str(row_number), *doses]))
    columns = range(1, len(x_values) + 1)
    lines.append("\t".join(["", "COL", *(str(column) for column in columns)]))
    lines.append("\t".join(["", "Xcm", *(f"{x:.1f}" for x in x_values)]))
    file_path = tmp_path / "synthetic_mapcheck.txt"
    file_path.write_text("\n".join(lines) + "\n")

    result = read_mapcheck(file_path)

    y_reversed = y_values_from_top[::-1]
    np.testing.assert_array_equal(result.x, x_values)
    np.testing.assert_array_equal(result.y, y_reversed)
    expected = np.array([[_dose_at(x, y) for y in y_reversed] for x in x_values])
    np.testing.assert_allclose(result.dose, expected)

    # The top left dose is independent of the direction of each coordinate.
    assert result.dose[0, -1] == pytest.approx(
        _dose_at(x_values[0], y_values_from_top[0])
    )


@pytest.mark.parametrize(
    "doses_per_line",
    [[2, 4], [4, 2], [3, 3, 2], [3, 4, 2]],
    ids=["short-then-long", "long-then-short", "one-short", "short-and-long"],
)
def test_read_mapcheck_rejects_lines_without_one_dose_per_column(
    tmp_path, doses_per_line
):
    """A line with another number of doses than x columns is an error.

    Lines of two and four doses under three x columns fill the total of six
    doses of two lines, so the total alone cannot tell them from a rectangular
    table; reshaping them would carry the first dose of the second line into
    the first line.
    """
    x_values = [-2.0, -1.0, 0.0]
    lines = ["Dose Interpolated", "Ycm\tROW"]
    y_values = list(range(len(doses_per_line), 0, -1))
    for y, count in zip(y_values, doses_per_line):
        doses = [f"{20 + 10 * y + k:.1f}" for k in range(count)]
        lines.append("\t".join([f"{y:.1f}", str(y), *doses]))
    lines.append("\t".join(["", "COL", "1", "2", "3"]))
    lines.append("\t".join(["", "Xcm", *(f"{x:.1f}" for x in x_values)]))
    file_path = tmp_path / "ragged_mapcheck.txt"
    file_path.write_text("\n".join(lines) + "\n")

    with pytest.raises(ValueError, match="x columns"):
        read_mapcheck(file_path)


@pytest.mark.parametrize(
    "invalid", ["21\t\t23", "21\t22\t", "21\tbad\t23", "21\tNaN\t23", "21\t22\tinf"]
)
def test_missing_or_invalid_dose_never_drops_a_row(tmp_path, invalid):
    path = tmp_path / "incomplete.txt"
    path.write_text(
        "Dose Interpolated\nYcm\tROW\n2\t3\t11\t12\t13\n"
        f"1\t2\t{invalid}\n0\t1\t31\t32\t33\n\tCOL\t1\t2\t3\n\tXcm\t-2\t-1\t0\n"
    )
    with pytest.raises(ValueError, match="line 4"):
        read_mapcheck(path)


def test_mapcheck_centimetres_convert_to_mm_for_gamma(tmp_path):
    path = tmp_path / "rectangular.txt"
    path.write_text(
        "Dose Interpolated\nYcm\tROW\n1\t2\t91\t101\t111\n"
        "0\t1\t90\t100\t110\n\tCOL\t1\t2\t3\n\tXcm\t-1\t0\t1\n"
    )
    table = read_mapcheck(path)
    measured = pymedphys.Grid(table.dose, {"x": 10 * table.x, "y": 10 * table.y})
    reference = pymedphys.Grid(
        [[90, 100, 110], [91, 101, 111]], {"y": [0, 10], "x": [-10, 0, 10]}
    )
    result = pymedphys.gamma(reference, measured, 3, 2)
    assert result.counts.passed == result.counts.analysed == 6
    np.testing.assert_array_equal(result.values, np.zeros((2, 3)))


@pytest.mark.parametrize("row", ["1", "1\t", "1\tbad\t10", "\t1\t10"])
def test_invalid_coordinate_or_row_number_within_the_table(tmp_path, row):
    path = tmp_path / "incomplete.txt"
    path.write_text(
        f"Dose Interpolated\nYcm\tROW\n2\t2\t20\n{row}\n\tCOL\t1\n\tXcm\t0\n"
    )
    with pytest.raises(ValueError, match="line 4"):
        read_mapcheck(path)


@pytest.mark.parametrize("heading", ["", "Ycm\tROW\n"])
@pytest.mark.parametrize(
    "row",
    ["1\t\t10", "\t2\t10", "bad\t2\t10", "1\t2.5\t10", "1\t1\t10", "1\tCOL\t10", ""],
)
def test_do_not_silently_lose_measurements(tmp_path, heading, row):
    path = tmp_path / "incomplete.txt"
    path.write_text(
        f"Dose Interpolated\n{heading}2\t3\t20\n{row}\n0\t1\t0\n\tCOL\t1\n\tXcm\t0\n"
    )
    with pytest.raises(ValueError):
        read_mapcheck(path)


@pytest.mark.parametrize("marker", ["\tCOL\t1", "\tXcm\t4", "\tCOL\t1\n\tXcm\t4"])
def test_premature_footer_cannot_hide_rows(tmp_path, marker):
    path = tmp_path / "truncated.txt"
    path.write_text(
        f"Dose Interpolated\nYcm\tROW\n2\t3\t20\n1\t2\t10\n{marker}\n0\t1\t0\n"
        "\tCOL\t1\n\tXcm\t0\n12345\n"
    )
    with pytest.raises(ValueError):
        read_mapcheck(path)


def test_samples_after_x_coordinates_are_not_a_checksum(tmp_path):
    path = tmp_path / "extra.txt"
    path.write_text("Dose Interpolated\n1\t2\t10\n\tXcm\t0\n0\t1\t0\n")
    with pytest.raises(ValueError):
        read_mapcheck(path)
