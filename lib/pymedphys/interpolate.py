# Copyright (C) 2024, 2026 Matthew Jennings

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Linear interpolation on one-, two-, and three-dimensional arrays.

Pass coordinate vectors in the order of the array dimensions. For example,
a field indexed ``[y, x]`` has one row per ``y`` and one column per ``x``.

>>> import numpy as np
>>> from pymedphys.interpolate import interp
>>> y = np.array([-2.0, 2.0])
>>> x = np.array([1.0, 3.0, 5.0])
>>> values = 10 * y[:, None] + x[None, :]
>>> values.shape
(2, 3)

For two individual points, give one ``(y, x)`` pair per row.

>>> points = np.array([[0.0, 2.0], [1.0, 4.0]])
>>> interp(coords_known=(y, x), values=values, points_interp=points).tolist()
[2.0, 14.0]

For every combination of two ``y`` and three ``x`` coordinates, give a
vector for each dimension. Use ``keep_dims=True`` to keep the rows and
columns. The default returns a flat array.

>>> queries = (np.array([0.0, 1.0]), np.array([2.0, 3.0, 4.0]))
>>> interp((y, x), values, coords_interp=queries, keep_dims=True).tolist()
[[2.0, 3.0, 4.0], [12.0, 13.0, 14.0]]
"""

# pylint: disable=unused-import
# ruff: noqa: F401
from ._interp.interp import (
    interp,
    interp_linear_1d,
    interp_linear_2d,
    interp_linear_3d,
    plot_interp_comparison_heatmap,
)
