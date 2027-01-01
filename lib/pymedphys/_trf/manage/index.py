# Copyright (C) 2026 Matthew Jennings
# Copyright (C) 2026 Jeffrey D. Cooney
# Copyright (C) 2018 Cancer Care Associates

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.


"""Index logfiles."""

import json
import os
import pathlib
import tempfile
import traceback
import unicodedata
from glob import escape, glob

from pymedphys._imports import attr

import pymedphys._mosaiq.api as _pp_mosaiq
from pymedphys._mosaiq.delivery import NoMosaiqEntries, get_mosaiq_delivery_details
from pymedphys._trf.decode.header import Header, decode_header_from_file
from pymedphys._utilities.config import confined_index_path
from pymedphys._utilities.filehash import hash_file
from pymedphys._utilities.filesystem import (
    encode_file_name,
    make_a_valid_directory_name,
)

from .identify import date_convert


def create_logfile_directory_name(
    centre, delivery_details, header: Header, path_string_time
):
    proposed_patient_directory_name = "{}_{}_{}".format(
        delivery_details.patient_id,
        delivery_details.last_name,
        delivery_details.first_name,
    )

    patient_directory_name = make_a_valid_directory_name(
        proposed_patient_directory_name
    )

    if delivery_details.qa_mode:
        clinical_or_qa = "qa"
    else:
        clinical_or_qa = "clinical"

    proposed_field_directory_name = "{}_{}_{}_{}".format(
        delivery_details.field_id,
        header.field_label,
        header.field_name,
        delivery_details.field_type,
    )

    field_directory_name = make_a_valid_directory_name(proposed_field_directory_name)

    proposed_delivery_directory = "{}_{}".format(path_string_time, header.machine)

    delivery_directory = make_a_valid_directory_name(proposed_delivery_directory)

    return os.path.join(
        encode_file_name(centre),
        patient_directory_name,
        clinical_or_qa,
        field_directory_name,
        delivery_directory,
    )


def write_index(index_filepath, index):
    """Atomically persist a logfile index using a private, unique temp file.

    A predictable temporary filename could be replaced with a symlink before
    an update, redirecting patient-bearing index JSON to another file.
    """
    target = pathlib.Path(index_filepath)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=target.parent,
            prefix=f".{target.name}.",
            suffix=".tmp",
            delete=False,
        ) as output:
            temporary = pathlib.Path(output.name)
            json.dump(index, output, indent=2)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, target)
        temporary = None
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def create_index_entry(
    new_filepath, delivery_details, header: Header, mosaiq_string_time
):
    # The decoder returns the item parts as a NumPy array, which JSON cannot
    # store.
    logfile_header = {
        **header._asdict(),
        "item_parts": [int(part) for part in header.item_parts],
    }

    index_entry = {
        "filepath": new_filepath,
        "delivery_details": {**attr.asdict(delivery_details)},
        "logfile_header": logfile_header,
        "local_time": mosaiq_string_time,
    }

    return index_entry


# CODE SMELL: The logic within `file_already_in_index` is actually
# already handled by `rename_and_handle_fileexists`. This is
# unnecessarily duplicated.


def file_already_in_index(indexed_filepath, to_be_indexed_filepath, filehash):
    try:
        new_hash = hash_file(indexed_filepath)
    except FileNotFoundError:
        raise FileNotFoundError(
            "Indexed logfile can't be found in its declared location."
        )

    if new_hash != filehash:
        raise AssertionError("The located file doesn't agree with the index hash.")

    print("Already exists in index")
    os.remove(to_be_indexed_filepath)


def rename_and_handle_fileexists(old_filepath, new_filepath):
    pathlib.Path(new_filepath).parent.mkdir(parents=True, exist_ok=True)

    # On POSIX os.rename replaces an existing file without an error.
    if os.path.lexists(new_filepath):
        print("    File already exists at {}".format(new_filepath))
        if hash_file(old_filepath) != hash_file(new_filepath):
            raise FileExistsError("File already exists and the hash does not match")
        os.remove(old_filepath)
    else:
        os.rename(old_filepath, new_filepath)


def get_logfile_mosaiq_info(
    connection,
    machine_id,
    utc_date,
    mosaiq_timezone,
    field_label,
    field_name,
    buffer=240,
):
    mosaiq_string_time, _ = date_convert(utc_date, mosaiq_timezone)
    delivery_details = get_mosaiq_delivery_details(
        connection,
        machine_id,
        mosaiq_string_time,
        field_label,
        field_name,
        buffer=buffer,
    )

    return attr.asdict(delivery_details)


def _reservation_key(path):
    """One key for the names that Windows or macOS can treat as the same file."""
    name = unicodedata.normalize("NFC", str(path)).casefold()
    return unicodedata.normalize("NFC", name)


def _reserved_destinations(indexed_directory, index):
    """The destinations that index entries point to, even if a file is missing.

    Each entry is resolved as it is when the index is read.
    """
    reserved = set()
    for entry in index.values():
        try:
            path = confined_index_path(indexed_directory, entry["filepath"])
        except ValueError:
            # An entry outside the archive cannot take a place within it.
            continue
        reserved.add(_reservation_key(path))
    return reserved


def _prepare_destination(indexed_directory, relative_path, reserved):
    """Check a new centre path before updating the index in a stable archive."""
    root = pathlib.Path(indexed_directory).resolve()
    destination = root / relative_path
    directory = confined_index_path(root, pathlib.Path(relative_path).parent)
    if pathlib.Path(directory) != destination.parent:
        raise ValueError("The logfile destination directory is redirected")

    # A centre containing a literal escape in an older archive can occupy
    # the name now produced by encoding a different centre.
    if _reservation_key(destination) in reserved:
        raise FileExistsError("The logfile destination is already indexed")

    try:
        destination.lstat()
    except FileNotFoundError:
        pass
    except OSError:
        raise OSError("Cannot check the logfile destination") from None
    else:
        raise FileExistsError("The logfile destination is occupied")
    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
    except OSError:
        raise OSError("Cannot create the logfile directory") from None
    return destination


# TODO Split this function up into smaller functions for easier reuse.
def file_ready_to_be_indexed(
    connections,
    filehash_list,
    to_be_indexed_dict,
    unknown_error_in_logfile,
    no_mosaiq_record_found,
    no_field_label_in_logfile,
    indexed_directory,
    index_filepath,
    index,
    reserved,
    machine_map,
    centre_details,
    centre_server_map,
):
    for filehash in filehash_list:
        logfile_basename = os.path.basename(to_be_indexed_dict[filehash])

        try:
            header = decode_header_from_file(to_be_indexed_dict[filehash])
            print("\n{}".format(header))
            site = None
            if header.field_label != "":
                centre = machine_map[header.machine]["centre"]
                server = centre_server_map[centre]
                times = date_convert(header.date, centre_details[centre]["timezone"])
                site = centre, server, times
        except Exception:  # pylint: disable = broad-except
            traceback.print_exc()
            new_filepath = os.path.join(unknown_error_in_logfile, logfile_basename)
            rename_and_handle_fileexists(to_be_indexed_dict[filehash], new_filepath)
            continue

        # Move the file outside the handler above, which would treat a name
        # that is already taken as a logfile that cannot be read.
        if site is None:
            print("No field label in logfile")
            new_filepath = os.path.join(no_field_label_in_logfile, logfile_basename)
            rename_and_handle_fileexists(to_be_indexed_dict[filehash], new_filepath)
            continue
        centre, server, (mosaiq_string_time, path_string_time) = site

        try:
            delivery_details = get_mosaiq_delivery_details(
                connections[server],
                header.machine,
                mosaiq_string_time,
                header.field_label,
                header.field_name,
                buffer=240,
            )
        except NoMosaiqEntries as e:
            print(e)
            new_filepath = os.path.join(no_mosaiq_record_found, logfile_basename)
            rename_and_handle_fileexists(to_be_indexed_dict[filehash], new_filepath)
            continue

        logfile_directory_name = create_logfile_directory_name(
            centre, delivery_details, header, path_string_time
        )

        new_filepath = os.path.join(logfile_directory_name, logfile_basename)
        abs_new_filepath = _prepare_destination(
            indexed_directory, new_filepath, reserved
        )

        index[filehash] = create_index_entry(
            new_filepath, delivery_details, header, mosaiq_string_time
        )

        write_index(index_filepath, index)
        reserved.add(_reservation_key(abs_new_filepath))

        os.rename(to_be_indexed_dict[filehash], abs_new_filepath)

        print(
            "Indexed logfile:\n    {} -->\n    {}".format(
                to_be_indexed_dict[filehash], abs_new_filepath
            )
        )


def _separate_server_port_string(sql_server_and_port):
    """separates a server:port string
    Parameters
    ----------
    sql_server_and_port : str
        the server:port string
    Returns
    -------
    tuple
        server (str) and port number
    Raises
    ------
    ValueError
        if the string isn't properly formatted
    """
    split_tuple = str(sql_server_and_port).split(":")
    if len(split_tuple) == 1:
        server = split_tuple[0]
        port = 1433
    elif len(split_tuple) == 2:
        server, port = split_tuple
    else:
        raise ValueError(
            "Only one : should appear in server name,"
            " and it should be used to divide hostname from port number"
        )

    return server, port


def index_logfiles(centre_map, machine_map, logfile_data_directory):
    data_directory = logfile_data_directory
    index_filepath = os.path.abspath(os.path.join(data_directory, "index.json"))
    to_be_indexed_directory = os.path.abspath(
        os.path.join(data_directory, "to_be_indexed")
    )
    indexed_directory = os.path.abspath(os.path.join(data_directory, "indexed"))
    no_mosaiq_record_found = os.path.abspath(
        os.path.join(data_directory, "no_mosaiq_record_found")
    )
    unknown_error_in_logfile = os.path.abspath(
        os.path.join(data_directory, "unknown_error_in_logfile")
    )
    no_field_label_in_logfile = os.path.abspath(
        os.path.join(data_directory, "no_field_label_in_logfile")
    )
    # machine_map = config['machine_map']
    centre_details = centre_map

    centre_server_map = {
        centre: centre_lookup["mosaiq_sql_server"]
        for centre, centre_lookup in centre_map.items()
    }

    sql_server_and_ports = [
        "{}".format(details["mosaiq_sql_server"])
        for _, details in centre_details.items()
    ]

    try:
        with open(index_filepath) as json_data_file:
            index = json.load(json_data_file)
    except FileNotFoundError:
        index = {}

    # Duplicates in later chunks must also see the records just archived.
    indexset = index.keys()

    print("\nConnecting to Mosaiq SQL servers...")

    connections = {
        server_port: _pp_mosaiq.connect(*_separate_server_port_string(server_port))
        for server_port in sql_server_and_ports
    }

    print("Globbing index directory...")
    to_be_indexed = glob(
        os.path.join(escape(to_be_indexed_directory), "**/*.trf"), recursive=True
    )

    chunk_size = 50
    number_to_be_indexed = len(to_be_indexed)
    to_be_indexed_chunked = [
        to_be_indexed[i : i + chunk_size]
        for i in range(0, number_to_be_indexed, chunk_size)
    ]

    reserved = None
    for i, a_to_be_indexed_chunk in enumerate(to_be_indexed_chunked):
        print(
            "\nHashing a chunk of logfiles ({}/{})".format(
                i + 1, len(to_be_indexed_chunked)
            )
        )
        hashlist = [
            hash_file(filename, dot_feedback=True) for filename in a_to_be_indexed_chunk
        ]

        print(" ")

        to_be_indexed_dict = dict(zip(hashlist, a_to_be_indexed_chunk))

        hashset = set(hashlist)

        for filehash in list(hashset.intersection(indexset)):
            file_already_in_index(
                confined_index_path(indexed_directory, index[filehash]["filepath"]),
                to_be_indexed_dict[filehash],
                filehash,
            )

        new_hashes = list(hashset.difference(indexset))
        if not new_hashes:
            continue
        if reserved is None:
            # Resolving every entry reads the disk, so do it once for each run.
            reserved = _reserved_destinations(indexed_directory, index)

        file_ready_to_be_indexed(
            connections,
            new_hashes,
            to_be_indexed_dict,
            unknown_error_in_logfile,
            no_mosaiq_record_found,
            no_field_label_in_logfile,
            indexed_directory,
            index_filepath,
            index,
            reserved,
            machine_map,
            centre_details,
            centre_server_map,
        )
    print("Complete")
