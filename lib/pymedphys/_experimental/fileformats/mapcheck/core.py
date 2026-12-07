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
    Read native MapCheck data file and return dose array.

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
        | If a line of the table does not have one dose per x column. The
          coordinate pairing above holds for rectangular tables, so a line
          with a different number of doses is rejected instead of shifting
          values into the neighbouring line. Square and non-square tables
          are both read.
    """

    Mapcheck = namedtuple("Mapcheck", ["x", "y", "dose"])

    with open(file_name) as mapcheck_file:
        m_chk = "\n".join(mapcheck_file.readlines())
        m_chk = m_chk.split("Dose Interpolated")[-1]
        m_chk = m_chk.split("\n")[2:]

    temp = [r for r in csv.reader(m_chk, delimiter="\t") if "Xcm" in r]
    x_coord = np.array(temp[0][2:]).astype(float)
    y_coord, dose = np.array([]), np.array([])

    for line in csv.reader(m_chk, delimiter="\t"):
        if len(line) > 1:
            try:
                line = [float(r) for r in line]
            except ValueError:
                continue
            if len(line) - 2 != len(x_coord):
                raise ValueError(
                    f"The line for y = {line[0]} cm has {len(line) - 2} doses, "
                    f"but the table has {len(x_coord)} x columns."
                )
            y_coord = np.insert(y_coord, 0, line[0])
            dose = np.append(dose, line[2:])
    dose = np.array(dose).flatten().astype(float)
    # Each line of the table holds the doses at one y, one per x column, so
    # the lines form a (y, x) array. y_coord lists their y values in reverse
    # file order, so reverse the lines to match, then transpose to (x, y).
    dose = dose.reshape(len(y_coord), len(x_coord))[::-1].T
    return Mapcheck(x_coord, y_coord, dose)
