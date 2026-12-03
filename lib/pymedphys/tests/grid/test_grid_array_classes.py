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
own.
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
    values under its mask.
    """

    mask = None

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


_OF_ANOTHER_CLASS = {
    "plain": _PlainOfItsOwn,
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
@pytest.mark.parametrize(
    "subclassed", _OF_ANOTHER_CLASS.values(), ids=_OF_ANOTHER_CLASS
)
def test_arrays_of_any_other_class_are_refused_unread(subclassed, place):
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


def test_a_memory_map_is_refused_and_numpy_asarray_gives_its_plain_array(tmp_path):
    mapped = np.memmap(tmp_path / "dose.dat", dtype=np.float64, mode="w+", shape=(3,))
    mapped[:] = [1.0, 2.0, 3.0]

    with pytest.raises(
        TypeError, match=r"^values is an array of type 'memmap'"
    ) as raised:
        Grid(mapped, {"x": [0, 1, 2]})
    assert "such as numpy.memmap" in str(raised.value)
    grid = Grid(np.asarray(mapped), {"x": [0, 1, 2]})

    assert np.shares_memory(grid.values, mapped)
    assert grid.values.tolist() == [1.0, 2.0, 3.0]
