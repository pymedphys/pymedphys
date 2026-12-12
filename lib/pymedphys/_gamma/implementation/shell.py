# Copyright (C) 2022-2026 Matthew Jennings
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


"""The shell search that :func:`pymedphys.gamma` calculates gamma with.

For each reference point the evaluation dose is interpolated on shells of
increasing radius. :mod:`pymedphys._gamma.calculate` checks the options that
users pass and builds the results. The options have the same names and
meanings here as in :func:`pymedphys.gamma`.
"""

import logging
from dataclasses import dataclass
from functools import cached_property
from typing import TYPE_CHECKING, Any, Literal, Optional

from pymedphys._imports import numpy as np
from pymedphys._imports import scipy

import pymedphys._utilities.createshells
from pymedphys._interp.interp import _interp_validated

from ..utilities import run_input_checks, warn_caller

if TYPE_CHECKING:
    import numpy.typing as npt

DEFAULT_SEARCH_STEP_FRACTION = 0.1
DEFAULT_MEMORY_BUDGET_BYTES = int(2**30 * 1.5)  # 1.5 GB

_NORMALISATIONS = ("global", "local")

logger = logging.getLogger(__name__)


def calculate_gamma_arrays(
    options: "GammaInternalFixedOptions", shape, lower_dose_cutoff_percent
):
    """Run the search and return gamma on the reference grid for every pair.

    Returns a dict of arrays shaped ``shape``, keyed by ``(dose criterion,
    distance criterion)`` with the dose criteria varying slowest. Reference
    points that were not analysed are NaN, and values above
    ``options.gamma_cap`` are reported as ``options.gamma_cap``.
    """
    logger.info("Calculating gamma with %s normalisation", options.normalisation)
    logger.info("Normalisation dose set to %.3f", options.normalisation_dose)
    if options.normalisation == "local":
        logger.info(
            "Dose criterion set to %s%% of each reference point's dose",
            _listed(options.dose_criterion_percent),
        )
    else:
        logger.info(
            "Dose criterion set to %s (%s%% of the normalisation dose)",
            _listed(options.global_dose_criterion),
            _listed(options.dose_criterion_percent),
        )

    logger.info("Distance criterion set to %s", _listed(options.distance_criterion_mm))
    logger.info(
        "Lower dose cutoff set to %.3f (%.1f%% of the normalisation dose)",
        options.lower_dose_cutoff,
        lower_dose_cutoff_percent,
    )

    current_gamma = gamma_loop(options)
    selected = options.reference_points_to_calc
    point_count = np.prod(shape)
    if current_gamma.shape != (
        point_count,
        len(options.dose_criterion_percent),
        len(options.distance_criterion_mm),
    ) or selected.shape != (point_count,):
        raise RuntimeError("Gamma search returned an array of the wrong shape.")

    unselected = ~selected
    gamma = {}
    for i, dose_criterion in enumerate(options.dose_criterion_percent):
        for j, distance_criterion in enumerate(options.distance_criterion_mm):
            key = (dose_criterion, distance_criterion)
            gamma_temp = current_gamma[:, i, j]
            if np.any(selected & (~np.isfinite(gamma_temp) | (gamma_temp < 0))):
                raise RuntimeError(
                    "Gamma must be finite and non-negative at every selected "
                    f"reference point for criteria {key}."
                )
            gamma_temp[unselected] = np.nan
            np.minimum(gamma_temp, options.gamma_cap, out=gamma_temp)
            gamma[key] = gamma_temp.reshape(shape)

    logger.info("Complete!")

    return gamma


def _listed(values):
    """Numbers as text for a log message: ``3, 2`` for the array [3.0, 2.0]."""
    return ", ".join(f"{value:g}" for value in np.atleast_1d(values))


def expand_dims_to_1d(array):
    array = np.array(array)
    dims = len(np.shape(array))

    if dims == 0:
        return array[None]

    if dims == 1:
        return array

    raise ValueError("Expected a 0-d or 1-d array")


def _prepare_evaluation_grid(
    axes_evaluation, dose_evaluation, interpolator, uneven_axes="raise"
):
    """Return the evaluation grid as the interpolators require it.

    Each axis becomes a contiguous, strictly ascending float64 array, with
    the dose flipped along any axis that was descending, so that grids
    stored in either order (as DICOM data often is) give the same gamma.
    The reference grid is left as given, because gamma is returned on it.

    The 'pymedphys' interpolator needs evenly spaced axes. ``uneven_axes``
    says what to do when it was asked for and they are not: ``"switch"``
    uses the 'scipy' interpolator instead, and ``"raise"`` raises
    ``ValueError``.
    """
    if uneven_axes not in ("switch", "raise"):
        raise ValueError(
            f'uneven_axes must be "switch" or "raise", not {uneven_axes!r}'
        )

    axes = [np.asarray(axis, dtype=np.float64) for axis in axes_evaluation]
    dose = np.asarray(dose_evaluation, dtype=np.float64)

    for dimension, axis in enumerate(axes):
        if axis.ndim != 1 or axis.size == 0 or not np.all(np.isfinite(axis)):
            raise ValueError(
                f"Evaluation axis {dimension} must be a non-empty finite 1D array"
            )
        if axis.size == 1:
            # A fixed coordinate: the grid is a plane, line or point there.
            continue
        # Two finite coordinates, one beyond about 9e307 in magnitude, can be
        # further apart than float64 holds. The spacing is then infinite,
        # which passes the test for even spacing and gives wrong values in
        # the cell: a weight of 0, or NaN where a point's offset from the
        # cell's start overflows too.
        with np.errstate(over="ignore"):
            diff = np.diff(axis)
        if not np.all(np.isfinite(diff)):
            raise ValueError(
                f"Evaluation axis {dimension} has a spacing too large for float64"
            )
        if np.all(diff < 0):
            axes[dimension] = axis[::-1]
            dose = np.flip(dose, axis=dimension)
        elif not np.all(diff > 0):
            raise ValueError(
                f"Evaluation axis {dimension} must be strictly ascending or "
                "strictly descending"
            )

    is_uneven = any(
        axis.size > 1 and not np.allclose(np.diff(axis), axis[1] - axis[0])
        for axis in axes
    )
    if is_uneven and interpolator.lower() == "pymedphys":
        if uneven_axes == "raise":
            raise ValueError(
                "The evaluation axes are not evenly spaced, which the "
                "'pymedphys' interpolator requires. Pass interpolator='scipy', "
                "or leave interpolator out so that the calculation chooses."
            )
        interpolator = "scipy"

    axes = tuple(np.ascontiguousarray(axis) for axis in axes)

    return axes, np.ascontiguousarray(dose), interpolator


def _grid_distance_bounds(axes_reference, axes_evaluation):
    """Bounds on distances between reference and evaluation points.

    Disjoint grids can have valid gamma values. Shells below the lower bound
    or above the upper bound cannot intersect the evaluation grid. The upper
    bound also ensures termination when no finite candidate is sampled.
    """
    nearest, farthest = [], []
    for dimension, (reference, evaluation) in enumerate(
        zip(axes_reference, axes_evaluation)
    ):
        reference = np.asarray(reference)
        if (
            reference.ndim != 1
            or reference.size == 0
            or not np.all(np.isfinite(reference))
        ):
            raise ValueError(
                f"Reference axis {dimension} must be a non-empty finite 1D array"
            )
        reference_min, reference_max = np.min(reference), np.max(reference)
        nearest.append(
            max(evaluation[0] - reference_max, reference_min - evaluation[-1], 0)
        )
        farthest.append(
            max(
                abs(reference_min - evaluation[-1]),
                abs(reference_max - evaluation[0]),
            )
        )

    return np.linalg.norm(nearest), np.linalg.norm(farthest)


def _nearest_grid_points(flat_mesh_axes_reference, index, axes_evaluation):
    """The nearest point of the evaluation grid's extent to each reference point.

    Returns the points that ``index`` selects, clipped to the grid's extent,
    with shape ``(points, dimensions)``.
    """
    return np.stack(
        [
            np.clip(coords[index], axis[0], axis[-1])
            for coords, axis in zip(flat_mesh_axes_reference, axes_evaluation)
        ],
        axis=-1,
    )


def _distance_outside_grid(flat_mesh_axes_reference, index, axes_evaluation):
    """Distance from each reference point that ``index`` selects to the
    evaluation grid's extent, zero inside it.

    Summed one dimension at a time to limit memory on large grids.
    """
    squared_distance = np.zeros(len(index))
    for coords, axis in zip(flat_mesh_axes_reference, axes_evaluation):
        coords = coords[index]
        squared_distance += (coords - np.clip(coords, axis[0], axis[-1])) ** 2
    return np.sqrt(squared_distance)


def _dose_as_float64(
    dose: "npt.ArrayLike", name: str, *, copy: bool
) -> "npt.NDArray[np.float64]":
    """``dose`` as a float64 array, refusing anything but real numbers.

    Gamma is calculated in float64 whatever the dtype a dose is stored in, so
    a result equals the result for the same values cast to float64. The cast
    is exact for bool, float16, float32, and integers up to ``2**53`` in
    magnitude. Extended precision is rounded, and a value too large to round
    to a finite float64 becomes infinite, which :func:`_check_finite_doses`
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


def _check_finite_doses(dose_reference, dose_evaluation, exclude_nan_reference):
    """Reject doses gamma cannot use, saying how to express the intent."""
    # The search compares the values under a mask with the cutoff too, and
    # positive infinity is above every cutoff, so it would be eligible for
    # analysis and gamma could not be found for it. Negative infinity is
    # never eligible.
    if np.any(np.isinf(dose_reference)) or (
        isinstance(dose_reference, np.ma.MaskedArray)
        and np.any(np.isposinf(np.ma.getdata(dose_reference)))
    ):
        raise ValueError("dose_reference must be finite, but contains infinite values.")

    if not exclude_nan_reference and np.any(np.isnan(dose_reference)):
        raise ValueError(
            "dose_reference must be finite, but contains NaN values. To leave "
            "those reference points out of the analysis, pass "
            "exclude_nan_reference=True; they are then reported as NaN."
        )

    if np.all(np.isnan(dose_reference)):
        raise ValueError("dose_reference has no finite values to analyse.")

    if not np.all(np.isfinite(dose_evaluation)):
        raise ValueError(
            "dose_evaluation must be finite, but contains NaN or infinite "
            "values. Gamma searches the evaluation dose between grid points, "
            "so it cannot skip missing values. Crop the evaluation grid to "
            "the region with valid dose. If the missing values are "
            "unmeasured points, use the measurement as the reference instead, "
            "with exclude_nan_reference=True."
        )


def _warn_about_points_outside_the_grid(
    flat_mesh_axes_reference, reference_points_to_calc, axes_evaluation, resolution
):
    analysed = np.count_nonzero(reference_points_to_calc)
    if analysed == 0:
        return

    distance = _distance_outside_grid(
        flat_mesh_axes_reference,
        np.flatnonzero(reference_points_to_calc),
        axes_evaluation,
    )
    outside = np.count_nonzero(distance > resolution)
    if outside == 0:
        return

    warn_caller(
        f"{outside} of {analysed} analysed reference points "
        f"({100 * outside / analysed:.1f}%) lie more than one search step "
        f"({resolution:.3g}) outside the evaluation grid. Each is compared "
        "with the evaluation data up to the grid's edge, so these points may "
        "fail. To analyse only the region the evaluation grid covers, crop "
        "the reference grid to it."
    )


@dataclass(frozen=True)
class GammaInternalFixedOptions:
    """Everything one search needs, worked out once from the inputs.

    The options of :func:`pymedphys.gamma` are held under its names, with
    its meanings, and resolved: the criteria as arrays,
    ``normalisation_dose`` and ``memory_budget_bytes`` as numbers,
    ``interpolator`` as the one in use, and ``gamma_cap`` as infinity when
    there is no cap.
    """

    axes_evaluation: Any
    dose_evaluation: Any
    flat_mesh_axes_reference: Any
    flat_dose_reference: Any
    reference_points_to_calc: Any
    dose_criterion_percent: Any
    distance_criterion_mm: Any
    search_step_fraction: float
    gamma_cap: float
    lower_dose_cutoff: float = 0
    maximum_test_distance: float = -1
    normalisation_dose: Optional[float] = None
    normalisation: Literal["global", "local"] = "global"
    skip_once_passed: bool = False
    memory_budget_bytes: Optional[int] = DEFAULT_MEMORY_BUDGET_BYTES
    interpolator: str = "pymedphys"
    minimum_test_distance: float = 0.0
    # Evaluation axes with more than one value. The search runs over these
    # only; singleton axes fix a coordinate of a plane, line or point.
    free_axes: Optional[tuple] = None
    # Each reference point's distance from the fixed coordinates, or None
    # when every evaluation axis is free.
    flat_perpendicular_distance: Any = None

    def __post_init__(self):
        # Normalisation was once a boolean. The search asks only whether it
        # is "local", so any other value would be treated as global.
        if not (
            isinstance(self.normalisation, str)
            and self.normalisation in _NORMALISATIONS
        ):
            raise ValueError(
                'normalisation must be "global" or "local", not '
                f"{self.normalisation!r}."
            )

        self.set_defaults()

    def set_defaults(self):
        if self.free_axes is None:
            object.__setattr__(
                self, "free_axes", tuple(range(len(self.axes_evaluation)))
            )

        if self.maximum_test_distance == -1:
            object.__setattr__(self, "maximum_test_distance", np.inf)

        if self.normalisation_dose is None:
            object.__setattr__(
                self, "normalisation_dose", np.max(self.flat_dose_reference)
            )

    @property
    def global_dose_criterion(self):
        return self.dose_criterion_percent / 100 * self.normalisation_dose

    @property
    def free_axes_evaluation(self):
        return tuple(self.axes_evaluation[axis] for axis in self.free_axes)

    @cached_property
    def free_dose_evaluation(self):
        """The evaluation dose over the free axes alone.

        Singleton axes have one value each, so dropping them is a reshape.
        """
        shape = tuple(axis.size for axis in self.free_axes_evaluation)
        return np.ascontiguousarray(np.reshape(self.dose_evaluation, shape))

    @cached_property
    def scipy_interpolator(self):
        """Reuse the fixed evaluation grid across every shell and RAM chunk."""
        # SciPy's 2D kernel depends on whether its input is writable.
        # A permutation can force a writable contiguous copy. Use a private
        # view so every layout takes the same path even at gamma = 1.
        dose = self.free_dose_evaluation.view()
        dose.setflags(write=False)
        return scipy.interpolate.RegularGridInterpolator(
            self.free_axes_evaluation,
            dose,
            bounds_error=False,
            fill_value=np.inf,
        )

    @classmethod
    def from_user_inputs(
        cls,
        axes_reference,
        dose_reference,
        axes_evaluation,
        dose_evaluation,
        dose_criterion_percent,
        distance_criterion_mm,
        *,
        lower_dose_cutoff_percent=20,
        search_step_fraction=DEFAULT_SEARCH_STEP_FRACTION,
        gamma_cap=None,
        normalisation="global",
        normalisation_dose=None,
        skip_once_passed=False,
        random_subset=None,
        memory_budget_bytes=None,
        interpolator="pymedphys",
        random_state=None,
        exclude_nan_reference=False,
        uneven_axes="raise",
    ):
        """Check the grids and work out everything the search needs.

        The options have the names and meanings that :func:`pymedphys.gamma`
        gives them. That function checks their types and ranges before it
        calls this one, and makes one choice for its callers. With no
        interpolator named, it passes ``interpolator="pymedphys"`` and
        ``uneven_axes="switch"``, so that evaluation axes that are not
        evenly spaced are interpolated with 'scipy'. With
        ``uneven_axes="raise"``, such axes raise ``ValueError``.
        """
        if gamma_cap is None:
            gamma_cap = np.inf

        if memory_budget_bytes is None:
            memory_budget_bytes = DEFAULT_MEMORY_BUDGET_BYTES

        if np.isnan(gamma_cap) or gamma_cap <= 1:
            raise ValueError(
                "gamma_cap must be greater than 1. Gamma values above it are "
                "reported as the cap, so a smaller cap would report failing "
                "points as passing."
            )

        axes_reference, axes_evaluation = run_input_checks(
            axes_reference, dose_reference, axes_evaluation, dose_evaluation
        )
        # Both doses are cast before any value is read from them, so the
        # checks, the normalisation dose, the cutoff, and the search all see
        # float64. The reference is copied, so the search never holds the
        # caller's array.
        dose_reference = _dose_as_float64(dose_reference, "dose_reference", copy=True)
        dose_evaluation = _dose_as_float64(
            dose_evaluation, "dose_evaluation", copy=False
        )
        _check_finite_doses(dose_reference, dose_evaluation, exclude_nan_reference)
        axes_evaluation, dose_evaluation, interpolator = _prepare_evaluation_grid(
            axes_evaluation, dose_evaluation, interpolator, uneven_axes
        )

        dose_criterion_percent = expand_dims_to_1d(dose_criterion_percent)
        distance_criterion_mm = expand_dims_to_1d(distance_criterion_mm)

        normalisation_is_default = normalisation_dose is None
        if normalisation_is_default:
            normalisation_dose = np.nanmax(dose_reference)

        if not (np.isfinite(normalisation_dose) and normalisation_dose > 0):
            if normalisation_is_default:
                raise ValueError(
                    "normalisation_dose defaults to the maximum reference dose, "
                    f"which is {normalisation_dose}, but it must be finite "
                    "and greater than zero. Check dose_reference, or pass "
                    "normalisation_dose."
                )
            raise ValueError(
                "normalisation_dose must be finite and greater than zero, but "
                f"got {normalisation_dose}."
            )

        lower_dose_cutoff = lower_dose_cutoff_percent / 100 * normalisation_dose

        # Validates every reference axis; the search itself only moves
        # within the free evaluation axes.
        _grid_distance_bounds(axes_reference, axes_evaluation)
        free_axes = tuple(
            axis for axis, values in enumerate(axes_evaluation) if values.size > 1
        )
        minimum_test_distance, spatial_limit = _grid_distance_bounds(
            [axes_reference[axis] for axis in free_axes],
            [axes_evaluation[axis] for axis in free_axes],
        )
        maximum_test_distance = min(
            np.max(distance_criterion_mm) * gamma_cap, spatial_limit
        )

        # The search reads the data of a masked reference, as it always has.
        dose_reference = np.ma.getdata(dose_reference)
        reference_dose_above_threshold = dose_reference >= lower_dose_cutoff

        mesh_axes_reference = np.meshgrid(*axes_reference, indexing="ij")
        flat_mesh_axes_reference = np.array(
            [np.ravel(item) for item in mesh_axes_reference]
        )

        flat_perpendicular_distance = None
        if len(free_axes) < len(axes_evaluation):
            squared_distance = np.zeros(flat_mesh_axes_reference.shape[1])
            for axis, values in enumerate(axes_evaluation):
                if axis not in free_axes:
                    squared_distance += (
                        flat_mesh_axes_reference[axis] - values[0]
                    ) ** 2
            flat_perpendicular_distance = np.sqrt(squared_distance)

        reference_points_to_calc = reference_dose_above_threshold
        reference_points_to_calc = np.ravel(reference_points_to_calc)

        if random_subset is not None:
            to_calc_index = np.where(reference_points_to_calc)[0]

            if random_state is None:
                np.random.shuffle(to_calc_index)
            else:
                to_calc_index = np.random.default_rng(random_state).permutation(
                    to_calc_index
                )
            random_subset_to_calc = np.full_like(
                reference_points_to_calc, False, dtype=bool
            )
            random_subset_to_calc[  # pylint: disable=unsupported-assignment-operation
                to_calc_index[0:random_subset]
            ] = True

            reference_points_to_calc = random_subset_to_calc

        flat_dose_reference = np.ravel(dose_reference)

        if normalisation == "local" and np.any(
            flat_dose_reference[reference_points_to_calc] == 0
        ):
            raise ValueError(
                "Local normalisation is undefined where the reference dose is "
                "zero, and some analysed reference points have zero dose. Raise "
                "lower_dose_cutoff_percent above zero to exclude them."
            )

        options = cls(
            axes_evaluation=axes_evaluation,
            dose_evaluation=dose_evaluation,
            flat_mesh_axes_reference=flat_mesh_axes_reference,
            flat_dose_reference=flat_dose_reference,
            reference_points_to_calc=reference_points_to_calc,
            dose_criterion_percent=dose_criterion_percent,
            distance_criterion_mm=distance_criterion_mm,
            search_step_fraction=search_step_fraction,
            gamma_cap=gamma_cap,
            lower_dose_cutoff=lower_dose_cutoff,
            maximum_test_distance=maximum_test_distance,
            normalisation_dose=normalisation_dose,
            normalisation=normalisation,
            skip_once_passed=skip_once_passed,
            memory_budget_bytes=memory_budget_bytes,
            interpolator=interpolator,
            minimum_test_distance=minimum_test_distance,
            free_axes=free_axes,
            flat_perpendicular_distance=flat_perpendicular_distance,
        )

        _warn_about_points_outside_the_grid(
            flat_mesh_axes_reference,
            reference_points_to_calc,
            axes_evaluation,
            resolution=np.min(distance_criterion_mm) * search_step_fraction,
        )

        return options


def gamma_loop(options: GammaInternalFixedOptions):
    """Gamma for every combination of dose and distance criterion.

    Returns an array shaped ``(reference points, dose criteria, distance
    criteria)``. Each distance criterion has a search of its own, at its
    own step, so the gamma for a combination is what a call with that pair
    alone gives, whatever else was requested with it. The dose criteria
    share each search, which is what makes a list of them cheaper than
    separate calls.
    """
    current_gamma = np.empty(
        (
            len(options.flat_dose_reference),
            len(options.dose_criterion_percent),
            len(options.distance_criterion_mm),
        )
    )
    for index, distance_criterion_mm in enumerate(options.distance_criterion_mm):
        current_gamma[:, :, index] = _gamma_loop_for_one_distance(
            options, distance_criterion_mm
        )

    return current_gamma


def _gamma_loop_for_one_distance(
    options: GammaInternalFixedOptions, distance_criterion_mm
):
    """Search with one distance criterion and every dose criterion.

    Returns an array shaped ``(reference points, dose criteria)``.
    """
    current_gamma = np.full(
        (len(options.flat_dose_reference), len(options.dose_criterion_percent)),
        np.inf,
    )
    current_gamma = gamma_at_nearest_grid_points(
        options, current_gamma, distance_criterion_mm
    )

    if not options.free_axes:
        # A single evaluation point: its gamma is the only candidate.
        return current_gamma

    maximum_test_distance = min(
        distance_criterion_mm * options.gamma_cap, options.maximum_test_distance
    )
    distance_step_size = distance_criterion_mm * options.search_step_fraction

    still_searching_for_gamma = np.full(current_gamma.shape, True)
    to_be_checked = options.reference_points_to_calc

    distance = options.minimum_test_distance

    # Include the spatial endpoint even when it is not a multiple of the
    # interpolation step; it can be the only sampled evaluation point.
    force_search_distances = np.unique([distance_criterion_mm, maximum_test_distance])
    force_search_distances = force_search_distances[force_search_distances > distance]
    while distance <= maximum_test_distance:
        logger.debug(
            "Current distance: %.2f mm | Number of reference points remaining: %i",
            distance,
            np.sum(to_be_checked),
        )

        min_relative_dose_difference = calculate_min_dose_difference(
            options, distance, to_be_checked, distance_step_size
        )

        current_gamma, still_searching_for_gamma = multi_criteria_gamma_calc(
            options,
            current_gamma,
            min_relative_dose_difference,
            distance,
            to_be_checked,
            distance_criterion_mm,
            still_searching_for_gamma,
        )

        to_be_checked = options.reference_points_to_calc & np.any(
            still_searching_for_gamma, axis=-1
        )

        if np.sum(to_be_checked) == 0:
            break

        distance_step_size = np.max(
            [
                distance * options.search_step_fraction / options.gamma_cap,
                distance_criterion_mm * options.search_step_fraction,
            ]
        )

        distance += distance_step_size
        if len(force_search_distances) != 0:
            if distance >= force_search_distances[0]:
                distance = force_search_distances[0]
                force_search_distances = np.delete(force_search_distances, 0)

    if not np.all(np.isfinite(current_gamma[options.reference_points_to_calc])):
        raise RuntimeError("Gamma was not found for every analysed reference point")

    return current_gamma


def gamma_at_nearest_grid_points(
    options: GammaInternalFixedOptions, current_gamma, distance_criterion_mm
):
    """Bound gamma at points outside the evaluation grid.

    The nearest point of the evaluation grid's extent is always a candidate,
    so every analysed reference point gets a gamma value, even where the search
    shells cannot sample the grid: a grid narrower than one search step, a
    singleton plane, or a grid more than ``gamma_cap`` times the distance
    criterion away. The shells then search for any lower value. Points inside
    the grid are their own nearest point, which the zero-distance shell
    samples, so they are left to the search.
    """
    analysed = np.where(options.reference_points_to_calc)[0]
    distance = _distance_outside_grid(
        options.flat_mesh_axes_reference, analysed, options.axes_evaluation
    )
    # Points inside the grid are sampled by the zero-radius shell, unless
    # the grid is a single point, which has no shells.
    outside = distance > 0 if options.free_axes else np.full(distance.shape, True)
    analysed, distance = analysed[outside], distance[outside]
    if analysed.size == 0:
        return current_gamma

    num_dimensions = len(options.axes_evaluation)
    estimated_ram_needed = analysed.size * 32 * num_dimensions * 2
    num_slices = int(estimated_ram_needed // options.memory_budget_bytes) + 1

    for current_slice in np.array_split(np.arange(analysed.size), num_slices):
        indices = analysed[current_slice]
        nearest = _nearest_grid_points(
            options.flat_mesh_axes_reference, indices, options.axes_evaluation
        )
        evaluation_dose = interpolate_evaluation_dose(
            options, nearest[None][..., list(options.free_axes or ())]
        )
        relative_dose_difference = np.abs(
            calculate_relative_dose_difference(options, evaluation_dose, indices)[0]
        )
        gamma_at_edge = np.sqrt(
            (
                relative_dose_difference[:, None]
                / (options.dose_criterion_percent[None, :] / 100)
            )
            ** 2
            + (distance[current_slice, None] / distance_criterion_mm) ** 2
        )
        current_gamma[indices] = np.minimum(current_gamma[indices], gamma_at_edge)

    return current_gamma


def multi_criteria_gamma_calc(
    options: GammaInternalFixedOptions,
    current_gamma,
    min_relative_dose_difference,
    distance,
    to_be_checked,
    distance_criterion_mm,
    still_searching_for_gamma,
):
    """Update gamma for one shell and say which combinations keep searching.

    ``current_gamma`` and ``still_searching_for_gamma`` are shaped
    ``(reference points, dose criteria)``. A combination that has stopped
    searching is left as it is, even while another dose criterion keeps its
    reference point in the search, so its gamma is what a call with that
    pair alone gives.
    """
    # The shell radius lies within the free axes. Off a plane, line or
    # point, the perpendicular distance adds in quadrature; hypot(r, 0) is
    # exactly r, so free-only grids are unaffected.
    if options.flat_perpendicular_distance is None:
        total_distance = np.full(len(options.flat_dose_reference), distance)
    else:
        total_distance = np.hypot(distance, options.flat_perpendicular_distance)
    total_distance = total_distance[:, None]

    gamma_at_distance = np.sqrt(
        (
            min_relative_dose_difference[:, None]
            / (options.dose_criterion_percent[None, :] / 100)
        )
        ** 2
        + (total_distance[to_be_checked] / distance_criterion_mm) ** 2
    )

    current_gamma[to_be_checked] = np.where(
        still_searching_for_gamma[to_be_checked],
        np.minimum(gamma_at_distance, current_gamma[to_be_checked]),
        current_gamma[to_be_checked],
    )

    still_searching_for_gamma = still_searching_for_gamma & (
        current_gamma > total_distance / distance_criterion_mm
    )

    if options.skip_once_passed:
        still_searching_for_gamma = still_searching_for_gamma & (current_gamma >= 1)

    return current_gamma, still_searching_for_gamma


def calculate_min_dose_difference(options, distance, to_be_checked, distance_step_size):
    """Determine the minimum dose difference.

    Calculated for a given distance from each reference point.
    """

    min_relative_dose_difference = np.nan * np.ones_like(
        options.flat_dose_reference[to_be_checked]
    )

    num_dimensions = len(options.free_axes)

    coordinates_at_distance_shell = (
        pymedphys._utilities.createshells.calculate_coordinates_shell(  # pylint: disable = protected-access
            distance, num_dimensions, distance_step_size
        )
    )

    num_points_in_shell = np.shape(coordinates_at_distance_shell)[1]

    estimated_ram_needed = (
        np.uint64(num_points_in_shell)
        * np.uint64(np.count_nonzero(to_be_checked))
        * np.uint64(32)
        * np.uint64(num_dimensions)
        * np.uint64(2)
    )

    num_slices = (
        np.floor(estimated_ram_needed / options.memory_budget_bytes).astype(int) + 1
    )

    logger.debug(
        "Points tested per reference point: %i | RAM split count: %i",
        num_points_in_shell,
        num_slices,
    )

    all_checks = np.where(np.ravel(to_be_checked))[0]
    index = np.arange(len(all_checks))
    sliced = np.array_split(index, num_slices)

    sorted_sliced = [np.sort(current_slice) for current_slice in sliced]

    for current_slice in sorted_sliced:
        to_be_checked_sliced = np.full_like(to_be_checked, False, dtype=bool)
        to_be_checked_sliced[  # pylint: disable=unsupported-assignment-operation
            all_checks[current_slice]
        ] = True

        assert np.all(to_be_checked[to_be_checked_sliced])

        axes_reference_to_be_checked = options.flat_mesh_axes_reference[
            np.ix_(options.free_axes, to_be_checked_sliced)
        ]

        evaluation_dose = interpolate_evaluation_dose_at_distance(
            options,
            axes_reference_to_be_checked,
            coordinates_at_distance_shell,
        )
        relative_dose_difference = calculate_relative_dose_difference(
            options, evaluation_dose, to_be_checked_sliced
        )

        min_relative_dose_difference[current_slice] = np.min(
            np.abs(relative_dose_difference), axis=0
        )

    return min_relative_dose_difference


def calculate_relative_dose_difference(options, evaluation_dose, reference_index):
    """Dose differences relative to the global or local normalisation.

    ``evaluation_dose`` has a trailing axis over the reference points that
    ``reference_index`` selects. With local normalisation, the analysed
    reference points were checked for zero dose. Evaluation dose outside the
    grid is infinite.
    """
    reference_dose = options.flat_dose_reference[reference_index][None, :]
    divisor = (
        reference_dose
        if options.normalisation == "local"
        else options.normalisation_dose
    )

    return (evaluation_dose - reference_dose) / divisor


def interpolate_evaluation_dose_at_distance(
    options,
    axes_reference_to_be_checked,
    coordinates_at_distance_shell,
):
    """Determine the evaluation dose for the points a given distance away for
    each reference coordinate.
    """
    all_points = add_shells_to_ref_coords(
        axes_reference_to_be_checked, coordinates_at_distance_shell
    )

    return interpolate_evaluation_dose(options, all_points)


def interpolate_evaluation_dose(options, all_points):
    """Interpolate the evaluation dose at points shaped ``(..., free axes)``.

    Points give coordinates on the free evaluation axes only. Points outside
    the evaluation grid are given infinite dose.
    """
    if not options.free_axes:
        return np.full(all_points.shape[:-1], options.dose_evaluation.item())

    if options.interpolator.lower() == "pymedphys":
        evaluation_dose = _run_custom_interp(options, all_points)
    elif options.interpolator.lower() == "scipy":
        evaluation_dose = _run_interp_with_scipy(options, all_points)
    else:
        raise ValueError(
            f"Interpolation algorithm '{options.interpolator}' not recognised"
        )
    return evaluation_dose


def _run_custom_interp(options, all_points):
    # add_shells_to_ref_coords returns contiguous points, so this is a view.
    points = all_points.reshape(-1, all_points.shape[-1])

    # _prepare_evaluation_grid has already validated and normalised these
    # arrays. Reuse that guarantee throughout the shell/chunk loop.
    return _interp_validated(
        axes_known=options.free_axes_evaluation,
        values=options.free_dose_evaluation,
        points_interp=points,
        extrap_fill_value=np.inf,
    ).reshape(all_points.shape[:-1])


def _run_interp_with_scipy(options, all_points):
    return options.scipy_interpolator(all_points)


def add_shells_to_ref_coords(
    axes_reference_to_be_checked, coordinates_at_distance_shell
):
    """Add the distance shells to each reference coordinate to make a set of
    points to be tested for this given distance"""

    coordinates_at_distance = []
    for shell_coord, ref_coord in zip(
        coordinates_at_distance_shell, axes_reference_to_be_checked
    ):
        coordinates_at_distance.append(
            np.array(ref_coord[None, :] + shell_coord[:, None])[:, :, None]
        )

    all_points = np.concatenate(coordinates_at_distance, axis=2)

    return all_points
