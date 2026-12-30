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
from typing import TYPE_CHECKING

from pymedphys._imports import numpy as np

if TYPE_CHECKING:
    import numpy.typing as npt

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


def dose_as_float64(
    dose: "npt.ArrayLike", name: str, *, copy: bool
) -> "npt.NDArray[np.float64]":
    """``dose`` as a float64 array, refusing anything but real numbers.

    Gamma is calculated in float64 whatever the dtype a dose is stored in, so
    a result equals the result for the same values cast to float64. The cast
    is exact for bool, float16, float32, and integers up to ``2**53`` in
    magnitude. Extended precision is rounded, and a value too large to round
    to a finite float64 becomes infinite, which :func:`check_finite_doses`
    then refuses where it is not masked, and where it is positive under the
    reference's mask. ``copy=True`` always returns a new array.

    A masked array stays masked, so that the finite checks and the default
    normalisation dose honour its mask as they did before the cast, apart
    from positive infinity in the reference. Only the dtype changes here.
    """
    array = dose if isinstance(dose, np.ma.MaskedArray) else np.asarray(dose)
    masked = isinstance(array, np.ma.MaskedArray)
    if array.dtype.kind not in "biuf":
        raise TypeError(
            f"{name} must hold real numbers (bool, integer, or floating point), "
            f"but its dtype is {array.dtype}."
        )

    # Rounding is the cast's purpose, whatever the caller's error settings:
    # an overflow becomes an infinite dose, which the finite checks report,
    # and an underflow is rounding below float64's normal range.
    with np.errstate(over="ignore", under="ignore"):
        if masked:
            return np.ma.array(array, dtype=np.float64, copy=copy)
        if copy:
            return np.array(array, dtype=np.float64)
        return np.asarray(array, dtype=np.float64)


def check_finite_doses(reference_values, evaluation_values, exclude_nan_reference):
    """Reject doses gamma cannot use, saying how to express the intent."""
    # The search compares the values under a mask with the cutoff too, and
    # positive infinity is above every cutoff, so it would be eligible for
    # analysis and gamma could not be found for it. Negative infinity is
    # never eligible.
    if np.any(np.isinf(reference_values)) or (
        isinstance(reference_values, np.ma.MaskedArray)
        and np.any(np.isposinf(np.ma.getdata(reference_values)))
    ):
        raise ValueError(
            "reference.values must be finite. The grid contains infinite values."
        )

    if not exclude_nan_reference and np.any(np.isnan(reference_values)):
        raise ValueError(
            "reference.values must be finite. The grid contains NaN values. To leave "
            "those reference points out of the analysis, pass "
            "exclude_nan_reference=True; they are then reported as NaN."
        )

    if np.all(np.isnan(reference_values)):
        raise ValueError("There are no finite samples in reference.values to analyse.")

    if not np.all(np.isfinite(evaluation_values)):
        raise ValueError(
            "evaluation.values must be finite. The grid contains NaN or infinite "
            "values. Gamma searches the evaluation dose between grid points, "
            "so it cannot skip missing values. Crop the evaluation grid to "
            "the region with valid dose. If the missing values are "
            "unmeasured points, use the measurement as the reference instead, "
            "with exclude_nan_reference=True."
        )
