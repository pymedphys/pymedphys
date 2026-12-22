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


"""Do not allow imported Pinnacle UIDs or symlinks to redirect DICOM writes."""

import hashlib
import os
import stat

from pymedphys._imports import pytest

from pymedphys._pinnacle import image, pinnacle_cli
from pymedphys._pinnacle.image import _safe_dicom_export_path
from pymedphys.tests.dicom.conftest import (  # pylint: disable=unused-import
    fixture_pydicom_behaviour,
)
from pymedphys.tests.pinnacle.test_image_export import (
    _cli_args,
    _make_image_set,
    _StubPinnacleExport,
    _supply_originals,
)


def _name(index):
    uid = f"1.2.3.{10 + index}"
    return f"CT.{hashlib.sha256(uid.encode('ascii')).hexdigest()}.dcm"


@pytest.mark.parametrize(
    "name",
    [
        "../outside.dcm",
        "NUL." + "a" * 64 + ".dcm",
        "COM1.dcm",
        "CT.1.2.840.dcm",
        "CT.1/../../outside.dcm",
        r"CT.1\..\outside.dcm",
        "CT:other.dcm",
        "CT.1\x00.dcm",
    ],
)
def test_pinnacle_export_rejects_unsafe_metadata_filename(tmp_path, name):
    folder = tmp_path / "reports"
    folder.mkdir()
    with pytest.raises(ValueError, match="Unsafe Pinnacle DICOM export filename"):
        _safe_dicom_export_path(folder, name)


def test_pinnacle_export_refuses_preexisting_symlink_to_patient_file(tmp_path):
    output = tmp_path / "reports"
    output.mkdir()
    outside = tmp_path / "unrelated-clinical-record"
    outside.write_bytes(b"must remain untouched")
    link = output / _name(0)
    try:
        link.symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip("Symlinks are unavailable")

    with pytest.raises(ValueError, match="Unsafe Pinnacle DICOM output path"):
        _safe_dicom_export_path(output, link.name)

    assert outside.read_bytes() == b"must remain untouched"


@pytest.mark.parametrize("prefix", ["CT", "IM"])
def test_pinnacle_export_keeps_digest_filename(tmp_path, prefix):
    name = f"{prefix}." + "a" * 64 + ".dcm"
    assert _safe_dicom_export_path(tmp_path, name) == tmp_path / name


def _exporter(tmp_path, monkeypatch, interface):
    series = _make_image_set(tmp_path, 3, 2, pixel_size_cm=(0.1, 0.25))
    originals = _supply_originals(series)
    stub = _StubPinnacleExport([series])
    monkeypatch.setattr(pinnacle_cli, "PinnacleExport", lambda *_: stub)
    output = tmp_path / "export"
    output.mkdir()

    def export():
        if interface == "cli":
            pinnacle_cli.export_cli(_cli_args(output, "all", ["CT"]))
        else:
            stub.export_image(image=series, export_path=str(output))

    return originals, output, export


@pytest.mark.pydicom
@pytest.mark.usefixtures("pydicom_behaviour")
@pytest.mark.parametrize("interface", ["cli", "api"])
@pytest.mark.parametrize("kind", ["symlink", "directory", "pipe"])
def test_rejected_second_destination_preserves_the_first(
    tmp_path, monkeypatch, interface, kind
):
    _, output, export = _exporter(tmp_path, monkeypatch, interface)
    outside = tmp_path / "unrelated"
    outside.write_bytes(b"unchanged")
    first, second = output / _name(0), output / _name(1)
    first.write_bytes(b"previous")
    if kind == "directory":
        second.mkdir()
    elif kind == "pipe":
        if not hasattr(os, "mkfifo"):
            pytest.skip("Requires named pipes")
        os.mkfifo(second)
    else:
        try:
            second.symlink_to(outside)
        except (OSError, NotImplementedError):
            pytest.skip("Symlinks are unavailable")

    with pytest.raises(ValueError, match="Unsafe Pinnacle DICOM output path"):
        export()
    assert set(output.iterdir()) == {first, second}
    assert first.read_bytes() == b"previous"
    assert outside.read_bytes() == b"unchanged"


@pytest.mark.pydicom
@pytest.mark.usefixtures("pydicom_behaviour")
@pytest.mark.parametrize("interface", ["cli", "api"])
def test_repeated_export_replaces_regular_files_without_changing_other_links(
    tmp_path, monkeypatch, interface
):
    originals, output, export = _exporter(tmp_path, monkeypatch, interface)
    outside = tmp_path / "unrelated"
    outside.write_bytes(b"unchanged")
    try:
        (output / _name(0)).hardlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip("Hard links are unavailable")
    previous = os.umask(0)
    try:
        export()
        export()
    finally:
        os.umask(previous)
    assert outside.read_bytes() == b"unchanged"
    assert {p.name for p in output.iterdir()} == {_name(0), _name(1)}
    for index in range(2):
        target = output / _name(index)
        assert target.read_bytes() == (originals / f"slice{index}.dcm").read_bytes()
        if os.name == "posix":
            assert stat.S_IMODE(target.stat().st_mode) == 0o600


@pytest.mark.pydicom
@pytest.mark.usefixtures("pydicom_behaviour")
def test_copy_error_cleans_up_staging_and_preserves_previous_files(
    tmp_path, monkeypatch
):
    _, output, export = _exporter(tmp_path, monkeypatch, "api")
    previous = output / _name(0)
    previous.write_bytes(b"previous")
    copy_file = image.shutil.copyfileobj
    attempts = []

    def fail_second(source, destination):
        attempts.append(True)
        if len(attempts) == 2:
            raise OSError("synthetic-source")
        copy_file(source, destination)

    monkeypatch.setattr(image.shutil, "copyfileobj", fail_second)
    with pytest.raises(OSError, match="Could not copy") as error:
        export()
    assert "synthetic-source" not in str(error.value)
    assert len(attempts) == 2
    assert list(output.iterdir()) == [previous]
    assert previous.read_bytes() == b"previous"
