# Copyright (C) 2026 Matthew Jennings
# Copyright (C) 2026 Jeffrey D. Cooney

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.


"""The centre name from configuration is a single logfile path component."""

import json
from functools import partial
from pathlib import PurePath
from types import SimpleNamespace

from pymedphys._imports import pytest
from pymedphys._mosaiq import api
from pymedphys._mosaiq.delivery import create_ois_delivery_details_class
from pymedphys._trf.decode.header import Header
from pymedphys._trf.manage import index
from pymedphys._trf.manage.index import create_logfile_directory_name
from pymedphys._utilities.filehash import hash_file


def _directory(centre):
    delivery = SimpleNamespace(
        patient_id="P123",
        last_name="Sample",
        first_name="Test",
        qa_mode=False,
        field_id="F1",
        field_type="Static",
    )
    header = SimpleNamespace(
        field_label="Field",
        field_name="Beam",
        machine="LINAC1",
    )
    return create_logfile_directory_name(centre, delivery, header, "2026-11-26T010101")


def test_normal_centre_name_remains_unchanged():
    assert PurePath(_directory("SITE-ONE")).parts[0] == "SITE-ONE"


def test_centre_name_with_parent_navigation_stays_one_component():
    path = PurePath(_directory("../../outside"))
    assert len(path.parts) == 5
    assert path.parts[0] == "..%2F..%2Foutside"
    assert ".." not in path.parts


def test_parent_only_centre_name_is_escaped():
    assert PurePath(_directory("..")).parts[0] == "%2E%2E"


def test_centre_name_with_separator_does_not_add_path_levels():
    assert len(PurePath(_directory("Site/North")).parts) == 5


def test_separator_and_literal_escape_remain_distinct():
    assert PurePath(_directory("Site/North")).parts[0] == "Site%2FNorth"
    assert PurePath(_directory("Site%2FNorth")).parts[0] == "Site%252FNorth"
    assert PurePath(_directory(r"C:\North")).parts[0] == "C%3A%5CNorth"


@pytest.fixture(name="intake")
def fixture_intake(tmp_path, monkeypatch):
    centre = "Site/North"
    details = create_ois_delivery_details_class()(
        "P123", "F1", "Sample", "Test", False, "Static", True
    )
    header = Header(
        "LINAC1", "26/11/26 01:01:01 Z", "+00:00", "Field", "Beam", 10, 3, 0, 0, []
    )
    monkeypatch.setattr(api, "connect", lambda *_: object())
    monkeypatch.setattr(index, "decode_header_from_file", lambda _: header)
    monkeypatch.setattr(index, "get_mosaiq_delivery_details", lambda *_, **__: details)
    centres = {centre: {"mosaiq_sql_server": "example.invalid", "timezone": "UTC"}}
    machines = {"LINAC1": {"centre": centre}}
    incoming = tmp_path / "to_be_indexed" / "sample.trf"
    incoming.parent.mkdir()
    incoming.write_bytes(b"new")
    root = tmp_path / "indexed"
    root.mkdir()
    directory = create_logfile_directory_name(
        centre, details, header, "2026-11-26_010101"
    )
    destination = root / directory / incoming.name
    run = partial(index.index_logfiles, centres, machines, tmp_path)
    return incoming, destination, run


def test_new_centre_indexes_the_file_in_one_folder(tmp_path, intake):
    incoming, destination, run = intake
    checksum = hash_file(incoming)
    run()
    assert destination.read_bytes() == b"new"
    assert not incoming.exists()
    saved = json.loads((tmp_path / "index.json").read_text(encoding="utf-8"))
    relative = destination.relative_to(tmp_path / "indexed")
    assert relative.parts[0] == "Site%2FNorth"
    assert saved[checksum]["filepath"] == str(relative)


@pytest.mark.parametrize("catalogued", [True, False])
def test_new_centre_cannot_replace_a_legacy_logfile(tmp_path, intake, catalogued):
    # An earlier release could use the literal centre name Site%2FNorth.
    incoming, destination, run = intake
    destination.parent.mkdir(parents=True)
    destination.write_bytes(b"original")
    relative = str(destination.relative_to(tmp_path / "indexed"))
    previous = {hash_file(destination): {"filepath": relative}} if catalogued else {}
    catalogue = tmp_path / "index.json"
    catalogue.write_text(json.dumps(previous), encoding="utf-8")
    before = catalogue.read_bytes()
    with pytest.raises(FileExistsError) as raised:
        run()
    assert "Site" not in str(raised.value)
    assert incoming.name not in str(raised.value)
    assert incoming.read_bytes() == b"new"
    assert destination.read_bytes() == b"original"
    assert catalogue.read_bytes() == before


@pytest.mark.parametrize("internal", [True, False])
def test_centre_link_rejected_before_creating_folders(tmp_path, intake, internal):
    incoming, _, run = intake
    root = tmp_path / "indexed"
    target = (root if internal else tmp_path) / "other"
    target.mkdir()
    try:
        (root / "Site%2FNorth").symlink_to(target, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Directory links are unavailable")
    with pytest.raises(ValueError) as raised:
        run()
    assert "Site" not in str(raised.value)
    assert incoming.read_bytes() == b"new"
    assert not (tmp_path / "index.json").exists()
    assert not list(target.iterdir())


def test_unusable_centre_folder_keeps_the_input_private(tmp_path, intake):
    incoming, _, run = intake
    occupied = tmp_path / "indexed" / "Site%2FNorth"
    occupied.write_bytes(b"existing")
    with pytest.raises(OSError) as raised:
        run()
    assert "Site" not in str(raised.value)
    assert incoming.name not in str(raised.value)
    assert incoming.read_bytes() == b"new"
    assert occupied.read_bytes() == b"existing"
    assert not (tmp_path / "index.json").exists()


def test_second_chunk_sees_the_index_from_the_first(tmp_path, intake, monkeypatch):
    incoming, destination, run = intake
    # Keep the duplicate outside the first chunk of 50 distinct files.
    paths = [incoming]
    for number in range(49):
        other = incoming.with_name(f"{number}.trf")
        other.write_bytes(bytes([number]))
        paths.append(other)
    duplicate = incoming.parent / "second" / incoming.name
    duplicate.parent.mkdir()
    duplicate.write_bytes(incoming.read_bytes())
    paths.append(duplicate)
    monkeypatch.setattr(index, "glob", lambda *_, **__: list(map(str, paths)))
    run()
    assert destination.read_bytes() == b"new"
    assert not duplicate.exists()
    saved = json.loads((tmp_path / "index.json").read_text(encoding="utf-8"))
    assert len(saved) == 50
