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

"""What a `pymedphys.Grid` makes of an ndarray of any class but ndarray itself.

A subclass can keep a mask or units beside the array, which NumPy drops as
it converts or stacks the array, so a grid refuses every one, wherever it
is met, and calls nothing of the class's as it does so. test_grid_inputs.py
covers numpy.ma.MaskedArray and its subclasses, which have messages of their
own; here, NumPy's masked array is met around a class that keeps a mask of
its own, and so are subclasses of it that keep exclusions beside NumPy's
mask, alone, in lists and tuples, in containers of other forms, and in
arrays of dtype object.
"""

import collections

from pymedphys._imports import numpy as np
from pymedphys._imports import pytest

from pymedphys import Grid


class _Untouchable(type):
    """A metaclass whose classes fail a test if anything hashes or names them."""

    def __hash__(cls):
        raise AssertionError("A class of the caller's was hashed.")

    def __getattribute__(cls, name):
        if name == "__name__":
            raise AssertionError(
                "A class of the caller's was named through its metaclass."
            )
        return super().__getattribute__(name)


class _PlainOfItsOwn(np.ndarray):
    """An ndarray of a class of its own, without a mask."""


_SUBCLASS = (
    "a subclass of numpy.ndarray, and a grid takes an array only if it is of no "
    "subclass, since it cannot tell what a subclass keeps beside the array, such "
    "as a mask or units."
)


class _MaskKeptApart(np.ndarray):
    """An ndarray that keeps its mask beside its values, outside numpy.ma.

    Astropy's MaskedNDArray does so. Viewed as a plain ndarray, it shows the
    values under its mask. Its mask follows only a view or copy of the same
    shape: NumPy's compress and indexing do not move it with the values.
    """

    mask = None

    def __array_finalize__(self, obj):
        # Kept on a view, as by such a class; NumPy's masked array keeps the
        # attributes of the array it wraps, and gives them to its data.
        self.mask = getattr(obj, "__dict__", {}).get("mask")

    def filled(self, fill_value):
        """Its values, with fill_value at each masked point, as a plain array."""
        return np.where(self.mask, fill_value, np.ndarray.view(self, np.ndarray))


def _kept_apart(values, mask):
    kept = np.array(values, dtype=float).view(_MaskKeptApart)
    kept.mask = np.array(mask)

    return kept


@pytest.mark.parametrize(
    "make_values, coords, refusal",
    [
        (lambda row: row, {"x": [0, 1]}, "values is"),
        (lambda row: [row, [3.0, 4.0]], {"y": [0, 1], "x": [0, 1]}, "values holds"),
        (lambda row: ([3.0, 4.0], row), {"y": [0, 1], "x": [0, 1]}, "values holds"),
        (lambda row: ((row,),), {"z": [0], "y": [0], "x": [0, 1]}, "values holds"),
    ],
    ids=["alone", "first-in-a-list", "after-a-list-in-a-tuple", "nested"],
)
def test_values_masked_apart_from_their_array_are_refused(make_values, coords, refusal):
    row = _kept_apart([1.0, 999.0], [False, True])

    with pytest.raises(TypeError) as raised:
        Grid(make_values(row), coords)

    message = str(raised.value)
    assert message.startswith(
        f"{refusal} an array of type '_MaskKeptApart', {_SUBCLASS}"
    )
    assert "fill any masked points and convert any units" in message
    assert message.endswith("such as numpy.memmap or numpy.recarray.")
    # The way round, filling the masked points as the array's class does.
    filled = Grid(make_values(np.asarray(row.filled(np.nan))), coords).values
    assert np.isnan(filled).sum() == 1
    assert 999.0 not in filled


@pytest.mark.parametrize(
    "coordinates, refusal",
    [
        (_kept_apart([0.0, 999.0, 2.0], [False, True, False]), "is"),
        ([0.0, _kept_apart(999.0, True), 2.0], "holds"),
    ],
    ids=["alone", "in-a-list"],
)
def test_coordinates_masked_apart_from_their_array_are_refused(coordinates, refusal):
    with pytest.raises(TypeError) as raised:
        Grid(np.array([[1.0, 2.0, 3.0]]), {"y": [0], "x": coordinates})

    message = str(raised.value)
    assert message.startswith(
        f"coords['x'] {refusal} an array of type '_MaskKeptApart', {_SUBCLASS}"
    )
    assert "Every point needs a known, finite coordinate" in message
    assert "numpy.delete(values, index, axis=1)" in message
    # A masked position is to be removed before anything is converted.
    removed = message.index("A masked coordinate is one that cannot be recovered.")
    assert removed < message.index("numpy.asarray")
    assert message.endswith("such as numpy.memmap.")


# What a refusal says of the data of NumPy's masked array, where its data
# is an array of a class that keeps a mask of its own.
_DATA_KEEPS = (
    "'_MaskKeptApart', a subclass of numpy.ndarray, which can keep a mask or "
    "units of its own beside the array, apart from the masked array's mask: "
)


@pytest.mark.parametrize(
    "outer", [[False] * 3, [True, False, False]], ids=["clear", "one-masked"]
)
def test_values_masked_apart_inside_a_masked_array_are_refused_with_a_way_round(
    outer,
):
    # NumPy's masked array reads its own mask only.
    values = np.ma.MaskedArray(
        _kept_apart([1.0, 99.0, 5.0], [False, True, False]), mask=outer
    )

    with pytest.raises(TypeError) as raised:
        Grid(values, {"x": [0, 1, 2]})

    message = str(raised.value)
    if any(outer):
        assert message.startswith(
            "values is a masked array, and a grid would drop its mask."
        )
        data = values.filled(np.nan)
    else:
        assert message.startswith(
            "values is a masked array whose own mask masks nothing, and a grid "
            "holds no mask."
        )
        data = np.ma.getdata(values)
    assert message.endswith(
        f"{_DATA_KEEPS}fill any points that it masks and convert any units with "
        "that class's own library, then pass the result through numpy.asarray, "
        "which gives the plain array of a subclass that carries neither, such as "
        "numpy.memmap."
    )
    # Converted alone, the data would show the point that its own mask hides.
    assert np.asarray(data).tolist()[1] == 99.0
    grid = Grid(np.asarray(data.filled(np.nan)), {"x": [0, 1, 2]})

    expected = [np.nan if any(outer) else 1.0, np.nan, 5.0]
    np.testing.assert_array_equal(grid.values, expected)


def test_values_masked_apart_inside_a_held_masked_array_are_refused():
    held = np.ma.MaskedArray(
        _kept_apart([1.0, 99.0, 5.0], [False, True, False]), mask=[True, False, False]
    )

    with pytest.raises(TypeError, match="^values holds a masked array") as raised:
        Grid([held], {"y": [0], "x": [0, 1, 2]})

    assert "so is the filled array, which can keep a mask or units" in str(raised.value)
    filled = held.filled(np.nan)
    # The filled array keeps the class of the data, and its mask, as the
    # message says, and so is refused in turn.
    with pytest.raises(
        TypeError, match="^values holds an array of type '_MaskKeptApart'"
    ):
        Grid([filled], {"y": [0], "x": [0, 1, 2]})
    grid = Grid([np.asarray(filled.filled(np.nan))], {"y": [0], "x": [0, 1, 2]})
    np.testing.assert_array_equal(grid.values, [[np.nan, np.nan, 5.0]])


@pytest.mark.parametrize(
    "outer", [[False] * 3, [True, False, False]], ids=["clear", "one-masked"]
)
def test_coordinates_masked_apart_inside_a_masked_array_are_refused_with_a_way_round(
    outer,
):
    values = np.array([[2.0, 99.0, 5.0]])
    coordinates = np.ma.MaskedArray(
        _kept_apart([0.0, 1.0, 2.0], [False, True, False]), mask=outer
    )

    with pytest.raises(TypeError) as raised:
        Grid(values, {"y": [0], "x": coordinates})

    message = str(raised.value)
    # The actionable parts: the data's class is named, NumPy's compressed()
    # is not offered, since it would move the masked array's mask but not
    # the class's, and the axis is named.
    assert _DATA_KEEPS in message
    assert "compressed() gives" not in message
    assert "numpy.delete(values, index, axis=1)" in message
    if any(outer):
        assert "numpy.ma.getdata(coords['x']) gives all of its coordinates" in message
        assert (
            "find each coordinate that either mask masks, "
            "numpy.ma.getmaskarray(coords['x']) or that class's own, before "
            "removing any" in message
        )
    else:
        assert message.startswith(
            "coords['x'] is a masked array whose own mask masks nothing"
        )
        assert "numpy.ma.getdata(coords['x']) gives its data" in message
        assert (
            "remove each coordinate that it masks, with its slice of values" in message
        )
    # As the message says: each coordinate that either mask masks, found at
    # full length, goes with its slice of values.
    data = np.ma.getdata(coordinates)
    masked = np.flatnonzero(np.ma.getmaskarray(coordinates) | data.mask)
    grid = Grid(
        np.delete(values, masked, axis=1),
        {"y": [0], "x": np.delete(np.asarray(data), masked)},
    )

    assert grid.coords["x"].tolist() == ([2.0] if any(outer) else [0.0, 2.0])
    assert grid.values.tolist() == ([[5.0]] if any(outer) else [[2.0, 5.0]])


class _MaskedOfItsOwn(np.ma.MaskedArray):  # pylint: disable=abstract-method
    """A masked array of a class of its own, whose data a grid does not read.

    MaskedArray.tofile raises NotImplementedError, which Pylint takes for an
    abstract method.
    """


def test_coordinates_masked_apart_inside_a_masked_array_of_its_own_class_work():
    values = np.array([[10.0, 20.0, 30.0]])
    coordinates = _MaskedOfItsOwn(
        _kept_apart([0.0, 1.0, 2.0], [False, True, False]), mask=[True, False, False]
    )

    with pytest.raises(TypeError) as raised:
        Grid(values, {"y": [0], "x": coordinates})

    message = str(raised.value)
    assert message.startswith(
        f"coords['x'] is a masked array of type '_MaskedOfItsOwn', {_MASKED_SUBCLASS}"
    )
    _assert_the_way_round_for_coordinates_excluded_apart(message, axis=1)
    # Here the class of its data, _MaskKeptApart, is the library that keeps the
    # second mask.
    data = np.ma.getdata(coordinates)
    masked = np.flatnonzero(np.ma.getmaskarray(coordinates) | data.mask)
    grid = Grid(
        np.delete(values, masked, axis=1),
        {"y": [0], "x": np.delete(np.asarray(data), masked)},
    )

    assert grid.coords["x"].tolist() == [2.0]
    assert grid.values.tolist() == [[30.0]]


# What a refusal says of a subclass of NumPy's masked array, which a grid
# does not read: it can keep exclusions beside NumPy's mask.
_MASKED_SUBCLASS = (
    "a subclass of numpy.ma.MaskedArray, which can keep exclusions or units of "
    "its own beside NumPy's mask, or hold its data in a class that does, and a "
    "grid would drop them all."
)
# What a refusal says of every masked array that a list or tuple holds,
# whichever of them it meets first.
_FILL_EACH_HELD = (
    "Fill every masked or excluded point first in each masked array that values "
    "holds, and convert any units, with the library of each class that keeps "
    "them"
)
_FIND_EACH_HELD = (
    "Find whether each masked array that coords['x'] holds is masked or "
    "excluded before removing any, with the library of each class that keeps "
    "them"
)


def _assert_the_way_round_for_coordinates_excluded_apart(message, axis):
    # The actionable parts: NumPy's own recipes are not offered, every
    # exclusion is found before any is removed, and the axis is named.
    assert "compressed() gives" not in message
    assert (
        "Find every coordinate that is masked or excluded, with the library of "
        "each class that keeps them: the masked array's own, and that of the "
        "class that holds its data" in message
    )
    assert "before removing any" in message
    assert f"numpy.delete(values, index, axis={axis})" in message
    assert message.endswith("and pass the result through numpy.asarray.")


class _ExcludesBesideItsMask(np.ma.MaskedArray):  # pylint: disable=abstract-method
    """A masked array that keeps exclusions of its own beside NumPy's mask.

    Its data is a plain ndarray. NumPy's own functions, such as filled and
    compressed, read only NumPy's mask, so its own library is needed to
    exclude the rest. MaskedArray.tofile raises NotImplementedError, which
    Pylint takes for an abstract method.
    """

    excluded = None

    def __array_finalize__(self, obj):
        super().__array_finalize__(obj)
        self.excluded = getattr(obj, "excluded", None)

    def all_excluded(self):
        """Each point that NumPy's mask, or the class's own, excludes."""
        return np.ma.getmaskarray(self) | self.excluded

    def filled_all(self, fill_value):
        """Its values, with fill_value at each excluded point, as a plain array."""
        return np.where(self.all_excluded(), fill_value, np.ma.getdata(self))


def _excluding(values, mask, excluded):
    array = _ExcludesBesideItsMask(np.array(values, dtype=float), mask=mask)
    array.excluded = np.array(excluded)

    return array


@pytest.mark.parametrize("held", [False, True], ids=["alone", "held"])
def test_values_excluded_beside_the_mask_of_a_masked_array_are_refused(held):
    values = _excluding([1.0, 99.0, 5.0], [True, False, False], [False, True, False])
    # NumPy's own fill reads NumPy's mask only.
    assert np.ma.getdata(values.filled(np.nan)).tolist()[1] == 99.0
    coords = {"y": [0], "x": [0, 1, 2]} if held else {"x": [0, 1, 2]}

    with pytest.raises(TypeError) as raised:
        Grid([values] if held else values, coords)

    message = str(raised.value)
    refusal = "values holds" if held else "values is"
    assert message.startswith(
        f"{refusal} a masked array of type '_ExcludesBesideItsMask', {_MASKED_SUBCLASS}"
    )
    if held:
        # The advice covers every masked array the list holds, and gives
        # NumPy's recipe for NumPy's own class alone.
        assert _FILL_EACH_HELD in message
        assert "filled(numpy.nan) on each" not in message
        assert (
            "For each masked array, a, of NumPy's own class, numpy.ma.MaskedArray, "
            "a.filled(numpy.nan)" in message
        )
    else:
        assert "filled(numpy.nan)" not in message
        assert "Fill every masked or excluded point" in message
        assert "with the library of each class that keeps them" in message
    filled = np.asarray(values.filled_all(np.nan))
    grid = Grid([filled] if held else filled, coords)

    np.testing.assert_array_equal(grid.values.ravel(), [np.nan, np.nan, 5.0])


@pytest.mark.parametrize(
    "numpy_first", [True, False], ids=["numpy-first", "subclass-first"]
)
def test_held_values_of_masked_arrays_of_mixed_classes_are_refused(numpy_first):
    # A dose plane: NumPy's mask excludes x = 0 in one row, and the class's
    # own exclusion x = 10 in the other.
    numpy_row = np.ma.MaskedArray([1.0, 2.0, 3.0], mask=[True, False, False])
    excluding_row = _excluding([4.0, 101.0, 6.0], False, [False, True, False])
    rows = [numpy_row, excluding_row] if numpy_first else [excluding_row, numpy_row]
    coords = {"y": [0, 6], "x": [0, 10, 25]}
    # NumPy's own fill, on every row, keeps the excluded 101.
    assert np.asarray(excluding_row.filled(np.nan)).tolist()[1] == 101.0

    with pytest.raises(TypeError) as raised:
        Grid(rows, coords)

    message = str(raised.value)
    first = (
        "a masked array, or numpy.ma.masked,"
        if numpy_first
        else "a masked array of type '_ExcludesBesideItsMask',"
    )
    assert message.startswith(f"values holds {first}")
    assert _FILL_EACH_HELD in message
    assert (
        "For each masked array, a, of NumPy's own class, numpy.ma.MaskedArray, "
        "a.filled(numpy.nan)" in message
    )
    # As the message says: each row filled with its own class's library.
    filled = [
        np.asarray(
            row.filled_all(np.nan)
            if isinstance(row, _ExcludesBesideItsMask)
            else row.filled(np.nan)
        )
        for row in rows
    ]
    grid = Grid(filled, coords)

    expected = {"numpy": [np.nan, 2.0, 3.0], "excluding": [4.0, np.nan, 6.0]}
    order = ["numpy", "excluding"] if numpy_first else ["excluding", "numpy"]
    np.testing.assert_array_equal(grid.values, [expected[row] for row in order])


def test_coordinates_excluded_beside_the_mask_of_a_masked_array_are_refused():
    # A dose plane: NumPy's mask excludes 0 mm, and the class's own 10 mm.
    values = np.array([[1.0, 99.0, 5.0], [3.0, 98.0, 7.0]])
    coordinates = _excluding(
        [0.0, 10.0, 20.0], [True, False, False], [False, True, False]
    )
    # NumPy's own compression reads NumPy's mask only.
    assert np.asarray(coordinates.compressed()).tolist() == [10.0, 20.0]

    with pytest.raises(TypeError) as raised:
        Grid(values, {"y": [0, 1], "x": coordinates})

    message = str(raised.value)
    assert message.startswith(
        "coords['x'] is a masked array of type '_ExcludesBesideItsMask', "
        f"{_MASKED_SUBCLASS}"
    )
    _assert_the_way_round_for_coordinates_excluded_apart(message, axis=1)
    excluded = np.flatnonzero(coordinates.all_excluded())
    grid = Grid(
        np.delete(values, excluded, axis=1),
        {"y": [0, 1], "x": np.delete(np.ma.getdata(coordinates), excluded)},
    )

    assert grid.coords["x"].tolist() == [20.0]
    assert grid.values.tolist() == [[5.0], [7.0]]


def test_a_coordinate_excluded_beside_the_mask_of_a_held_masked_array_is_refused():
    held = _excluding(10.0, False, True)

    with pytest.raises(TypeError) as raised:
        Grid(np.zeros(3), {"x": [0.0, held, 20.0]})

    message = str(raised.value)
    assert message.startswith(
        "coords['x'] holds a masked array of type '_ExcludesBesideItsMask', "
        f"{_MASKED_SUBCLASS}"
    )
    assert "numpy.delete(values, index, axis=0)" in message
    assert _FIND_EACH_HELD in message
    assert message.endswith(
        "Replace each other such entry with the number it holds, such as "
        "float(entry), once any units are converted."
    )
    # The way round: the excluded coordinate goes, with its slice of values,
    # and the one that is not excluded gives the number it holds.
    kept = _excluding(15.0, False, False)
    entries = [0.0, held, kept, 20.0]
    excluded = [
        index
        for index, entry in enumerate(entries)
        if isinstance(entry, _ExcludesBesideItsMask) and entry.all_excluded()
    ]
    grid = Grid(
        np.delete(np.array([1.0, 99.0, 3.0, 4.0]), excluded),
        {"x": [float(e) for i, e in enumerate(entries) if i not in excluded]},
    )

    assert grid.coords["x"].tolist() == [0.0, 15.0, 20.0]
    assert grid.values.tolist() == [1.0, 3.0, 4.0]


@pytest.mark.parametrize(
    "numpy_first", [True, False], ids=["numpy-first", "subclass-first"]
)
def test_coordinates_held_in_masked_arrays_of_mixed_classes_are_refused(numpy_first):
    # A dose plane: NumPy's mask excludes one held coordinate, and the
    # class's own exclusion the other, so that only x = 25 is known.
    values = np.array([[1.0, 101.0, 6.0], [3.0, 102.0, 8.0]])
    masked = np.ma.MaskedArray(0.0 if numpy_first else 10.0, mask=True)
    excluded = _excluding(10.0 if numpy_first else 0.0, False, True)
    entries = [masked, excluded, 25.0] if numpy_first else [excluded, masked, 25.0]
    # NumPy's own mask alone, on every entry, keeps the excluded coordinate.
    assert [
        float(np.ma.getdata(entry))
        for entry in entries
        if not np.ma.getmaskarray(entry).any()
    ] == ([10.0, 25.0] if numpy_first else [0.0, 25.0])

    with pytest.raises(TypeError) as raised:
        Grid(values, {"y": [0, 1], "x": entries})

    message = str(raised.value)
    first = (
        "a masked array, or numpy.ma.masked,"
        if numpy_first
        else "a masked array of type '_ExcludesBesideItsMask',"
    )
    assert message.startswith(f"coords['x'] holds {first}")
    assert "numpy.delete(values, index, axis=1)" in message
    assert _FIND_EACH_HELD in message
    # As the message says: every exclusion, found with each class's own
    # library, before any coordinate is removed with its slice of values.
    gone = [
        index
        for index, entry in enumerate(entries)
        if isinstance(entry, np.ma.MaskedArray)
        and (
            entry.all_excluded()
            if isinstance(entry, _ExcludesBesideItsMask)
            else np.ma.getmaskarray(entry)
        ).any()
    ]
    grid = Grid(
        np.delete(values, gone, axis=1),
        {"y": [0, 1], "x": [float(e) for i, e in enumerate(entries) if i not in gone]},
    )

    assert grid.coords["x"].tolist() == [25.0]
    assert grid.values.tolist() == [[6.0], [8.0]]


def _filled_each(rows):
    """Each masked row filled with NaN, with the library of its own class."""
    return [
        np.asarray(
            row.filled_all(np.nan)
            if isinstance(row, _ExcludesBesideItsMask)
            else np.ma.filled(row, np.nan)
        )
        for row in rows
    ]


_Plane = collections.namedtuple("_Plane", ["first", "second"])
_CONTAINERS = {
    "deque": collections.deque,
    "named-tuple": lambda rows: _Plane(*rows),
}


@pytest.mark.parametrize("contain", _CONTAINERS.values(), ids=_CONTAINERS)
def test_values_of_another_form_holding_masked_arrays_of_mixed_classes(contain):
    # The rows of the dose plane above, in a container that a grid does not
    # read, whose refusal must still cover the class's own exclusion.
    numpy_row = np.ma.MaskedArray([1.0, 2.0, 3.0], mask=[True, False, False])
    excluding_row = _excluding([4.0, 101.0, 6.0], False, [False, True, False])
    coords = {"y": [0, 6], "x": [0, 10, 25]}

    with pytest.raises(TypeError) as raised:
        Grid(contain([numpy_row, excluding_row]), coords)

    message = str(raised.value)
    assert "Fill every masked or excluded point in values first" in message
    assert "with the library of each class that keeps them" in message
    grid = Grid(np.asarray(_filled_each([numpy_row, excluding_row])), coords)

    np.testing.assert_array_equal(grid.values, [[np.nan, 2.0, 3.0], [4.0, np.nan, 6.0]])


def test_an_entry_of_another_form_holding_an_excluded_value_is_refused():
    row = _Plane(4.0, _excluding(101.0, False, True))

    with pytest.raises(TypeError) as raised:
        Grid([[1.0, 2.0], row], {"y": [0, 6], "x": [0, 10]})

    assert (
        "a NumPy array with every masked or excluded point filled, and any units "
        "converted, with the library of each class that keeps them"
    ) in str(raised.value)
    filled = [row.first, float(row.second.filled_all(np.nan))]
    grid = Grid([[1.0, 2.0], filled], {"y": [0, 6], "x": [0, 10]})

    np.testing.assert_array_equal(grid.values, [[1.0, 2.0], [4.0, np.nan]])


def _gone(entries):
    """The index of each coordinate that a mask or an exclusion covers."""
    return [
        index
        for index, entry in enumerate(entries)
        if isinstance(entry, np.ma.MaskedArray)
        and (
            entry.all_excluded()
            if isinstance(entry, _ExcludesBesideItsMask)
            else np.ma.getmaskarray(entry)
        ).any()
    ]


def _object_array(entries):
    held = np.empty(len(entries), dtype=object)
    held[:] = entries

    return held


_HOLDERS = {
    "deque": collections.deque,
    "object-array": _object_array,
}


@pytest.mark.parametrize("hold", _HOLDERS.values(), ids=_HOLDERS)
def test_coordinates_of_another_form_holding_masked_arrays_are_refused(hold):
    values = np.array([[1.0, 101.0, 6.0], [3.0, 102.0, 8.0]])
    entries = [
        np.ma.MaskedArray(0.0, mask=True),
        _excluding(10.0, False, True),
        25.0,
    ]

    with pytest.raises(TypeError) as raised:
        Grid(values, {"y": [0, 1], "x": hold(entries)})

    message = str(raised.value)
    assert "numpy.delete(values, index, axis=1)" in message
    assert (
        "Find every coordinate in coords['x'] that a mask or an exclusion covers, "
        "none of which can be recovered, before removing any, with the library "
        "of each class that keeps them"
    ) in message
    # As the message says: every exclusion found before any is removed.
    gone = _gone(entries)
    grid = Grid(
        np.delete(values, gone, axis=1),
        {"y": [0, 1], "x": [float(e) for i, e in enumerate(entries) if i not in gone]},
    )

    assert grid.coords["x"].tolist() == [25.0]
    assert grid.values.tolist() == [[6.0], [8.0]]


class _Holds:
    """An object that holds an array, which NumPy reads through __array__."""

    def __init__(self, held):
        self.held = held

    def __array__(self, dtype=None, **_kwargs):
        return np.asarray(self.held, dtype=dtype)


@pytest.mark.parametrize(
    "held",
    [
        lambda: np.ma.MaskedArray(10.0, mask=True),
        lambda: _excluding(10.0, False, True),
    ],
    ids=["numpy-mask", "excluded"],
)
def test_a_coordinate_entry_of_another_form_holding_a_masked_array_is_refused(held):
    values = np.array([[1.0, 101.0, 6.0]])
    entries = [0.0, _Holds(held()), _Holds(np.array(25.0))]

    with pytest.raises(TypeError) as raised:
        Grid(values, {"y": [0], "x": entries})

    message = str(raised.value)
    assert message.startswith("coords['x'] holds an object of type '_Holds'")
    assert "numpy.delete(values, index, axis=1)" in message
    # The masked or excluded coordinates are found before any entry is
    # replaced with the number it holds.
    found = message.index("Find every coordinate in coords['x'] that a mask")
    assert found < message.index("Then replace each other such entry")
    gone = _gone([getattr(entry, "held", entry) for entry in entries])
    grid = Grid(
        np.delete(values, gone, axis=1),
        {
            "y": [0],
            "x": [float(np.asarray(e)) for i, e in enumerate(entries) if i not in gone],
        },
    )

    assert grid.coords["x"].tolist() == [0.0, 25.0]
    assert grid.values.tolist() == [[1.0, 6.0]]


def test_values_of_dtype_object_holding_masked_arrays_are_refused():
    entries = [
        1.0,
        np.ma.MaskedArray(55.0, mask=True),
        _excluding(101.0, False, True),
        4.0,
    ]
    # NumPy reads the class's own exclusion as a number.
    assert np.asarray(_object_array(entries[2:]), dtype=float)[0] == 101.0

    with pytest.raises(TypeError) as raised:
        Grid(_object_array(entries), {"x": [0, 10, 20, 30]})

    message = str(raised.value)
    assert message.startswith(
        "values is, or NumPy converts it to, an array of dtype object"
    )
    assert (
        "Where it holds masked arrays, which numpy.asarray can read without "
        "their masks or exclusions, fill every masked or excluded point in each "
        "first, and convert any units, with the library of each class that keeps "
        "them"
    ) in message
    grid = Grid(
        np.asarray([float(np.asarray(e)) for e in _filled_each(entries)]),
        {"x": [0, 10, 20, 30]},
    )

    np.testing.assert_array_equal(grid.values, [1.0, np.nan, np.nan, 4.0])


def test_coordinates_masked_apart_inside_a_held_masked_array_are_refused():
    held = np.ma.MaskedArray(_kept_apart(1.0, True), mask=False)

    with pytest.raises(
        TypeError, match=r"^coords\['x'\] holds a masked array"
    ) as raised:
        Grid(np.zeros(3), {"x": [0.0, held, 2.0]})

    message = str(raised.value)
    assert "numpy.delete(values, index, axis=0)" in message
    assert _FIND_EACH_HELD in message
    assert message.endswith(
        "Replace each other such entry with the number it holds, such as "
        "float(entry), once any units are converted."
    )
    # The way round: the coordinate that the data's mask excludes goes, with
    # its slice of values, and the other masked entry gives its number.
    kept = np.ma.MaskedArray(_kept_apart(1.5, False), mask=False)
    entries = [0.0, held, kept, 2.0]
    excluded = [
        index
        for index, entry in enumerate(entries)
        if isinstance(entry, np.ma.MaskedArray)
        and (np.ma.getmaskarray(entry) | np.ma.getdata(entry).mask).any()
    ]
    grid = Grid(
        np.delete(np.array([1.0, 99.0, 3.0, 4.0]), excluded),
        {"x": [float(e) for i, e in enumerate(entries) if i not in excluded]},
    )

    assert grid.coords["x"].tolist() == [0.0, 1.5, 2.0]
    assert grid.values.tolist() == [1.0, 3.0, 4.0]


def test_numpy_masked_in_a_list_is_taken_for_numpy_s_own_masked_array():
    # Its class subclasses numpy.ma.MaskedArray, but is NumPy's own.
    with pytest.raises(TypeError) as raised:
        Grid([1.0, np.ma.masked], {"x": [0, 1]})
    assert str(raised.value).startswith(
        "values holds a masked array, or numpy.ma.masked, and a grid would drop "
        f"its mask. {_FILL_EACH_HELD}"
    )
    with pytest.raises(TypeError) as raised:
        Grid(np.zeros(3), {"x": [0.0, np.ma.masked, 2.0]})
    assert str(raised.value).startswith(
        "coords['x'] holds a masked array, or numpy.ma.masked, and a grid would "
        "drop its mask. Every point needs a known, finite coordinate"
    )


@pytest.mark.parametrize("held", [False, True], ids=["alone", "held"])
def test_values_of_a_masked_array_subclass_around_data_masked_apart_are_refused(held):
    values = _MaskedOfItsOwn(
        _kept_apart([1.0, 99.0, 5.0], [False, True, False]), mask=[True, False, False]
    )
    coords = {"y": [0], "x": [0, 1, 2]} if held else {"x": [0, 1, 2]}

    with pytest.raises(TypeError) as raised:
        Grid([values] if held else values, coords)

    message = str(raised.value)
    if held:
        # The advice covers every masked array that the list holds, of
        # either kind of class.
        assert _FILL_EACH_HELD in message
        assert (
            "since a subclass of numpy.ma.MaskedArray, or the class of a masked "
            "array's data, can keep exclusions or units of its own" in message
        )
    else:
        assert (
            "with the library of each class that keeps them: the masked array's "
            "own, and that of the class that holds its data, since what its "
            "filled, compressed, or numpy.ma.getdata gives can keep that class"
        ) in message
    # The masked array's own library alone leaves the data's mask behind.
    filled = values.filled(np.nan)
    assert np.asarray(filled).tolist()[1] == 99.0
    plain = np.asarray(filled.filled(np.nan))
    grid = Grid([plain] if held else plain, coords)

    np.testing.assert_array_equal(grid.values.ravel(), [np.nan, np.nan, 5.0])


def test_the_way_round_for_coordinates_masked_apart_works():
    coordinates = _kept_apart([0.0, 999.0, 2.0], [False, True, False])
    masked = np.flatnonzero(coordinates.mask)
    grid = Grid(
        np.delete(np.array([[1.0, 2.0, 3.0]]), masked, axis=1),
        {"y": [0], "x": np.delete(np.asarray(coordinates), masked)},
    )

    assert grid.coords["x"].tolist() == [0.0, 2.0]
    assert grid.values.tolist() == [[1.0, 3.0]]


class _ReadsItsOwnWay(np.ndarray):
    """An ndarray whose number methods fail a test if anything calls them."""

    def __float__(self):
        raise AssertionError("A grid called a method of the caller's class.")

    __int__ = __index__ = __complex__ = __float__


class _ArrayOfAnUntouchableClass(np.ndarray, metaclass=_Untouchable):
    """An ndarray whose class fails a test if anything hashes or names it."""


class _Unreadable(np.ndarray):
    """An ndarray that fails a test if anything reads an attribute of it.

    NumPy looks up __array_finalize__ on each new array of the class.
    """

    def __getattribute__(self, name):
        if name != "__array_finalize__":
            raise AssertionError(f"A grid read {name!r} of the caller's array.")
        return super().__getattribute__(name)


# Each of these fails a test if a grid reads it in a way of its own.
_UNREAD = {
    "reads-its-own-way": _ReadsItsOwnWay,
    "untouchable-class": _ArrayOfAnUntouchableClass,
    "unreadable-attributes": _Unreadable,
}
_PLACES = {
    "values": (lambda row, _point: Grid(row, {"x": [0, 1]}), "values is"),
    "row": (lambda row, _point: Grid([row], {"y": [0], "x": [0, 1]}), "values holds"),
    "point": (
        lambda _row, point: Grid(
            [[point, 4.0], [1.0, 2.0]], {"y": [0, 1], "x": [0, 1]}
        ),
        "values holds",
    ),
    "coordinates": (
        lambda row, _point: Grid(np.zeros(2), {"x": row}),
        "coords['x'] is",
    ),
    "coordinate": (
        lambda _row, point: Grid(np.zeros(2), {"x": [point, 4.0]}),
        "coords['x'] holds",
    ),
}


@pytest.mark.parametrize("place", _PLACES.values(), ids=_PLACES)
def test_arrays_of_another_class_are_refused_wherever_they_are_met(place):
    _refused_at(place, _PlainOfItsOwn)


# Values and coordinates each have checks of their own before the checks they
# share, which a row and a point of the values each take one route through.
_ROUTES = ("values", "row", "point", "coordinates")


@pytest.mark.parametrize("place", [_PLACES[route] for route in _ROUTES], ids=_ROUTES)
@pytest.mark.parametrize("subclassed", _UNREAD.values(), ids=_UNREAD)
def test_arrays_of_another_class_are_refused_unread(subclassed, place):
    _refused_at(place, subclassed)


def _refused_at(place, subclassed):
    build, refusal = place
    row = np.array([1.0, 2.0]).view(subclassed)
    point = np.array(3.0).view(subclassed)
    # Read without the metaclass, which the untouchable class's would fail.
    name = type.__dict__["__name__"].__get__(subclassed)

    with pytest.raises(TypeError) as raised:
        build(row, point)

    assert str(raised.value).startswith(
        f"{refusal} an array of type {name!r}, {_SUBCLASS}"
    )
