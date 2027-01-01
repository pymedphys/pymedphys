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

"""DICOM wrapper exports must not create broadly readable clinical files."""

import io
import os
import stat
from pathlib import Path
from unittest.mock import Mock

from pymedphys._imports import pydicom, pytest

from pymedphys._dicom.collection import DicomBase


class SyntheticDataset:
    def save_as(self, stream):
        stream.write(b"synthetic DICOM bytes")


def wrapped(dataset=None):
    obj = DicomBase.__new__(DicomBase)
    obj.dataset = dataset or SyntheticDataset()
    return obj


POSIX = pytest.mark.skipif(os.name != "posix", reason="POSIX path staging")


@POSIX
def test_path_exports_are_private_on_create_and_overwrite(tmp_path):
    destination = tmp_path / "clinical.dcm"
    wrapped().to_file(destination)
    assert destination.read_bytes() == b"synthetic DICOM bytes"
    assert stat.S_IMODE(destination.stat().st_mode) == 0o600

    destination.chmod(0o644)
    wrapped().to_file(destination)
    assert stat.S_IMODE(destination.stat().st_mode) == 0o600


@POSIX
def test_path_export_replaces_symlink_instead_of_following_it(tmp_path):
    outside = tmp_path / "outside.dcm"
    outside.write_bytes(b"original")
    link = tmp_path / "clinical.dcm"
    link.symlink_to(outside)

    wrapped().to_file(link)

    assert outside.read_bytes() == b"original"
    assert link.read_bytes() == b"synthetic DICOM bytes"
    assert not link.is_symlink()


def test_filelike_output_is_preserved():
    output = io.BytesIO()
    wrapped().to_file(output)
    assert output.getvalue() == b"synthetic DICOM bytes"


@POSIX
def test_failed_export_preserves_previous_file_and_cleans_temp(tmp_path):
    destination = tmp_path / "clinical.dcm"
    destination.write_bytes(b"prior")

    class Broken:
        def save_as(self, stream):
            stream.write(b"partial patient data")
            raise RuntimeError("synthetic write failure")

    with pytest.raises(RuntimeError, match="synthetic write failure"):
        wrapped(Broken()).to_file(destination)

    assert destination.read_bytes() == b"prior"
    assert list(tmp_path.iterdir()) == [destination]


@POSIX
@pytest.mark.parametrize("ending", ["/", "/.", "/.."])
def test_directory_form_destination_cannot_replace_file(tmp_path, ending):
    output = tmp_path / "existing"
    output.write_bytes(b"before")
    with pytest.raises(OSError):
        wrapped().to_file(str(output) + ending)
    assert output.read_bytes() == b"before"
    assert list(tmp_path.iterdir()) == [output]


@POSIX
def test_staging_follows_parent_links_before_resolving_dotdot(tmp_path, monkeypatch):
    actual = tmp_path / "actual"
    (actual / "sub").mkdir(parents=True)
    link = tmp_path / "linked"
    link.symlink_to(actual / "sub", target_is_directory=True)
    replace = os.replace

    def check_parents(source, target):
        assert Path(source).parent == Path(target).parent == actual.resolve()
        replace(source, target)

    monkeypatch.setattr(os, "replace", check_parents)
    wrapped().to_file(link / ".." / "data.dcm")
    assert (actual / "data.dcm").read_bytes() == b"synthetic DICOM bytes"
    assert not (tmp_path / "data.dcm").exists()


@pytest.mark.skipif(os.name != "nt", reason="Keep existing Windows file ACLs")
def test_windows_preserves_direct_write(tmp_path):
    dataset = Mock()
    path = tmp_path / "data.dcm"
    wrapped(dataset).to_file(path)
    dataset.save_as.assert_called_once_with(path)


@pytest.mark.pydicom
@pytest.mark.usefixtures("pydicom_behaviour")
def test_wrapper_writes_readable_dicom(tmp_path):
    original = DicomBase.from_dict({"Manufacturer": "Synthetic"})
    output = tmp_path / "synthetic.dcm"
    original.to_file(os.fsencode(output) if os.name == "posix" else output)
    actual = pydicom.dcmread(output, force=True)
    assert actual.Manufacturer == "Synthetic"
    assert actual.original_encoding == (True, True)


@POSIX
def test_replace_failure_preserves_the_previous_file(tmp_path, monkeypatch):
    output = tmp_path / "destination"
    output.write_bytes(b"before")

    def refuse(source, destination):
        assert Path(source).read_bytes() == b"synthetic DICOM bytes"
        raise PermissionError(13, "no access", destination)

    monkeypatch.setattr(os, "replace", refuse)
    with pytest.raises(PermissionError) as error:
        wrapped().to_file(output)
    assert str(output) not in str(error.value)
    assert output.read_bytes() == b"before"
    assert list(tmp_path.iterdir()) == [output]
