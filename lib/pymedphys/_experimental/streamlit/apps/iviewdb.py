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


import pathlib
from xml.parsers.expat import ExpatError

from pymedphys._imports import pandas as pd
from pymedphys._imports import streamlit as st
from pymedphys._imports import xmltodict

from pymedphys._experimental.streamlit.utilities import dbf
from pymedphys._streamlit import categories
from pymedphys._streamlit.utilities import config as _config
from pymedphys._streamlit.utilities import misc

CATEGORY = categories.DRAFT
TITLE = "iView Database Explorer"
# Cap untrusted XML before parsing; reading an entire oversized export can
# exhaust the server process shared by Streamlit sessions.
MAX_XML_BYTES = 32 * 1024 * 1024


def read_iview_xml(path):
    """Read and parse no more than MAX_XML_BYTES of XML."""
    with open(path, "rb") as source:
        content = source.read(MAX_XML_BYTES + 1)
    if len(content) > MAX_XML_BYTES:
        raise ValueError("XML export exceeds the permitted size")
    return xmltodict.parse(content)


def _is_export_file(target: pathlib.Path, root: pathlib.Path) -> bool:
    """A second hard link could place the same file outside the export."""
    return (
        target.is_relative_to(root) and target.is_file() and target.stat().st_nlink <= 1
    )


@st.cache_data(scope="session")
def get_files_for_extension(directory: pathlib.Path, extension: str):
    """Cached file list.

    Parameters
    ----------
    directory
        The directory within which to search
    extension
        The extension to recursively search for

    """
    try:
        root = directory.resolve(strict=True)
    except (OSError, RuntimeError):
        return []

    files = []
    for item in directory.glob(f"**/*{extension}"):
        try:
            target = item.resolve(strict=True)
            if _is_export_file(target, root):
                files.append(str(item.relative_to(directory)))
        except (OSError, RuntimeError):
            # One unavailable export must not hide other choices.
            continue
    return files


def safe_iview_xml_path(database_directory, relative_filename):
    """Check a relative XML choice at selection time in a stable, trusted tree.

    The subsequent open is separate. Keep the export unchanged during use.
    """
    if not isinstance(relative_filename, str):
        raise ValueError("No XML file selected")
    candidate = pathlib.Path(relative_filename)
    if candidate.anchor or ".." in candidate.parts:
        raise ValueError("Choose a relative XML file inside the database folder")
    root = pathlib.Path(database_directory).resolve(strict=True)
    target = (root / candidate).resolve(strict=True)
    if candidate.suffix.lower() != ".xml" or not _is_export_file(target, root):
        raise ValueError("XML file is not a regular file inside the database folder")
    return target


def main():
    config = _config.get_config()

    st.write(
        """
            This tool was created to for my (Simon) own exploration
            while building the Winston Lutz GUI. It is not intended to
            ever come out of an experimental state (unless some amazing
            use case is found).

            For now, it is simply an exploratory tool, shared in the
            small chance that someone might find it helpful.
        """
    )

    _, database_directory = misc.get_site_and_directory(
        config, "Database Site", "iviewdb"
    )

    database_paths = {
        path.stem.lower(): path
        for path in database_directory.glob("*.DBF")
        if not path.stem.endswith("_N")
    }

    table_records = {
        key: dbf.get_dbf_table(path) for key, path in database_paths.items()
    }

    table_to_view = st.radio("Table to view", list(table_records.keys()))

    dbf_record = table_records[table_to_view]

    st.write("## Field Names")

    field_names = dbf_record.field_names

    selected_fields = st.multiselect(
        "Field names to view", field_names, default=field_names
    )

    if selected_fields:
        full_pandas_table = pd.DataFrame(dbf.read_dbf_records(dbf_record))
        st.write(full_pandas_table[selected_fields])

    st.write("## File lists")

    if st.button("Show *.jpg files"):
        st.write(get_files_for_extension(database_directory, ".jpg"))

    xml_files = get_files_for_extension(database_directory, ".xml")

    if st.button("Show *.xml files"):
        st.write(xml_files)

    st.write("## Display XML")

    st.caption(
        "Use a trusted export that stays unchanged during viewing. The preview "
        "checks that the file resolves inside the database directory when selected. "
        "It accepts up to 32 MiB and uses the XML encoding declaration or byte-order "
        "mark, with UTF-8 as the default. Use an approved local viewer for larger files."
    )
    chosen_file = st.selectbox("Select XML file", options=xml_files)
    if chosen_file is not None:
        display_iview_xml(database_directory, chosen_file)


def display_iview_xml(database_directory, chosen_file):
    """Recheck a cached choice and report preview errors without source details."""
    try:
        xml_path = safe_iview_xml_path(database_directory, chosen_file)
        doc = read_iview_xml(xml_path)
    except (ValueError, OSError, RuntimeError, LookupError, ExpatError):
        st.error(
            "Unable to display this XML file. Check access, location, size, and encoding."
        )
        return
    st.write(doc)
