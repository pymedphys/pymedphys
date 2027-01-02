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


"""Converts a trf file into a csv file."""

import logging
import os
import pathlib
import sys
import tempfile
from contextlib import ExitStack, contextmanager
from glob import glob

from .trf2pandas import trf2pandas


def _redact_progress_paths():
    """Opt in when conversion logs may leave a clinical workstation."""
    return os.environ.get("PYMEDPHYS_REDACT_TRF_PATHS") == "1"


@contextmanager
def _stage_csv(frame, destination):
    """Write through the original descriptor. Publish only on a clean exit."""
    with ExitStack() as stack:
        directory = pathlib.Path(destination).parent
        if os.name == "nt":
            # On current Windows Python a newly created mode-0700 directory
            # restricts access during staging. Sites must also secure the root.
            directory = stack.enter_context(tempfile.TemporaryDirectory(dir=directory))
        descriptor, temporary = tempfile.mkstemp(
            prefix=".pmp-csv-", suffix=".tmp", dir=directory
        )
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as stream:
                identity = os.fstat(stream.fileno())
                frame.to_csv(stream)
            yield

            current = os.stat(temporary, follow_symlinks=False)
            if not os.path.samestat(current, identity):
                raise OSError("Temporary clinical CSV changed during export")
            os.replace(temporary, destination)
            temporary = None
        finally:
            if temporary is not None:
                pathlib.Path(temporary).unlink(missing_ok=True)


def _write_private_csv(frame, destination, *additional):
    """Stage both frames before publishing either. Each rename is independent."""
    with ExitStack() as stack:
        for data, path in ((frame, destination), *additional):
            stack.enter_context(_stage_csv(data, path))


def trf2csv_by_directory(input_directory, output_directory):
    # The supplied root is a literal directory, not a glob pattern. Brackets
    # in centre or patient folder names must never select a sibling folder.
    filepaths = [
        str(path)
        for path in pathlib.Path(input_directory).glob("*.trf")
        if not path.name.startswith(".")
    ]

    for filepath in filepaths:
        filename = os.path.basename(filepath)
        new_filename = os.path.join(output_directory, filename)

        header_csv_filepath = "{}.header.csv".format(new_filename)
        table_csv_filepath = "{}.table.csv".format(new_filename)

        if _redact_progress_paths():
            print("Converting TRF file")
        else:
            print("Converting {}".format(filepath))

        header, table = trf2pandas(filepath)
        _write_private_csv(header, header_csv_filepath, (table, table_csv_filepath))


def trf2csv(trf_filepath, output_directory=None):
    trf_filepath = pathlib.Path(trf_filepath)

    if not trf_filepath.exists():
        raise ValueError("The provided trf filepath cannot be found.")

    if output_directory is None:
        output_directory = trf_filepath.parent
    else:
        output_directory = pathlib.Path(output_directory)

    filepaths = {
        contents: output_directory.joinpath(f"{trf_filepath.stem}_{contents}.csv")
        for contents in ["header", "table"]
    }

    if _redact_progress_paths():
        logging.info("Converting TRF file")
    else:
        logging.info("Converting %(trf_filepath)s", {"trf_filepath": trf_filepath})

    header, table = trf2pandas(trf_filepath)
    _write_private_csv(header, filepaths["header"], (table, filepaths["table"]))

    return filepaths["header"], filepaths["table"]


def trf2csv_cli(args):
    """Convert every file. The status is 1 if any was refused or not found."""
    count = failed = missing = 0
    for glob_string in args.filepaths:
        glob_string = glob_string.replace("[", "<[>")
        glob_string = glob_string.replace("]", "<]>")
        glob_string = glob_string.replace("?", "[?]")

        glob_string = glob_string.replace("<[>", "[[]")
        glob_string = glob_string.replace("<]>", "[]]")

        filepaths = sorted(glob(glob_string))
        missing += not filepaths

        for filepath in filepaths:
            count += 1
            try:
                trf2csv(filepath)
            except (ValueError, LookupError, OSError) as error:
                failed += 1
                redact = _redact_progress_paths()
                name = f"TRF file {count}" if redact else filepath
                reason = str(error)
                if not isinstance(error, ValueError):
                    # The message of an OSError can hold the path.
                    detail = "" if redact else f": {error}"
                    reason = f"{type(error).__name__}{detail}"
                logging.error("Could not convert %s: %s", name, reason)

    if missing:
        logging.error(
            "No TRF files were found for %d of %d names or patterns.",
            missing,
            len(args.filepaths),
        )
    if failed:
        logging.error("%d of %d TRF files were not converted.", failed, count)
    if failed or missing:
        sys.exit(1)
