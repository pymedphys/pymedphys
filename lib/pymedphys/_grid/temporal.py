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

# pyright: strict, reportMissingTypeStubs=false

"""Validation of timestamps and durations before NumPy stacks Grid values."""

from typing import TYPE_CHECKING, cast

from pymedphys._imports import numpy as np

if TYPE_CHECKING:
    from numpy.typing import NDArray


def check_temporal_units(entries: object) -> None:
    """Refuse mixed temporal units before NumPy can overflow on conversion."""
    unit: tuple[str, int] | None = None
    pending = [entries]
    while pending:
        entry = pending.pop()
        kind = type(entry)
        if kind is list:
            pending.extend(cast("list[object]", entry))
            continue
        if (
            kind is not np.ndarray
            and kind is not np.datetime64
            and kind is not np.timedelta64
        ):
            continue
        source = cast(
            "NDArray[np.generic] | np.datetime64 | np.timedelta64", entry
        ).dtype
        if source.kind not in "Mm":
            continue
        source_unit = np.datetime_data(
            cast("np.dtype[np.datetime64 | np.timedelta64]", source)
        )
        if unit is not None and unit != source_unit:
            raise ValueError(
                "values holds timestamps or durations in different units. "
                "Choose a common unit that represents every value and pass a "
                "plain NumPy array in that unit."
            )
        unit = source_unit
