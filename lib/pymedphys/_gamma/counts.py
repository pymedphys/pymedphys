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

"""Count the analysed reference points of a gamma array, and those that pass.

This is the one place that decides which gamma values count as analysed and
which as passing, so that a percentage always agrees with its counts.
"""

from __future__ import annotations

import numbers
from collections.abc import Mapping
from dataclasses import dataclass

from pymedphys._imports import numpy as np

from pymedphys._grid.grid import Grid

RESULT_IS_NOT_AN_ARRAY = (
    "Pass result.values for the gamma values of a grid. A GammaGrid also "
    "reports its passed and analysed counts and percent_passed."
)

_NO_ANALYSED_POINTS = (
    "No reference point was analysed, so there is no percentage passed. Every "
    "gamma value is NaN or masked; check the lower dose cutoff, random_subset, "
    "and any mask."
)


@dataclass(frozen=True, slots=True)
class GammaPassCounts:
    """How many reference points were analysed, and how many of them passed.

    Parameters
    ----------
    passed : int
        The number of analysed points whose gamma is at most 1.
    analysed : int
        The number of points that have a gamma value. Points whose gamma is
        NaN or masked were not analysed.

    Raises
    ------
    TypeError
        If either count is not an integer.
    ValueError
        If a count is negative, or ``passed`` is greater than ``analysed``.
    """

    passed: int
    analysed: int

    def __post_init__(self) -> None:
        for name in ("passed", "analysed"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, numbers.Integral):
                raise TypeError(f"{name} must be an integer, not {value!r}.")
        if not 0 <= self.passed <= self.analysed:
            raise ValueError(
                "Counts must satisfy 0 <= passed <= analysed, but passed is "
                f"{self.passed} and analysed is {self.analysed}."
            )

    @property
    def percent_passed(self) -> float:
        """The percentage of analysed points that passed, from 0 to 100.

        Raises
        ------
        ValueError
            If no point was analysed, so that there is no percentage.
        """
        if self.analysed == 0:
            raise ValueError(_NO_ANALYSED_POINTS)

        # Python integers, because 100 times a NumPy integer count can
        # overflow its fixed width.
        return 100 * int(self.passed) / int(self.analysed)


def _preserve_masks(values, ancestors=()):
    """Stack from the inside out before NumPy can discard an inner mask."""
    if isinstance(values, Grid):
        raise TypeError(RESULT_IS_NOT_AN_ARRAY)
    if isinstance(values, Mapping):
        raise TypeError(
            "gamma is a mapping, not an array of gamma values. Pass one array "
            "at a time, for example each of its values."
        )
    # NumPy also treats objects with just len and indexed access as
    # sequences. Read each row once, leaving array providers and scalar
    # values in their original precision.
    if isinstance(values, (str, bytes, memoryview)) or hasattr(values, "__array__"):
        return values
    if not (hasattr(values, "__len__") and hasattr(values, "__getitem__")):
        return values
    if id(values) in ancestors:
        raise ValueError("A gamma sequence cannot contain itself.")
    ancestors = (*ancestors, id(values))
    parts = [_preserve_masks(values[i], ancestors) for i in range(len(values))]
    if any(np.ma.isMaskedArray(item) for item in parts):
        return np.ma.stack(parts)
    return parts


def gamma_pass_counts(gamma) -> GammaPassCounts:
    """Count the analysed reference points of a gamma array and those that pass.

    A point passes when its gamma is at most 1. NaN marks reference points
    that :func:`pymedphys.gamma` did not analyse (below the lower dose
    cutoff, not selected by ``random_subset``, or with NaN dose left out by
    ``exclude_nan_reference``), so they are left out of both counts, as are
    the masked values of a masked array, including arrays nested in lists
    and tuples. Positive infinity is an analysed point that fails.

    Every NaN is taken to mark a point that was not analysed. Gamma from other
    software, or from :func:`pymedphys.gamma` before version 0.42.0, can also
    be NaN at analysed points, which would then be left out. Recalculate such
    gamma with this version of :func:`pymedphys.gamma` first.

    Parameters
    ----------
    gamma : array_like
        Gamma values of any shape, such as the ``values`` array of a result
        from :func:`pymedphys.gamma`, or any part of it, such as the points
        within a region of interest.

    Returns
    -------
    GammaPassCounts
        The numbers of passing and analysed points. Both are zero when no
        point was analysed.

    Raises
    ------
    TypeError
        If ``gamma`` is a result from :func:`pymedphys.gamma`, or several of
        them, rather than an array. A result carries its own counts. Also if
        ``gamma`` is a mapping.
    ValueError
        If any gamma value is negative.

    See Also
    --------
    pymedphys.gamma_percent_passed : The percentage alone.
    """
    # Masked values, like NaN, were not analysed.
    # Compare in the supplied precision. Narrowing longdouble to float64
    # can turn the next value above one into a pass.
    array = np.ma.asarray(_preserve_masks(gamma))
    if array.dtype.kind not in "biuf":
        raise TypeError("Gamma values must be real numbers.")
    unmasked = array.compressed()
    analysed_gamma = unmasked[~np.isnan(unmasked)]

    negative = np.count_nonzero(analysed_gamma < 0)
    if negative:
        raise ValueError(
            f"Gamma cannot be negative, but {negative} of the values are. "
            "Check that the input is a gamma array."
        )

    return GammaPassCounts(
        passed=int(np.count_nonzero(analysed_gamma <= 1)),
        analysed=int(analysed_gamma.size),
    )


def gamma_percent_passed(gamma) -> float:
    """The percentage of analysed reference points that pass gamma.

    This is :func:`pymedphys.gamma_pass_counts` reduced to one number: the
    passing points as a percentage of the analysed points, from 0 to 100. A
    percentage does not say how many points it rests on, so report the counts
    with it wherever the number of analysed points could be small.

    Parameters
    ----------
    gamma : array_like
        Gamma values of any shape, such as the ``values`` array of a result
        from :func:`pymedphys.gamma`, or any part of it.

    Returns
    -------
    float
        The percentage of analysed points whose gamma is at most 1.

    Raises
    ------
    TypeError
        If ``gamma`` is a result from :func:`pymedphys.gamma`, or several of
        them, rather than an array, or is a mapping.
    ValueError
        If no reference point was analysed, so every value is NaN or masked,
        or if any gamma value is negative.

    See Also
    --------
    pymedphys.gamma_pass_counts : The counts behind the percentage.
    """
    return gamma_pass_counts(gamma).percent_passed
