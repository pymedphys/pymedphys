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

"""What a `pymedphys.Grid` makes of arrays held in a memory map.

A memory map is a subclass of ndarray, so a grid refuses one, and so is what
NumPy's masked array gives of its data where it holds a memory map. Each
refusal names the step that gives a plain array.
"""

from pymedphys._imports import numpy as np
from pymedphys._imports import pytest

from pymedphys import Grid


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


def _mapped(directory, held):
    """A memory map holding the numbers given."""
    mapped = np.memmap(
        directory / "held.dat", dtype=np.float64, mode="w+", shape=(len(held),)
    )
    mapped[:] = held

    return mapped


# What a refusal says of the data of a masked array held in a memory map.
_KEEPS = (
    "'memmap', a subclass of numpy.ndarray, which can keep a mask or units of "
    "its own beside the array, apart from the masked array's mask: "
)
_THEN = (
    "with that class's own library, then pass the result through "
    "numpy.asarray, which gives the plain array of a subclass that carries "
    "neither, such as numpy.memmap."
)
_VALUES_DATA = f"{_KEEPS}fill any points that it masks and convert any units {_THEN}"
_COORDINATES_DATA = (
    f"{_KEEPS}remove each coordinate that it masks, with its slice of values, "
    f"such as with numpy.delete(values, index, axis=1), and convert any units "
    f"{_THEN}"
)
_COORDINATES_BOTH = (
    f"{_KEEPS}find each coordinate that either mask masks, "
    "numpy.ma.getmaskarray(coords['x']) or that class's own, before removing "
    "any, since a step such as coords['x'].compressed() need not move that "
    "class's mask with the coordinates. Then remove each one, with its slice of "
    "values, and convert any units, with that class's own library, and pass the "
    "result through numpy.asarray, which gives the plain array of a subclass "
    "that carries neither, such as numpy.memmap."
)


@pytest.mark.parametrize(
    "mask", [[False] * 3, [False, True, False]], ids=["none", "one"]
)
def test_the_way_round_for_masked_values_held_in_a_memory_map_works(tmp_path, mask):
    masked = np.ma.masked_array(_mapped(tmp_path, [1.0, 2.0, 3.0]), mask=mask)

    with pytest.raises(TypeError) as raised:
        Grid(masked, {"x": [0, 1, 2]})
    message = str(raised.value)
    if any(mask):
        assert f"The filled array keeps the type of its data, {_VALUES_DATA}" in message
        data = masked.filled(np.nan)
    else:
        # Only the masked array's own mask is known to mask nothing.
        assert message.startswith(
            "values is a masked array whose own mask masks nothing, and a grid "
            "holds no mask."
        )
        assert (
            f"numpy.ma.getdata(values) gives its data, of type {_VALUES_DATA}"
            in message
        )
        data = np.ma.getdata(masked)
    assert message.endswith(_VALUES_DATA)
    # The data keeps its type, as the message says.
    with pytest.raises(TypeError, match="^values is an array of type 'memmap'"):
        Grid(data, {"x": [0, 1, 2]})
    grid = Grid(np.asarray(data), {"x": [0, 1, 2]})

    expected = [1.0, np.nan if any(mask) else 2.0, 3.0]
    np.testing.assert_array_equal(grid.values, expected)


@pytest.mark.parametrize(
    "mask", [[False] * 3, [False, True, False]], ids=["none", "one"]
)
def test_the_way_round_for_masked_coordinates_held_in_a_memory_map_works(
    tmp_path, mask
):
    values = np.arange(6.0).reshape(2, 3)
    coordinates = np.ma.masked_array(_mapped(tmp_path, [0.0, 1.0, 2.0]), mask=mask)

    with pytest.raises(TypeError) as raised:
        Grid(values, {"y": [0, 1], "x": coordinates})
    message = str(raised.value)
    if any(mask):
        assert message.endswith(
            "numpy.ma.getdata(coords['x']) gives all of its coordinates, of the "
            f"type of its data, {_COORDINATES_BOTH}"
        )
    else:
        assert message.startswith(
            "coords['x'] is a masked array whose own mask masks nothing"
        )
        assert message.endswith(
            f"numpy.ma.getdata(coords['x']) gives its data, of type {_COORDINATES_DATA}"
        )
    data = np.ma.getdata(coordinates)
    # The coordinates keep the type of the data, as the message says.
    with pytest.raises(TypeError, match=r"^coords\['x'\] is an array of type 'memmap'"):
        Grid(values, {"y": [0, 1], "x": data})
    # A memory map keeps no mask of its own, so only the masked array's goes.
    masked = np.flatnonzero(np.ma.getmaskarray(coordinates))
    grid = Grid(
        np.delete(values, masked, axis=1),
        {"y": [0, 1], "x": np.delete(np.asarray(data), masked)},
    )

    expected = [0.0, 2.0] if any(mask) else [0.0, 1.0, 2.0]
    assert grid.coords["x"].tolist() == expected
    assert grid.values.tolist() == [
        [row[int(x)] for x in expected] for row in values.tolist()
    ]


def test_the_way_round_for_held_masked_arrays_in_a_memory_map_works(tmp_path):
    rows = [
        np.ma.masked_array(_mapped(tmp_path, [1.0, 2.0]), mask=[False, True]),
        [3.0, 4.0],
    ]

    with pytest.raises(TypeError, match="^values holds a masked array") as raised:
        Grid(rows, {"y": [0, 1], "x": [0, 1]})
    assert str(raised.value).endswith(
        "Where a masked array holds its data as a subclass of numpy.ndarray, "
        "such as numpy.memmap, so does the filled array, which can keep a mask "
        "or units of its own beside the array: fill any points that it masks "
        "and convert any units with that class's own library, then pass the "
        "result through numpy.asarray."
    )
    filled = [rows[0].filled(np.nan), rows[1]]
    with pytest.raises(TypeError, match="^values holds an array of type 'memmap'"):
        Grid(filled, {"y": [0, 1], "x": [0, 1]})
    grid = Grid([np.asarray(filled[0]), rows[1]], {"y": [0, 1], "x": [0, 1]})

    np.testing.assert_array_equal(grid.values, [[1.0, np.nan], [3.0, 4.0]])
