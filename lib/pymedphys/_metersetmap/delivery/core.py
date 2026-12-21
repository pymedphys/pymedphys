# Copyright (C) 2026 Matthew Jennings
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


from pymedphys._base.delivery import DeliveryBase
from pymedphys._grid.grid import Grid
from pymedphys._vendor.deprecated import deprecated as _deprecated

from ..metersetmap import calc_metersetmap, calculate_grid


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
            A single array indexed ``[jaw, mlc]`` when one map is computed and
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
        metersetmaps = []
        for delivery_data in self._metersetmap_deliveries(
            gantry_angles, gantry_tolerance
        ):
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

    def metersetmap_grid(
        self,
        gantry_angles=None,
        gantry_tolerance=3,
        *,
        spacing=None,
        max_leaf_gap=None,
        leaf_pair_widths=None,
        min_step_per_pixel=None,
    ) -> Grid | tuple[Grid, ...]:
        """Calculate the delivery's MetersetMap on named coordinates.

        Parameters
        ----------
        gantry_angles : sequence of float, optional
            Field angles in degrees. Each positive-MU run must fit one
            field throughout. Where several qualify, one must be closest
            at every reading. Omit to combine all fields directly. See
            :meth:`metersetmap` for the selection rules and arc limitations.
        gantry_tolerance : float, optional
            Maximum circular distance in degrees between a control point
            and a requested angle. Defaults to 3.
        spacing : float, optional
            Cell width in both directions in mm. Defaults to 1.
        max_leaf_gap : float, optional
            Maximum distance between opposing leaves in mm. Defaults to 400.
        leaf_pair_widths : sequence of float, optional
            Physical width of each pair in mm. Defaults to 80 pairs of 5 mm.
        min_step_per_pixel : int, optional
            Time steps per cell of device travel. Defaults to 10.

        Returns
        -------
        pymedphys.Grid or tuple of pymedphys.Grid
            One grid for the entire delivery when ``gantry_angles`` is omitted.
            Otherwise a tuple in the requested order, even for a single angle.
            See :func:`pymedphys.metersetmap.calculate_grid` for the geometry.

        Raises
        ------
        ValueError
            If the requested angles overlap ambiguously, name the same
            orientation twice, leave a run uncovered, miss a field, or
            require returning to a field already assigned.
        """
        grids = tuple(
            calculate_grid(
                delivery.monitor_units,
                delivery.mlc,
                delivery.jaw,
                spacing=spacing,
                max_leaf_gap=max_leaf_gap,
                leaf_pair_widths=leaf_pair_widths,
                min_step_per_pixel=min_step_per_pixel,
            )
            for delivery in self._metersetmap_deliveries(
                gantry_angles, gantry_tolerance
            )
        )
        return grids[0] if gantry_angles is None else grids

    def _metersetmap_deliveries(self, gantry_angles, gantry_tolerance):
        if gantry_angles is None:
            # The calculation already filters inactive control points.
            # An integrated map has no gantry origin or angular window.
            return (self,)

        filtered = self._filter_cps()
        return filtered._mask_by_gantry(  # pylint: disable=protected-access
            tuple(gantry_angles), gantry_tolerance
        )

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
