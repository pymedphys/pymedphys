# Copyright (C) 2026 Marchant Van der Walt
# Copyright (C) 2018 Paul King

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.


import struct

import pytest

from pymedphys._imports import numpy as np

from pymedphys._data import download

from pymedphys._experimental.paulking.sinogram import (
    crop,
    find_modulation_factor,
    make_histogram,
    read_bin_file,
    read_csv_file,
    unshuffle,
)


def get_sinogram_csv_path():
    return download.get_file_within_data_zip("paulking_test_data.zip", "sinogram.csv")


def test_read_csv_file():
    pat_id, results = read_csv_file(get_sinogram_csv_path())
    assert pat_id == "00000 - ANONYMOUS, PATIENT"
    num_projections = len(results)
    assert num_projections == 464
    num_leaves = len(results[0])
    assert num_leaves == 64


def test_read_bin_file():
    sinogram = read_bin_file(
        download.get_file_within_data_zip(
            "paulking_test_data.zip", "MLC_all_test_old_800P.bin"
        )
    )
    assert sinogram.shape == (800, 64)
    assert sinogram.min() >= 0
    assert sinogram.max() <= 1


@pytest.mark.parametrize("number_of_projections", [3, 800])
def test_read_bin_file_reads_little_endian_float32(tmp_path, number_of_projections):
    # A BIN sinogram holds one little-endian 4-byte float per leaf, 64 leaves
    # per projection: the fraction of the projection that the leaf is open,
    # from 0 to 1. MLC_all_test_old_800P.bin is 800 projections in 204800
    # bytes. Multiples of 1/64 are exact in 4-byte floats; these differ
    # between neighbouring leaves and between neighbouring projections. An
    # odd count of projections (3) was rejected by the 8-byte reader.
    leaf_open_fractions = [
        [((projection + leaf) % 65) / 64 for leaf in range(64)]
        for projection in range(number_of_projections)
    ]
    path = tmp_path / "sinogram.bin"
    path.write_bytes(
        b"".join(struct.pack("<64f", *leaves) for leaves in leaf_open_fractions)
    )

    sinogram = read_bin_file(str(path))

    assert sinogram.shape == (number_of_projections, 64)
    assert np.array_equal(sinogram, leaf_open_fractions)


@pytest.mark.parametrize(
    "contents",
    [
        pytest.param(struct.pack("<129f", *[0.5] * 129), id="one-leaf-over"),
        pytest.param(struct.pack("<128f", *[0.5] * 128) + b"\0\0", id="two-bytes-over"),
    ],
)
def test_read_bin_file_rejects_partial_projections(tmp_path, contents):
    path = tmp_path / "sinogram.bin"
    path.write_bytes(contents)

    with pytest.raises(ValueError, match="whole number of projections"):
        read_bin_file(str(path))


# convert this to a nested list


def test_crop():
    STRIP = [[0.0] * 31 + [1.0] * 2 + [0.0] * 31, [0.0] * 31 + [1.0] * 2 + [0.0] * 31]
    assert crop(STRIP) == [[1.0, 1.0], [1.0, 1.0]]


def test_unshuffle():
    unshuffled = unshuffle([[0] * 25 + [1.0] * 14 + [0] * 25] * 510)
    assert len(unshuffled) == 51  # number of angles
    assert len(unshuffled[0]) == 10  # number of projections
    assert unshuffled[0][0][0] == 0  # first leaf is closed


def test_make_histogram():
    sinogram = read_csv_file(get_sinogram_csv_path())[-1]
    assert np.allclose(make_histogram(sinogram)[0][0], [0.0, 0.1])
    assert make_histogram(sinogram)[0][1] == 25894
    # [(array([0. , 0.1]), 25894),
    #  (array([0.1, 0.2]), 0),
    #  (array([0.2, 0.3]), 11),
    #  (array([0.3, 0.4]), 3523), ...]


def test_find_modulation_factor():
    sinogram = read_csv_file(get_sinogram_csv_path())[-1]
    assert np.isclose(find_modulation_factor(sinogram), 2.762391)
