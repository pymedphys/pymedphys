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

"""The derivation hook: how a grid, and a subclass, is rearranged.

Every method that selects or rearranges a grid's points goes through one
protected method, ``Grid._derive``, which receives a full description of
the rearrangement: for each dimension a slice or an integer, and the order
of the dimensions kept. A subclass with arrays of its own overrides that
one method, and moves each array with the description it receives.
"""

# The tests exercise the protected derivation hook, and compare types
# exactly because the hook must keep a subclass's own type.
# pylint: disable = protected-access, unidiomatic-typecheck

import copy
import dataclasses
import functools
import pickle
import re

from pymedphys._imports import numpy as np
from pymedphys._imports import pytest

from pymedphys import Grid
from pymedphys._grid.rearrangement import Rearrangement

from ._grid_fixtures import X, Y, Z, expected_values, make_grid, stored_values


def difference(z, y, x):
    """A second value at each point, as a dose difference would be."""
    return z - 2.0 * y + 3.0 * x


class _Labelled(Grid):
    """A subclass with no state of its own."""


class _WithDifference(Grid):
    """A subclass holding a second array on its points, and a label."""

    __slots__ = ("_difference", "_label")
    _difference: np.ndarray
    _label: str

    def __init__(self, values, coords, *, label, coordinate_system=None):
        super().__init__(values, coords, coordinate_system=coordinate_system)
        mesh = np.meshgrid(*(self.coords[name] for name in self.dims), indexing="ij")
        object.__setattr__(
            self, "_difference", difference(**dict(zip(self.dims, mesh)))
        )
        object.__setattr__(self, "_label", label)

    def _derive(self, rearrangement):
        derived = super()._derive(rearrangement)
        object.__setattr__(
            derived, "_difference", rearrangement.apply(self._difference)
        )
        object.__setattr__(derived, "_label", self._label)
        return derived


class _ForgetsItsState(Grid):
    """A subclass with state of its own that does not override the hook."""

    __slots__ = ("_label",)
    _label: str

    def __init__(self, values, coords, *, label):
        super().__init__(values, coords)
        object.__setattr__(self, "_label", label)


REVERSE_AND_PERMUTE = Rearrangement(
    selection=(slice(None), slice(None, None, -1), slice(1, None)),
    order=(2, 0, 1),
)


def test_derive_keeps_every_value_at_its_coordinates():
    grid = make_grid(coordinate_system="DICOM patient")
    derived = grid._derive(REVERSE_AND_PERMUTE)

    assert type(derived) is Grid
    assert derived.dims == ("x", "z", "y")
    assert derived.coordinate_system == "DICOM patient"
    assert np.array_equal(derived.coords["x"], X[1:])
    assert np.array_equal(derived.coords["z"], Z)
    assert np.array_equal(derived.coords["y"], Y[::-1])
    assert np.array_equal(derived.values, expected_values(derived))
    assert np.shares_memory(derived.values, grid.values)
    assert not derived.values.flags.writeable


def test_apply_gives_a_view_indexed_then_transposed():
    values = stored_values()
    applied = REVERSE_AND_PERMUTE.apply(values)

    assert np.shares_memory(applied, values)
    assert np.array_equal(applied, values[:, ::-1, 1:].transpose(2, 0, 1))


def test_apply_drops_a_dimension_selected_by_an_integer():
    values = stored_values()
    rearrangement = Rearrangement(selection=(slice(None), 1, slice(None)), order=(2, 0))
    applied = rearrangement.apply(values)

    assert np.shares_memory(applied, values)
    assert np.array_equal(applied, values[:, 1, :].T)


def test_apply_with_only_integers_gives_a_view_without_dimensions():
    values = stored_values()
    applied = Rearrangement(selection=(1, 2, 0), order=()).apply(values)

    assert applied.shape == ()
    assert np.shares_memory(applied, values)
    assert applied[()] == values[1, 2, 0]


def test_derive_refuses_an_integer_selection_until_isel_exists():
    rearrangement = Rearrangement(selection=(slice(None), 1, slice(None)), order=(0, 2))

    with pytest.raises(NotImplementedError):
        make_grid()._derive(rearrangement)


@pytest.mark.parametrize(
    "selection, order",
    [
        ((slice(None), slice(None)), (0,)),
        ((slice(None), slice(None)), (0, 0)),
        ((slice(None), slice(None)), (0, 2)),
        ((slice(None), 0), (0, 1)),
        ((slice(None),), (-1,)),
    ],
)
def test_order_must_list_each_kept_dimension_once(selection, order):
    with pytest.raises(ValueError, match="order"):
        Rearrangement(selection=selection, order=order)


@pytest.mark.parametrize("entry", [True, 1.0, None, [0], "x"])
def test_selection_holds_slices_and_integers_only(entry):
    with pytest.raises(TypeError, match="slice or an int"):
        Rearrangement(selection=(slice(None), entry), order=(0,))


def test_a_numpy_integer_selection_is_accepted():
    rearrangement = Rearrangement(selection=(np.int64(1), slice(None)), order=(1,))

    assert rearrangement.selection == (1, slice(None))
    assert type(rearrangement.selection[0]) is int


def test_apply_refuses_an_array_with_another_number_of_dimensions():
    with pytest.raises(ValueError, match="3 dimensions"):
        REVERSE_AND_PERMUTE.apply(np.zeros((2, 3)))


def test_derive_refuses_a_description_of_another_number_of_dimensions():
    with pytest.raises(ValueError, match="3 dimensions"):
        make_grid()._derive(Rearrangement(selection=(slice(None),), order=(0,)))


def test_a_subclass_without_state_survives_the_hook():
    grid = make_grid(cls=_Labelled)

    assert type(grid._derive(REVERSE_AND_PERMUTE)) is _Labelled
    assert type(grid.transpose("x", "y", "z")) is _Labelled


def test_a_subclass_moves_its_own_array_with_the_values():
    grid = _WithDifference(stored_values(), {"z": Z, "y": Y, "x": X}, label="3%/2 mm")

    for derived in (
        grid._derive(REVERSE_AND_PERMUTE),
        grid.transpose("y", "x", "z"),
        grid.with_coordinate_system("DICOM patient"),
    ):
        assert type(derived) is _WithDifference
        assert derived._label == "3%/2 mm"
        assert np.array_equal(derived.values, expected_values(derived))
        assert np.array_equal(
            derived._difference, expected_values(derived, function=difference)
        )


class _WithPrivateState(Grid):
    """A subclass with a name-mangled slot and an instance dictionary."""

    __slots__ = ("__secret", "__dict__")

    def __init__(self, values, coords):
        super().__init__(values, coords)
        object.__setattr__(self, "_WithPrivateState__secret", "kept")
        object.__setattr__(self, "note", "also kept")


@dataclasses.dataclass(frozen=True, slots=True, init=False, eq=False, repr=False)
class _Dose(Grid):
    """A frozen, slotted dataclass, which defines __getstate__ and __setstate__."""

    unit: str
    fraction: int

    def __init__(self, values, coords, *, unit, fraction):
        # Zero-argument super() fails in a slotted dataclass before Python 3.14.
        Grid.__init__(self, values, coords)
        object.__setattr__(self, "unit", unit)
        object.__setattr__(self, "fraction", fraction)


class _RefersToItself(Grid):
    """A subclass whose state refers back to the grid."""

    __slots__ = ("_itself",)

    def __init__(self, values, coords):
        super().__init__(values, coords)
        object.__setattr__(self, "_itself", self)


def _unmangled():
    """A subclass named only with underscores, so its private slot is not mangled."""
    cls = type("_", (Grid,), {"__slots__": ("__x",)})
    grid = cls(np.zeros(2), {"x": [0, 1]})
    object.__setattr__(grid, "__x", 1)
    return grid


def _slots_from_an_iterator():
    """A subclass whose __slots__ is an iterator, used up when it was made."""
    cls = type("_IterSlots", (Grid,), {"__slots__": iter(["label"])})
    grid = cls(np.zeros(2), {"x": [0, 1]})
    object.__setattr__(grid, "label", "a")
    return grid


class _Renamed(Grid):
    """A subclass renamed after it was made, as a decorator might."""

    __slots__ = ("__secret",)


_Renamed.__name__ = "_Dose"


def _renamed():
    grid = _Renamed(np.zeros(2), {"x": [0, 1]})
    object.__setattr__(grid, "_Renamed__secret", "kept")
    return grid


SUBCLASSES_WITH_STATE = [
    (
        lambda: _WithDifference(stored_values(), {"z": Z, "y": Y, "x": X}, label="a"),
        "'_difference', '_label'",
    ),
    (
        lambda: _WithPrivateState(stored_values(), {"z": Z, "y": Y, "x": X}),
        "'_WithPrivateState__secret', 'note'",
    ),
    (
        lambda: _Dose(np.arange(3.0), {"x": [0, 1, 2]}, unit="Gy", fraction=5),
        "'fraction', 'unit'",
    ),
    (lambda: _RefersToItself(np.zeros(2), {"x": [0, 1]}), "'_itself'"),
    (_unmangled, "'__x'"),
    (_slots_from_an_iterator, "'label'"),
    (_renamed, "'_Renamed__secret'"),
]


@pytest.mark.parametrize("make, names", SUBCLASSES_WITH_STATE)
@pytest.mark.parametrize("duplicate", [copy.copy, copy.deepcopy, pickle.dumps])
def test_copying_a_subclass_with_state_of_its_own_is_refused(make, names, duplicate):
    grid = make()

    with pytest.raises(TypeError, match=f"attributes of its own: {re.escape(names)}"):
        duplicate(grid)


class _Remembers(Grid):
    """A subclass that copies and pickles its state through its own __reduce__."""

    __slots__ = ("_label",)
    _label: str

    def __reduce__(self):
        return (*super().__reduce__(), {"_label": self._label})

    def __setstate__(self, state):
        for name, value in state.items():
            object.__setattr__(self, name, value)


@dataclasses.dataclass(frozen=True, slots=True, init=False, eq=False, repr=False)
class _RemembersDose(Grid):
    """A frozen, slotted dataclass whose own __reduce__ adds its fields."""

    unit: str

    def __reduce__(self):
        # Zero-argument super() fails in a slotted dataclass before Python 3.14.
        return (*Grid.__reduce__(self), self.__getstate__())


def _with_state(cls, **state):
    grid = cls._from_parts(
        values=stored_values(),
        coords={"z": Z, "y": Y, "x": X},
        fixed_coords={"t": 12.5},
        coordinate_system="IEC fixed",
    )
    for name, value in state.items():
        object.__setattr__(grid, name, value)
    return grid


@pytest.mark.parametrize(
    "cls, state", [(_Remembers, {"_label": "a"}), (_RemembersDose, {"unit": "Gy"})]
)
@pytest.mark.parametrize(
    "duplicate",
    [copy.copy, copy.deepcopy, lambda grid: pickle.loads(pickle.dumps(grid))],
    ids=["copy", "deepcopy", "pickle"],
)
def test_a_subclass_with_its_own_reduce_adds_its_state_to_the_grids(
    cls, state, duplicate
):
    grid = _with_state(cls, **state)
    copied = duplicate(grid)

    assert type(copied) is cls
    assert {name: getattr(copied, name) for name in state} == state
    assert dict(copied._fixed_coords) == {"t": 12.5}
    assert copied.coordinate_system == "IEC fixed"
    assert np.array_equal(copied.values, expected_values(copied))
    assert not copied.values.flags.writeable


class _Cached(Grid):
    """A subclass with no state of its own, but a cached property."""

    @functools.cached_property
    def maximum(self):
        return float(self.values.max())


@pytest.mark.parametrize(
    "duplicate",
    [copy.copy, copy.deepcopy, lambda grid: pickle.loads(pickle.dumps(grid))],
    ids=["copy", "deepcopy", "pickle"],
)
def test_a_cached_property_is_left_out_of_copies_and_computed_again(duplicate):
    grid = make_grid(cls=_Cached)
    maximum = grid.maximum
    copied = duplicate(grid)

    assert "maximum" not in vars(copied)
    assert copied.maximum == maximum


def test_a_subclass_that_does_not_override_the_hook_fails_loudly():
    grid = _ForgetsItsState(stored_values(), {"z": Z, "y": Y, "x": X}, label="a")
    derived = grid.transpose("x", "y", "z")

    with pytest.raises(AttributeError):
        _ = derived._label


# The slot for fixed coordinates, which stays empty until isel exists.


def _with_fixed_coordinate():
    return Grid._from_parts(
        values=stored_values(),
        coords={"z": Z, "y": Y, "x": X},
        fixed_coords={"t": 12.5},
        coordinate_system="DICOM patient",
    )


def test_the_constructor_states_no_fixed_coordinates():
    assert not make_grid()._fixed_coords


def test_fixed_coordinates_are_read_only():
    grid = _with_fixed_coordinate()

    assert dict(grid._fixed_coords) == {"t": 12.5}
    assert type(grid._fixed_coords["t"]) is float
    with pytest.raises(TypeError):
        grid._fixed_coords["t"] = 0.0


def test_fixed_coordinates_follow_a_derivation_and_a_pickle():
    grid = _with_fixed_coordinate()

    assert dict(grid.transpose("x", "y", "z")._fixed_coords) == {"t": 12.5}
    assert dict(pickle.loads(pickle.dumps(grid))._fixed_coords) == {"t": 12.5}


def test_repr_shows_a_fixed_coordinate():
    assert repr(_with_fixed_coordinate()).endswith(
        "    'x': 4 points, from 12 to -6\n    't': fixed at 12.5>"
    )


@pytest.mark.parametrize(
    "fixed_coords, error, message",
    [
        ({"z": 1.0}, ValueError, "also a dimension"),
        ({"t": np.nan}, ValueError, "finite"),
        ({"": 1.0}, ValueError, "empty"),
        ({1: 1.0}, TypeError, "must be a str"),
        ({"t": "1"}, TypeError, "real number"),
    ],
)
def test_fixed_coordinates_are_checked(fixed_coords, error, message):
    with pytest.raises(error, match=message):
        Grid._from_parts(
            values=stored_values(),
            coords={"z": Z, "y": Y, "x": X},
            fixed_coords=fixed_coords,
            coordinate_system=None,
        )
