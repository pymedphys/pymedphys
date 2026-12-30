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

"""Preserve constant regions when evaluating gamma with SciPy."""

from itertools import product

from pymedphys._imports import numpy as np
from pymedphys._imports import scipy

from pymedphys._grid.operations import _brackets


def _has_flat_edges(dose):
    """A non-zero constant cell or face needs at least one equal edge."""
    for axis in range(dose.ndim):
        planes = np.moveaxis(dose, axis, 0)
        if np.any((planes[:-1] == planes[1:]) & (planes[:-1] != 0)):
            return True
    return False


def regular_grid_interpolator(coords, dose):
    """Prepare one interpolator for all the shells and chunks in a search."""
    # SciPy selects its faster 2D kernel only for writable inputs.
    # Give every layout the same path without changing the caller's flags.
    if dose.ndim == 2 and not dose.flags.writeable:
        dose = dose.copy()
    interpolator = scipy.interpolate.RegularGridInterpolator(
        coords,
        dose,
        bounds_error=False,
        fill_value=np.inf,
    )

    if not _has_flat_edges(dose):
        return interpolator

    constant = np.all(dose == dose.flat[0])

    def evaluate(points):
        result = interpolator(points)
        # Preserve SciPy's fill outside the grid. A constant field needs
        # no cell lookup, even when a shell crosses a boundary.
        inside = np.ones(result.shape, dtype=bool)
        for i, vector in enumerate(coords):
            inside &= (vector[0] <= points[..., i]) & (points[..., i] <= vector[-1])
        if constant:
            result[inside] = dose.flat[0]
            return result
        return _restore_constants(coords, dose, points, result, inside)

    return evaluate


def _restore_constants(coords, dose, all_points, result, inside):
    # The weighted sum of identical samples can differ from the stored
    # value by an ulp. Restore the value only when *all* corners with
    # positive weight agree, including on an exact plane, edge, or node.
    brackets = [_brackets(v, all_points[..., i][inside]) for i, v in enumerate(coords)]
    corners = product(*brackets)
    first = dose[next(corners)]
    flat = np.ones(first.shape, dtype=bool)
    for index in corners:
        flat &= dose[index] == first
        if not flat.any():
            return result
    result[inside] = np.where(flat, first, result[inside])
    return result
