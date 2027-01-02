# Copyright (C) 2026 Jeffrey D. Cooney
# Copyright (C) 2026 Matthew Jennings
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

""

import os
import pathlib
import shutil
import stat
import tempfile
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from typing import BinaryIO

from pymedphys._imports import streamlit as st

from pymedphys._streamlit import categories
from pymedphys._streamlit.utilities import config as _config
from pymedphys._streamlit.utilities import misc as st_misc
from pymedphys._streamlit.utilities import monaco as st_monaco

CATEGORY = categories.DRAFT
TITLE = "Anonymising Monaco Backend Files"

HERE = pathlib.Path(__file__).parent.resolve()
ANON_DEMOGRAPHIC_FILE = HERE.joinpath("data", "demographic.000000")


def _path_within(directory: str | os.PathLike[str], name: str) -> pathlib.Path:
    """Return the path of the file ``name`` inside ``directory``.

    The patient ID typed into this app forms part of the names of the files
    it creates and deletes, so a name that leads anywhere other than inside
    ``directory``, such as ``../012345.zip``, is refused. The path returned
    is the entry ``name`` itself, so when it is a symbolic link the app acts
    on the link, not on the file it points to; the link must also lead
    inside ``directory``.

    Raises
    ------
    ValueError
        If ``name``, or the target of a symbolic link on its path, is not
        inside ``directory``.
    """
    root = os.path.realpath(directory)
    inside = os.path.join(root, "")
    path = os.path.normpath(os.path.join(root, name))
    if not path.startswith(inside):
        raise ValueError(
            "The patient ID would place a file outside the selected directory."
        )
    if not os.path.realpath(path).startswith(inside):
        raise ValueError(
            "The patient ID would place a file outside the selected directory."
        )

    return pathlib.Path(path)


def _ignore_patient_data_files(_directory, names):
    """Exclude DICOM and source demographics regardless of filename casing."""
    return [
        name
        for name in names
        if name.casefold().endswith((".dcm", ".dicom"))
        or name.casefold().startswith("demographic.")
    ]


def _check_source_entry(path: pathlib.Path) -> None:
    entry = path.lstat()
    if stat.S_ISLNK(entry.st_mode) or (
        getattr(entry, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    ):
        raise ValueError("The patient source contains a symbolic link or junction.")


def _raise_walk_error(error: OSError) -> None:
    # os.walk otherwise skips directories that it cannot read.
    raise error


def _reject_source_links(directory: pathlib.Path) -> None:
    """Check a stable Monaco source tree before copying any files."""
    try:
        _check_source_entry(directory)
        for parent, directories, files in os.walk(
            directory, followlinks=False, onerror=_raise_walk_error
        ):
            for name in (*directories, *files):
                _check_source_entry(pathlib.Path(parent) / name)
    except OSError:
        raise ValueError("Could not check the Monaco source tree.") from None


@contextmanager
def _reserve_private_export(path: pathlib.Path) -> Iterator[BinaryIO]:
    """Keep the new ZIP open for writing and clean up a failed export."""

    def private_opener(name, flags):
        return os.open(name, flags, 0o600)

    created = None
    complete = False
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with open(path, "xb", opener=private_opener) as output:
            created = os.fstat(output.fileno())
            yield output
        complete = True
    except FileExistsError:
        raise FileExistsError("A Monaco export already exists.") from None
    except OSError:
        raise OSError("Could not write the Monaco export.") from None
    finally:
        if created is not None and not complete:
            # Close before removing on Windows. If the name has changed
            # hands, leave the replacement alone.
            try:
                if os.path.samestat(created, path.lstat()):
                    path.unlink()
            except FileNotFoundError:
                pass
            except OSError:
                raise OSError("Could not remove an incomplete Monaco export.") from None


def _write_archive(source: pathlib.Path, path: pathlib.Path) -> None:
    """Keep the original folder layout, including empty directories."""
    with (
        _reserve_private_export(path) as output,
        zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive,
    ):
        archive.write(source, source.name)
        for parent, directories, files in os.walk(source, onerror=_raise_walk_error):
            for name in (*sorted(directories), *files):
                entry = pathlib.Path(parent) / name
                archive.write(entry, entry.relative_to(source.parent))


def main():
    config = _config.get_config()

    st.write("## Select Patient")

    (
        monaco_site,
        _,
        patient_id,
        _,
        patient_directory,
    ) = st_monaco.monaco_patient_directory_picker(config, advanced_mode=True)

    st.write(f"Directory to anonymise: `{patient_directory}`")

    st.write("## Select Export Location")

    _, export_directory = st_misc.get_site_and_directory(
        config,
        "Site to save anonymised zip file",
        "anonymised_monaco",
        default=monaco_site,
        key="export_site",
    )

    st.write(f"Export directory: `{export_directory}`")

    zip_path = _path_within(export_directory, f"{patient_id}.zip")

    st.write(f"Zip file to be created: `{zip_path}`")

    if zip_path.exists():
        st.write(FileExistsError("This zip file already exists."))
        if st.button("Delete zip file"):
            zip_path.unlink()
            st.rerun()

        st.stop()

    if st.button("Copy and Anonymise"):
        with tempfile.TemporaryDirectory() as temp_dir:
            pl_temp_dir = pathlib.Path(temp_dir)
            new_temp_location = pl_temp_dir.joinpath(patient_directory.name)

            st.write("Copying to temp directory, skipping DICOM files...")

            _reject_source_links(patient_directory)
            shutil.copytree(
                patient_directory,
                new_temp_location,
                ignore=_ignore_patient_data_files,
            )

            st.write("Creating anonymised demographic file...")

            new_demographic_file = _path_within(
                new_temp_location, f"demographic.{patient_id}"
            )

            shutil.copy2(ANON_DEMOGRAPHIC_FILE, new_demographic_file)
            with open(new_demographic_file) as f:
                demographic_data = f.readlines()

            demographic_data[3] = demographic_data[3].replace("000000", patient_id)

            with open(new_demographic_file, "w") as f:
                f.writelines(demographic_data)

            st.write("Creating zip file...")

            _write_archive(new_temp_location, zip_path)

            st.write("Complete!")
