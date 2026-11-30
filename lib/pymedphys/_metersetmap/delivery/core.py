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
from pymedphys._vendor.deprecated import deprecated as _deprecated

from ..metersetmap import calc_metersetmap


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
            Requested gantry angles in degrees (compared modulo 360 degrees,
            so +/-180 degrees wrap cleanly). When ``None``, all control
            points are combined into a single MetersetMap.
        gantry_tolerance : float, optional
            Maximum circular angular distance in degrees between a kept
            control point and a requested gantry angle. Defaults to 3
            degrees. Ignored when ``gantry_angles`` is ``None``.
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
            If a gantry angle matches non-contiguous control points (such as
            revisiting the same angle during a full rotation), if any kept
            control point or irradiated interval does not fall within
            ``gantry_tolerance`` degrees of a requested gantry angle, if a
            requested gantry angle captures no control points, or if multiple
            requested gantry angles cover an irradiated interval within
            ``gantry_tolerance`` and either a control point is equidistant
            from them or samples within the interval are closer to different
            requested angles.

        Notes
        -----
        Control points with no monitor-unit change on either side are
        filtered out before angle matching. Both endpoints of every
        irradiated interval (consecutive kept control points with changing
        monitor units) are assigned together to a single requested gantry
        angle so no delivered monitor units are lost across field
        boundaries. Distance comparisons include a small floating-point
        round-off allowance at inclusive tolerance boundaries. When multiple
        requested angles cover an entire irradiated interval within
        ``gantry_tolerance``, the interval is assigned only if one angle is
        strictly closer to every sample in the interval.
        """
        if gantry_angles is None:
            gantry_angles = 0
            gantry_tolerance = 500
        else:
            gantry_angles = tuple(gantry_angles)

        filtered_delivery = self._filter_cps()

        masked_by_gantry = filtered_delivery._mask_by_gantry(  # pylint: disable = protected-access
            gantry_angles, gantry_tolerance
        )

        metersetmaps = []
        for delivery_data in masked_by_gantry:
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
