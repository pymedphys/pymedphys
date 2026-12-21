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


"""Build named grids for existing numerical fixtures defined on arrays."""

import pymedphys


def grid_from_arrays(coords, values):
    if not isinstance(coords, tuple):
        coords = (coords,)
    return pymedphys.Grid(
        values, {f"d{axis}": points for axis, points in enumerate(coords)}
    )


def gamma_from_arrays(
    reference_coords, reference, evaluation_coords, evaluation, *args, **kwargs
):
    return pymedphys.gamma(
        grid_from_arrays(reference_coords, reference),
        grid_from_arrays(evaluation_coords, evaluation),
        *args,
        **kwargs,
    )
