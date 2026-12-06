# Copyright (C) 2026 Marchant Van der Walt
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
        """Calculate MetersetMaps of this delivery, whole or by gantry angle.

        Parameters
        ----------
        gantry_angles : sequence of float, optional
            Gantry angles, from -180 to 180 degrees, to calculate a
            MetersetMap for, each from the control points within
            ``gantry_tolerance`` of that angle. By default, one
            MetersetMap of the whole delivery is calculated.
        gantry_tolerance : float, optional
            How far, in degrees, a control point's gantry angle may be
            from a requested angle. Used only with ``gantry_angles``.
        grid_resolution, max_leaf_gap, leaf_pair_widths, min_step_per_pixel : optional
            Passed to :func:`pymedphys.metersetmap.calculate`.
        output_always_list : bool, optional
            Return a list even when there is one MetersetMap.

        Returns
        -------
        numpy.ndarray or list of numpy.ndarray
            The MetersetMap, or one for each requested gantry angle in
            the order given.

        Raises
        ------
        ValueError
            If a requested angle has no control point within
            ``gantry_tolerance`` of it while the other requested angles
            capture every control point next to a change in monitor
            units, as for ``(0, 180, 90)`` in a delivery of beams at 0
            and 180 degrees.
        AssertionError
            If a control point next to a change in monitor units is not
            within ``gantry_tolerance`` of exactly one requested angle,
            or if the control points within the tolerance of one angle
            are not consecutive, as for two beams at the same angle.

        Notes
        -----
        A MetersetMap by gantry angle holds the monitor units delivered
        between consecutive control points within the tolerance of its
        angle. Angles are compared as held, from -180 to 180 degrees,
        without wrapping round at 180, so a control point at -180 is not
        within the tolerance of 179. It is selected by angles within the
        tolerance of -180, such as -178, and not by 179. Monitor units
        delivered while the gantry turns from one requested angle to
        another, as in an arc, are in none of them; the MetersetMap of the
        whole delivery includes them. In a delivery
        read by ``from_dicom`` or ``from_mosaiq``, an angle of exactly 180
        degrees is held as 180 or -180, from the nearest control point at
        another angle, and as 180 next to one at 0, so
        ``gantry_angles=(0, 180)`` gives the two beams of an AP/PA pair.
        In a delivery read by ``from_monaco``, each static segment holds
        its own angle, so a static beam at 180 degrees is held as 180;
        the nearest-point rule applies only within a dynamic run, where
        an arc that ends at 180 degrees after 190 is held as -180.
        ``from_trf`` and ``from_icom`` keep the angles as recorded.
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
