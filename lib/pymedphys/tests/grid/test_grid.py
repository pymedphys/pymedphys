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
import collections
import contextlib
import copy
import enum
import pathlib
import pickle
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


def test_fixture_can_show_a_wrong_order():
    values = stored_values()
    assert len(set(values.shape)) == values.ndim
    assert np.unique(values).size == values.size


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
    "record": np.rec.array([(1.0, 2), (3.0, 4)], dtype=[("dose", "f8"), ("n", "i4")]),
    "aligned": np.zeros(2, dtype=np.dtype([("dose", "f8"), ("n", "i4")], align=True)),
}


@pytest.mark.parametrize("values", STRUCTURED.values(), ids=STRUCTURED)
def test_values_with_named_fields_are_refused(values):
    # Renaming the fields of any array that shares the dtype, even a copy,
    # renames them in place, so a grid of such values could change.
    with pytest.raises(TypeError, match=r"named fields.*values\['dose'\]"):
        Grid(values, {"x": [0, 1]})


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


def test_a_string_subclass_name_is_stored_as_str():
    grid = Grid(np.zeros(2), {np.str_("x"): [0, 1]})

    assert grid.dims == ("x",)
    assert type(grid.dims[0]) is str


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


def test_coordinates_equal_once_converted_to_float64_are_refused():
    # 2**53 and 2**53 + 1 are distinct integers but the same float64.
    coordinates = np.array([2**53, 2**53 + 1], dtype=np.int64)

    with pytest.raises(ValueError, match="strictly ascending"):
        Grid(np.zeros(2), {"x": coordinates})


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
    with pytest.raises(TypeError, match="real numbers"):
        Grid(np.zeros(2), {"x": coordinates})


def test_values_without_dimensions_are_refused():
    with pytest.raises(ValueError, match="at least one dimension"):
        Grid(np.float64(1.0), {})


def test_a_dimension_without_coordinates_is_refused():
    with pytest.raises(ValueError, match="at least one coordinate"):
        Grid(np.zeros((0, 2)), {"y": [], "x": [0, 1]})


def test_masked_values_are_refused():
    values = np.ma.masked_array([1.0, 2.0], mask=[False, True])

    with pytest.raises(TypeError, match="mask"):
        Grid(values, {"x": [0, 1]})


@pytest.mark.parametrize("dtype", [np.int16, np.bool_, np.float32])
def test_the_masked_values_message_shows_a_fill_for_every_dtype(dtype):
    values = np.ma.masked_array(np.ones(2, dtype=dtype), mask=[False, True])
    with pytest.raises(TypeError) as raised:
        Grid(values, {"x": [0, 1]})

    assert "values.astype(float).filled(numpy.nan)" in str(raised.value)
    filled = values.astype(float).filled(np.nan)
    assert np.isnan(filled[1])
    assert Grid(filled, {"x": [0, 1]}).values[0] == 1.0


@pytest.mark.parametrize("dtype", [np.int16, np.bool_, np.float32])
def test_the_message_for_a_held_masked_array_shows_a_fill_for_every_dtype(dtype):
    rows = [
        np.ma.masked_array(np.ones(2, dtype=dtype), mask=[False, True]),
        np.zeros(2, dtype=dtype),
    ]
    with pytest.raises(TypeError) as raised:
        Grid(rows, {"y": [0, 1], "x": [0, 1]})

    assert ".astype(float).filled(numpy.nan)" in str(raised.value)
    filled = [
        row.astype(float).filled(np.nan) if np.ma.isMaskedArray(row) else row
        for row in rows
    ]
    grid = Grid(filled, {"y": [0, 1], "x": [0, 1]})
    assert grid.values[0, 0] == 1.0
    assert np.isnan(grid.values[0, 1])


def test_masked_coordinates_are_refused():
    coordinates = np.ma.masked_array([0.0, 1.0], mask=[False, True])

    with pytest.raises(TypeError, match=r"coords\['x'\] is a masked array"):
        Grid(np.zeros(2), {"x": coordinates})


class _GivesAMaskedArray:
    """An array-like object whose NumPy conversion gives a masked array."""

    def __array__(self, *_args, **_kwargs):
        return np.ma.array([1.0, 999.0], mask=[False, True])


class _ConvertsItsRows(collections.UserList):
    """A sequence of rows whose NumPy conversion drops the rows' masks."""

    def __array__(self, *_args, **_kwargs):
        return np.asarray(self.data)


def _masked_and_plain_rows():
    return [np.ma.array([1.0, 999.0], mask=[False, True]), np.array([3.0, 4.0])]


def _rows_with_a_masked_row():
    return _ConvertsItsRows(_masked_and_plain_rows())


class _BufferBacked(collections.UserList):
    """A sequence that shows NumPy its entries through the buffer protocol."""

    def __buffer__(self, _flags):
        return memoryview(np.asarray(self.data, dtype=float))


class _MasksOnSecondCall:
    """A row whose NumPy conversion is plain at first, and masked after."""

    def __init__(self):
        self.calls = 0

    def __array__(self, *_args, **_kwargs):
        self.calls += 1
        if self.calls == 1:
            return np.array([1.0, 2.0])
        return np.ma.array([1.0, 999.0], mask=[False, True])


class _GivesAPlainArray:
    """An array-like object whose NumPy conversion is an ordinary array."""

    def __init__(self):
        self.calls = 0

    def __array__(self, *_args, **_kwargs):
        self.calls += 1
        return np.array([1.0, 2.0])


@pytest.mark.parametrize(
    "values, coords",
    [
        (
            [np.ma.array([1.0, 999.0], mask=[False, True]), np.array([3.0, 4.0])],
            {"y": [0, 1], "x": [0, 1]},
        ),
        (_rows_with_a_masked_row(), {"y": [0, 1], "x": [0, 1]}),
        (_BufferBacked(_masked_and_plain_rows()), {"y": [0, 1], "x": [0, 1]}),
        (
            [_BufferBacked(_masked_and_plain_rows())],
            {"z": [0], "y": [0, 1], "x": [0, 1]},
        ),
        (([1.0, np.ma.masked], (3.0, 4.0)), {"y": [0, 1], "x": [0, 1]}),
        ([[[1.0, 2.0], [3.0, np.ma.masked]]], {"z": [0], "y": [0, 1], "x": [0, 1]}),
        (
            collections.deque(
                [np.ma.array([1.0, 999.0], mask=[False, True]), np.array([3.0, 4.0])]
            ),
            {"y": [0, 1], "x": [0, 1]},
        ),
        (
            collections.UserList(
                [[1.0, 2.0], collections.UserList([3.0, np.ma.masked])]
            ),
            {"y": [0, 1], "x": [0, 1]},
        ),
    ],
)
def test_masked_entries_inside_a_sequence_are_refused(values, coords):
    with pytest.raises(TypeError, match="values holds a masked array"):
        Grid(values, coords)


def test_an_object_that_converts_to_a_masked_array_is_refused():
    with pytest.raises(TypeError, match="values gives a masked array"):
        Grid(_GivesAMaskedArray(), {"x": [0, 1]})


@pytest.mark.parametrize(
    "coordinates",
    [
        [1.0, np.ma.masked, 3.0],
        _BufferBacked([1.0, np.ma.array(999.0, mask=True), 3.0]),
    ],
)
def test_masked_entries_inside_coordinates_are_refused(coordinates):
    with pytest.raises(TypeError, match=r"coords\['x'\] holds a masked array"):
        Grid(np.zeros(3), {"x": coordinates})


@pytest.mark.parametrize(
    "make_values, coords",
    [
        (lambda: [_GivesAMaskedArray(), [3.0, 4.0]], {"y": [0, 1], "x": [0, 1]}),
        (lambda: [_MasksOnSecondCall(), [3.0, 4.0]], {"y": [0, 1], "x": [0, 1]}),
        (lambda: [_GivesAPlainArray(), [3.0, 4.0]], {"y": [0, 1], "x": [0, 1]}),
        (lambda: [_rows_with_a_masked_row()], {"z": [0], "y": [0, 1], "x": [0, 1]}),
        (
            lambda: ([[1.0, 2.0]], [_GivesAMaskedArray()]),
            {"z": [0, 1], "y": [0], "x": [0, 1]},
        ),
    ],
)
def test_an_entry_that_numpy_converts_is_refused_before_conversion(make_values, coords):
    # NumPy converts such an entry while it stacks the sequence, where a mask
    # is dropped, and a second conversion need not match a first.
    values = make_values()
    with pytest.raises(TypeError, match="through __array__"):
        Grid(values, coords)

    converters = [row for row in values if hasattr(row, "calls")]
    assert [row.calls for row in converters] == [0] * len(converters)


@pytest.mark.parametrize("copies", [1, 2])
def test_a_sequence_that_holds_itself_is_refused(copies):
    # NumPy can exhaust memory on a list that holds itself twice.
    values = []
    values.extend([values] * copies)
    with pytest.raises(ValueError, match="holds itself"):
        Grid(values, {"x": [0] * copies})


def test_a_sequence_as_deep_as_numpy_allows_is_accepted():
    values = 1.0
    for _ in range(64):
        values = [values]
    grid = Grid(values, {f"d{number}": [0] for number in range(64)})

    assert grid.values.shape == (1,) * 64


def test_an_array_like_object_is_converted_once():
    values = _GivesAPlainArray()
    grid = Grid(values, {"x": [0, 1]})

    assert values.calls == 1
    assert np.array_equal(grid.values, [1.0, 2.0])


def test_variable_width_strings_are_refused_with_a_way_round():
    values = np.array(["air", "bone"], dtype="T")

    with pytest.raises(
        TypeError,
        match=r"StringDType.*values\.astype\(object\).*numpy\.array\(values\.tolist\(\)\)",
    ):
        Grid(values, {"x": [0, 1]})
    assert Grid(np.array(values.tolist()), {"x": [0, 1]}).values.dtype == "<U4"
    assert Grid(values.astype(object), {"x": [0, 1]}).values[1] == "bone"


def test_a_grid_is_not_accepted_as_values():
    grid = make_grid()

    with pytest.raises(TypeError, match=r"grid\.values"):
        Grid(grid, grid.coords)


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
def test_the_grid_modules_import_only_numpy_and_the_standard_library(path):
    # Imports relative to pymedphys._grid stay within the package.
    tree = ast.parse(path.read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and not node.level:
            imported.update(f"{node.module}.{alias.name}" for alias in node.names)

    allowed = sys.stdlib_module_names | {"__future__", "numpy"}
    assert not [
        name
        for name in imported
        if name.partition(".")[0] not in allowed and name != "pymedphys._imports.numpy"
    ]


@pytest.mark.parametrize("path", GRID_MODULES, ids=lambda path: path.name)
def test_the_grid_modules_are_type_checked_strictly(path):
    # The repository's pyright settings accept code that strict mode refuses,
    # and removing the comment raises no error anywhere else.
    lines = path.read_text(encoding="utf-8").splitlines()

    assert any(line.startswith("# pyright: strict") for line in lines)
