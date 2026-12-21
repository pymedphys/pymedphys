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

"""What a `pymedphys.Grid` refuses: it is not an array, and nothing can be set on it."""

import copy
import enum
import operator

from pymedphys._imports import numpy as np
from pymedphys._imports import pytest

from ._grid_fixtures import make_grid


# Unpacking, list(), and a for loop all go through the same __iter__.
def test_unpacking_is_refused_with_the_ways_to_the_names_and_the_values():
    with pytest.raises(TypeError) as raised:
        _z, _y, _x = make_grid()

    message = str(raised.value)
    assert "unpacking grid.coords" in message
    assert "grid.values gives the values" in message


def test_membership_is_refused():
    with pytest.raises(TypeError, match=r"name in grid\.dims"):
        _ = "z" in make_grid()


@pytest.mark.parametrize("key", [0, (0, 1), slice(None), "x", Ellipsis])
def test_indexing_is_refused(key):
    with pytest.raises(TypeError, match=r"grid\.values"):
        _ = make_grid()[key]


@pytest.mark.parametrize(
    "convert", [np.asarray, np.array, np.asanyarray, np.ascontiguousarray]
)
def test_conversion_to_an_array_is_refused(convert):
    with pytest.raises(TypeError, match=r"grid\.values"):
        convert(make_grid())


@pytest.mark.parametrize(
    "function",
    [
        np.mean,
        np.max,
        np.nanmax,
        np.sum,
        np.transpose,
        np.shape,
        np.flip,
        lambda grid: np.concatenate([grid, grid]),
        lambda grid: np.where(grid, 1, 0),
    ],
)
def test_numpy_functions_are_refused(function):
    with pytest.raises(TypeError, match=r"grid\.values"):
        function(make_grid())


def test_a_ufunc_is_refused():
    with pytest.raises(TypeError, match=r"grid\.values"):
        np.sqrt(make_grid())
    # Only __array_ufunc__ refuses a grid given as out: without it, NumPy
    # refuses one with a message of its own.
    with pytest.raises(TypeError, match=r"grid\.values"):
        np.sqrt(np.ones((2, 3, 4)), out=make_grid())


BINARY_OPERATORS = [
    operator.add,
    operator.sub,
    operator.mul,
    operator.truediv,
    operator.floordiv,
    operator.mod,
    divmod,
    operator.pow,
    operator.matmul,
    operator.lt,
    operator.le,
    operator.gt,
    operator.ge,
    operator.and_,
    operator.or_,
    operator.xor,
    operator.lshift,
    operator.rshift,
]


@pytest.mark.parametrize("operation", BINARY_OPERATORS)
@pytest.mark.parametrize("grid_first", [True, False])
def test_each_operator_and_its_reflection_is_refused(operation, grid_first):
    operands = (make_grid(), 2) if grid_first else (2, make_grid())

    with pytest.raises(TypeError, match=r"grid\.values"):
        operation(*operands)


# NumPy dispatches an operation with an array through the same ufunc hook for
# every operator, so a few stand for the rest.
@pytest.mark.parametrize("operation", [operator.add, operator.lt, operator.matmul])
@pytest.mark.parametrize("other", ["array", "grid"])
@pytest.mark.parametrize("grid_first", [True, False])
def test_operations_with_an_array_or_a_grid_are_refused(operation, other, grid_first):
    grid = make_grid()
    operand = {"array": np.ones((2, 3, 4)), "grid": make_grid()}[other]
    operands = (grid, operand) if grid_first else (operand, grid)

    with pytest.raises(TypeError, match=r"grid\.values"):
        operation(*operands)


@pytest.mark.parametrize(
    "operation", [operator.neg, operator.pos, operator.abs, operator.invert]
)
def test_unary_operators_are_refused(operation):
    with pytest.raises(TypeError, match=r"grid\.values"):
        operation(make_grid())


def test_in_place_arithmetic_is_refused():
    grid = make_grid()

    with pytest.raises(TypeError, match=r"grid\.values"):
        grid += 1


def test_equality_is_identity():
    grid = make_grid()

    assert grid == grid  # pylint: disable = comparison-with-itself
    assert grid != make_grid()
    assert grid != copy.copy(grid)
    assert len({grid, grid, make_grid()}) == 2


def test_comparison_with_an_array_is_refused():
    with pytest.raises(TypeError, match=r"grid\.values"):
        _ = make_grid() == np.ones((2, 3, 4))


@pytest.mark.parametrize(
    "name", ["values", "coords", "dims", "coordinate_system", "_values", "other"]
)
def test_attributes_cannot_be_set_or_deleted(name):
    grid = make_grid()

    with pytest.raises(AttributeError, match="cannot be changed"):
        setattr(grid, name, None)
    with pytest.raises(AttributeError, match="cannot be changed"):
        delattr(grid, name)


def test_setting_the_coordinate_system_points_to_with_coordinate_system():
    with pytest.raises(AttributeError, match=r"grid\.with_coordinate_system"):
        make_grid().coordinate_system = "DICOM patient"


class _Attribute(str, enum.Enum):
    """Attribute names held in an enumeration, whose repr is not the text."""

    VALUES = "values"
    COORDINATE_SYSTEM = "coordinate_system"


def test_an_attribute_named_by_a_subclass_of_str_is_refused_by_its_text():
    grid = make_grid()

    with pytest.raises(AttributeError) as raised:
        setattr(grid, _Attribute.VALUES, None)
    assert "so 'values' cannot be set or deleted" in str(raised.value)

    with pytest.raises(AttributeError, match=r"grid\.with_coordinate_system"):
        delattr(grid, _Attribute.COORDINATE_SYSTEM)
