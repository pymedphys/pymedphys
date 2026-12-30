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

"""A grid that can show a wrong order, and an independent check of it.

The grid has a different length along every dimension, off-centre and
unevenly spaced coordinates, one dimension that descends, and values that
are a known function of the physical position. Every value differs, so no
flip or transpose preserves them, and the value at any index can be checked
against the coordinates that the grid itself reports for that index.
"""

from pymedphys._imports import numpy as np

import pymedphys

Z = np.array([-7.5, 2.5])
Y = np.array([40.0, 42.5, 46.0])
X = np.array([12.0, 9.0, 3.0, -6.0])


def physical(z, y, x):
    """The value at a physical position, the same however it is stored."""
    return 1000.0 * z + 10.0 * y + x


def stored_values():
    return physical(*np.meshgrid(Z, Y, X, indexing="ij"))


def make_grid(*, coordinate_system=None, cls=None):
    cls = pymedphys.Grid if cls is None else cls
    return cls(
        stored_values(),
        {"z": Z, "y": Y, "x": X},
        coordinate_system=coordinate_system,
    )


def expected_values(grid, function=physical):
    """The value at every index of a grid, from the coordinates it reports.

    The coordinates are matched to the function's arguments by name, so a
    grid whose values do not sit at the coordinates its names give fails.
    """
    mesh = np.meshgrid(*(grid.coords[name] for name in grid.dims), indexing="ij")
    return function(**dict(zip(grid.dims, mesh)))
