# Copyright (C) 2026 Matthew Jennings
# Copyright (C) 2015-2018 Simon Biggs
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Compare two dose grids with the gamma index, and return results."""

from __future__ import annotations

import functools
import itertools
import numbers
from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, Literal, ParamSpec, TypeVar, overload

from pymedphys._imports import numpy as np

from pymedphys._dicom.dose import DoseGrid, check_dose_compatibility
from pymedphys._grid.grid import Grid
from pymedphys._grid.reductions import canonical_order

from .implementation import shell
from .result import GammaGrid, GammaSettings, current_provenance
from .utilities import warn_caller

if TYPE_CHECKING:
    import numpy.typing as npt

    _Criteria = Sequence[float] | npt.NDArray

_INTERPOLATORS = ("pymedphys", "scipy")


def _boolean(value, name: str) -> bool:
    if not isinstance(value, (bool, np.bool_)):
        raise TypeError(f"{name} must be a Boolean.")
    return bool(value)


def _real_number(value, name: str) -> float:
    if isinstance(value, (bool, np.timedelta64)) or not isinstance(value, numbers.Real):
        raise TypeError(f"{name} must be a number, not {value!r}.")

    return float(value)


def _whole_number(value, name: str) -> int:
    if isinstance(value, (bool, np.timedelta64)) or not isinstance(
        value, numbers.Integral
    ):
        raise TypeError(f"{name} must be a whole number, not {value!r}.")

    return int(value)


def _criteria(value, name: str) -> tuple[tuple[float, ...], bool]:
    """The criteria as floats, and whether they were given as a list."""
    # NumPy otherwise discards a mask and can turn a Boolean into 0 or 1.
    items = value if isinstance(value, (list, tuple)) else (value,)
    if any(
        np.ma.isMaskedArray(item)
        or isinstance(item, (bool, np.bool_))
        or (isinstance(item, np.ndarray) and item.dtype.kind == "b")
        for item in items
    ):
        raise TypeError(f"{name} needs unmasked numbers without Boolean flags.")
    array = np.asarray(value)
    if array.dtype.kind not in "iuf":
        raise TypeError(f"{name} must be a number or a list of numbers, not {value!r}.")
    if array.ndim > 1:
        raise ValueError(f"{name} must be a number or a one-dimensional list.")

    values = tuple(float(item) for item in np.atleast_1d(array))
    if not values:
        raise ValueError(f"{name} is an empty list; give at least one value.")
    for item in values:
        if not (np.isfinite(item) and item > 0):
            raise ValueError(
                f"{name} must be finite and greater than zero, but got {item}."
            )
    if len(set(values)) != len(values):
        raise ValueError(f"{name} lists a value more than once: {list(values)}.")

    return values, array.ndim == 1


def _random_record(random_subset, random_state):
    """Check the sampling options and describe where the subset comes from."""
    if random_subset is not None:
        random_subset = _whole_number(random_subset, "random_subset")
        if random_subset < 0:
            raise ValueError(
                f"random_subset must not be negative, but got {random_subset}."
            )

    is_generator = isinstance(random_state, np.random.Generator)
    seed = None
    if random_state is not None and not is_generator:
        if isinstance(random_state, (bool, np.timedelta64)) or not isinstance(
            random_state, numbers.Integral
        ):
            raise TypeError(
                "random_state must be a whole-number seed or a "
                f"numpy.random.Generator, not {random_state!r}."
            )
        seed = int(random_state)
        if seed < 0:
            raise ValueError(f"random_state must not be negative, but got {seed}.")

    if random_subset is None:
        return None, None, None
    if random_state is None:
        return random_subset, "global", None
    if is_generator:
        return random_subset, "generator", None

    return random_subset, "seed", seed


_GRID_CALL = (
    "gamma takes two Grid objects. Use "
    "pymedphys.gamma(reference, evaluation, dose_criterion_percent, "
    "distance_criterion_mm)."
)
_LEGACY_INPUTS = {
    "axes_reference",
    "dose_reference",
    "axes_evaluation",
    "dose_evaluation",
}
_LEGACY_OPTIONS = {
    "dose_percent_threshold": "Use dose_criterion_percent instead of dose_percent_threshold.",
    "distance_mm_threshold": "Use distance_criterion_mm instead of distance_mm_threshold.",
    "lower_percent_dose_cutoff": "Use lower_dose_cutoff_percent instead of lower_percent_dose_cutoff.",
    "local_gamma": 'Replace local_gamma with normalisation="local" for True or "global" for False.',
    "global_normalisation": "Use normalisation_dose instead of global_normalisation.",
    "interp_fraction": "Use search_step_fraction = 1 / interp_fraction (10 becomes 0.1).",
    "interp_algo": "Use interpolator instead of interp_algo.",
    "max_gamma": "Use gamma_cap instead of max_gamma.",
    "ram_available": "Use memory_budget_bytes instead of ram_available.",
    "quiet": "Remove quiet and configure logging to control progress messages.",
}


def legacy_option_hint(key: str) -> str | None:
    """Explain a removed gamma setting without translating its value."""
    return _LEGACY_OPTIONS.get(key)


_Parameters = ParamSpec("_Parameters")
_Result = TypeVar("_Result")


def _explain_old_call(
    function: Callable[_Parameters, _Result],
) -> Callable[_Parameters, _Result]:
    @functools.wraps(function)
    def wrapped(*args: _Parameters.args, **kwargs: _Parameters.kwargs) -> _Result:
        if len(args) > 4 or _LEGACY_INPUTS.intersection(kwargs):
            raise TypeError(_GRID_CALL)
        for key in kwargs:
            hint = legacy_option_hint(key)
            if hint:
                raise TypeError(f"{_GRID_CALL} {hint}")
        return function(*args, **kwargs)

    return wrapped


def _working_dimensions(reference: Grid, evaluation: Grid) -> tuple[str, ...]:
    if not isinstance(reference, Grid) or not isinstance(evaluation, Grid):
        raise TypeError(_GRID_CALL)
    if isinstance(reference, DoseGrid) and isinstance(evaluation, DoseGrid):
        check_dose_compatibility(reference, evaluation)
    names = set(reference.dims).union(reference.fixed_coords)
    other_names = set(evaluation.dims).union(evaluation.fixed_coords)
    if not 1 <= len(names) <= 3:
        raise ValueError("Gamma requires one, two or three dimensions.")
    if names != other_names:
        raise ValueError(
            "Gamma grids must have the same dimension names. "
            f"Got {sorted(names)} and {sorted(other_names)} including fixed coordinates."
        )
    if reference.coordinate_system != evaluation.coordinate_system:
        raise ValueError(
            "Gamma grids must state the same coordinate system or both leave it "
            f"unset. Got {reference.coordinate_system!r} and "
            f"{evaluation.coordinate_system!r}."
        )

    return canonical_order(names)


def _full_coords(grid: Grid):
    """Treat a fixed position as a one-point dimension for the search."""
    return {
        **grid.coords,
        **{name: np.array([point]) for name, point in grid.fixed_coords.items()},
    }


def _working_arrays(grid: Grid, dims: tuple[str, ...]):
    """Put coordinate vectors and samples in ascending working order."""
    coords = _full_coords(grid)
    selection = tuple(
        slice(None, None, -1) if coords[name][0] > coords[name][-1] else slice(None)
        for name in dims
    )
    layout = tuple(coords)
    values = grid.values.reshape(tuple(len(points) for points in coords.values()))
    order = tuple(layout.index(name) for name in dims)
    return (
        tuple(coords[name][index] for name, index in zip(dims, selection, strict=True)),
        values.transpose(order)[selection],
        selection,
    )


@overload
def gamma(
    reference: Grid,
    evaluation: Grid,
    dose_criterion_percent: float,
    distance_criterion_mm: float,
    *,
    lower_dose_cutoff_percent: float = 20.0,
    normalisation: Literal["global", "local"] = "global",
    normalisation_dose: float | None = None,
    gamma_cap: float | None = None,
    skip_once_passed: bool = False,
    random_subset: int | None = None,
    random_state: int | np.random.Generator | None = None,
    exclude_nan_reference: bool = False,
    search_step_fraction: float | None = None,
    interpolator: Literal["pymedphys", "scipy"] | None = None,
    memory_budget_bytes: int | None = None,
) -> GammaGrid: ...


@overload
def gamma(
    reference: Grid,
    evaluation: Grid,
    dose_criterion_percent: _Criteria,
    distance_criterion_mm: float | _Criteria,
    *,
    lower_dose_cutoff_percent: float = 20.0,
    normalisation: Literal["global", "local"] = "global",
    normalisation_dose: float | None = None,
    gamma_cap: float | None = None,
    skip_once_passed: bool = False,
    random_subset: int | None = None,
    random_state: int | np.random.Generator | None = None,
    exclude_nan_reference: bool = False,
    search_step_fraction: float | None = None,
    interpolator: Literal["pymedphys", "scipy"] | None = None,
    memory_budget_bytes: int | None = None,
) -> tuple[GammaGrid, ...]: ...


@overload
def gamma(
    reference: Grid,
    evaluation: Grid,
    dose_criterion_percent: float,
    distance_criterion_mm: _Criteria,
    *,
    lower_dose_cutoff_percent: float = 20.0,
    normalisation: Literal["global", "local"] = "global",
    normalisation_dose: float | None = None,
    gamma_cap: float | None = None,
    skip_once_passed: bool = False,
    random_subset: int | None = None,
    random_state: int | np.random.Generator | None = None,
    exclude_nan_reference: bool = False,
    search_step_fraction: float | None = None,
    interpolator: Literal["pymedphys", "scipy"] | None = None,
    memory_budget_bytes: int | None = None,
) -> tuple[GammaGrid, ...]: ...


@_explain_old_call
def gamma(
    reference: Grid,
    evaluation: Grid,
    dose_criterion_percent,
    distance_criterion_mm,
    *,
    lower_dose_cutoff_percent=20.0,
    normalisation="global",
    normalisation_dose=None,
    gamma_cap=None,
    skip_once_passed=False,
    random_subset=None,
    random_state=None,
    exclude_nan_reference=False,
    search_step_fraction=None,
    interpolator=None,
    memory_budget_bytes=None,
):
    """Compare two dose grids with the gamma index.

    Gamma is calculated for 1, 2, or 3 dimensional grids of any size. For
    each reference point, the evaluation dose is interpolated on shells of
    increasing radius, using ideas presented in
    <http://dx.doi.org/10.1118/1.2721657>.

    Parameters
    ----------
    reference : pymedphys.Grid
        The reference dose and its coordinates in mm. The result follows
        its dimension order and direction. Both doses may contain bool,
        integer or real floating-point values in the same dose units. The
        calculation uses float64, which can round extended precision and
        integers beyond ``2**53`` in magnitude.

        To exclude reference samples, fill them with NaN before making the
        grid and set ``exclude_nan_reference=True``.
    evaluation : pymedphys.Grid
        The evaluation dose and its coordinates in mm. Dimension names
        must match the reference by name. Both grids must state the same
        coordinate system or leave it unset. Bring the coordinates into a
        common physical frame and apply any required registration before
        comparing the grids. Their geometry may have different spacing,
        dimensions in a different order, and different extents.
        Fixed coordinates retained by ``isel`` count as dimensions of length
        one. Two DICOM dose grids must have compatible units and dose types.
        Check that relative doses share a scale and that the summations
        and biological models are appropriate for the comparison.

        Unevenly spaced coordinates need the SciPy interpolator. A
        dimension with one coordinate makes the evaluation grid a plane,
        line or point with no thickness. Gamma searches that extent and
        includes each reference point's distance from it. Crop to valid
        evaluation values when samples are missing.
    dose_criterion_percent : float or list of float
        The dose-difference criterion, in percent of ``normalisation_dose``
        for global normalisation, or of each reference point's dose for
        local normalisation.
    distance_criterion_mm : float or list of float
        The distance-to-agreement criterion, in mm.
    lower_dose_cutoff_percent : float, optional
        Reference points whose dose is below this percentage of
        ``normalisation_dose`` are not analysed. Defaults to 20.
    normalisation : {"global", "local"}, optional
        ``"global"``, the default, takes the dose criterion as a percentage
        of ``normalisation_dose``. ``"local"`` takes it as a percentage of
        each reference point's own dose, which must then not be zero at any
        analysed point.
    normalisation_dose : float, optional
        The dose that 100% refers to. It sets the global dose criterion and,
        for both kinds of normalisation, the lower dose cutoff. Defaults to
        the maximum reference dose. It must be finite and greater than zero.
    gamma_cap : float, optional
        The largest gamma value reported. The search stops at the distance
        beyond which gamma would exceed the cap, and larger values are
        reported as the cap, which speeds up the calculation. It must be
        greater than 1, so that it never changes whether a point passes.
        Defaults to no cap.
    skip_once_passed : bool, optional
        Stop searching for a reference point as soon as its gamma is below 1.
        This is faster and does not change which points pass, compared with
        the same search with early stopping disabled, but the gamma values of
        passing points are then upper bounds on what that search would
        return, not its minima, so do not use it where the values themselves
        are reported. Defaults to False.
    random_subset : int, optional
        Analyse only this many reference points, chosen at random from those
        at or above the lower dose cutoff. It is a number of points, not a
        fraction. If it exceeds the number of eligible points, all of them
        are analysed.
    random_state : int or numpy.random.Generator, optional
        A seed or generator that selects the ``random_subset``. Defaults to
        NumPy's global random state, so :func:`numpy.random.seed` applies.
        To repeat a sample, use the same NumPy version, integer seed,
        subset size, and eligible reference points with the same dimension
        names. For a generator or the global state, the result records
        the source only.
    exclude_nan_reference : bool, optional
        If True, exclude NaNs in ``reference.values`` from the analysis
        and from the default normalisation dose. The default, False,
        raises ``ValueError`` for these NaNs. Infinite reference doses
        and any non-finite values in ``evaluation.values`` always raise
        ``ValueError``. A grid refuses masked arrays.
    search_step_fraction : float, optional
        The step between search shells, and between the points sampled on
        each shell, as a fraction of the distance criterion. It must be
        greater than 0 and at most 1, and defaults to 0.1. A smaller step
        lowers the bound given below and usually takes longer, but it
        samples different points, so it can raise some gamma values.

        In exact arithmetic, the search can only overestimate gamma, apart
        from values reported as ``gamma_cap``, so too coarse a step can
        report passing points as failing. In floating point, rounding in the
        dose calculation can move gamma across 1 in either direction. The
        dose rounding error grows with the magnitude of the doses relative
        to the dose criterion. Adding a shell offset to a reference
        coordinate can also round the sampled position. The dose is taken
        at that rounded position and the distance term uses the shell
        radius, which can report a failing point as passing. If the gap
        between representable coordinates approaches or exceeds the search
        step, subtract a nearby common origin from both grids before
        precision is lost. For integer coordinates, use arithmetic that can
        represent every difference exactly before converting to float64.
        In each unsigned dimension, choose a representable origin at or
        below both grids' minimum coordinate to avoid wraparound.

        Where a point of the exact minimum lies at least ``c`` search steps
        inside the edges of the evaluation grid, along each of its dimensions with
        more than one value, the exact-arithmetic overestimate is at most
        ``c * search_step_fraction * sqrt(1 + G**2)``.
        That holds for every reference point at least
        ``gamma * distance_criterion_mm`` plus ``c`` search steps inside
        those edges, with ``gamma`` the reported value. ``G`` is the
        steepest slope of the evaluation dose, in any direction, within
        ``c`` search steps of the minimum, in dose criteria per distance
        criterion, and ``c`` is 0.5, 0.791, or 1.090 for an evaluation grid
        with 1, 2, or 3 dimensions of more than one value. The bound does not
        apply to values below 1 with ``skip_once_passed=True``, whose search
        may have stopped early, or to values reported as ``gamma_cap``,
        which can be below the exact minimum. Nearer the grid's edge, and on
        a grid narrower than the search step, the overestimate can be
        larger, enough to report a passing point as failing, as
        :ref:`Accuracy of the search <gamma-search-accuracy>` shows.

        Where the bound applies, a step of at most
        ``e / (c * sqrt(1 + G**2))`` keeps the overestimate to at most ``e``.
        Lower the step where ``G`` is large, as where a tight dose criterion
        meets a large distance criterion or the dose gradient is steep, and
        where many points have gamma near 1. To check a result, compare
        several smaller steps and look at points with gamma near 1: the
        percentage passed can be the same at two steps and still be wrong.
    interpolator : {"pymedphys", "scipy"}, optional
        The implementation that interpolates the evaluation dose. Both
        interpolate linearly in float64. Where positions have a large
        common offset, apply the common-origin advice under
        ``search_step_fraction`` before making the grids.

        By default the calculation uses "pymedphys", or "scipy" where the
        evaluation coordinates are unevenly spaced, without a warning, and
        the result records which was used in ``result.settings.interpolator``.
        Asking for "pymedphys" with unevenly spaced evaluation coordinates
        raises ``ValueError``. For each dimension, every spacing must match
        the spacing between the two lowest coordinates within the default
        tolerances of ``numpy.allclose``, relative 1e-5 and absolute 1e-8,
        for the dimension to count as evenly spaced.
    memory_budget_bytes : int, optional
        A budget for the search's working memory, used to split the work
        into chunks. It does not change results and is not a limit on the
        memory of the process. Defaults to 1.5 GiB.

    Returns
    -------
    GammaGrid or tuple of GammaGrid
        One result when both criteria are single numbers. When either is a
        list, a tuple with one result for each combination, in the order
        given with the dose criteria varying slowest. Each is what a call
        with that pair alone returns for the same reference points. A
        list shares one random sample. Use the same integer seed to
        repeat that sample in separate calls.

        The values and named coordinates follow the reference grid's layout.
        Use ``result.values`` for the gamma array and ``result.coords`` for
        its coordinates. The result keeps the settings described by
        :class:`pymedphys.GammaSettings`, package versions, and analysed
        and passing counts. ``result.settings.eligible`` counts
        the eligible points in the whole calculation before sampling.

        Both grids are searched in ascending working order, with any of
        ``z``, ``y``, ``x`` first in that order and the other names in
        alphabetical order. A fixed seed selects the same physical points
        regardless of the input layouts.

        A reference point is analysed when its dose is at or above the lower
        dose cutoff and, if ``random_subset`` is set, it was selected. Every
        analysed point has a gamma value; NaN marks only the points that
        were not analysed.

        An analysed reference point outside the evaluation grid is compared
        with the evaluation data up to the grid's edge, so it may fail. A
        warning gives the number of such points more than one search step
        outside the grid. Crop the reference grid to the region the
        evaluation grid covers if only that region should be analysed.

    Raises
    ------
    TypeError
        If an input is not a grid, an option has the wrong type, or either
        grid holds values that are not real numbers.
    ValueError
        If dimensions, coordinate systems or RT Dose quantities disagree, a
        criterion or setting is invalid, coordinates exceed the numeric
        range of the search, or the doses are infinite or contain NaN where
        it is disallowed. Local normalisation requires a non-zero dose at
        every selected reference point.
    RuntimeError
        If gamma cannot be calculated for a selected reference point.

    Warns
    -----
    UserWarning
        If no reference point was analysed, or if analysed reference points
        lie more than one search step outside the evaluation grid.

    See Also
    --------
    pymedphys.gamma_pass_counts : Count the analysed and passing points of
        part of a gamma array, such as a region of interest.

    Examples
    --------
    Compare two dose profiles sampled every millimetre, with criteria of 3%
    and 0.1 mm. The first reference point is below the lower dose cutoff, so
    it is not analysed, and one of the other four points fails.

    >>> import numpy as np
    >>> import pymedphys
    >>> position = np.arange(5.0)
    >>> reference = pymedphys.Grid([0.1, 1.0, 1.0, 1.0, 1.0], {"x": position})
    >>> evaluation = pymedphys.Grid([0.1, 1.0, 1.02, 1.05, 1.0], {"x": position})
    >>> result = pymedphys.gamma(reference, evaluation, 3, 0.1)
    >>> counts = result.counts
    >>> counts.passed, counts.analysed
    (3, 4)
    >>> counts.percent_passed
    75.0
    >>> np.isnan(result.values)
    array([ True, False, False, False, False])
    >>> result.settings.lower_dose_cutoff_percent
    20.0

    A list of criteria gives one result for each combination.

    >>> results = pymedphys.gamma(reference, evaluation, [3, 6], 0.1)
    >>> [(r.settings.dose_criterion_percent, r.passed) for r in results]
    [(3.0, 3), (6.0, 4)]
    """
    dims = _working_dimensions(reference, evaluation)
    skip_once_passed = _boolean(skip_once_passed, "skip_once_passed")
    exclude_nan_reference = _boolean(exclude_nan_reference, "exclude_nan_reference")
    reference_coords, reference_dose, reference_selection = _working_arrays(
        reference, dims
    )
    evaluation_coords, evaluation_dose, _ = _working_arrays(evaluation, dims)

    doses, dose_is_list = _criteria(dose_criterion_percent, "dose_criterion_percent")
    distances, distance_is_list = _criteria(
        distance_criterion_mm, "distance_criterion_mm"
    )

    lower_dose_cutoff_percent = _real_number(
        lower_dose_cutoff_percent, "lower_dose_cutoff_percent"
    )
    if not np.isfinite(lower_dose_cutoff_percent):
        raise ValueError("lower_dose_cutoff_percent must be finite.")

    if not isinstance(normalisation, str) or normalisation not in ("global", "local"):
        raise ValueError(
            f'normalisation must be "global" or "local", not {normalisation!r}.'
        )

    if normalisation_dose is not None:
        normalisation_dose = _real_number(normalisation_dose, "normalisation_dose")
        if not (np.isfinite(normalisation_dose) and normalisation_dose > 0):
            raise ValueError(
                "normalisation_dose must be finite and greater than zero, but "
                f"got {normalisation_dose}."
            )

    if gamma_cap is not None:
        gamma_cap = _real_number(gamma_cap, "gamma_cap")
        if np.isnan(gamma_cap) or gamma_cap <= 1:
            raise ValueError(
                "gamma_cap must be greater than 1. Gamma values above it are "
                "reported as the cap, so a smaller cap would report failing "
                "points as passing."
            )

    random_subset, random_source, random_seed = _random_record(
        random_subset, random_state
    )

    if search_step_fraction is None:
        search_step_fraction = shell.DEFAULT_SEARCH_STEP_FRACTION
    else:
        search_step_fraction = _real_number(
            search_step_fraction, "search_step_fraction"
        )
        if not 0 < search_step_fraction <= 1:
            raise ValueError(
                "search_step_fraction must be greater than 0 and at most 1, "
                f"but got {search_step_fraction}. It is the search step as a "
                "fraction of the distance criterion."
            )

    if interpolator is not None and (
        not isinstance(interpolator, str) or interpolator not in _INTERPOLATORS
    ):
        raise ValueError(
            f'interpolator must be "pymedphys" or "scipy", not {interpolator!r}.'
        )

    if memory_budget_bytes is None:
        memory_budget_bytes = shell.DEFAULT_MEMORY_BUDGET_BYTES
    else:
        memory_budget_bytes = _whole_number(memory_budget_bytes, "memory_budget_bytes")
        if memory_budget_bytes <= 0:
            raise ValueError("memory_budget_bytes must be greater than zero.")

    options = shell.GammaInternalFixedOptions.from_user_inputs(
        reference_coords,
        reference_dose,
        evaluation_coords,
        evaluation_dose,
        list(doses),
        list(distances),
        lower_dose_cutoff_percent=lower_dose_cutoff_percent,
        search_step_fraction=search_step_fraction,
        gamma_cap=gamma_cap,
        normalisation=normalisation,
        normalisation_dose=normalisation_dose,
        skip_once_passed=skip_once_passed,
        random_subset=random_subset,
        memory_budget_bytes=memory_budget_bytes,
        interpolator="pymedphys" if interpolator is None else interpolator,
        random_state=random_state,
        exclude_nan_reference=exclude_nan_reference,
        dims=dims,
        uneven_spacing="switch" if interpolator is None else "raise",
    )

    arrays = shell.calculate_gamma_arrays(
        options, reference_dose.shape, lower_dose_cutoff_percent
    )

    # Counted from the float64 reference that was compared with the cutoff,
    # not from the caller's array, which may be stored in another dtype.
    with np.errstate(invalid="ignore"):
        eligible = int(
            np.count_nonzero(options.flat_reference_values >= options.lower_dose_cutoff)
        )
    selected = int(np.count_nonzero(options.reference_points_to_calc))
    if selected == 0:
        warn_caller(
            "No reference point was analysed, so every gamma value is NaN. "
            "Check lower_dose_cutoff_percent, normalisation_dose and "
            "random_subset."
        )

    original_coords = _full_coords(reference)
    reference_order = tuple(dims.index(name) for name in original_coords)
    provenance = current_provenance()

    results = []
    for (dose, distance), values in zip(
        itertools.product(doses, distances), arrays.values(), strict=True
    ):
        result = GammaGrid(
            values[reference_selection].transpose(reference_order),
            original_coords,
            coordinate_system=reference.coordinate_system,
            settings=GammaSettings(
                eligible=eligible,
                dose_criterion_percent=dose,
                distance_criterion_mm=distance,
                normalisation=normalisation,
                normalisation_dose=float(options.normalisation_dose),
                normalisation_dose_supplied=normalisation_dose is not None,
                lower_dose_cutoff_percent=lower_dose_cutoff_percent,
                lower_dose_cutoff=float(options.lower_dose_cutoff),
                exclude_nan_reference=exclude_nan_reference,
                gamma_cap=gamma_cap,
                skip_once_passed=skip_once_passed,
                random_subset=random_subset,
                random_source=random_source,
                random_seed=random_seed,
                method="shell",
                search_step_fraction=search_step_fraction,
                interpolator=str(options.interpolator).lower(),
            ),
            provenance=provenance,
        )
        if reference.fixed_coords:
            result = result.isel(**dict.fromkeys(reference.fixed_coords, 0))
        results.append(result)

    if dose_is_list or distance_is_list:
        return tuple(results)

    return results[0]


# pymedphys.gamma is this function's public name, so that is the module that
# help() gives for it. The documentation tool then also shows its one real
# signature, where it would otherwise list each typing overload above.
gamma.__module__ = "pymedphys"
