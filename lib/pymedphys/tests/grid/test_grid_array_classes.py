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
mask.
"""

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

    assert "so does the filled array, which can keep a mask or units" in str(
        raised.value
    )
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


def _assert_the_way_round_for_coordinates_excluded_apart(message, axis):
    # The actionable parts: NumPy's own recipes are not offered, every
    # exclusion is found before any is removed, and the axis is named.
    assert "compressed() gives" not in message
    assert (
        "Find every coordinate that is excluded, with the library of each class "
        "that keeps them: the masked array's own, and that of the class that "
        "holds its data" in message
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
    assert "filled(numpy.nan)" not in message
    assert "Fill every point that is excluded" in message
    assert "with the library of each class that keeps them" in message
    filled = np.asarray(values.filled_all(np.nan))
    grid = Grid([filled] if held else filled, coords)

    np.testing.assert_array_equal(grid.values.ravel(), [np.nan, np.nan, 5.0])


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
    assert "Find whether each such coordinate is excluded, with the library" in message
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


def test_coordinates_masked_apart_inside_a_held_masked_array_are_refused():
    held = np.ma.MaskedArray(_kept_apart(1.0, True), mask=False)

    with pytest.raises(
        TypeError, match=r"^coords\['x'\] holds a masked array"
    ) as raised:
        Grid(np.zeros(3), {"x": [0.0, held, 2.0]})

    assert str(raised.value).endswith(
        "numpy.delete(values, index, axis=0). The data of a masked array can be of "
        "a subclass of numpy.ndarray that keeps a mask of its own, and a "
        "coordinate that either mask masks is one that cannot be recovered. "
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
        "its mask. Fill the masked points first"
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

    assert (
        "with the library of each class that keeps them: the masked array's own, "
        "and that of the class that holds its data, since what its filled, "
        "compressed, or numpy.ma.getdata gives can keep that class"
    ) in str(raised.value)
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
