# Copyright (C) 2026 Matthew Jennings
# Copyright (C) 2026 Marchant Van der Walt
# Copyright (C) 2018 Simon Biggs

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.


"""Test end to end conversion agrees."""

import io
import pathlib
import tempfile

from pymedphys._imports import numpy as np
from pymedphys._imports import pandas as pd
from pymedphys._imports import pytest

import pymedphys
from pymedphys._trf.decode.trf2csv import trf2csv

# TODO need to include header test


def compare_reference_to_converted(reference_dataframe, converted_dataframe):
    np.testing.assert_array_equal(
        reference_dataframe.columns,
        converted_dataframe.columns,
        "Columns should be equal.",
    )

    np.testing.assert_array_equal(
        reference_dataframe.index, converted_dataframe.index, "Index should be equal."
    )

    if not np.all(reference_dataframe.values == converted_dataframe.values):
        for column in reference_dataframe.columns:
            np.testing.assert_array_equal(
                reference_dataframe[column].values,
                converted_dataframe[column].values,
                "The {} column should be equal".format(column),
            )


def convert_and_check_against_baseline(filepath: pathlib.Path, output_directory):
    baseline_csv_file = filepath.parent.joinpath(filepath.stem + "_table.csv")
    baseline_dataframe = pd.read_csv(baseline_csv_file, index_col=0)

    convert_and_check(filepath, output_directory, baseline_dataframe)


def convert_and_check_against_reference(filepath: pathlib.Path, output_directory):
    reference_csv_file = filepath.with_suffix(".csv")
    reference_dataframe = pd.read_csv(reference_csv_file, skiprows=9, index_col=0)
    del reference_dataframe[reference_dataframe.columns[-1]]

    convert_and_check(filepath, output_directory, reference_dataframe)


def convert_and_check(filepath: pathlib.Path, output_directory, reference_dataframe):
    _, table_filepath = trf2csv(filepath, output_directory=output_directory)
    converted_dataframe = pd.read_csv(table_filepath, index_col=0)

    compare_reference_to_converted(reference_dataframe, converted_dataframe)


@pytest.mark.slow
def test_conversions():
    data_paths = pymedphys.zip_data_paths("trf-references-and-baselines.zip")

    files_with_references = [
        path
        for path in data_paths
        if path.parent.name == "with_reference" and path.suffix == ".trf"
    ]

    assert len(files_with_references) >= 5

    files_without_references = [
        path
        for path in data_paths
        if path.parent.name == "with_baseline" and path.suffix == ".trf"
    ]

    assert len(files_without_references) >= 4

    with tempfile.TemporaryDirectory() as output_directory:
        for filepath in files_with_references:
            convert_and_check_against_reference(filepath, output_directory)

        for filepath in files_without_references:
            convert_and_check_against_baseline(filepath, output_directory)


def _synthetic_trf(item_parts, rows, version=3):
    """Return a synthetic TRF with one table row per item of rows.

    The header holds the date, time zone, field and machine, each preceded
    by its length in one byte, then the MU as a float64, the version and the
    number of columns as int32, and the pair of int16 item parts that names
    each column. Table values are int16 in versions 1 to 3 and int32 in
    version 4. From version 2, an int64 timestamp precedes each row.
    """

    def with_length(text):
        return bytes([len(text)]) + text

    header = (
        with_length(b"20/09/24 06:29:58 Z")
        + with_length(b"+02:00")
        + with_length(b"1-1/AP G0")
        + with_length(b"2619")
        + np.array([100.0], dtype=np.float64).tobytes()
        + np.array([version, len(item_parts)], dtype=np.int32).tobytes()
        + np.array(item_parts, dtype=np.int16).tobytes()
    )
    value_dtype = np.int32 if version == 4 else np.int16
    table = b"".join(
        (np.array([timestamp], dtype=np.int64).tobytes() if version > 1 else b"")
        + np.array(row, dtype=value_dtype).tobytes()
        for timestamp, row in enumerate(rows)
    )

    return header + table


def test_csv_files_keep_the_recorded_units(tmp_path):
    item_parts = [
        (2543, 111),
        (2238, 111),
        (2162, 101),
        (2541, 111),
        (2224, 129),
        (2226, 129),
    ]
    source = tmp_path / "synthetic.trf"
    source.write_bytes(_synthetic_trf(item_parts, [(42, 0, 0, 2, 1805, 90)]))
    header, table = trf2csv(source)
    assert header.name == "synthetic_header.csv"
    assert table.name == "synthetic_table.csv"
    assert pd.read_csv(header)["mu"].item() == 100
    row = pd.read_csv(table)
    # The gantry is in tenths of a degree and the table in whole degrees.
    assert row["Step Gantry/Scaled Actual (deg)"].item() == 180.5
    assert row["Table Isocentric/Scaled Actual (deg)"].item() == 90


@pytest.mark.parametrize("version", [1, 2, 3, 4])
def test_the_isocentric_table_angle_is_read_as_recorded(version):
    # The gantry angle is recorded in tenths of a degree, so 1805 is 180.5
    # degrees. The isocentric table angle is recorded in whole degrees.
    # Versions before 0.40.0 returned it unchanged, and v0.40.0 and later
    # return the default integer type.
    item_parts = [
        (2543, 111),  # Linac State
        (2238, 111),  # Step Dose
        (2162, 101),  # Dose raw value
        (2541, 111),  # Wedge Position
        (2224, 129),  # Step Gantry scaled actual
        (2226, 129),  # Table Isocentric scaled actual
    ]
    table_angles = [0, 3, 7, 12, 90, 270, 358, 359, -3]
    # Radiation on (42), no dose, wedge out (2) and the gantry at 180.5 degrees.
    rows = [(42, 0, 0, 2, 1805, angle) for angle in table_angles]
    if version == 4:
        item_parts.append((2170, 111))  # Mlc Status ends the positional columns
        rows = [(*row, 1) for row in rows]

    _, table = pymedphys.trf.read(
        io.BytesIO(_synthetic_trf(item_parts, rows, version=version))
    )

    assert table.columns.is_unique
    table_angle = table["Table Isocentric/Scaled Actual (deg)"]
    np.testing.assert_array_equal(table_angle, table_angles)
    assert table_angle.dtype == np.dtype(int)
    # A stored 16-bit value would wrap here: 350 degrees is 35,000
    # centidegrees, which does not fit in 16 bits.
    assert (table_angle * 100).max() == 35900
    np.testing.assert_array_equal(table["Step Gantry/Scaled Actual (deg)"], 180.5)


def test_rejects_isocentric_angle_after_mlc_status():
    """An angle outside the positional columns must not be copied into them."""
    item_parts = [
        (2543, 111),  # Linac State
        (2238, 111),  # Step Dose
        (2162, 101),  # Dose raw value
        (2541, 111),  # Wedge Position
        (2224, 129),  # Step Gantry scaled actual
        (2170, 111),  # Mlc Status
        (2226, 129),  # Table Isocentric scaled actual
    ]
    rows = [(42, 0, 0, 2, 1805, 1, 359)]
    with pytest.raises(KeyError, match="Table Isocentric"):
        pymedphys.trf.read(io.BytesIO(_synthetic_trf(item_parts, rows, version=4)))
