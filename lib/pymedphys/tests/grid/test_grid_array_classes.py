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
own; here, NumPy's masked array is met only around a class that keeps a mask
of its own.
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
    grid = Grid(
        [np.asarray(held.filled(np.nan).filled(np.nan))], {"y": [0], "x": [0, 1, 2]}
    )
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
    if any(outer):
        # compressed() would move the masked array's mask, but not the class's.
        assert "compressed() gives" not in message
        assert message.endswith(
            "numpy.ma.getdata(coords['x']) gives all of its coordinates, of the "
            f"type of its data, {_DATA_KEEPS}find each coordinate that either mask "
            "masks, numpy.ma.getmaskarray(coords['x']) or that class's own, "
            "before removing any, since a step such as coords['x'].compressed() "
            "need not move that class's mask with the coordinates. Then remove "
            "each one, with its slice of values, and convert any units, with that "
            "class's own library, and pass the result through numpy.asarray, "
            "which gives the plain array of a subclass that carries neither, such "
            "as numpy.memmap."
        )
    else:
        assert message.startswith(
            "coords['x'] is a masked array whose own mask masks nothing"
        )
        assert message.endswith(
            "numpy.ma.getdata(coords['x']) gives its data, of type "
            f"{_DATA_KEEPS}remove each coordinate that it masks, with its slice of "
            "values, such as with numpy.delete(values, index, axis=1), and convert "
            "any units with that class's own library, then pass the result "
            "through numpy.asarray, which gives the plain array of a subclass that "
            "carries neither, such as numpy.memmap."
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
    # compressed() would move the masked array's mask, but not the data's.
    assert "compressed() gives" not in message
    assert message.endswith(
        "Find each coordinate that its mask masks, "
        "numpy.ma.getmaskarray(coords['x']), and any that the class of its data, "
        "numpy.ma.getdata(coords['x']), masks in its own way, before removing "
        "any, since a step such as coords['x'].compressed() need not move the "
        "data's own mask with the coordinates. Then remove each one, with its "
        "slice of values, and convert any units, with the library of the class "
        "that keeps them, and pass the result through numpy.asarray."
    )
    data = np.ma.getdata(coordinates)
    masked = np.flatnonzero(np.ma.getmaskarray(coordinates) | data.mask)
    grid = Grid(
        np.delete(values, masked, axis=1),
        {"y": [0], "x": np.delete(np.asarray(data), masked)},
    )

    assert grid.coords["x"].tolist() == [2.0]
    assert grid.values.tolist() == [[30.0]]


def test_coordinates_masked_apart_inside_a_held_masked_array_are_refused():
    held = np.ma.MaskedArray(_kept_apart(1.0, True), mask=False)

    with pytest.raises(
        TypeError, match=r"^coords\['x'\] holds a masked array"
    ) as raised:
        Grid(np.zeros(3), {"x": [0.0, held, 2.0]})

    assert str(raised.value).endswith(
        "numpy.delete(values, index, axis=0). The data of a masked array can be of "
        "a subclass of numpy.ndarray that keeps a mask of its own, and a "
        "coordinate that either mask masks is one that cannot be recovered."
    )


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
