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

from pymedphys._imports import numpy as np
from pymedphys._imports import pytest
from pymedphys._mosaiq import api
from pymedphys._mosaiq.delivery import create_ois_delivery_details_class
from pymedphys._trf.decode.header import Header, decode_header_from_file
from pymedphys._trf.manage import index
from pymedphys._trf.manage.index import create_logfile_directory_name
from pymedphys._utilities.filehash import hash_file

from .test_decode import _synthetic_trf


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
    # The decoder returns the item parts as an int16 array.
    item_parts = np.array([2224, 129], dtype=np.int16)
    header = Header(
        "LINAC1",
        "26/11/26 01:01:01 Z",
        "+00:00",
        "Field",
        "Beam",
        10,
        3,
        1,
        2,
        item_parts,
    )
    monkeypatch.setattr(api, "connect", lambda *_: object())
    monkeypatch.setattr(index, "decode_header_from_file", lambda _: header)
    monkeypatch.setattr(index, "get_mosaiq_delivery_details", lambda *_, **__: details)
    centres = {centre: {"mosaiq_sql_server": "example.invalid", "timezone": "UTC"}}
    machines = {name: {"centre": centre} for name in ("LINAC1", "2619")}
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


def test_decoded_logfile_is_saved_in_the_index(tmp_path, intake, monkeypatch):
    incoming, _, run = intake
    monkeypatch.setattr(index, "decode_header_from_file", decode_header_from_file)
    contents = _synthetic_trf([(2224, 129), (2226, 129)], [(1805, 90)])
    incoming.write_bytes(contents)
    run()

    saved = json.loads((tmp_path / "index.json").read_text(encoding="utf-8"))
    ((checksum, entry),) = saved.items()
    relative = PurePath(
        "Site%2FNorth",
        "P123_Sample_Test",
        "clinical",
        "F1_1-1_AP-G0_Static",
        "2020-09-24_062958_2619",
        "sample.trf",
    )
    assert entry["filepath"] == str(relative)
    assert entry["logfile_header"] == {
        "machine": "2619",
        "date": "20/09/24 06:29:58 Z",
        "timezone": "+02:00",
        "field_label": "1-1",
        "field_name": "AP G0",
        "mu": 100.0,
        "version": 3,
        "item_parts_number": 2,
        "item_parts_length": 4,
        "item_parts": [2224, 129, 2226, 129],
    }
    destination = tmp_path / "indexed" / relative
    assert destination.read_bytes() == contents
    assert checksum == hash_file(destination)
    assert not incoming.exists()


@pytest.mark.parametrize("absolute", [True, False])
def test_missing_indexed_file_still_reserves_its_destination(
    tmp_path, intake, absolute
):
    incoming, destination, run = intake
    path = destination.parent / ".." / destination.parent.name / destination.name
    if not absolute:
        path = path.relative_to(tmp_path / "indexed")
    previous = {
        # An entry outside the archive must not hide the conflict.
        "outside": {"filepath": str(tmp_path / destination.name)},
        "missing": {"filepath": str(path)},
    }
    catalogue = tmp_path / "index.json"
    catalogue.write_text(json.dumps(previous), encoding="utf-8")
    before = catalogue.read_bytes()
    with pytest.raises(FileExistsError, match="already indexed") as raised:
        run()
    assert "Site" not in str(raised.value)
    assert catalogue.read_bytes() == before
    assert incoming.read_bytes() == b"new"
    assert not destination.exists()


@pytest.mark.parametrize(
    "spelling",
    [
        "{folder}/sample.trf/",
        "{folder}/sample.trf/.",
        "{folder}/unused/../sample.trf",
        "{folder}/SAMPLE.trf",
        "{folder_upper}/sample.trf",
    ],
)
def test_other_spellings_of_a_missing_file_reserve_it(tmp_path, intake, spelling):
    # Windows and macOS can treat names that differ only in case as one file.
    incoming, destination, run = intake
    folder = destination.parent.relative_to(tmp_path / "indexed").as_posix()
    path = spelling.format(folder=folder, folder_upper=folder.upper())
    catalogue = tmp_path / "index.json"
    catalogue.write_text(json.dumps({"missing": {"filepath": path}}), encoding="utf-8")
    before = catalogue.read_bytes()
    with pytest.raises(FileExistsError, match="already indexed"):
        run()
    assert catalogue.read_bytes() == before
    assert incoming.read_bytes() == b"new"
    assert not destination.exists()


def test_linked_entry_reserves_the_missing_file_it_points_to(tmp_path, intake):
    incoming, destination, run = intake
    destination.parent.mkdir(parents=True)
    alias = tmp_path / "indexed" / "alias.trf"
    try:
        alias.symlink_to(destination)
    except (OSError, NotImplementedError):
        pytest.skip("File symlinks are unavailable")
    previous = json.dumps({"missing": {"filepath": alias.name}})
    (tmp_path / "index.json").write_text(previous, encoding="utf-8")
    with pytest.raises(FileExistsError, match="already indexed"):
        run()
    assert incoming.read_bytes() == b"new"
    assert not destination.exists()


def test_two_new_logfiles_cannot_share_a_destination(tmp_path, intake):
    # Case-insensitive storage would give these the same file.
    incoming, _, run = intake
    other = incoming.parent / "second" / "SAMPLE.trf"
    other.parent.mkdir()
    other.write_bytes(b"other")
    with pytest.raises(FileExistsError, match="already indexed"):
        run()
    saved = json.loads((tmp_path / "index.json").read_text(encoding="utf-8"))
    (entry,) = saved.values()
    assert (tmp_path / "indexed" / entry["filepath"]).is_file()
    assert incoming.exists() != other.exists()


@pytest.mark.parametrize(
    ("folder", "problem"),
    [
        ("no_field_label_in_logfile", "no label"),
        ("no_mosaiq_record_found", "no record"),
        ("unknown_error_in_logfile", "unreadable"),
    ],
)
def test_set_aside_logfile_cannot_replace_another(
    tmp_path, intake, monkeypatch, folder, problem
):
    incoming, _, run = intake

    def fail(error):
        def raise_error(*_, **__):
            raise error

        return raise_error

    if problem == "no label":
        header = index.decode_header_from_file(incoming)
        header = header._replace(field_label="")
        monkeypatch.setattr(index, "decode_header_from_file", lambda _: header)
    elif problem == "no record":
        monkeypatch.setattr(
            index, "get_mosaiq_delivery_details", fail(index.NoMosaiqEntries())
        )
    else:
        monkeypatch.setattr(index, "decode_header_from_file", fail(ValueError()))

    earlier = tmp_path / folder / incoming.name
    earlier.parent.mkdir()
    earlier.write_bytes(b"earlier")
    with pytest.raises(FileExistsError, match="hash does not match"):
        run()
    assert incoming.read_bytes() == b"new"
    assert earlier.read_bytes() == b"earlier"
    assert len(list(tmp_path.rglob("*.trf"))) == 2

    # With the earlier logfile out of the way, the new one can be set aside.
    earlier.unlink()
    run()
    assert earlier.read_bytes() == b"new"
    assert not incoming.exists()


def test_failed_move_keeps_the_logfile_and_its_index_entry(
    tmp_path, intake, monkeypatch
):
    incoming, destination, run = intake
    checksum = hash_file(incoming)

    def fail_rename(*_):
        raise OSError("synthetic failed move")

    monkeypatch.setattr(index.os, "rename", fail_rename)
    with pytest.raises(OSError, match="synthetic failed move"):
        run()
    saved = json.loads((tmp_path / "index.json").read_text(encoding="utf-8"))
    relative = destination.relative_to(tmp_path / "indexed")
    assert saved[checksum]["filepath"] == str(relative)
    assert incoming.read_bytes() == b"new"
    assert not destination.exists()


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
