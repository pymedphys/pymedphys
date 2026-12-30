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

# The repository's pyright settings accept code that strict mode refuses, so
# this module asks for strict mode itself.
# pyright: strict

"""How the points of a derived grid are taken from the grid it derives from."""

from __future__ import annotations

import numbers
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, cast

if TYPE_CHECKING:
    from numpy.typing import NDArray


@dataclass(frozen=True, slots=True)
class Rearrangement:
    """How the points of a derived grid are taken from the grid it derives from.

    It is applied in two steps. First, each dimension of the source grid, in
    the source's order, is indexed by its entry of ``selection``: a slice
    keeps the dimension, perhaps shortened or reversed, and an integer
    selects one index and drops the dimension. Then the dimensions kept are
    put in the order of ``order``, which lists them by their number in the
    source grid.

    Parameters
    ----------
    selection : tuple of slice or int
        One entry for each dimension of the source grid, in its order.
    order : tuple of int
        The dimensions kept, by their number in the source grid, in the
        order of the derived grid's dimensions. Every dimension that
        ``selection`` slices is listed once, and no other.

    Raises
    ------
    TypeError
        If an entry of ``selection`` is neither a slice nor an integer, or
        an entry of ``order`` is not an integer. A bool is refused in both.
    ValueError
        If ``order`` does not list each dimension kept exactly once.
    """

    selection: tuple[slice | int, ...]
    order: tuple[int, ...]

    def __post_init__(self) -> None:
        selection = tuple(_selection_entry(entry) for entry in self.selection)
        order = tuple(_dimension_number(entry) for entry in self.order)
        kept = _kept(selection)
        if sorted(order) != list(kept):
            raise ValueError(
                f"order must list each dimension that the selection keeps, "
                f"{kept}, once, but is {order}."
            )
        object.__setattr__(self, "selection", selection)
        object.__setattr__(self, "order", order)

    def apply(self, array: NDArray[Any]) -> NDArray[Any]:
        """Rearrange an array with one entry for each point of the source grid.

        Parameters
        ----------
        array : numpy.ndarray
            An array whose dimensions are those of the source grid, in its
            order.

        Returns
        -------
        numpy.ndarray
            A view of ``array``, rearranged as the derived grid's values
            are, so that it keeps one entry for each of its points. It has
            no dimensions where ``selection`` holds only integers.

        Raises
        ------
        ValueError
            If ``array`` does not have one dimension for each entry of
            ``selection``.
        IndexError
            If an integer of ``selection`` is out of range for ``array``.
        """
        if array.ndim != len(self.selection):
            raise ValueError(
                f"This rearrangement describes {len(self.selection)} "
                f"dimensions, but the array has {array.ndim}."
            )
        kept = _kept(self.selection)
        # The trailing Ellipsis keeps the result an array view even where
        # every dimension is selected by an integer.
        selected = array[(*self.selection, Ellipsis)]

        return selected.transpose([kept.index(number) for number in self.order])


def _selection_entry(entry: object) -> slice | int:
    if isinstance(entry, slice):
        return cast("slice[Any, Any, Any]", entry)
    if not isinstance(entry, bool) and isinstance(entry, numbers.Integral):
        return int(entry)
    raise TypeError(
        f"Each entry of selection must be a slice or an int, but one is {entry!r}."
    )


def _dimension_number(entry: object) -> int:
    if not isinstance(entry, bool) and isinstance(entry, numbers.Integral):
        return int(entry)
    raise TypeError(f"Each entry of order must be an int, but one is {entry!r}.")


def _kept(selection: tuple[slice | int, ...]) -> tuple[int, ...]:
    return tuple(
        number for number, entry in enumerate(selection) if isinstance(entry, slice)
    )
