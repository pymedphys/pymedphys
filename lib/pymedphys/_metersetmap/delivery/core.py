# Copyright (C) 2026 Chen-Yang Su
# Copyright (C) 2019 Simon Biggs

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.


from pymedphys._imports import numpy as np

from pymedphys._base.delivery import DeliveryBase
from pymedphys._vendor.deprecated import deprecated as _deprecated

from ..metersetmap import calc_metersetmap

# Round-off allowance (degrees) for circular angle comparisons on [0, 360],
# where a double-precision ULP is up to ~5.7e-14 degrees.
_ANGLE_ROUNDOFF_TOL = 1e-12


def _circular_distance(gantry, angle):
    distance = np.abs(gantry - angle) % 360
    return np.minimum(distance, 360 - distance)


def _irradiated_run_masks(monitor_units, gantry, gantry_angles, gantry_tolerance):
    """Assign each irradiated run of control points to one requested angle.

    An irradiated run is a stretch of consecutive control points between
    which the monitor units change. Assigning runs whole keeps the monitor
    units delivered between two control points in a single map.
    """
    gantry = np.asarray(gantry, dtype=float)
    n_points = len(gantry)
    masks = [np.zeros(n_points, dtype=bool) for _ in gantry_angles]

    if n_points > 0 and masks and gantry_tolerance >= 0:
        distances = np.vstack(
            [_circular_distance(gantry, angle) for angle in gantry_angles]
        )
        split_indices = np.where(np.diff(monitor_units) == 0)[0] + 1
        runs = np.split(np.arange(n_points), split_indices)
        tolerance = float(gantry_tolerance) + _ANGLE_ROUNDOFF_TOL

        for run in runs:
            run_distances = distances[:, run]
            eligible = np.where(np.all(run_distances <= tolerance, axis=1))[0]
            if len(eligible) == 0:
                continue

            if len(eligible) > 1:
                eligible_distances = run_distances[eligible]
                candidate = int(np.argmin(eligible_distances[:, 0]))
                others = np.delete(eligible_distances, candidate, axis=0)
                if not np.all(
                    eligible_distances[candidate] + _ANGLE_ROUNDOFF_TOL < others
                ):
                    raise ValueError(
                        "Gantry angle assignment is ambiguous: the tolerances "
                        "of more than one requested gantry angle cover an "
                        "irradiated run, and no one of those angles is "
                        "strictly closest to every control point in the run."
                    )
                eligible = eligible[[candidate]]

            masks[int(eligible[0])][run] = True

    for mask in masks:
        if (
            np.any(mask)
            and np.sum(np.abs(np.diff(np.concatenate([[0], mask, [0]])))) != 2
        ):
            raise ValueError("Duplicate gantry angles not yet supported")

    assigned = np.any(masks, axis=0) if masks else np.zeros(n_points, dtype=bool)
    if not np.all(assigned):
        uncovered_readings = np.unique(gantry[~assigned]).tolist()
        raise ValueError(
            f"Not all beams were captured by the gantry tolerance of {gantry_tolerance}. "
            f"Requested gantry angles = {gantry_angles}; "
            f"readings in runs that no single request covers = {uncovered_readings}"
        )

    empty_angles = [
        angle for angle, mask in zip(gantry_angles, masks) if not np.any(mask)
    ]
    if empty_angles:
        raise ValueError(
            f"No control points were captured for gantry angle(s) {empty_angles} "
            f"within the gantry tolerance of {gantry_tolerance}."
        )

    return masks


class DeliveryMetersetMap(DeliveryBase):
    def metersetmap(
        self,
        gantry_angles=None,
        gantry_tolerance=3,
        grid_resolution=None,
        max_leaf_gap=None,
        leaf_pair_widths=None,
        min_step_per_pixel=None,
        output_always_list=False,
    ):
        """Calculate MetersetMaps for the whole delivery or per gantry angle.

        Parameters
        ----------
        gantry_angles : sequence of float, optional
            Requested gantry angles in degrees. Distances to them are
            measured round the circle, so 181 and -179 request the same
            angle, and a control point at -179.9 degrees is 0.1 degree
            from a request at 180 degrees. When ``None``, all control
            points are combined into a single MetersetMap.
        gantry_tolerance : float, optional
            The largest distance round the circle, in degrees, between a
            control point and a requested gantry angle it can be assigned
            to. Defaults to 3 degrees. Ignored when ``gantry_angles`` is
            ``None``.
        grid_resolution : float, optional
            Calculation grid resolution in mm. Defaults to 1 mm.
        max_leaf_gap : float, optional
            Maximum distance between opposing leaves in mm. Defaults to
            400 mm.
        leaf_pair_widths : tuple of float, optional
            Widths of each MLC leaf pair in mm. Defaults to 80 pairs of
            5 mm.
        min_step_per_pixel : int, optional
            Minimum number of time steps used per pixel for each control
            point. Defaults to 10.
        output_always_list : bool, optional
            When ``True``, always return a list of 2-D arrays even if only
            one gantry angle (or ``gantry_angles=None``) is computed.
            Defaults to ``False``.

        Returns
        -------
        numpy.ndarray or list of numpy.ndarray
            A single 2-D MetersetMap array when one map is computed and
            ``output_always_list`` is ``False``; otherwise a list of 2-D
            arrays in the order of ``gantry_angles``.

        Raises
        ------
        ValueError
            If ``gantry_angles`` is given and an irradiated run is not
            within ``gantry_tolerance`` of any one requested angle at all
            of its control points, if a requested angle receives no
            control points, if an irradiated run is ambiguous as described
            under Notes, or if a requested angle's control points are not
            consecutive, as when the same angle is reached at the start
            and end of a full rotation.

        Notes
        -----
        Control points with no change in monitor units on either side are
        left out first. With ``gantry_angles`` given, the remaining
        control points are split into irradiated runs: consecutive control
        points between which the monitor units change, so a run ends where
        the monitor units stay the same from one control point to the
        next. Each run goes whole to one requested angle, so the monitor
        units delivered between two control points are never divided
        between maps. A run goes to the requested angle whose tolerance
        covers all of its control points, even if some of them are closer
        to another requested angle: with requests at 177 and 181 degrees
        and the default tolerance, a run from 177 to 179.5 degrees goes to
        177 degrees, because 179.5 is within 3 degrees of 177 but 177 is
        not within 3 degrees of 181. Where the tolerances of two or more
        requested angles each cover the whole run, it goes to the angle
        that is strictly closest to every one of its control points; if
        there is no such angle, because of a tie or because different
        control points are closest to different angles, the run is
        ambiguous. Tolerance comparisons allow 1e-12 degree for
        floating-point round-off.

        Use per-angle maps for known fixed fields or for records that sample
        the gantry path throughout irradiation. Selection checks the supplied
        readings. In a two-control-point RT Plan, angles of 179.9 and 180.1
        degrees can describe either 0.2 or 359.8 degrees of travel, depending
        on the rotation direction. Both endpoints qualify for a request at
        180 degrees. Use ``gantry_angles=None`` for the integrated map of a
        sparsely sampled arc.
        """
        filtered_delivery = self._filter_cps()

        if gantry_angles is None:
            deliveries = [
                filtered_delivery._apply_mask_to_delivery_data(slice(None))  # pylint: disable = protected-access
            ]
        else:
            masks = _irradiated_run_masks(
                filtered_delivery.monitor_units,
                filtered_delivery.gantry,
                tuple(gantry_angles),
                gantry_tolerance,
            )
            deliveries = [
                filtered_delivery._apply_mask_to_delivery_data(mask)  # pylint: disable = protected-access
                for mask in masks
            ]

        metersetmaps = []
        for delivery_data in deliveries:
            metersetmaps.append(
                calc_metersetmap(
                    delivery_data.monitor_units,
                    delivery_data.mlc,
                    delivery_data.jaw,
                    grid_resolution=grid_resolution,
                    max_leaf_gap=max_leaf_gap,
                    leaf_pair_widths=leaf_pair_widths,
                    min_step_per_pixel=min_step_per_pixel,
                )
            )

        if not output_always_list:
            if len(metersetmaps) == 1:
                return metersetmaps[0]

        return metersetmaps

    @_deprecated(
        reason=(
            "pymedphys.Delivery.mudensity has been replaced by "
            "pymedphys.Delivery.metersetmap"
        )
    )
    def mudensity(
        self,
        gantry_angles=None,
        gantry_tolerance=3,
        grid_resolution=None,
        max_leaf_gap=None,
        leaf_pair_widths=None,
        min_step_per_pixel=None,
        output_always_list=False,
    ):
        return self.metersetmap(
            gantry_angles=gantry_angles,
            gantry_tolerance=gantry_tolerance,
            grid_resolution=grid_resolution,
            max_leaf_gap=max_leaf_gap,
            leaf_pair_widths=leaf_pair_widths,
            min_step_per_pixel=min_step_per_pixel,
            output_always_list=output_always_list,
        )
