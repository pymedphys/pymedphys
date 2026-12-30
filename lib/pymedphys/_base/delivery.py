# Copyright (C) 2026 Matthew Jennings
# Copyright (C) 2026 Chen-Yang Su
# Copyright (C) 2019 Cancer Care Associates

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.


import functools
from collections import namedtuple
from typing import Dict, List, Tuple, Type, TypeVar, Union

from pymedphys._imports import numpy as np

from pymedphys._utilities.controlpoints import (
    remove_irrelevant_control_points,
    to_tuple,
)

# https://stackoverflow.com/a/44644576/3912576
# Create a generic variable that can be 'Parent', or any subclass.
DeliveryGeneric = TypeVar("DeliveryGeneric", bound="DeliveryBase")


DeliveryNamedTuple = namedtuple(
    "DeliveryNamedTuple", ["monitor_units", "gantry", "collimator", "mlc", "jaw"]
)


# A subtraction at 360 degrees can lose several binary64 ulps. Use the
# same numerical allowance for field selection and template matching.
GANTRY_ANGLE_ROUND_OFF = 1e-12


def gantry_separation(first, last):
    """Shortest angular distance in degrees, independent of signed encoding."""
    first = np.remainder(np.asarray(first, dtype=float), 360)
    last = np.remainder(np.asarray(last, dtype=float), 360)
    difference = np.abs(first - last)
    return np.minimum(difference, 360 - difference)


def _owner_of_run(distances, tolerance):
    """Choose a field covering the entire run, or report a tie."""
    eligible = np.flatnonzero(np.all(distances <= tolerance, axis=1))
    if not len(eligible):
        return None
    if len(eligible) == 1:
        return eligible[0]

    best = eligible[np.argmin(distances[eligible, 0])]
    others = eligible[eligible != best]
    if not np.all(distances[best] + GANTRY_ANGLE_ROUND_OFF < distances[others]):
        raise ValueError(
            "Gantry angle assignment is ambiguous. More than one field covers "
            "the entire run and none is closest at every control point."
        )
    return best


class DeliveryBase(DeliveryNamedTuple):
    @property
    def mu(self):
        return self.monitor_units

    @classmethod
    def combine(cls: Type[DeliveryGeneric], *args) -> DeliveryGeneric:
        first = cls(*args[0])

        if len(args) == 1:
            return first

        return first.merge(*args[1::])

    def merge(self: DeliveryGeneric, *args: DeliveryGeneric) -> DeliveryGeneric:
        cls = type(self)
        separate: List[DeliveryGeneric] = [self] + [*args]
        collection: Dict[str, Union[Tuple, np.ndarray]] = {}

        for delivery_data in separate:
            for field in delivery_data._fields:  # pylint: disable=no-member
                try:
                    collection[field] = np.concatenate(
                        [collection[field], getattr(delivery_data, field)], axis=0
                    )
                except KeyError:
                    collection[field] = getattr(delivery_data, field)

        mu = np.concatenate(
            [[0], np.diff(np.asarray(collection["monitor_units"], dtype=float))]
        )
        mu[mu < 0] = 0
        collection["monitor_units"] = np.cumsum(mu)

        merged = cls(**collection)

        return merged

    def __new__(cls, *args, **kwargs):
        new_args = (to_tuple(arg) for arg in args)
        new_kwargs = {key: to_tuple(item) for key, item in kwargs.items()}
        return super().__new__(cls, *new_args, **new_kwargs)

    @classmethod
    def _empty(cls: Type[DeliveryGeneric]) -> DeliveryGeneric:
        return cls(
            tuple(),
            tuple(),
            tuple(),
            tuple((tuple((tuple(), tuple())),)),
            tuple((tuple(), tuple())),
        )

    @functools.lru_cache()
    def _filter_cps(self):
        cls = type(self)
        return cls(*remove_irrelevant_control_points(*self))

    @functools.lru_cache()
    def _mask_by_gantry(
        self,
        angles: Union[Tuple, float, int],
        gantry_tolerance=3,
        allow_missing_angles=False,
    ):
        try:
            _ = iter(angles)  # type: ignore
            iterable_angles = tuple(angles)  # type: ignore
        except TypeError:
            # Not iterable, assume just one angle provided
            iterable_angles = tuple((angles,))

        masks = self._gantry_angle_masks(
            iterable_angles, gantry_tolerance, allow_missing_angles=allow_missing_angles
        )

        all_masked_delivery_data = tuple(
            self._apply_mask_to_delivery_data(mask) for mask in masks
        )

        return all_masked_delivery_data

    @functools.lru_cache()
    def _metersets(self, gantry_angles, gantry_tolerance):
        all_masked_delivery_data = self._mask_by_gantry(
            gantry_angles, gantry_tolerance, allow_missing_angles=True
        )

        metersets = []
        for delivery_data in all_masked_delivery_data:
            try:
                metersets.append(delivery_data.monitor_units[-1])
            except IndexError:
                continue

        return tuple(metersets)

    def _extract_one_gantry_angle(
        self: DeliveryGeneric, gantry_angle, gantry_tolerance=3
    ) -> DeliveryGeneric:
        near_angle = self._gantry_angle_mask(gantry_angle, gantry_tolerance)

        return self._apply_mask_to_delivery_data(near_angle)

    def _gantry_angle_masks(
        self, gantry_angles, gantry_tol, allow_missing_angles=False
    ):
        gantry = np.asarray(self.gantry, dtype=float)
        angles = np.asarray(gantry_angles, dtype=float)
        tolerance = float(gantry_tol)
        if angles.ndim != 1 or not angles.size or not np.all(np.isfinite(angles)):
            raise ValueError("Request one or more finite gantry angles.")
        if not np.isfinite(tolerance) or tolerance < 0:
            raise ValueError("The gantry tolerance must be finite and non-negative.")
        if not np.all(np.isfinite(gantry)):
            raise ValueError("Retained gantry readings must be finite.")
        pairs = np.triu_indices(len(angles), k=1)
        if np.any(
            gantry_separation(angles[pairs[0]], angles[pairs[1]])
            <= GANTRY_ANGLE_ROUND_OFF
        ):
            raise ValueError("Duplicate gantry angles refer to the same orientation.")

        distances = gantry_separation(angles[:, None], gantry)
        increments = np.diff(np.asarray(self.mu, dtype=float))
        if not np.all(np.isfinite(increments)) or np.any(increments < 0):
            raise ValueError("Cumulative MU must be finite and non-decreasing.")

        masks = np.zeros_like(distances, dtype=bool)
        boundaries = np.flatnonzero(increments == 0) + 1
        for run in np.split(np.arange(len(gantry)), boundaries):
            if len(run) < 2:
                continue
            owner = _owner_of_run(distances[:, run], tolerance + GANTRY_ANGLE_ROUND_OFF)
            if owner is None:
                raise ValueError(
                    "No single requested field covers the whole positive-MU run "
                    f"at retained control points {run[0]} to {run[-1]} within "
                    "the gantry tolerance."
                )
            masks[owner, run] = True

        for mask in masks:
            if not allow_missing_angles and not np.any(mask):
                raise ValueError(
                    "No control points were captured for a requested gantry angle."
                )
            if np.any(np.diff(np.flatnonzero(mask)) != 1):
                raise ValueError("A gantry angle recurs after a different field.")

        return masks

    def _gantry_angle_mask(self, gantry_angle, gantry_angle_tol):
        near_angle = gantry_separation(self.gantry, gantry_angle) <= (
            float(gantry_angle_tol) + GANTRY_ANGLE_ROUND_OFF
        )
        if np.any(np.diff(np.flatnonzero(near_angle)) != 1):
            raise ValueError("A gantry angle recurs after a different field.")
        if np.any((near_angle[1:] != near_angle[:-1]) & (np.diff(self.mu) != 0)):
            raise ValueError("Cannot split a positive-MU run between gantry angles.")
        return near_angle

    def _apply_mask_to_delivery_data(self: DeliveryGeneric, mask) -> DeliveryGeneric:
        cls = type(self)

        new_delivery_data = []
        for item in self:
            new_delivery_data.append(np.array(item)[mask])

        new_monitor_units = new_delivery_data[0]
        try:
            first_monitor_unit_item = new_monitor_units[0]
        except IndexError:
            return cls(*new_delivery_data)

        # Rebasing a field must not round a small non-zero interval to zero.
        new_delivery_data[0] = np.asarray(new_monitor_units, dtype=float) - float(
            first_monitor_unit_item
        )

        return cls(*new_delivery_data)

    def _strip_delivery_data(self: DeliveryGeneric, skip_size) -> DeliveryGeneric:
        cls = type(self)

        new_delivery_data = []
        for item in self:
            new_delivery_data.append(np.array(item)[::skip_size])

        return cls(*new_delivery_data)
