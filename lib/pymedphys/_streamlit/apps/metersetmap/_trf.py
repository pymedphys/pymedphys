# Copyright (C) 2026 Matthew Jennings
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


import io
import os
import struct
from typing import BinaryIO

from pymedphys._imports import pandas as pd
from pymedphys._imports import streamlit as st

from pymedphys._mosaiq.delivery import NoMosaiqEntries as _NoMosaiqEntries
from pymedphys._streamlit.apps.metersetmap import (
    _config,
    _deliveries,
    _utilities,
    _patient_pattern,
)
from pymedphys._streamlit.utilities import exceptions as _exceptions
from pymedphys._streamlit.utilities import misc as st_misc
from pymedphys._streamlit.utilities import mosaiq as st_mosaiq
from pymedphys._trf.decode import header as _header
from pymedphys._trf.decode import partition as _partition
from pymedphys._trf.decode import table as _table
from pymedphys._trf.manage import index as pmp_index
from pymedphys._utilities import patient as utl_patient


@st.cache_data
def _get_mosaiq_configuration(config, headers):
    machine_centre_map = _config.get_machine_centre_map(config)
    mosaiq_details = _config.get_mosaiq_details(config)

    centres = {machine_centre_map[machine_id] for machine_id in headers["machine"]}
    mosaiq_servers = [mosaiq_details[centre]["server"] for centre in centres]

    return machine_centre_map, mosaiq_details, mosaiq_servers


def get_logfile_mosaiq_info(
    headers: "pd.DataFrame", machine_centre_map, mosaiq_details, mosaiq_servers
):
    details = []

    connections = {
        server["alias"]: st_mosaiq.get_cached_mosaiq_connection(**server)
        for server in mosaiq_servers
    }

    for _, header in headers.iterrows():
        machine_id = header["machine"]
        centre = machine_centre_map[machine_id]
        mosaiq_timezone = mosaiq_details[centre]["timezone"]
        server_alias = mosaiq_details[centre]["server"]["alias"]
        connection = connections[server_alias]

        field_label = header["field_label"]
        field_name = header["field_name"]
        utc_date = header["date"]

        current_details = pmp_index.get_logfile_mosaiq_info(
            connection, machine_id, utc_date, mosaiq_timezone, field_label, field_name
        )
        current_details = pd.Series(data=current_details)

        details.append(current_details)

    details = pd.concat(details, axis=1).T

    return details


def _attempt_patient_name_from_mosaiq(config, headers):
    UNKNOWN_PATIENT_NAME = "Unknown"

    st.write(
        """
        #### Corresponding Mosaiq SQL Details
        """
    )

    try:
        (
            machine_centre_map,
            mosaiq_details,
            mosaiq_servers,
        ) = _get_mosaiq_configuration(config, headers)
    except KeyError:
        st.warning(
            "Need Mosaiq access to determine patient name. "
            f"Patient name set to '{UNKNOWN_PATIENT_NAME}'."
        )
        patient_name = UNKNOWN_PATIENT_NAME

        return patient_name

    try:
        mosaiq_details = get_logfile_mosaiq_info(
            headers, machine_centre_map, mosaiq_details, mosaiq_servers
        )
    except _NoMosaiqEntries:
        st.warning(
            "Searched Mosaiq for an entry corresponding to this logfile. "
            "No entry was found. As such, for now, patient name has been "
            f"set to '{UNKNOWN_PATIENT_NAME}'."
        )
        patient_name = UNKNOWN_PATIENT_NAME

        return patient_name

    mosaiq_details = mosaiq_details.drop("beam_completed", axis=1)
    st.write(mosaiq_details)

    patient_names = set()
    for _, row in mosaiq_details.iterrows():
        st.write(row)
        patient_name = utl_patient.convert_patient_name_from_split(
            row["last_name"], row["first_name"]
        )
        patient_names.add(patient_name)

    patient_name = _utilities.filter_patient_names(patient_names)

    return patient_name


# As in the DICOM picker, reject an invalid ID before looking for any files.
def trf_input_method(  # pylint: disable = too-many-return-statements
    config, patient_id="", key_namespace="", **_
):
    """Streamlit GUI method to facilitate TRF data provision.

    Notes
    -----
    TRF files themselves have no innate patient alignment. An option
    for TRF collection is to use the CLI tool
    ``pymedphys trf orchestrate``. This connects to the SAMBA server
    hosted on the Elekta NSS and downloads the diagnostic backup zips.
    It then takes these TRF files and queries the Mosaiq database using
    time of delivery to identify these with a patient id (Ident.Pat_ID1)
    and name.

    As such, all references to patient ID and name within this
    ``trf_input_method`` are actually a reference to their Mosaiq
    database counterparts.

    """

    FILE_UPLOAD = "File upload"
    INDEXED_TRF_SEARCH = "Search indexed TRF directory"

    import_method = st.radio(
        "TRF import method",
        [FILE_UPLOAD, INDEXED_TRF_SEARCH],
        key=f"{key_namespace}_trf_file_import_method",
    )

    if import_method == FILE_UPLOAD:
        selected_files = st.file_uploader(
            "Upload TRF files",
            key=f"{key_namespace}_trf_file_uploader",
            accept_multiple_files=True,
        )

        if not selected_files:
            return {}

        data_paths = []

    elif import_method == INDEXED_TRF_SEARCH:
        try:
            indexed_trf_directory = _config.get_indexed_trf_directory(config)
        except KeyError:
            st.write(
                _exceptions.ConfigMissing(
                    "No indexed TRF directory is configured. Please use "
                    f"'{FILE_UPLOAD}' instead."
                )
            )
            return {}

        patient_id_key = f"{key_namespace}_patient_id"
        st_misc.follow_default(patient_id_key, patient_id)
        patient_id = st.text_input("Patient ID", key=patient_id_key)
        st.write(patient_id)

        try:
            literal_patient_id = _patient_pattern.escape_patient_id(patient_id)
        except ValueError:
            st.error("Patient ID must be a single directory component.")
            return {"patient_id": patient_id}

        filepaths = list(
            indexed_trf_directory.glob(f"*/{literal_patient_id}_*/*/*/*/*.trf")
        )

        raw_timestamps = [
            "_".join(path.parent.name.split("_")[0:2]) for path in filepaths
        ]
        recordings = _utilities.label_recordings(
            raw_timestamps, filepaths, "%Y-%m-%d_%H%M%S"
        )

        selected_trf_deliveries = _utilities.select_recordings(
            "Select TRF delivery timestamp(s)",
            recordings,
            patient_id=patient_id,
            key=f"{key_namespace}_trf_deliveries",
        )

        if not recordings:
            if patient_id != "":
                st.write(
                    _exceptions.NoRecordsFound(
                        f"No TRF log file found for patient ID {patient_id}"
                    )
                )
            return {"patient_id": patient_id}

        if not selected_trf_deliveries:
            return {"patient_id": patient_id}

        st.write(
            """
            #### TRF filepath(s)
            """
        )

        selected_files = [recordings[selected] for selected in selected_trf_deliveries]
        st.write([str(path.resolve()) for path in selected_files])

        data_paths = selected_files
    else:
        return {}

    st.write(
        """
        #### Log file header(s)
        """
    )

    headers = []
    deliveries = []
    digests = []
    for number, path_or_binary in enumerate(selected_files, start=1):
        try:
            header, delivery, digest = _load_trf(path_or_binary)
        except _TrfInputError as error:
            st.error(
                f"Cannot load TRF file {number} in this selection. {error}. "
                "Check the original log and reselect complete recordings "
                "of up to 512 MiB each. Keep all parts of the fraction together."
            )
            st.stop()
        deliveries.append(delivery)
        digests.append(digest)
        headers.append(header)

    headers = pd.concat(headers)
    headers.reset_index(inplace=True)
    headers.drop("index", axis=1, inplace=True)

    st.write(headers)

    identifier = _deliveries.recording_label("TRF", digests)

    patient_name = _attempt_patient_name_from_mosaiq(config, headers)

    return {
        "site": None,
        "patient_id": patient_id,
        "patient_name": patient_name,
        "data_paths": data_paths,
        "identifier": identifier,
        "deliveries": deliveries,
    }


# At 25 Hz four hours of version 4 samples with 351 four-byte fields
# and an eight-byte timestamp take about 485 MiB, before the header.
# This per-file input limit excludes decoded tables and other selections.
MAX_TRF_INPUT_BYTES = 512 * 1024 * 1024
_READ_CHUNK_BYTES = 64 * 1024


class _TrfInputError(ValueError):
    """A selected recording could not be read in full."""


def _read_limited_trf_bytes(path_or_binary) -> bytes:
    try:
        if hasattr(path_or_binary, "seek"):
            path_or_binary.seek(0)
            return _read_stream(path_or_binary)
        with open(path_or_binary, "rb", buffering=0) as stream:
            before = _size_and_time(stream)
            contents = _read_stream(stream)
            # Another program can still be copying or rewriting the file.
            changed = _size_and_time(stream) != before
        if changed:
            raise _TrfInputError("The file changed while it was read")
        return contents
    except _TrfInputError:
        raise
    except (OSError, ValueError):
        raise _TrfInputError("Cannot read this recording") from None
    except MemoryError:
        raise _TrfInputError("The server doesn't have enough memory") from None


def _size_and_time(stream) -> tuple[int, int]:
    status = os.fstat(stream.fileno())
    return status.st_size, status.st_mtime_ns


def _read_stream(stream: BinaryIO) -> bytes:
    """Read to EOF, allowing one extra byte to detect overflow."""
    with io.BytesIO() as contents:
        while True:
            remaining = MAX_TRF_INPUT_BYTES - contents.tell()
            chunk = stream.read(min(_READ_CHUNK_BYTES, remaining + 1))
            if not chunk:
                return contents.getvalue()
            if len(chunk) > remaining:
                raise _TrfInputError("TRF logfile exceeds the allowed input size")
            contents.write(chunk)


def _delivery_from_table(table):
    try:
        return _deliveries.delivery_from_trf(table)
    except (ValueError, LookupError, TypeError, ArithmeticError, AttributeError):
        raise _TrfInputError("The file is damaged or isn't a TRF logfile") from None
    except MemoryError:
        raise _TrfInputError("The server doesn't have enough memory") from None


def _load_trf(path_or_binary):
    # The decoded table can be much larger than the file. It goes when this
    # returns, before the next file is read.
    header, table, digest = _read_trf(path_or_binary)
    return header, _delivery_from_table(table), digest


def _read_trf(path_or_binary):
    # Read the current contents on every selection. Keep the full decoded
    # header and table out of process-wide caches.
    trf_contents = _read_limited_trf_bytes(path_or_binary)

    try:
        trf_header_contents, trf_table_contents = _partition.split_into_header_table(
            trf_contents
        )

        header = _header.decode_header(trf_header_contents)
        header_dataframe = pd.DataFrame([header], columns=_header.Header._fields)

        # The decoder refuses a table that ends partway through a row too, but
        # with its own message, and it accepts a file without rows.
        row_length = _table.row_length(header.version, header.item_parts_length)
        if not row_length:
            raise ValueError("The header lists no columns")
        if not trf_table_contents or len(trf_table_contents) % row_length:
            raise _TrfInputError("The file is incomplete")

        table_dataframe = _table.decode_trf_table(trf_table_contents, header_dataframe)
    except _TrfInputError:
        raise
    except (ValueError, LookupError, TypeError, OverflowError, struct.error):
        raise _TrfInputError("The file is damaged or isn't a TRF logfile") from None
    except MemoryError:
        raise _TrfInputError("The server doesn't have enough memory") from None

    return header_dataframe, table_dataframe, _deliveries.recording_digest(trf_contents)
