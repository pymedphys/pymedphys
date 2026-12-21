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


def check_temporal_values(entries: object) -> None:
    """Check temporal kinds and units before NumPy stacks validated entries."""
    temporal: tuple[str, tuple[str, int]] | None = None
    has_numeric = False
    numbers = (bool, int, float, complex, np.number, np.bool_)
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
            has_numeric |= issubclass(kind, numbers)
            continue
        source = cast(
            "NDArray[np.generic] | np.datetime64 | np.timedelta64", entry
        ).dtype
        if source.kind not in "Mm":
            has_numeric |= source.kind in "biufc"
            continue
        source_unit = np.datetime_data(
            cast("np.dtype[np.datetime64 | np.timedelta64]", source)
        )
        signature = (source.kind, source_unit)
        if temporal is not None and temporal != signature:
            raise ValueError(
                "values mixes temporal kinds or units. Choose a common unit "
                "for one temporal kind and pass a plain NumPy array in that dtype."
            )
        temporal = signature

    if temporal is not None and has_numeric:
        raise ValueError(
            "values mixes timestamps or durations with numbers. "
            "Give numeric ticks an explicit datetime64 or timedelta64 dtype "
            "and pass a plain NumPy array in that dtype."
        )
