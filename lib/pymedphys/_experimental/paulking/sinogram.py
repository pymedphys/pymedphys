# Copyright (C) 2026 Matthew Jennings
# Copyright (C) 2026 Marchant Van der Walt
# Copyright (C) 2018 King Paul

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.


"""
Sinogram Toolbox

@author: king.r.paul@gmail.com
"""
# The following needs to be removed before leaving the experimental module
# pylint: skip-file

from __future__ import annotations

import csv
import os
from array import array
from string import ascii_letters as LETTERS
from string import digits as DIGITS
from typing import BinaryIO

from pymedphys._imports import numpy as np


def read_csv_file(file_name):
    """read sinogram from csv file

    Return patient ID and sinogram array produced by reading a RayStation
    sinogram CSV file with the provided file name.

    Parameters
    ----------
    file_name : str
        long file name of csv file

    Returns
    -------
    document_id, array

    Notes
    -----
    Files are produced by ExportTomoSinogram.py, Brandon Merz,
    RaySearch customer forum, 1/18/2018.
    File first row contains demographics.
    Subsequent rows correspond to couch positions.
    Leaf-open time range from zero to one.

    Examples
    --------
    "Patient name: ANONYMOUS^PATIENT, ID: 00000",,,,,,,,,
    ,0,0,0,0,0,0,0,0,0,0,0,0,0.39123373,0.366435635 ...

    """

    with open(file_name) as csvfile:
        pat_name, pat_num = csvfile.readline().split("ID:")
        pat_name = pat_name.replace("Patient name:", "")

        pat_name_last, pat_name_first = pat_name.split("^")
        pat_name_last = "".join([c for c in pat_name_last if c in LETTERS])
        pat_name_first = "".join([c for c in pat_name_first if c in LETTERS])
        pat_num = "".join([c for c in pat_num if c in DIGITS])

        document_id = pat_num + " - " + pat_name_last + ", " + pat_name_first
        reader = csv.reader(csvfile, delimiter=",")
        array = np.asarray([line[1:] for line in reader]).astype(float)

    return document_id, array


_BIN_LEAVES = 64


def read_bin_file(file_name: str | bytes | os.PathLike | BinaryIO) -> np.ndarray:
    """read sinogram from binary file

    Return sinogram np.array produced by reading an Accuray sinogram
    BIN file with the provided file name.

    Parameters
    ----------
    file_name : str, path-like, or binary file
        Path to the BIN file, or an open binary file. An open file is read
        from its current position and left open.

    Returns
    -------
    sinogram : numpy.ndarray
        Writable float64 array with one row per projection and one column
        per leaf.

    Raises
    ------
    OSError
        If the file cannot be opened or read.
    ValueError
        If the data does not hold a whole number of projections.

    Notes
    -----
    BIN files are sinograms stored in binary format used in
    TomoTherapy calibration plans. Each projection in turn holds
    the leaf-open time of each of the 64 leaves, as a little-endian
    4-byte float ranging from zero to one.

    Input is read in blocks of at most 64 KiB. Allow memory for the
    returned array (512 bytes per projection) and its growth while reading.
    """
    try:
        if not isinstance(file_name, (str, bytes, os.PathLike)):
            return _decode_bin(file_name)
        with open(os.fspath(file_name), "rb") as bin_file:
            return _decode_bin(bin_file)
    except OSError as error:
        # Retain the OS error category without the path or a chained error.
        failure = OSError(error.errno, "Could not read a TomoTherapy BIN file")

    raise failure


def _decode_bin(stream: BinaryIO) -> np.ndarray:
    """Decode complete projections, carrying any partial row to the next read."""
    row_bytes = 4 * _BIN_LEAVES
    # A growing buffer of native doubles can back the result directly, even
    # when a non-seekable stream gives no indication of the projection count.
    fractions = array("d")
    pending = b""
    while True:
        block = stream.read(64 * 1024)
        if block is None:
            # A non-blocking stream without data has not reached EOF.
            raise OSError("No BIN data available")
        if not block:
            break

        data = pending + block
        rows = len(data) // row_bytes
        pending = data[rows * row_bytes :]
        if rows:
            values = np.frombuffer(data, dtype="<f4", count=rows * _BIN_LEAVES)
            fractions.frombytes(values.astype(np.float64).tobytes())

    if pending:
        raise ValueError(
            "A sinogram BIN file must hold a whole number of projections of "
            f"{_BIN_LEAVES} four-byte leaf-open times ({row_bytes} bytes each)."
        )

    return np.frombuffer(fractions, dtype=np.float64).reshape(-1, _BIN_LEAVES)


def crop(sinogram):
    """crop sinogram

    Return a symmetrically cropped sinogram, such that always-closed
    leaves are excluded and the sinogram center is maintained.

    Parameters
    ----------
    sinogram : np.array

    Returns
    -------
    sinogram : np.array

    """

    include = [False for f in range(64)]
    for i, projection in enumerate(sinogram):
        for j, leaf in enumerate(projection):
            if sinogram[i][j] > 0.0:
                include[j] = True
    include = include or include[::-1]
    idx = [i for i, yes in enumerate(include) if yes]
    sinogram = [[projection[i] for i in idx] for projection in sinogram]
    return sinogram


def unshuffle(sinogram):
    """unshuffle singram by angle

    Return a list of 51 sinograms, by unshuffling the provided
    sinogram; so that all projections in the result correspond
    to the same gantry rotation angle, analogous to a fluence map.

    Parameters
    ----------
    sinogram : np.array

    Returns
    -------
    unshuffled: list of sinograms

    """
    unshufd = [[] for i in range(51)]
    idx = 0
    for prj in sinogram:
        unshufd[idx].append(prj)
        idx = (idx + 1) % 51
    return unshufd


def make_histogram(sinogram, num_bins=10):
    """make a leaf-open-time histogram

    Return a histogram of leaf-open-times for the provided sinogram
    comprised of the specified number of bins, in the form of a list
    of tuples: [(bin, count)...] where bin is a 2-element array setting
    the bounds and count in the number leaf-open-times in the bin.

    Parameters
    ----------
    sinogram : np.array
    num_bins : int

    Returns
    -------
    histogram : list of tuples: [(bin, count)...]
        bin is a 2-element array

    """

    lfts = sinogram.flatten()

    bin_inc = (max(lfts) - min(lfts)) / num_bins
    bin_min = min(lfts)
    bin_max = max(lfts)

    bins_strt = np.arange(bin_min, bin_max, bin_inc)
    bins_stop = np.arange(bin_inc, bin_max + bin_inc, bin_inc)
    bins = np.dstack((bins_strt, bins_stop))[0]

    counts = [0 for b in bins]

    for lft in lfts:
        for idx, bin in enumerate(bins):
            if lft >= bin[0] and lft < bin[1]:
                counts[idx] = counts[idx] + 1

    histogram = list(zip(bins, counts))

    return histogram


def find_modulation_factor(sinogram):
    """read sinogram from csv file

    Calculate the ratio of the maximum leaf open time (assumed
    fully open) to the mean leaf open time, as determined over all
    non-zero leaf open times, where zero is interpreted as blocked
    versus modulated.

    Parameters
    ----------
    sinogram : np.array

    Returns
    -------
    modulation factor : float

    """

    lfts = [lft for lft in sinogram.flatten() if lft > 0.0]
    modulation_factor = max(lfts) / np.mean(lfts)

    return modulation_factor
