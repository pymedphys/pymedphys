# Copyright (C) 2026 Matthew Jennings
# Copyright (C) 2026 Jeffrey D. Cooney
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""The experimental iView XML reader must stay inside its configured root."""

import inspect
from pathlib import Path
from unittest.mock import Mock

from pymedphys._imports import pytest

pytest.importorskip("streamlit")
pytest.importorskip("xmltodict")

from pymedphys._experimental.streamlit.apps import iviewdb  # noqa: E402


def test_xml_selection_rejects_directory_traversal(tmp_path):
    root = tmp_path / "database"
    root.mkdir()
    (tmp_path / "other.xml").write_text("<private />", encoding="utf-8")
    with pytest.raises(ValueError, match="inside the database folder"):
        iviewdb.safe_iview_xml_path(root, "../other.xml")


def test_xml_selection_rejects_symlink_escape(tmp_path):
    root = tmp_path / "database"
    root.mkdir()
    (tmp_path / "other.xml").write_text("<private />", encoding="utf-8")
    leak = root / "leak.xml"
    try:
        leak.symlink_to(tmp_path / "other.xml")
    except (OSError, NotImplementedError):
        pytest.skip("Symlinks unavailable on this platform")
    with pytest.raises(ValueError, match="inside the database folder"):
        iviewdb.safe_iview_xml_path(root, "leak.xml")
    assert "leak.xml" not in inspect.unwrap(iviewdb.get_files_for_extension)(
        root, ".xml"
    )


def test_xml_selection_accepts_regular_file_inside_root(tmp_path):
    root = tmp_path / "database"
    root.mkdir()
    expected = root / "export.xml"
    expected.write_text("<study />", encoding="utf-8")
    assert iviewdb.safe_iview_xml_path(root, "export.xml") == expected


@pytest.mark.parametrize("extension", [".xml", ".jpg"])
@pytest.mark.parametrize("inside", [False, True])
def test_explorer_skips_files_with_multiple_hard_links(tmp_path, extension, inside):
    root = tmp_path / "database"
    root.mkdir()
    source = (root if inside else tmp_path) / "other"
    source.touch()
    regular = root / f"ordinary{extension}"
    regular.touch()
    linked = root / f"linked{extension}"
    try:
        linked.hardlink_to(source)
    except (OSError, NotImplementedError):
        pytest.skip("Cannot make hard links on this filesystem")
    listing = inspect.unwrap(iviewdb.get_files_for_extension)
    assert listing(root, extension) == [regular.name]


def test_xml_selection_rechecks_link_count_after_listing(tmp_path):
    root = tmp_path / "database"
    root.mkdir()
    selected = root / "export.xml"
    selected.touch()
    assert inspect.unwrap(iviewdb.get_files_for_extension)(root, ".xml") == [
        selected.name
    ]
    try:
        (tmp_path / "other").hardlink_to(selected)
    except (OSError, NotImplementedError):
        pytest.skip("Cannot make hard links on this filesystem")
    with pytest.raises(ValueError, match="inside the database folder"):
        iviewdb.safe_iview_xml_path(root, selected.name)


def test_xml_choice_must_be_relative_even_inside_export(tmp_path):
    selected = tmp_path / "test.xml"
    selected.touch()
    with pytest.raises(ValueError, match="relative"):
        iviewdb.safe_iview_xml_path(tmp_path, str(selected))


@pytest.mark.parametrize("extension", [".xml", ".jpg"])
def test_unavailable_metadata_only_excludes_one_choice(
    tmp_path, monkeypatch, extension
):
    inaccessible = tmp_path / f"skipped{extension}"
    available = tmp_path / f"available{extension}"
    inaccessible.touch()
    available.touch()
    original = Path.is_file

    def check(path):
        if path == inaccessible.resolve():
            raise PermissionError("synthetic detail")
        return original(path)

    monkeypatch.setattr(Path, "is_file", check)
    listing = inspect.unwrap(iviewdb.get_files_for_extension)
    assert listing(tmp_path, extension) == [available.name]


@pytest.mark.parametrize("failure", [RuntimeError, PermissionError])
def test_selection_failure_is_path_free(tmp_path, monkeypatch, failure):
    chosen = tmp_path / "selected.xml"
    chosen.write_bytes(b"<test/>")
    ui = Mock()
    monkeypatch.setattr(iviewdb, "st", ui)
    if failure is RuntimeError:
        monkeypatch.setattr(
            iviewdb, "safe_iview_xml_path", Mock(side_effect=failure(str(chosen)))
        )
    else:
        monkeypatch.setattr(
            iviewdb, "read_iview_xml", Mock(side_effect=failure(str(chosen)))
        )
    iviewdb.display_iview_xml(tmp_path, chosen.name)
    ui.write.assert_not_called()
    ui.error.assert_called_once_with(
        "Unable to display this XML file. Check access, location, size, and encoding."
    )
