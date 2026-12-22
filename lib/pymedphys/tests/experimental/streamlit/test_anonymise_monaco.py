# Copyright (C) 2026 Jeffrey D. Cooney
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

"""Where the Monaco anonymisation app creates and deletes files."""

import os
import pathlib

from pymedphys._imports import pytest

pytest.importorskip("streamlit")

# The app imports the Streamlit utilities at import time, so this import must
# come after the skip guard.
from pymedphys._experimental.streamlit.apps.anonymise_monaco import (  # noqa: E402
    _ignore_patient_data_files,
    _path_within,
)


def test_file_name_resolves_inside_directory(tmp_path):
    path = _path_within(tmp_path, "012345.zip")

    assert path == pathlib.Path(os.path.realpath(tmp_path), "012345.zip")


@pytest.mark.parametrize(
    "name",
    [
        "../012345.zip",
        "../export-other/synthetic.zip",
        "archive/../../012345.zip",
        "..",
        ".",
    ],
)
def test_file_name_leaving_directory_is_refused(tmp_path, name):
    directory = tmp_path / "export"
    directory.mkdir()

    with pytest.raises(ValueError):
        _path_within(directory, name)


def test_absolute_file_name_is_refused(tmp_path):
    directory = tmp_path / "export"
    directory.mkdir()

    with pytest.raises(ValueError):
        _path_within(directory, str(tmp_path / "012345.zip"))


def test_symbolic_link_out_of_directory_is_refused(tmp_path):
    directory = tmp_path / "export"
    directory.mkdir()
    outside = tmp_path / "export-other"
    outside.mkdir()
    try:
        (directory / "link").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("Creating symbolic links is not permitted here")

    with pytest.raises(ValueError):
        _path_within(directory, "link/012345.zip")


def test_chained_links_cannot_lead_into_a_sibling_directory(tmp_path):
    export = tmp_path / "export"
    export.mkdir()
    sibling = tmp_path / "export-other"
    sibling.mkdir()
    try:
        (export / "outside").symlink_to(sibling, target_is_directory=True)
        (export / "alias").symlink_to(export / "outside", target_is_directory=True)
    except OSError:
        pytest.skip("Creating symbolic links is not permitted here")

    with pytest.raises(ValueError):
        _path_within(export, "alias/synthetic.zip")


def test_root_alias_and_normalised_internal_path_remain_usable(tmp_path):
    export = tmp_path / "export"
    export.mkdir()
    alias = tmp_path / "export-alias"
    try:
        alias.symlink_to(export, target_is_directory=True)
    except OSError:
        pytest.skip("Creating symbolic links is not permitted here")

    result = _path_within(alias, "nested/../synthetic.zip")
    assert result == pathlib.Path(export.resolve(), "synthetic.zip")


def test_symbolic_link_inside_directory_is_the_entry_itself(tmp_path):
    """Deleting a patient's zip file that is a link to another export removes
    the link, not the other export."""
    directory = tmp_path / "export"
    directory.mkdir()
    other_export = directory / "654321.zip"
    other_export.write_bytes(b"another patient's export")
    link = directory / "012345.zip"
    try:
        link.symlink_to(other_export)
    except OSError:
        pytest.skip("Creating symbolic links is not permitted here")

    path = _path_within(directory, "012345.zip")
    path.unlink()

    assert not os.path.lexists(link)
    assert other_export.read_bytes() == b"another patient's export"


def test_symbolic_link_to_a_file_outside_directory_is_refused(tmp_path):
    directory = tmp_path / "export"
    directory.mkdir()
    try:
        (directory / "012345.zip").symlink_to(tmp_path / "012345.zip")
    except OSError:
        pytest.skip("Creating symbolic links is not permitted here")

    with pytest.raises(ValueError):
        _path_within(directory, "012345.zip")


@pytest.mark.parametrize(
    ("name", "excluded"),
    [
        ("RTDOSE.DCM", True),
        ("rtplan.dcm", True),
        ("series.DcM", True),
        ("instance.dicom", True),
        ("DEMOGRAPHIC.012345", True),
        ("demographic.000000", True),
        ("safe-readme.txt", False),
    ],
)
def test_patient_data_exclusion_is_case_insensitive(name, excluded):
    assert (name in _ignore_patient_data_files("unused", [name])) is excluded
