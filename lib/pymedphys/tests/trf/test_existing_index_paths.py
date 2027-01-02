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


"""Imported logfile index entries cannot escape the indexed directory."""

import json

from pymedphys._imports import pytest
from pymedphys._trf.manage.index import index_logfiles
from pymedphys._utilities.config import confined_index_path
from pymedphys._utilities.filehash import hash_file


def test_existing_index_accepts_nested_logfile(tmp_path):
    root = tmp_path / "indexed"
    root.mkdir()
    expected = root / "centre" / "delivery.trf"
    assert confined_index_path(root, "centre/delivery.trf") == str(expected)


@pytest.mark.parametrize(
    "path", ["../../elsewhere.trf", "../elsewhere.trf", "/tmp/elsewhere.trf"]
)
def test_existing_index_rejects_parent_or_absolute_escape(tmp_path, path):
    root = tmp_path / "indexed"
    root.mkdir()
    with pytest.raises(ValueError, match="outside the indexed directory"):
        confined_index_path(root, path)


def test_existing_index_rejects_symlink_escape(tmp_path):
    root = tmp_path / "indexed"
    root.mkdir()
    external = tmp_path / "external"
    external.mkdir()
    try:
        (root / "linked").symlink_to(external, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Directory symlinks are unavailable")
    with pytest.raises(ValueError, match="outside the indexed directory"):
        confined_index_path(root, "linked/record.trf")


def test_imported_path_checked_before_removing_duplicate(tmp_path):
    incoming = tmp_path / "to_be_indexed" / "incoming.trf"
    incoming.parent.mkdir()
    incoming.write_bytes(b"synthetic")
    outside = tmp_path / "outside.trf"
    outside.write_bytes(incoming.read_bytes())
    (tmp_path / "indexed").mkdir()
    index = {hash_file(incoming): {"filepath": "../outside.trf"}}
    (tmp_path / "index.json").write_text(json.dumps(index), encoding="utf-8")

    with pytest.raises(ValueError, match="outside the indexed directory") as error:
        index_logfiles({}, {}, tmp_path)
    assert outside.name not in str(error.value)
    assert incoming.read_bytes() == outside.read_bytes() == b"synthetic"


def test_indexed_paths_are_checked_by_destination(tmp_path):
    root = tmp_path / "indexed"
    root.mkdir()
    (root / "nested").mkdir()
    filename = root / "entry.trf"
    for path in ("nested/../entry.trf", str(filename)):
        assert confined_index_path(root, path) == str(filename.resolve())
