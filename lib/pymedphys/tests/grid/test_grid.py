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

"""`pymedphys.Grid`: construction, members, transpose, representation, and copies."""

# The tests reach the grid's protected state, and compare types exactly
# because a subclass in place of a Grid would be wrong.
# pylint: disable = protected-access, unidiomatic-typecheck

import ast
import contextlib
import copy
import enum
import inspect
import pathlib
import pickle
import re
import sys
import warnings
from collections.abc import Mapping

from pymedphys._imports import numpy as np
from pymedphys._imports import pytest

import pymedphys
from pymedphys import Grid

from ._grid_fixtures import X, Y, Z, expected_values, make_grid, stored_values

GRID_PACKAGE = pathlib.Path(pymedphys.__file__).parent / "_grid"
GRID_MODULES = sorted(GRID_PACKAGE.glob("*.py"))


# Construction


def test_members_describe_the_arguments():
    values = stored_values()
    grid = Grid(values, {"z": Z, "y": Y, "x": X}, coordinate_system="DICOM patient")

    assert grid.dims == ("z", "y", "x")
    assert isinstance(grid.dims, tuple)
    assert grid.coordinate_system == "DICOM patient"
    assert np.array_equal(grid.values, values)
    for name, expected in zip(grid.dims, (Z, Y, X)):
        assert np.array_equal(grid.coords[name], expected)
    assert np.array_equal(grid.values, expected_values(grid))


def test_coordinate_system_defaults_to_not_stated():
    assert make_grid().coordinate_system is None


def test_unpacking_coords_gives_the_names():
    z, y, x = make_grid().coords

    assert (z, y, x) == ("z", "y", "x")


def test_coords_is_a_read_only_mapping_in_the_order_of_the_dimensions():
    grid = make_grid()

    assert isinstance(grid.coords, Mapping)
    assert list(grid.coords) == list(grid.dims)
    assert len(grid.coords) == 3
    with pytest.raises(TypeError):
        grid.coords["z"] = Z
    with pytest.raises(TypeError):
        del grid.coords["z"]


def test_coordinates_are_read_only_float64_copies():
    z = np.array([-7.5, 2.5])
    grid = Grid(stored_values(), {"z": z, "y": Y, "x": X})

    z[0] = 100.0
    assert grid.coords["z"][0] == -7.5
    for name in grid.dims:
        coordinates = grid.coords[name]
        assert coordinates.dtype == np.float64
        assert coordinates.ndim == 1
        assert not coordinates.flags.writeable
        with pytest.raises(ValueError, match="read-only"):
            coordinates[0] = 0.0
        with pytest.raises(ValueError, match="WRITEABLE"):
            coordinates.flags.writeable = True


@pytest.mark.parametrize(
    "coordinates",
    [
        np.array([3, 7], dtype=np.int16),
        np.array([3, 7], dtype=np.uint8),
        np.array([3.1, 7.2], dtype=np.float32),
        np.array([3.1, 7.2], dtype=np.float16),
        [3, 7],
        (3.5, 7.25),
    ],
)
def test_real_coordinates_are_converted_to_float64_exactly(coordinates):
    grid = Grid(np.zeros(2), {"x": coordinates})

    assert grid.coords["x"].dtype == np.float64
    assert np.array_equal(grid.coords["x"], np.asarray(coordinates, dtype=np.float64))


def test_coordinates_may_descend_be_uneven_or_be_single():
    grid = Grid(
        np.zeros((1, 3)),
        {"z": [5.0], "x": [9.0, 2.0, 1.5]},
    )

    assert np.array_equal(grid.coords["z"], [5.0])
    assert np.array_equal(grid.coords["x"], [9.0, 2.0, 1.5])


def test_values_are_a_read_only_view_of_the_callers_array():
    values = stored_values()
    grid = Grid(values, {"z": Z, "y": Y, "x": X})

    assert np.shares_memory(grid.values, values)
    assert not grid.values.flags.writeable
    assert values.flags.writeable
    with pytest.raises(ValueError, match="read-only"):
        grid.values[0, 0, 0] = 0.0

    # The grid does not copy, so a write to the caller's own array shows.
    values[0, 0, 0] = -1.0
    assert grid.values[0, 0, 0] == -1.0


def test_values_cannot_be_made_writeable_through_a_grid():
    grid = make_grid()
    transposed = grid.transpose("x", "y", "z")

    for values in (grid.values, transposed.values, grid.values.view()):
        with pytest.raises(ValueError, match="WRITEABLE"):
            values.flags.writeable = True
    assert np.array_equal(grid.values, stored_values())


def test_changing_the_shape_of_a_returned_array_leaves_the_grid_alone():
    grid = make_grid()
    resized = grid.values
    resized.resize((4, 3, 2))
    grid.coords["x"].resize((1, 4))
    with warnings.catch_warnings():
        # Setting the shape in place is deprecated from NumPy 2.5, but works.
        warnings.simplefilter("ignore", DeprecationWarning)
        reshaped = grid.values
        reshaped.shape = (6, 4)
        grid.coords["y"].shape = (3, 1)

    assert grid.values.shape == (2, 3, 4)
    assert np.array_equal(grid.values, expected_values(grid))
    assert {name: grid.coords[name].shape for name in grid.dims} == {
        "z": (2,),
        "y": (3,),
        "x": (4,),
    }
    assert np.array_equal(grid.coords["x"], X)
    assert np.shares_memory(resized, grid.values)


def test_changing_the_strides_or_dtype_of_a_returned_array_leaves_the_grid_alone():
    # A square grid, where reversed strides keep the shape and labels.
    grid = Grid(np.array([[0.0, 1.0], [10.0, 11.0]]), {"y": [0, 1], "x": [0, 1]})
    with warnings.catch_warnings():
        # Setting strides or dtype in place is deprecated from NumPy 2.5.
        warnings.simplefilter("ignore", DeprecationWarning)
        values = grid.values
        values.strides = values.strides[::-1]
        coordinates = grid.coords["x"]
        coordinates.dtype = np.int64

    assert values[0, 1] == 10.0
    assert grid.values[0, 1] == 1.0
    assert grid.values.strides == (16, 8)
    assert grid.coords["x"].dtype == np.float64
    assert np.array_equal(grid.coords["x"], [0.0, 1.0])


def _arrays_behind(array):
    """The array, and every array its base attributes lead to."""
    while isinstance(array, np.ndarray):
        yield array
        array = array.base


def test_no_array_behind_a_returned_array_holds_the_grids_layout():
    # A square grid, where reversed strides keep the shape and labels.
    grid = Grid(np.array([[0.0, 1.0], [10.0, 11.0]]), {"y": [0, 10], "x": [0, 1]})
    reached = [*_arrays_behind(grid.values), *_arrays_behind(grid.coords["x"])]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        for array in reached:
            for change in (
                lambda a: a.resize(a.shape[::-1], refcheck=False),
                lambda a: setattr(a, "strides", a.strides[::-1]),
                lambda a: setattr(a, "dtype", np.int64),
            ):
                with contextlib.suppress(ValueError, TypeError, AttributeError):
                    change(array)

    assert grid.values.shape == (2, 2)
    assert grid.values.strides == (16, 8)
    assert np.array_equal(grid.values, [[0.0, 1.0], [10.0, 11.0]])
    assert grid.coords["x"].dtype == np.float64
    assert np.array_equal(grid.coords["x"], [0.0, 1.0])


def test_a_write_into_returned_coordinates_leaves_the_grid_alone():
    grid = make_grid()
    # NumPy 2.5's ufunc.at ignores the write flag; other versions refuse.
    with contextlib.suppress(ValueError):
        np.add.at(grid.coords["x"], 0, 100.0)

    assert np.array_equal(grid.coords["x"], X)


def test_each_access_gives_a_new_array():
    grid = make_grid()

    first, second = grid.values, grid.values
    assert first is not second
    first, second = grid.coords["x"], grid.coords["x"]
    assert first is not second


def test_a_view_is_wrapped_as_it_is_laid_out():
    values = np.asfortranarray(stored_values())[:, ::-1, :]
    grid = Grid(values, {"z": Z, "y": Y[::-1], "x": X})

    assert np.shares_memory(grid.values, values)
    assert grid.values.strides == values.strides
    assert np.array_equal(grid.values, expected_values(grid))


@pytest.mark.parametrize("dtype", [np.bool_, np.int16, np.uint8, np.float32])
def test_values_keep_their_dtype(dtype):
    values = np.ones((2, 3), dtype=dtype)

    assert Grid(values, {"y": [0, 1], "x": [0, 1, 2]}).values.dtype == dtype


def _dtype_details(dtype):
    """What NumPy's dtype equality ignores, beside the dtype itself."""
    return dtype, dtype.type, dtype.char, dtype.metadata, dtype.isalignedstruct


DTYPES_WITH_DETAILS = {
    "metadata": np.ones(2, dtype=np.dtype("f8", metadata={"unit": "Gy"})),
    "longlong": np.ones(2, dtype=np.longlong),
    "big-endian": np.ones(2, dtype=">f8"),
}


@pytest.mark.parametrize(
    "values", DTYPES_WITH_DETAILS.values(), ids=DTYPES_WITH_DETAILS
)
@pytest.mark.parametrize(
    "duplicate",
    [
        lambda obj: obj,
        copy.copy,
        copy.deepcopy,
        lambda obj: pickle.loads(pickle.dumps(obj)),
    ],
    ids=["original", "copy", "deepcopy", "pickle"],
)
def test_values_keep_every_detail_of_their_dtype(values, duplicate):
    grid = duplicate(Grid(values, {"x": [0, 1]}))
    # NumPy's own pickle of an array of longlong gives int64.
    expected = _dtype_details(duplicate(values).dtype)

    assert _dtype_details(grid.values.dtype) == expected
    assert _dtype_details(grid._values.dtype) == expected


STRUCTURED = {
    "structured": np.array(
        [(1.25, 0.05), (8.0, 0.10)], dtype=[("dose", "f8"), ("uncertainty", "f8")]
    ),
    "aligned": np.zeros(2, dtype=np.dtype([("dose", "f8"), ("n", "i4")], align=True)),
    # A record alone is not stacked from entries, so is told to index itself.
    "a-record": np.array([(1.0, 2)], dtype=[("dose", "f8"), ("n", "i4")])[0],
}


@pytest.mark.parametrize("values", STRUCTURED.values(), ids=STRUCTURED)
def test_values_with_named_fields_are_refused(values):
    # Renaming the fields of any array that shares the dtype, even a copy,
    # renames them in place, so a grid of such values could change.
    with pytest.raises(TypeError, match=r"named fields.*values\['dose'\]"):
        Grid(values, {"x": [0, 1]})


def test_a_record_array_is_refused_as_a_subclass_then_for_its_fields():
    record = np.rec.array([(1.0, 2), (3.0, 4)], dtype=[("dose", "f8"), ("n", "i4")])

    with pytest.raises(TypeError) as raised:
        Grid(record, {"x": [0, 1]})
    assert str(raised.value).startswith(
        "values is an array of type 'recarray', a subclass of numpy.ndarray"
    )
    assert "numpy.recarray" in str(raised.value)
    with pytest.raises(TypeError, match=r"named fields.*values\['dose'\]"):
        Grid(np.asarray(record), {"x": [0, 1]})
    grid = Grid(np.asarray(record)["dose"], {"x": [0, 1]})

    assert grid.values.tolist() == [1.0, 3.0]
    assert np.shares_memory(grid.values, record)


def test_values_of_a_structured_dtype_without_fields_are_refused():
    with pytest.raises(TypeError, match="no fields"):
        Grid(np.empty(2, dtype=[]), {"x": [0, 1]})


def test_a_grid_holds_one_field_of_structured_values():
    # A copy of an array shares its dtype, so the table is made afresh.
    values = np.array(
        [(1.25, 0.05), (8.0, 0.10)], dtype=[("dose", "f8"), ("uncertainty", "f8")]
    )
    grid = Grid(values["dose"], {"x": [0, 1]})
    renamed = values.copy()
    renamed.dtype.names = ("uncertainty", "dose")

    assert np.array_equal(grid.values, [1.25, 8.0])
    assert np.shares_memory(grid.values, values)


def test_values_may_be_a_nested_list():
    grid = Grid([[1, 2, 3], [4, 5, 6]], {"y": [0, 1], "x": [0, 1, 2]})

    assert np.array_equal(grid.values, [[1, 2, 3], [4, 5, 6]])
    assert not grid.values.flags.writeable


def test_a_grids_members_rebuild_it():
    grid = make_grid(coordinate_system="IEC fixed")
    rebuilt = Grid(grid.values, grid.coords, coordinate_system=grid.coordinate_system)

    assert rebuilt.dims == grid.dims
    assert rebuilt.coordinate_system == grid.coordinate_system
    assert np.shares_memory(rebuilt.values, grid.values)
    for name in grid.dims:
        assert np.array_equal(rebuilt.coords[name], grid.coords[name])


def test_names_are_any_non_empty_string_compared_exactly():
    grid = Grid(
        np.zeros((2, 3, 4)),
        {"X": [0, 1], "x": [0, 1, 2], "crossline position": [0, 1, 2, 3]},
    )

    assert grid.dims == ("X", "x", "crossline position")
    assert grid.coords["X"].size == 2
    assert grid.coords["x"].size == 3
    assert grid.transpose("x", "crossline position", "X").values.shape == (3, 4, 2)


class _Axis(str, enum.Enum):
    X = "x"
    Y = "y"


class _System(str, enum.Enum):
    DICOM = "DICOM patient"


def test_a_string_enum_is_stored_as_its_text():
    grid = Grid(
        np.zeros((2, 3)),
        {_Axis.Y: [0, 1], _Axis.X: [0, 1, 2]},
        coordinate_system=_System.DICOM,
    )

    assert grid.dims == ("y", "x")
    assert [type(name) for name in grid.dims] == [str, str]
    assert grid.coords["x"].size == 3
    assert grid.transpose(_Axis.X, "y").dims == ("x", "y")
    assert grid.coordinate_system == "DICOM patient"
    assert type(grid.coordinate_system) is str
    assert grid.with_coordinate_system("DICOM patient") is grid

    stated = make_grid().with_coordinate_system(_System.DICOM)
    assert stated.coordinate_system == "DICOM patient"
    assert type(stated.coordinate_system) is str


class _CaseInsensitive(str):
    """A string that compares equal to any string with the same letters."""

    def __eq__(self, other):
        return isinstance(other, str) and self.lower() == other.lower()

    def __hash__(self):
        return hash(self.lower())


def test_transpose_matches_names_by_their_text():
    grid = Grid(np.zeros((2, 3)), {"y": [0, 1], "x": [0, 1, 2]})

    with pytest.raises(ValueError, match="the grid has no 'X'"):
        grid.transpose(_CaseInsensitive("X"), "y")
    transposed = grid.transpose(_CaseInsensitive("x"), "y")
    assert transposed.dims == ("x", "y")
    assert [type(name) for name in transposed.dims] == [str, str]


def test_selection_matches_names_by_their_text():
    grid = Grid([[1, 2], [3, 4]], {"X": [0, 1], "x": [0, 1]})
    upper = _CaseInsensitive("X")
    positions = {upper: 0}
    selections = grid.sel(positions), grid.sel(**positions), grid.isel(**positions)
    for selected in selections:
        np.testing.assert_array_equal(selected.values, [1, 2])
        assert selected.fixed_coords == {"X": 0}
        assert selected.drop_fixed(upper).fixed_coords == {}
    assert grid.sel({upper: 0}, x=1).values.item() == 2
    np.testing.assert_array_equal(grid.sum(upper).values, [4, 6])
    np.testing.assert_array_equal(grid.interp(**positions).values, [1, 2])
    with pytest.raises(ValueError, match="once"):
        grid.sel({upper: 0}, X=0)


def test_a_string_subclass_name_is_stored_as_str():
    grid = Grid(np.zeros(2), {np.str_("x"): [0, 1]})

    assert grid.dims == ("x",)
    assert type(grid.dims[0]) is str


class _Truthy(str):
    """Text that is true whatever it holds."""

    def __bool__(self):
        return True


class _Falsy(str):
    """Text that is false whatever it holds."""

    def __bool__(self):
        return False


def test_an_empty_name_is_refused_whatever_its_truth_value():
    # The grid stores the text, which transpose and copying check again.
    with pytest.raises(ValueError, match="^Each dimension name must not be empty"):
        Grid(np.zeros(2), {_Truthy(""): [0, 1]})
    with pytest.raises(ValueError, match="^coordinate_system must not be an empty"):
        Grid(np.zeros(2), {"x": [0, 1]}, coordinate_system=_Truthy(""))
    with pytest.raises(ValueError, match="^coordinate_system must not be an empty"):
        make_grid().with_coordinate_system(_Truthy(""))


def test_a_name_is_taken_by_its_text_whatever_its_truth_value():
    grid = Grid(
        np.zeros((2, 3)),
        {_Falsy("y"): [0, 1], "x": [0, 1, 2]},
        coordinate_system=_Falsy("IEC fixed"),
    )

    assert grid.dims == ("y", "x")
    assert grid.coordinate_system == "IEC fixed"
    assert grid.transpose("x", "y").dims == ("x", "y")
    for copied in (
        copy.copy(grid),
        copy.deepcopy(grid),
        pickle.loads(pickle.dumps(grid)),
    ):
        assert copied.dims == ("y", "x")
        assert copied.coordinate_system == "IEC fixed"
    stated = make_grid().with_coordinate_system(_Falsy("DICOM patient"))
    assert stated.coordinate_system == "DICOM patient"


@pytest.mark.parametrize(
    "coords",
    [
        (Z, Y, X),
        [Z, Y, X],
        np.stack([Z, Z]),
    ],
)
def test_coordinates_without_names_are_refused(coords):
    with pytest.raises(TypeError, match="name of each dimension.*has type"):
        Grid(stored_values(), coords)


@pytest.mark.parametrize("name", [0, None, b"x", ("x",)])
def test_a_name_that_is_not_a_string_is_refused(name):
    with pytest.raises(TypeError, match="must be a str"):
        Grid(np.zeros(2), {name: [0, 1]})


def test_an_empty_name_is_refused():
    with pytest.raises(ValueError, match="empty"):
        Grid(np.zeros(2), {"": [0, 1]})


def test_a_different_number_of_names_and_dimensions_is_refused():
    with pytest.raises(ValueError, match="3 dimensions.*2 names"):
        Grid(stored_values(), {"z": Z, "y": Y})


def test_coordinates_listed_in_the_wrong_order_are_refused():
    # The grid has a different length along every dimension, so a wrong
    # order cannot match every length.
    with pytest.raises(
        ValueError, match=r"2 points along dimension 0.*coords\['x'\] has 4"
    ):
        Grid(stored_values(), {"x": X, "y": Y, "z": Z})


@pytest.mark.parametrize(
    "coordinates, message",
    [
        (np.float64(2.0), "one-dimensional"),
        (np.zeros((2, 1)), "one-dimensional"),
        (np.array([0.0, np.nan]), "finite"),
        (np.array([0.0, np.inf]), "finite"),
        (np.array([-np.inf, 0.0]), "finite"),
        (np.array([0.0, 0.0]), "strictly ascending or strictly descending"),
        (np.array([0.0, 1.0, 1.0]), "strictly ascending or strictly descending"),
        (np.array([0.0, 2.0, 1.0]), "strictly ascending or strictly descending"),
        (np.array([3.0, 2.0, 2.5]), "strictly ascending or strictly descending"),
    ],
)
def test_coordinates_must_be_one_dimensional_finite_and_monotonic(coordinates, message):
    size = np.size(coordinates)
    with pytest.raises(ValueError, match=message):
        Grid(np.zeros(size), {"x": coordinates})


@pytest.mark.parametrize(
    "coordinates", [[-1e308, 1e308], [1e308, -1e308], [-1e308, 0.0, 1e308]]
)
def test_extreme_coordinates_are_ordered_without_overflow(coordinates):
    with np.errstate(all="raise"):
        grid = Grid(np.zeros(len(coordinates)), {"x": coordinates})

    assert np.array_equal(grid.coords["x"], coordinates)


def test_an_extreme_reversal_is_named_without_overflow():
    with (
        np.errstate(all="raise"),
        pytest.raises(
            ValueError, match=r"coordinates 1 and 2 are 1e\+308 and -1e\+308"
        ),
    ):
        Grid(np.zeros(3), {"x": [-1e308, 1e308, -1e308]})


def test_the_first_repeated_or_reversed_coordinate_is_named():
    with pytest.raises(ValueError, match=r"coordinates 2 and 3 are 2\.0 and 1\.5"):
        Grid(np.zeros(4), {"x": [0.0, 1.0, 2.0, 1.5]})


@pytest.mark.parametrize(
    "coordinates",
    [
        np.array([True, False]),
        np.array([1 + 0j, 2 + 0j]),
        np.array(["0", "1"]),
        np.array([0.0, 1.0], dtype=object),
        np.array(["2026-01-01", "2026-01-02"], dtype="datetime64[D]"),
    ],
)
def test_coordinates_that_are_not_real_numbers_are_refused(coordinates):
    held = re.escape(str(coordinates.dtype))
    # An array of dtype object can hold masked arrays, so its refusal says
    # how to deal with them.
    advice = r" .*masked arrays.*" if coordinates.dtype.kind == "O" else ""

    with pytest.raises(
        TypeError, match=rf"real numbers, but has dtype {held}\.{advice}$"
    ):
        Grid(np.zeros(2), {"x": coordinates})


@pytest.mark.parametrize("flag", [True, np.bool_(True), np.array(True)])
@pytest.mark.parametrize("container", [list, tuple])
def test_boolean_flags_cannot_be_mixed_with_real_coordinates(flag, container):
    with pytest.raises(TypeError, match="contains a Boolean"):
        Grid(np.zeros(3), {"x": container([0.0, flag, 20.0])})


def test_values_without_dimensions_are_refused():
    with pytest.raises(ValueError, match="at least one dimension"):
        Grid(np.float64(1.0), {})


def test_a_dimension_without_coordinates_is_refused():
    with pytest.raises(ValueError, match="at least one coordinate"):
        Grid(np.zeros((0, 2)), {"y": [], "x": [0, 1]})


def test_variable_width_strings_are_refused_with_a_way_round():
    values = np.array(["air", "bone"], dtype="T")

    with pytest.raises(
        TypeError, match=r"StringDType.*numpy\.array\(values\.tolist\(\)\)"
    ) as raised:
        Grid(values, {"x": [0, 1]})
    assert "astype(object)" not in str(raised.value)
    assert Grid(np.array(values.tolist()), {"x": [0, 1]}).values.dtype == "<U4"


_TEXT_ROWS = [["pass", "fail"], ["fail", "pass"]]


@pytest.mark.parametrize("rows", [1, 2])
@pytest.mark.parametrize("container", [list, tuple])
def test_variable_width_strings_in_a_list_or_tuple_are_refused_with_a_way_round(
    container, rows
):
    values = container(np.array(row, dtype="T") for row in _TEXT_ROWS[:rows])
    coords = {"y": list(range(rows)), "x": [0, 1]}

    with pytest.raises(TypeError) as raised:
        Grid(values, coords)
    message = str(raised.value)
    assert message.startswith("values has dtype StringDType() once NumPy stacks it")
    assert (
        "[row.tolist() for row in values] for a list or tuple of such rows" in message
    )
    assert message.endswith("the grid then stacks the text at a fixed width.")
    assert "numpy.array(values.tolist())" not in message
    grid = Grid([row.tolist() for row in values], coords)

    assert grid.values.tolist() == _TEXT_ROWS[:rows]
    assert grid.values.dtype == "<U4"


def test_the_way_round_for_variable_width_strings_beside_other_rows_works():
    values = [np.array(["pass", "fail"], dtype="T"), ["x", "yy"]]

    with pytest.raises(TypeError, match="Replace each NumPy array of that dtype"):
        Grid(values, {"y": [0, 1], "x": [0, 1]})
    grid = Grid([values[0].tolist(), values[1]], {"y": [0, 1], "x": [0, 1]})

    assert grid.values.tolist() == [["pass", "fail"], ["x", "yy"]]


def test_the_way_round_for_variable_width_strings_of_two_kinds_works():
    # Rows that mark a missing string in different ways stack to dtype object.
    # Pylint cannot see the dtype classes that NumPy makes at import.
    string_dtype = np.dtypes.StringDType  # pylint: disable=no-member
    values = [
        np.array(["pass", "fail"], dtype=string_dtype(na_object=None)),
        np.array(["fail", "pass"], dtype=string_dtype(na_object=np.nan)),
    ]

    with pytest.raises(TypeError, match="dtype object") as raised:
        Grid(values, {"y": [0, 1], "x": [0, 1]})
    assert "its .tolist()" in str(raised.value)
    listed = [row.tolist() for row in values]

    assert Grid(listed, {"y": [0, 1], "x": [0, 1]}).values.tolist() == _TEXT_ROWS
    as_text = Grid(np.asarray(listed, dtype=str), {"y": [0, 1], "x": [0, 1]})
    assert as_text.values.tolist() == _TEXT_ROWS


def test_the_way_round_for_rows_of_two_kinds_keeps_a_missing_string_apart():
    # Pylint cannot see the dtype classes that NumPy makes at import.
    string_dtype = np.dtypes.StringDType  # pylint: disable=no-member
    values = [
        np.array(["pass", None], dtype=string_dtype(na_object=None)),
        np.array(["None", "fail"], dtype=string_dtype(na_object=np.nan)),
    ]
    coords = {"y": [0, 1], "x": [0, 1]}

    with pytest.raises(TypeError, match="dtype object") as raised:
        Grid(values, coords)
    message = str(raised.value)
    assert "first replace each NumPy array of variable-width text" in message
    assert "each missing entry, such as None or NaN, with a label of your" in message
    assert 'would write it as the text "None" or "nan"' in message
    # What the message warns of: the missing string and the label collide.
    listed = [row.tolist() for row in values]
    assert np.asarray(listed, dtype=str).tolist() == [
        ["pass", "None"],
        ["None", "fail"],
    ]
    # As lists, the rows still mark the missing string, which a grid refuses.
    with pytest.raises(TypeError, match="^values holds an object of type 'NoneType'"):
        Grid([row.tolist() for row in values], coords)
    # Resolved at the source, the missing string stays apart from the label.
    resolved = [
        ["missing" if text is None else text for text in row.tolist()] for row in values
    ]
    grid = Grid(np.asarray(resolved, dtype=str), coords)

    assert grid.values.tolist() == [["pass", "missing"], ["None", "fail"]]


def test_the_way_round_for_variable_width_strings_refuses_a_missing_none():
    # Pylint cannot see the dtype classes that NumPy makes at import.
    missing = np.dtypes.StringDType(na_object=None)  # pylint: disable=no-member
    row = np.array(["pass", None], dtype=missing)

    with pytest.raises(TypeError, match="StringDType"):
        Grid([row], {"y": [0], "x": [0, 1]})
    # A missing string becomes None, which a grid refuses, not the text "None".
    with pytest.raises(TypeError, match="^values holds an object of type 'NoneType'"):
        Grid([row.tolist()], {"y": [0], "x": [0, 1]})


@pytest.mark.parametrize("coordinate_system", [1, b"DICOM patient", ("IEC fixed",)])
def test_a_coordinate_system_that_is_not_a_string_is_refused(coordinate_system):
    with pytest.raises(TypeError, match="coordinate_system must be a str"):
        Grid(np.zeros(2), {"x": [0, 1]}, coordinate_system=coordinate_system)


def test_an_empty_coordinate_system_is_refused():
    with pytest.raises(ValueError, match="None"):
        Grid(np.zeros(2), {"x": [0, 1]}, coordinate_system="")


def test_coordinate_system_is_keyword_only():
    with pytest.raises(TypeError):
        Grid(  # pylint: disable = too-many-function-args
            np.zeros(2), {"x": [0, 1]}, "DICOM patient"
        )


# Transpose


def test_transpose_keeps_every_value_at_its_coordinates():
    grid = make_grid(coordinate_system="DICOM patient")
    transposed = grid.transpose("x", "z", "y")

    assert transposed.dims == ("x", "z", "y")
    assert transposed.values.shape == (4, 2, 3)
    assert transposed.coordinate_system == "DICOM patient"
    for name in grid.dims:
        assert np.array_equal(transposed.coords[name], grid.coords[name])
    assert np.array_equal(transposed.values, expected_values(transposed))


def test_transpose_round_trip_shares_the_values():
    grid = make_grid()
    transposed = grid.transpose("y", "x", "z")
    back = transposed.transpose("z", "y", "x")

    assert np.shares_memory(transposed.values, grid.values)
    assert np.shares_memory(back.values, grid.values)
    assert back.values.strides == grid.values.strides
    assert back.dims == grid.dims
    assert np.array_equal(back.values, grid.values)
    assert not transposed.values.flags.writeable


def test_transpose_returns_a_new_grid_and_leaves_the_original():
    grid = make_grid()
    transposed = grid.transpose("x", "y", "z")

    assert transposed is not grid
    assert grid.dims == ("z", "y", "x")
    assert grid.values.shape == (2, 3, 4)


def test_transpose_in_the_same_order_gives_an_equal_grid():
    grid = make_grid()
    same = grid.transpose("z", "y", "x")

    assert same.dims == grid.dims
    assert np.array_equal(same.values, grid.values)


@pytest.mark.parametrize(
    "dims, message",
    [
        ((), "every dimension"),
        (("y", "x"), "missing 'z'"),
        (("z", "y", "x", "x"), "repeats 'x'"),
        (("z", "y", "w"), "has no 'w'"),
        (("Z", "y", "x"), "has no 'Z'"),
    ],
)
def test_transpose_needs_every_name_once(dims, message):
    with pytest.raises(ValueError, match=message):
        make_grid().transpose(*dims)


def test_transpose_names_each_unknown_name_once():
    with pytest.raises(ValueError) as raised:
        make_grid().transpose("w", "w", "z", "y", "x")

    assert str(raised.value).count("'w'") == 1


def test_transpose_refuses_a_sequence_of_names():
    with pytest.raises(TypeError, match=r"transpose\(\*names\)"):
        make_grid().transpose(("z", "y", "x"))


# Representation


def test_repr_names_each_dimension_with_its_extent():
    grid = make_grid(coordinate_system="DICOM patient")

    assert repr(grid) == (
        "<Grid of float64, coordinate system 'DICOM patient'\n"
        "    'z': 2 points, from -7.5 to 2.5\n"
        "    'y': 3 points, from 40 to 46\n"
        "    'x': 4 points, from 12 to -6>"
    )


def test_repr_of_a_single_coordinate_and_an_unstated_system():
    grid = Grid(np.zeros((1, 2), dtype=np.int16), {"z": [3.0], "x": [0, 1]})

    assert repr(grid) == (
        "<Grid of int16, coordinate system not stated\n"
        "    'z': 1 point, at 3\n"
        "    'x': 2 points, from 0 to 1>"
    )


def test_repr_tells_close_coordinates_apart():
    grid = Grid(np.zeros(2), {"x": [1.0000001, 1.0000002]})

    assert "from 1.0000001 to 1.0000002" in repr(grid)


# Pickling and copying


class _Labelled(Grid):
    """A subclass with no state of its own."""


@pytest.mark.parametrize("protocol", range(2, pickle.HIGHEST_PROTOCOL + 1))
@pytest.mark.parametrize("cls", [Grid, _Labelled])
def test_pickle_round_trip(protocol, cls):
    grid = cls(
        np.asfortranarray(stored_values().astype(np.float32)),
        {"z": Z, "y": Y, "x": X},
        coordinate_system="IEC fixed",
    )

    loaded = pickle.loads(pickle.dumps(grid, protocol=protocol))

    _assert_same_grid(loaded, grid)
    assert type(loaded) is cls
    assert not np.shares_memory(loaded.values, grid.values)


def test_deep_copy_shares_no_memory():
    values = stored_values()
    grid = Grid(values, {"z": Z, "y": Y, "x": X}, coordinate_system="DICOM patient")
    copied = copy.deepcopy(grid)

    _assert_same_grid(copied, grid)
    assert not np.shares_memory(copied.values, values)
    values[0, 0, 0] = -1.0
    assert copied.values[0, 0, 0] != -1.0


def test_shallow_copy_shares_the_values():
    grid = make_grid(cls=_Labelled)
    copied = copy.copy(grid)

    _assert_same_grid(copied, grid)
    assert type(copied) is _Labelled
    assert np.shares_memory(copied.values, grid.values)


def test_streamlit_caches_by_the_grids_contents():
    # The MetersetMap app caches its calculations with st.cache_data, which
    # hashes a grid through its pickled form, so the app can pass grids.
    # Streamlit belongs to the user extra, not to the gamma extra this
    # module's tests otherwise need.
    st = pytest.importorskip("streamlit")
    calls = []

    @st.cache_data(show_spinner=False)
    def reorder(grid):
        calls.append(grid.dims)
        return grid.transpose(*grid.dims[::-1])

    try:
        first = reorder(make_grid(coordinate_system="DICOM patient"))
        reorder(make_grid(coordinate_system="DICOM patient"))
        reorder(make_grid(coordinate_system="IEC fixed"))
        reorder(make_grid(coordinate_system="DICOM patient").transpose("y", "z", "x"))
    finally:
        reorder.clear()

    assert len(calls) == 3
    assert type(first) is Grid
    assert first.dims == ("x", "y", "z")
    assert np.array_equal(first.values, expected_values(first))


def _assert_same_grid(actual, expected):
    assert actual is not expected
    assert actual.dims == expected.dims
    assert actual.coordinate_system == expected.coordinate_system
    assert actual.values.dtype == expected.values.dtype
    assert np.array_equal(actual.values, expected.values)
    assert not actual.values.flags.writeable
    for name in expected.dims:
        assert np.array_equal(actual.coords[name], expected.coords[name])
        assert not actual.coords[name].flags.writeable


# The module


def test_grid_is_public():
    assert pymedphys.Grid is Grid
    assert Grid.__module__ == "pymedphys._grid.grid"


@pytest.mark.parametrize("path", GRID_MODULES, ids=lambda path: path.name)
def test_only_sampling_needs_more_than_numpy_and_the_standard_library(path):
    # Imports relative to pymedphys._grid stay within the package.
    tree = ast.parse(path.read_text(encoding="utf-8"))
    # Only interpolation may import SciPy, lazily inside sample_values.
    sampling_imports = set()
    if path.name == "operations.py":
        for function in tree.body:
            if (
                isinstance(function, ast.FunctionDef)
                and function.name == "sample_values"
            ):
                sampling_imports.update(function.body)
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and not node.level:
            for alias in node.names:
                name = f"{node.module}.{alias.name}"
                if node in sampling_imports and name == "pymedphys._imports.scipy":
                    continue
                imported.add(name)

    allowed = sys.stdlib_module_names | {"__future__", "numpy"}
    assert not [
        name
        for name in imported
        if name.partition(".")[0] not in allowed and name != "pymedphys._imports.numpy"
    ]


def test_library_meshgrids_follow_array_dimension_order():
    """NumPy defaults to swapping the first two dimensions."""
    package = GRID_PACKAGE.parent
    violations = []
    for path in sorted(package.rglob("*.py")):
        relative = path.relative_to(package)
        if relative.parts[0] in {"docs", "tests"}:
            continue
        source = path.read_bytes()
        if b"meshgrid" not in source:
            continue
        for node in ast.walk(ast.parse(source, filename=str(relative))):
            # Grid.meshgrid() takes no arguments and uses named dimensions.
            if not isinstance(node, ast.Call) or not node.args:
                continue
            if not (
                (isinstance(node.func, ast.Attribute) and node.func.attr == "meshgrid")
                or (isinstance(node.func, ast.Name) and node.func.id == "meshgrid")
            ):
                continue
            if not any(
                keyword.arg == "indexing"
                and isinstance(keyword.value, ast.Constant)
                and keyword.value.value == "ij"
                for keyword in node.keywords
            ):
                violations.append(f"{relative}:{node.lineno}")
    assert not violations, (
        f'Use explicit indexing="ij" in dimension order at {violations}'
    )


# These existing paths keep their old contracts through the release of their
# replacements. Review the entries again when deprecating the array interfaces.
_ARRAY_NAMES = {
    ("pymedphys.dicom", "zyx_and_dose_from_dataset"),
    ("pymedphys.metersetmap.calculate", "grid_resolution"),
    ("pymedphys.metersetmap.display", "grid_resolution"),
    ("pymedphys.metersetmap.grid", "grid_resolution"),
    ("Delivery.metersetmap", "grid_resolution"),
    ("Delivery.mudensity", "grid_resolution"),
}


def test_grid_interfaces_use_the_coordinate_vocabulary():
    """Check public names, including inherited delivery methods and aliases."""
    exposed = set()
    for owner in (
        pymedphys,
        pymedphys.dicom,
        pymedphys.metersetmap,
        pymedphys.interpolate,
        pymedphys.Grid,
        pymedphys.GammaGrid,
        pymedphys.dicom.DoseGrid,
        pymedphys.Delivery,
    ):
        for name, member in inspect.getmembers(owner):
            if name.startswith("_"):
                continue
            exposed.add((owner.__name__, name))
            if inspect.isfunction(member) or inspect.ismethod(member):
                path = f"{owner.__name__}.{name}"
                exposed.update(
                    (path, key) for key in inspect.signature(member).parameters
                )

    exceptions = {
        (path, name)
        for path, name in exposed
        if {"axes", "zyx", "mesh", "resolution"}.intersection(name.split("_"))
    }
    assert exceptions == _ARRAY_NAMES
