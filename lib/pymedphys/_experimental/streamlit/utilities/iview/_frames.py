# Copyright (C) 2026-2027 Matthew Jennings
# Copyright (C) 2026 Jeffrey D. Cooney
# Copyright (C) 2020 Cancer Care Associates

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Functions for loading up the iViewDB frame database contents.

The frame database format has changed accross the iView versions. The
older iView version has a FRAME.DBF file with all of the required
information. The new iView version spreads this information out over
nested _Frame.xml files.

To support these two database formats two functions are exposed from
this module. ``dbf_frame_based_database`` and
``xml_frame_based_database``.
"""

import pathlib
from xml.parsers.expat import ExpatError

from pymedphys._imports import pandas as pd
from pymedphys._imports import streamlit as st
from pymedphys._imports import xmltodict

from . import _dbf


def dbf_frame_based_database(
    database_directory: pathlib.Path,
    refresh_cache: bool,
    filtered_table: "pd.DataFrame",
):
    """Determine the filepaths and delivery times for each frame
    relevant to the user for a dbf based frame database.

    This is achieved by loading up the FRAME.DBF database and
    determining filename from the DBID column and delivery time by
    adjusting the image series datetime data by the DELTA_MS column.

    Parameters
    ----------
    database_directory
        The path to the iViewDB directory.
    refresh_cache
        Whether or not to reload the database caches from disk.
    filtered_table
        A filtered ``pd.DataFrame`` containing the image sequences
        relevant to the user. The column ``PIMG_DBID`` is used within
        this table to merge with the loaded FRAME database.

    Returns
    -------
    table
        A ``pandas.DataFrame`` that contains the columns "filepath",
        "time", "machine_id", "patient_id", "treatment", "port",
        "datetime", and "PIMG_DBID"

        filepath : str
            The filepath of the jpg image. Defined relative to the
            iView database directory.
        time : datetime.time
            The time of the image frame. Defined as the sum of the
            IMG_TIME column within the PATIMG database and the DELTA_MS
            column within the FRAME database. Although this information
            is available within the datetime column, this is provided
            so that the table is more informative to the user within
            the streamlit display.
        machine_id : str
            A machine identifier as defined by ORG_DTL within the
            PATIMG database.
        patient_id : str
            A patient identifier as defined by the ID column within the
            PATIENT database.
        treatment : str
            The treatment identifier as defined by the ID column within
            the TRTMNT database.
        port : str
            A port identifier as defined by the ID column within the
            PORT database.
        datetime : datetime.datetime
            The datetime representation of the image sequence start.
            Converted from the combination of the DELTA_MS columns
            within the FRAME database and the IMG_DATE and IMG_TIME
            columns within the PATIMG database.
        PIMG_DBID : int
            The DBID column from the PATIMG database.

    Notes
    -----
    If this has been run before for this given path, and
    ``refresh_cache=False``, the cached result
    for each database will be provided. The cache can be reset from the
    DBF files by passing ``refresh_cache=True``.

    """
    frame = _dbf.load_iview_dbf(database_directory, refresh_cache, "frame")
    with_frame = filtered_table.merge(frame, left_on="PIMG_DBID", right_on="PIMG_DBID")

    with_frame = _calculate_delta_offsets(with_frame)

    filepaths = _calc_filepath_from_frames_dbid(with_frame["FRAME_DBID"])
    with_frame["filepath"] = filepaths

    return _final_frame_column_adjustment(with_frame)


def xml_frame_based_database(
    database_directory: pathlib.Path, filtered_table: "pd.DataFrame"
):
    """Determine the filepaths and delivery times for each frame
    relevant to the user for an xml based frame database.

    This is achieved by loading the ``_Frame.xml`` files for each
    image series relevant to the user. The filepath is determined from
    a combination of patient_id, DICOM_UID with the ``Seq`` key found
    within the ``_Frame.xml`` file. The delivery time is determined by
    adjusting the image series datetime by the ``DeltaMs`` parameter
    found within the ``_Frame.xml`` file.

    Parameters
    ----------
    database_directory
        The path to the iViewDB directory.
    filtered_table
        A filtered ``pd.DataFrame`` containing the image sequences
        relevant to the user. The column ``DICOM_UID`` is used within
        this table to merge with the data loaded from the ``_Frame.xml``
        files.

    Returns
    -------
    table
        A ``pandas.DataFrame`` that contains the columns "filepath",
        "time", "machine_id", "patient_id", "treatment", "port",
        "datetime", and "PIMG_DBID"

        filepath : str
            The filepath of the jpg image. Defined relative to the
            iView database directory.
        time : datetime.time
            The time of the image frame. Defined as the sum of the
            IMG_TIME column within the PATIMG database and the DeltaMs
            parameter within the corresponding ``_Frame.xml`` file.
            Although this information
            is available within the datetime column, this is provided
            so that the table is more informative to the user within
            the streamlit display.
        machine_id : str
            A machine identifier as defined by ORG_DTL within the
            PATIMG database.
        patient_id : str
            A patient identifier as defined by the ID column within the
            PATIENT database.
        treatment : str
            The treatment identifier as defined by the ID column within
            the TRTMNT database.
        port : str
            A port identifier as defined by the ID column within the
            PORT database.
        datetime : datetime.datetime
            The datetime representation of the image sequence start.
            Converted from the combination of the DeltaMs
            parameter within the corresponding ``_Frame.xml`` file and
            the IMG_DATE and IMG_TIME columns within the PATIMG
            database.
        PIMG_DBID : int
            The DBID column from the PATIMG database.

    Raises
    ------
    ValueError
        A missing patient ID or DICOM UID, an unsafe path component
        (including a supplied sequence), or a frame XML file that
        cannot be resolved, confined to the database, read, or parsed
        stops the entire selection. So does one that names another
        series or has an unexpected structure, and two selected series
        with the same DICOM UID. Check the export for the repeated UID.
        An empty sequence leaves only that frame's JPG path missing.

        A selected ``_Frame.xml`` over the 16 MiB per-document limit
        also stops the selection. Files exactly at the limit proceed
        to XML parsing. The error omits the filename and contents.

    Notes
    -----
    The database and its links must remain stable between path
    resolution and opening the XML file. The JPG paths are relative
    names. Check their targets against the database directory when
    opening images.

    """
    xml_filepaths = _calc_xml_filepaths(filtered_table)

    documents = [
        _load_frames(_safe_iview_xml_path(database_directory, filepath))
        for filepath in xml_filepaths
    ]
    frame_table_rows = []
    for dicom_uid, rows in zip(filtered_table["DICOM_UID"], documents):
        # The frames belong to the series that the document names. A copied
        # or linked document would otherwise move them to another series.
        if any(row["DICOM_UID"] != str(dicom_uid) for row in rows):
            raise ValueError("An iView frame XML belongs to another series")
        frame_table_rows += rows

    frame_table = pd.DataFrame.from_dict(frame_table_rows)

    # Each series has one document. Two rows with the same UID would each be
    # given both series' frames.
    if filtered_table["DICOM_UID"].duplicated().any():
        raise ValueError("Two selected iView series have the same DICOM UID")

    merged = filtered_table.merge(
        frame_table, left_on="DICOM_UID", right_on="DICOM_UID"
    )

    merged = _calculate_delta_offsets(merged)

    filepaths = _calc_xml_based_jpg_filepaths(merged)
    merged["filepath"] = filepaths

    return _final_frame_column_adjustment(merged)


@st.cache_data(scope="session")
def _calc_filepath_from_frames_dbid(dbid_series):
    return [f"img/{f'{dbid:0>8x}'.upper()}.jpg" for dbid in dbid_series]


def _calculate_delta_offsets(table):
    delta = pd.to_timedelta(table["DELTA_MS"].astype(int), unit="ms")
    timestamps = table["datetime"] + delta

    table["time"] = timestamps.dt.time
    table["datetime"] = timestamps

    table.sort_values("datetime", ascending=False, inplace=True)

    return table


def _final_frame_column_adjustment(table):
    return table[
        [
            "filepath",
            "time",
            "machine_id",
            "patient_id",
            "treatment",
            "port",
            "datetime",
            "PIMG_DBID",
            "LAST_NAME",
            "FIRST_NAME",
        ]
    ]


MAX_IVIEW_FRAME_XML_BYTES = 16 * 1024 * 1024


# An offset in milliseconds that the image times can hold, in either direction.
_MAX_DELTA_MS = 10**12


@st.cache_data(scope="session")
def _load_frames(filepath):
    """List the frames of one document. Only the list is cached.

    Streamlit's cache can fail on a deeply nested document, with an error
    that names the function instead of the problem.
    """
    return _data_from_doc(_load_xml(filepath))


def _load_xml(filepath):
    """Parse one iView frame XML document with a bounded raw read.

    PyMedPhys limits each raw read to 16 MiB plus one byte to detect
    larger files. Native iView export sizes may vary. An input exactly
    at the limit goes to the parser.

    Raises
    ------
    ValueError
        If the document exceeds 16 MiB or cannot be read or parsed.
        The error omits the filename and contents.
    """
    try:
        with open(filepath, "rb") as fd:
            # One extra byte distinguishes oversize input from an exact fit.
            raw = fd.read(MAX_IVIEW_FRAME_XML_BYTES + 1)
    except OSError:
        raise ValueError("Cannot read iView frame XML") from None
    if len(raw) > MAX_IVIEW_FRAME_XML_BYTES:
        # Do not echo the patient-bearing filename or XML content.
        raise ValueError("iView frame XML exceeds its permitted size")
    try:
        return xmltodict.parse(raw)
    except (ValueError, LookupError, RecursionError, ExpatError):
        raise ValueError("Cannot read iView frame XML") from None


def _data_from_doc(doc):
    """List the frames of one document, without quoting it in an error."""
    try:
        projection_set = doc["ProjectionSet"]
        dicom_uid = projection_set["Image"]["DicomUID"]
        frames = projection_set["Frames"]["Frame"]

        rows = [
            {
                "sequence": frame["Seq"],
                "DELTA_MS": int(frame["DeltaMs"]),
                "DICOM_UID": dicom_uid,
            }
            for frame in (frames if isinstance(frames, list) else [frames])
        ]
        if any(
            abs(row["DELTA_MS"]) > _MAX_DELTA_MS
            or not isinstance(row["sequence"], (str, type(None)))
            or not isinstance(row["DICOM_UID"], str)
            for row in rows
        ):
            raise ValueError
        return rows
    except (KeyError, TypeError, ValueError):
        raise ValueError("Unexpected content in iView frame XML") from None


def _safe_iview_component(value: str) -> str:
    """Keep untrusted DBF/XML identifiers within one filesystem component."""
    if (
        pd.isna(value)
        or not value
        or value.endswith((" ", "."))
        or any(char in value for char in '/\\:<>"|?*')
        or any(ord(char) < 32 for char in value)
    ):
        raise ValueError("Invalid iView image path component")
    return value


def _safe_iview_xml_path(
    database_directory: pathlib.Path, filename: str
) -> pathlib.Path:
    """Require a single-link file inside the configured iView data root."""
    try:
        root = pathlib.Path(database_directory).resolve(strict=True)
        candidate = (root / filename).resolve(strict=True)
        if (
            candidate.is_relative_to(root)
            and candidate.is_file()
            and candidate.stat().st_nlink <= 1
        ):
            return candidate
    except (OSError, ValueError, RuntimeError):
        # Resolution can fail on inaccessible shares or cyclic links.
        pass
    raise ValueError("Cannot locate iView frame XML within the database directory")


def _frame_directory(table):
    patient = table["patient_id"].astype("string").map(_safe_iview_component)
    uid = table["DICOM_UID"].astype("string").map(_safe_iview_component)
    return "patient_" + patient + "/MV_IMAGES/img_" + uid, uid


@st.cache_data(scope="session")
def _calc_xml_filepaths(table):
    directory, _ = _frame_directory(table)
    return directory + "/_Frame.xml"


@st.cache_data(scope="session")
def _calc_xml_based_jpg_filepaths(table):
    directory, uid = _frame_directory(table)
    sequence = (
        table["sequence"]
        .astype("string")
        .map(_safe_iview_component, na_action="ignore")
        .astype("string")
        .str.zfill(5)
    )
    return directory + "/" + sequence + "." + uid + ".jpg"
