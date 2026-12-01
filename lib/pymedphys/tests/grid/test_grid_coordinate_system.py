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

"""`Grid.with_coordinate_system` states a system, and never removes or replaces one.

When it refuses, its message says how to rebuild the grid instead. The tests
run each instruction as the message gives it, on the grid that was refused,
and check that only the coordinate system changed.
"""

# The tests run each instruction in a message as a caller would copy it, and
# reach the grid's protected state.
# pylint: disable = eval-used, protected-access, unidiomatic-typecheck

from pymedphys._imports import numpy as np
from pymedphys._imports import pytest

import pymedphys
from pymedphys import Grid

from ._grid_fixtures import expected_values, make_grid


class _Labelled(Grid):
    """A subclass with no state of its own."""


def _instructions(message):
    """The lines of code in an error message, as a caller would copy them."""
    return [
        line.strip()
        for line in message.splitlines()
        if line.startswith("    ") and line.strip()
    ]


def _assert_only_the_system_differs(actual, grid, coordinate_system):
    assert actual is not grid
    assert actual.coordinate_system == coordinate_system
    assert actual.dims == grid.dims
    assert actual.values.dtype == grid.values.dtype
    assert actual.values.strides == grid.values.strides
    assert np.shares_memory(actual.values, grid.values)
    assert dict(actual._fixed_coords) == dict(grid._fixed_coords)
    assert np.array_equal(actual.values, grid.values)
    for name in grid.dims:
        assert np.array_equal(actual.coords[name], grid.coords[name])


def test_states_a_system_on_a_grid_that_states_none():
    grid = make_grid()
    stated = grid.with_coordinate_system("DICOM patient")

    _assert_only_the_system_differs(stated, grid, "DICOM patient")
    assert np.array_equal(stated.values, expected_values(stated))
    assert grid.coordinate_system is None


def test_accepts_the_system_the_grid_states():
    grid = make_grid(coordinate_system="DICOM patient")

    assert grid.with_coordinate_system("DICOM patient") is grid


def test_a_subclass_keeps_its_type():
    grid = make_grid(cls=_Labelled)

    assert type(grid.with_coordinate_system("IEC fixed")) is _Labelled


def test_refuses_to_remove_a_stated_system():
    grid = make_grid(coordinate_system="DICOM patient")

    with pytest.raises(ValueError, match="cannot remove") as raised:
        grid.with_coordinate_system(None)

    message = str(raised.value)
    assert "'DICOM patient'" in message
    assert _instructions(message) == [
        "pymedphys.Grid(grid.values, grid.coords)",
        "other.with_coordinate_system('DICOM patient')",
    ]


def test_the_instructions_after_a_refused_removal_work():
    grid = make_grid(coordinate_system="DICOM patient")
    other = make_grid().transpose("x", "y", "z")
    with pytest.raises(ValueError) as raised:
        grid.with_coordinate_system(None)
    rebuild, state_other = _instructions(str(raised.value))

    rebuilt = eval(rebuild, {"pymedphys": pymedphys, "grid": grid})
    _assert_only_the_system_differs(rebuilt, grid, None)

    stated = eval(state_other, {"other": other})
    _assert_only_the_system_differs(stated, other, "DICOM patient")


def test_refuses_to_replace_a_stated_system():
    grid = make_grid(coordinate_system="DICOM patient")

    with pytest.raises(ValueError, match="cannot replace") as raised:
        grid.with_coordinate_system("IEC fixed")

    message = str(raised.value)
    assert "'DICOM patient'" in message
    assert "'IEC fixed'" in message
    assert "converted, not relabelled" in message
    assert _instructions(message) == [
        "pymedphys.Grid(grid.values, grid.coords, coordinate_system='IEC fixed')",
        "pymedphys.Grid(grid.values, grid.coords)",
    ]


def test_the_instructions_after_a_refused_replacement_work():
    grid = make_grid(coordinate_system="DICOM patient").transpose("y", "x", "z")
    with pytest.raises(ValueError) as raised:
        grid.with_coordinate_system("IEC fixed")
    relabel, unstate = _instructions(str(raised.value))
    namespace = {"pymedphys": pymedphys, "grid": grid}

    _assert_only_the_system_differs(
        eval(relabel, namespace),
        grid,
        "IEC fixed",
    )
    _assert_only_the_system_differs(
        eval(unstate, namespace),
        grid,
        None,
    )


def _unusual_grid():
    """Integer values stored column-major, a single-point dimension, a name
    with a space in it, and descending coordinates."""
    values = np.asfortranarray(np.arange(2 * 1 * 3, dtype=np.int16).reshape(2, 1, 3))
    return Grid(
        values,
        {
            "gantry angle": [180.0, 90.0],
            "y": [5.0],
            "x": [-1.0, 0.0, 2.5],
        },
        coordinate_system="IEC fixed",
    )


def test_the_instructions_rebuild_an_unusual_grid_exactly():
    grid = _unusual_grid()
    assert grid.values.flags.f_contiguous
    with pytest.raises(ValueError) as raised:
        grid.with_coordinate_system("DICOM patient")
    relabel, unstate = _instructions(str(raised.value))
    namespace = {"pymedphys": pymedphys, "grid": grid}

    for instruction, coordinate_system in ((relabel, "DICOM patient"), (unstate, None)):
        rebuilt = eval(instruction, namespace)
        assert type(rebuilt) is Grid
        _assert_only_the_system_differs(rebuilt, grid, coordinate_system)


def test_names_of_systems_are_compared_exactly():
    grid = make_grid(coordinate_system="DICOM patient")

    with pytest.raises(ValueError, match="cannot replace"):
        grid.with_coordinate_system("DICOM Patient")


def test_a_name_is_quoted_so_that_the_instruction_runs():
    grid = make_grid(coordinate_system="site's own")

    with pytest.raises(ValueError) as raised:
        grid.with_coordinate_system('the "other" system')
    relabel = _instructions(str(raised.value))[0]

    rebuilt = eval(relabel, {"pymedphys": pymedphys, "grid": grid})
    assert rebuilt.coordinate_system == 'the "other" system'


def test_none_on_a_grid_that_states_none_is_refused():
    with pytest.raises(TypeError, match="must be a str"):
        make_grid().with_coordinate_system(None)


@pytest.mark.parametrize("coordinate_system", [1, b"IEC fixed"])
def test_a_system_that_is_not_a_string_is_refused(coordinate_system):
    with pytest.raises(TypeError, match="must be a str"):
        make_grid().with_coordinate_system(coordinate_system)


def test_an_empty_system_is_refused():
    with pytest.raises(ValueError, match="empty"):
        make_grid().with_coordinate_system("")
