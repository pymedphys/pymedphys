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

import csv
from collections import namedtuple

from pymedphys._imports import numpy as np


def read_mapcheck_txt(file_name):
    """
    Read the last Dose Interpolated table of a Sun Nuclear MapCHECK export.

    Doses retain their file units. Before gamma comparison, verify the
    calibration and phantom alignment and convert coordinates to millimetres.
    For example, use ``pymedphys.Grid(result.dose, {"x": 10 * result.x,
    "y": 10 * result.y})`` for a comparison in the same phantom coordinates.

    Parameters
    ----------
    file_name : string
        | file name of MapCheck file including path

    Returns
    -------
    MapCheck : named tuple
        | MapCheck.x = np.array, float x-coords in cm, one per column of
          the Dose Interpolated table, in file order
        | MapCheck.y = np.array, float y-coords in cm, one per line of the
          table, in reverse file order (ascending when the file lists the
          largest y first)
        | MapCheck.dose = np.array (x,y), float dose with shape
          (len(x), len(y)): dose[i, j] is the dose at (x[i], y[j]). To plot
          it with x across and y up, use for example
          ``plt.pcolormesh(x, y, dose.T, shading="nearest")``.

    Raises
    ------
    ValueError
        | If the table is missing, a coordinate is invalid, or a line does
          not have one finite numeric dose per x column. The
          row numbers must be consecutive integers. The
          coordinate pairing above holds for rectangular tables, so a line
          with a different number of doses is rejected instead of shifting
          values into the neighbouring line. Square and non-square tables
          are both read.
    """

    Mapcheck = namedtuple("Mapcheck", ["x", "y", "dose"])

    with open(file_name, newline="") as stream:
        lines = stream.read().splitlines()

    # Work only within the final table. Earlier numeric calibration records
    # and labelled footers are not dose samples. Preserve empty fields.
    starts = [i for i, line in enumerate(lines) if "Dose Interpolated" in line]
    if not starts:
        raise ValueError("No Dose Interpolated table found.")
    start = starts[-1] + 1
    rows = list(csv.reader(lines[start:], delimiter="\t"))
    positions = [i for i, row in enumerate(rows) if row[:2] == ["", "Xcm"]]
    if len(positions) != 1:
        raise ValueError("Expected exactly one Xcm row in Dose Interpolated table.")
    end = positions[0]
    x_row = rows[end]
    # A premature footer must never hide later samples. Some instruments
    # append a single checksum field after the coordinates.
    columns = [i for i, row in enumerate(rows) if row[:2] == ["", "COL"]]
    if columns and columns != [end - 1]:
        raise ValueError("Expected a single COL row immediately before Xcm.")
    if any(len(row) > 1 for row in rows[end + 1 :]):
        raise ValueError("Unexpected record after Xcm coordinates.")
    if len(x_row) <= 2:
        raise ValueError("Missing Xcm coordinates in Dose Interpolated table.")
    try:
        x_coord = np.asarray(x_row[2:], dtype=float)
    except ValueError:
        raise ValueError("Expected numeric Xcm coordinates.") from None
    if not np.isfinite(x_coord).all():
        raise ValueError("Expected finite Xcm coordinates.")

    y_coord = []
    doses = []
    in_table = False
    row_numbers = []
    for number, row in enumerate(rows, start=start + 1):
        if row[:2] == ["Ycm", "ROW"] and not in_table:
            in_table = True
            continue
        if row[:2] in (["", "COL"], ["", "Xcm"]):
            break
        if not in_table and not row:
            continue
        try:
            y = float(row[0])
            row_index = int(row[1])
        except (ValueError, IndexError):
            raise ValueError(
                f"Invalid coordinate or row number on line {number}."
            ) from None
        # Some files omit the heading. Once a row starts, never skip a
        # damaged record or bridge a gap between two row numbers.
        in_table = True
        if not np.isfinite(y):
            raise ValueError(f"Invalid coordinate or row number on line {number}.")
        row_numbers.append(row_index)
        if len(row) - 2 != len(x_coord):
            raise ValueError(
                f"Dose count on line {number} differs from the number of x columns."
            )
        try:
            values = np.asarray(row[2:], dtype=float)
        except ValueError:
            raise ValueError(f"Missing or non-numeric dose on line {number}.") from None
        if not np.isfinite(values).all():
            raise ValueError(f"Non-finite dose on line {number}.")
        y_coord.append(y)
        doses.append(values)

    if not doses:
        raise ValueError("No dose rows in Dose Interpolated table.")
    if len(row_numbers) > 1:
        step = row_numbers[1] - row_numbers[0]
        if abs(step) != 1 or any(
            value != row_numbers[0] + i * step for i, value in enumerate(row_numbers)
        ):
            raise ValueError("Expected consecutive MapCHECK row numbers.")
    if len(set(y_coord)) != len(y_coord) or len(set(x_coord)) != len(x_coord):
        raise ValueError("Expected distinct MapCHECK coordinates on each axis.")
    # File rows vary in y, columns in x. Reverse the rows together with
    # their coordinates before returning the released [x, y] array layout.
    return Mapcheck(x_coord, np.asarray(y_coord)[::-1], np.asarray(doses)[::-1].T)
