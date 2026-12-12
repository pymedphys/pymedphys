# Copyright (C) 2026 Matthew Jennings
# Copyright (C) 2015 Simon Biggs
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
import warnings

from pymedphys._imports import numpy as np

# Frames in the gamma package are skipped when a warning is attributed, so
# that it names the line that called pymedphys.gamma.
_GAMMA_PACKAGE = os.path.join(os.path.dirname(os.path.dirname(__file__)), "")


def warn_caller(message: str) -> None:
    """Warn the user, naming the line of their code that called gamma."""
    warnings.warn(message, UserWarning, skip_file_prefixes=(_GAMMA_PACKAGE,))


def run_input_checks(
    reference_coords, reference_values, evaluation_coords, evaluation_values
):
    """Check coordinate lengths against both dose arrays.

    Returns the reference and evaluation coordinates as tuples.
    """

    if not isinstance(evaluation_coords, tuple) or not isinstance(
        reference_coords, tuple
    ):
        if isinstance(evaluation_coords, np.ndarray) and isinstance(
            reference_coords, np.ndarray
        ):
            if (
                len(np.shape(evaluation_coords)) == 1
                and len(np.shape(reference_coords)) == 1
            ):
                evaluation_coords = (evaluation_coords,)
                reference_coords = (reference_coords,)

            else:
                raise ValueError(
                    "reference_coords and evaluation_coords may be single NumPy "
                    "arrays only for one-dimensional doses, where each is a "
                    "1D array. Otherwise pass a tuple of 1D arrays."
                )
        else:
            raise ValueError(
                "reference_coords and evaluation_coords must each be a tuple with "
                "one 1D array of coordinates for each dimension of the dose, "
                "in the order of its dimensions. For one-dimensional doses a "
                "single 1D NumPy array is also accepted for each."
            )

    reference_coords_shape = tuple(len(item) for item in reference_coords)
    if reference_coords_shape != np.shape(reference_values):
        raise ValueError(
            "Length of items in reference_coords ({}) does not match the "
            "shape of reference_values ({})".format(
                reference_coords_shape, np.shape(reference_values)
            )
        )

    evaluation_coords_shape = tuple(len(item) for item in evaluation_coords)
    if evaluation_coords_shape != np.shape(evaluation_values):
        raise ValueError(
            "Length of items in evaluation_coords does not match the "
            "shape of evaluation_values"
        )

    if not (
        len(np.shape(evaluation_values))
        == len(np.shape(reference_values))
        == len(evaluation_coords)
        == len(reference_coords)
    ):
        raise ValueError("The dimensions of the input data do not match")

    return reference_coords, evaluation_coords
