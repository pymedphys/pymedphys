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

"""A named gamma grid and the settings and provenance of its calculation."""

from __future__ import annotations

import functools
import importlib.metadata
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING, Literal, Self

from pymedphys._imports import numpy as np
from pymedphys._grid.grid import Grid
from pymedphys._grid.arrays import read_only_values
from pymedphys._grid.rearrangement import Rearrangement
from pymedphys._version import __version__

from .counts import GammaPassCounts, gamma_pass_counts

if TYPE_CHECKING:
    import numpy.typing as npt

_VERSIONED_PACKAGES = ("numpy", "scipy", "numba")


@dataclass(frozen=True, slots=True, kw_only=True)
class GammaSettings:
    """The criteria, normalisation, search settings, and sampling details for a result.

    The record holds plain values only, so ``dataclasses.asdict`` gives a
    dictionary that can be written as JSON. The memory budget controls how
    the search divides its work and is omitted. For random subsets, an
    integer seed is recorded when supplied. A supplied generator or NumPy's
    global random state is identified by source only.

    Parameters
    ----------
    eligible : int
        Number of eligible reference points in the whole calculation before
        random sampling.
    dose_criterion_percent : float
        The dose-difference criterion, in percent.
    distance_criterion_mm : float
        The distance-to-agreement criterion, in mm.
    normalisation : {"global", "local"}
        Whether the dose criterion is a percentage of ``normalisation_dose``
        or of each reference point's own dose.
    normalisation_dose : float
        The dose that 100% refers to, in the dose units of the input. It sets
        the lower dose cutoff for both kinds of normalisation.
    normalisation_dose_supplied : bool
        True if the caller passed the normalisation dose, and False if it was
        taken from the maximum reference dose.
    lower_dose_cutoff_percent : float
        The lower dose cutoff as passed, in percent of ``normalisation_dose``.
    lower_dose_cutoff : float
        The lower dose cutoff that was used, in the dose units of the input.
        This is the first float64 value at or above the exact percentage
        of the normalisation dose. Reference points below it were not analysed.
    exclude_nan_reference : bool
        Whether reference points with NaN dose were left out of the analysis.
    gamma_cap : float or None
        The largest gamma value reported, or None if values were not capped.
    skip_once_passed : bool
        Whether the search for a point stopped as soon as it passed. If so,
        the gamma values of passing points are upper bounds, not minima.
    random_subset : int or None
        The number of reference points that was asked for, or None if every
        eligible point was analysed.
    random_source : {"seed", "generator", "global"} or None
        Where the random subset came from: an integer seed, a
        ``numpy.random.Generator``, or NumPy's global random state. None if
        there was no random subset.
    random_seed : int or None
        The seed, when ``random_source`` is ``"seed"``.
    method : str
        The calculation method.
    search_step_fraction : float or None
        The search step as a fraction of the distance criterion. None for a
        method that has no search step.
    interpolator : str or None
        The interpolator that was used. None for a method that has none.
    """

    eligible: int
    dose_criterion_percent: float
    distance_criterion_mm: float
    normalisation: Literal["global", "local"]
    normalisation_dose: float
    normalisation_dose_supplied: bool
    lower_dose_cutoff_percent: float
    lower_dose_cutoff: float
    exclude_nan_reference: bool
    gamma_cap: float | None
    skip_once_passed: bool
    random_subset: int | None
    random_source: Literal["seed", "generator", "global"] | None
    random_seed: int | None
    method: str
    search_step_fraction: float | None
    interpolator: str | None


@dataclass(frozen=True, slots=True, kw_only=True, eq=False)
class GammaProvenance:
    """What produced a gamma result.

    Parameters
    ----------
    versions : Mapping[str, str]
        The installed version of each package the calculation depends on,
        by package name. It is read-only.
    """

    versions: Mapping[str, str]

    def __post_init__(self) -> None:
        object.__setattr__(self, "versions", MappingProxyType(dict(self.versions)))

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, GammaProvenance):
            return NotImplemented
        return self.versions == other.versions

    # Equal mappings can list their items in different orders, so hash them
    # without order.
    def __hash__(self) -> int:
        return hash(frozenset(self.versions.items()))

    # A read-only mapping view cannot be pickled or copied, so rebuild from a
    # plain dictionary.
    def __reduce__(self):
        return _rebuild_provenance, (dict(self.versions),)


def _rebuild_provenance(versions: dict[str, str]) -> GammaProvenance:
    return GammaProvenance(versions=versions)


@functools.cache
def current_provenance() -> GammaProvenance:
    """The provenance of a calculation made in this process.

    Reading the installed versions takes longer than a small gamma
    calculation, and they do not change while a process runs, so they are
    read once. The provenance cannot be changed, so results share it.
    """
    versions = {"pymedphys": __version__}
    for package in _VERSIONED_PACKAGES:
        try:
            versions[package] = importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:
            continue

    return GammaProvenance(versions=versions)


class GammaGrid(Grid):
    """Gamma values on the reference grid for one pair of criteria.

    Created by :func:`pymedphys.gamma`. The values are an independent
    read-only result. Counts describe the values held by this grid. Settings
    and provenance describe the full calculation. Direct construction
    copies unmasked, non-negative real values, with NaN for unanalysed
    points. The caller supplies the original settings and provenance.
    Use a plain Grid for derived values without that calculation record.
    """

    __slots__ = ("_settings", "_provenance")
    _settings: GammaSettings
    _provenance: GammaProvenance

    def __init__(
        self,
        values: npt.NDArray,
        coords: Mapping[str, npt.NDArray],
        *,
        coordinate_system: str | None,
        settings: GammaSettings,
        provenance: GammaProvenance,
    ) -> None:
        checked = read_only_values(values)
        if checked.dtype.kind not in "iuf" or np.any(checked < 0):
            raise ValueError("Gamma values must be non-negative real numbers or NaN.")
        if not isinstance(settings, GammaSettings) or not isinstance(
            provenance, GammaProvenance
        ):
            raise TypeError(
                "Supply GammaSettings and GammaProvenance for this calculation."
            )
        owned_values = np.array(checked, copy=True, order="C")
        owned_values.flags.writeable = False
        super().__init__(owned_values, coords, coordinate_system=coordinate_system)
        self.__setstate__((settings, provenance))

    @property
    def settings(self) -> GammaSettings:
        """The settings and eligible point count of the full calculation."""
        return self._settings

    @property
    def provenance(self) -> GammaProvenance:
        """Versions of the packages used to run the calculation."""
        return self._provenance

    @property
    def counts(self) -> GammaPassCounts:
        """Count passing and analysed points on this selection in one pass."""
        return gamma_pass_counts(self.values)

    @property
    def passed(self) -> int:
        """Number of values on this grid with gamma at most 1."""
        return self.counts.passed

    @property
    def analysed(self) -> int:
        """Number of analysed reference points on this grid."""
        return self.counts.analysed

    @property
    def percent_passed(self) -> float:
        """Percentage of analysed points passing, from 0 to 100.

        Raises
        ------
        ValueError
            If no point was analysed.
        """
        return self.counts.percent_passed

    def _statistic_caution(self) -> str:
        reasons = []
        if self.settings.skip_once_passed and np.any(self.values < 1):
            reasons.append("skip_once_passed gives upper bounds for passing points")
        cap = self.settings.gamma_cap
        if cap is not None and np.any(self.values == cap):
            reasons.append("gamma_cap may have clipped values")
        if not reasons:
            return ""
        return (
            "Statistics describe reported gamma values. " + " and ".join(reasons) + "."
        )

    def _derive(self, rearrangement: Rearrangement) -> Self:
        derived = super()._derive(rearrangement)
        derived.__setstate__((self.settings, self.provenance))
        return derived

    def __reduce__(self):
        return (*super().__reduce__(), (self.settings, self.provenance))

    def __setstate__(self, state: tuple[GammaSettings, GammaProvenance]) -> None:
        settings, provenance = state
        object.__setattr__(self, "_settings", settings)
        object.__setattr__(self, "_provenance", provenance)

    def __repr__(self) -> str:
        counts = self.counts
        if counts.analysed:
            summary = (
                f"{counts.percent_passed:.1f}% passed "
                f"({counts.passed} of {counts.analysed} analysed)"
            )
        else:
            summary = "no points analysed"

        settings = self.settings
        return (
            f"<GammaGrid {summary}; {settings.dose_criterion_percent:g}%/"
            f"{settings.distance_criterion_mm:g} mm, {settings.normalisation} "
            f"normalisation, {settings.lower_dose_cutoff_percent:g}% cutoff>"
        )
