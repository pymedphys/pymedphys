# Copyright (C) 2026 Matthew Jennings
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
        """Return arrays indexed ``[jaw, mlc]``, one per requested angle.

        A single map is returned as an array unless ``output_always_list``
        is true. For named grids use ``metersetmap_grid``, passing
        ``spacing`` in place of ``grid_resolution``.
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
            Field angles in degrees. Choose angles so each retained
            control point lies within tolerance of exactly one angle and
            each field forms a contiguous group. Omit to combine all fields.
        gantry_tolerance : float, optional
            Maximum absolute difference in degrees between a control point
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
            If the split crosses an interval with delivered MU. Specify
            separate angles only for fields separated by zero delivered MU.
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
            gantry_angles = (0,)
            gantry_tolerance = 500
        else:
            gantry_angles = tuple(gantry_angles)

        filtered_delivery = self._filter_cps()
        # Both interfaces split only between fields. Subtracting the first
        # cumulative MU of a new group would drop a beam-on transition.
        masks = filtered_delivery._gantry_angle_masks(  # pylint: disable=protected-access
            gantry_angles, gantry_tolerance
        )
        delivered = np.diff(filtered_delivery.monitor_units)
        if any(np.any((mask[1:] != mask[:-1]) & (delivered != 0)) for mask in masks):
            raise ValueError(
                "Cannot split gantry angles across an interval with delivered MU."
            )
        return tuple(
            filtered_delivery._apply_mask_to_delivery_data(mask)  # pylint: disable=protected-access
            for mask in masks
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
