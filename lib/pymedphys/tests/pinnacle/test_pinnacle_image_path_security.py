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


"""External Pinnacle image IDs and DICOM files cannot escape patient input."""

import logging
import os
import struct
import subprocess
from types import SimpleNamespace

from pymedphys._imports import pydicom, pytest

from pymedphys._pinnacle import pinnacle_image
from pymedphys._pinnacle.pinn_yaml import pinn_to_dict
from pymedphys.pinnacle import PinnacleExport
from pymedphys.tests.dicom.conftest import (  # pylint: disable=unused-import
    fixture_pydicom_behaviour,
)
from pymedphys.tests.pinnacle.test_image_export import (
    _make_image_set,
    _StubPinnacleExport,
    _supply_originals,
)


def _image(root, image_id):
    parent = SimpleNamespace(logger=logging.getLogger("pinnacle-image-security"))
    return pinnacle_image.PinnacleImage(parent, str(root), {"ImageSetID": image_id})


@pytest.mark.parametrize(
    "image_id",
    [
        None,
        "",
        "  ",
        "control\x7f",
        "../outside",
        "nested/../../outside",
        r"..\outside",
        "C:outside",
        "bad\x00id",
    ],
)
@pytest.mark.parametrize("property_name", ["image_info", "image_header", "image_set"])
def test_pinnacle_image_properties_reject_untrusted_ids(
    tmp_path, image_id, property_name
):
    image = _image(tmp_path, image_id)
    with pytest.raises(ValueError, match="Unsafe Pinnacle image set identifier"):
        getattr(image, property_name)


def test_pinnacle_image_input_alias_is_not_followed(tmp_path):
    parent = tmp_path / "selected"
    parent.mkdir()
    unrelated = tmp_path / "other-patient"
    unrelated.write_text("private", encoding="utf-8")
    try:
        (parent / "ImageSet_7.ImageInfo").symlink_to(unrelated)
    except (OSError, NotImplementedError):
        pytest.skip("Symlinks are unavailable")

    with pytest.raises(ValueError, match="Unsafe Pinnacle image set path"):
        _ = _image(parent, "7").image_info


@pytest.mark.parametrize(
    "written, selected", [("7", "7"), ('"01"', "01"), ("01", "1"), ("010", "8")]
)
def test_patient_file_identifier_selects_the_documented_image_set(
    tmp_path, written, selected
):
    patient = tmp_path / "Patient"
    # The reader drops the last line, which is a closing line in real files.
    patient.write_text(f"PatientID = 1;\nImageSetID = {written};\nEnd = 1;\n")
    identifier = pinn_to_dict(str(patient))["ImageSetID"]
    path = pinnacle_image.image_set_path(tmp_path, identifier, ".ImageInfo")
    assert path.name == f"ImageSet_{selected}.ImageInfo"


def test_pinnacle_image_normal_names_are_preserved(tmp_path):
    for extension in [".ImageInfo", ".DICOM"]:
        assert pinnacle_image.image_set_path(tmp_path, 7, extension) == (
            tmp_path / f"ImageSet_7{extension}"
        )


@pytest.mark.parametrize("attribute", ["image_info", "image_set"])
def test_missing_metadata_log_omits_resolved_directory(
    tmp_path, caplog, monkeypatch, attribute
):
    folder = tmp_path / "synthetic-source"
    folder.mkdir()
    monkeypatch.chdir(folder)
    with caplog.at_level(logging.DEBUG):
        assert getattr(_image(".", "synthetic-identifier"), attribute) is None
    assert "Missing Pinnacle" in caplog.text
    assert "synthetic-source" not in caplog.text
    assert "synthetic-identifier" not in caplog.text


def test_image_discovery_never_returns_a_partial_cache(tmp_path, monkeypatch):
    records = [{"ImageSetID": value} for value in (0, "../bad", 2)]
    for index in (0, 2):
        (tmp_path / f"ImageSet_{index}.ImageInfo").touch()
    monkeypatch.setattr(
        pinnacle_image, "pinn_to_dict", lambda _: [{"SeriesUID": "1.2"}]
    )
    monkeypatch.setattr(PinnacleExport, "patient_info", {"ImageSetList": records})
    with pytest.warns(UserWarning, match="research"):
        export = PinnacleExport(str(tmp_path), logging.getLogger(__name__))
    for _ in range(2):
        with pytest.raises(ValueError, match="Unsafe Pinnacle image set identifier"):
            _ = export.images
    del records[1]
    assert [item.image["ImageSetID"] for item in export.images] == [0, 2]


def _link(source, target, kind):
    try:
        if kind == "junction":
            if os.name != "nt":
                pytest.skip("Junctions need Windows")
            # Creating a junction needs no extra privilege.
            subprocess.run(
                ["cmd", "/c", "mklink", "/J", str(target), str(source)],
                check=True,
                capture_output=True,
            )
        elif kind == "hard":
            target.hardlink_to(source)
        else:
            target.symlink_to(source, target_is_directory=source.is_dir())
    except (OSError, NotImplementedError):
        pytest.skip("Filesystem does not support this link")


@pytest.mark.parametrize("suffix", [".ImageInfo", ".ImageSet", ".header"])
def test_metadata_refuses_hard_links(tmp_path, suffix):
    source = tmp_path / "unrelated"
    source.touch()
    _link(source, tmp_path / f"ImageSet_0{suffix}", "hard")
    with pytest.raises(ValueError, match="Unsafe Pinnacle image set path"):
        pinnacle_image.image_set_path(tmp_path, 0, suffix)


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="Requires named pipes")
def test_metadata_refuses_pipes(tmp_path):
    os.mkfifo(tmp_path / "ImageSet_0.header")
    with pytest.raises(ValueError, match="Unsafe Pinnacle image set path"):
        _ = _image(tmp_path, 0).image_header


@pytest.mark.pydicom
@pytest.mark.usefixtures("pydicom_behaviour")
@pytest.mark.parametrize("kind", ["directory", "junction", "symbolic", "hard"])
def test_rejected_original_stops_series_before_reading_or_copying(
    tmp_path, kind, monkeypatch
):
    image = _make_image_set(tmp_path, 3, 2, pixel_size_cm=(0.1, 0.25))
    originals = _supply_originals(image)
    folder = kind in {"directory", "junction"}
    target = originals if folder else originals / "slice1.dcm"
    source = target.rename(tmp_path / "unrelated")
    _link(source, target, kind)
    dest = tmp_path / "export"
    dest.mkdir()
    monkeypatch.setattr(
        pydicom, "dcmread", lambda *a, **kw: pytest.fail("read a slice")
    )
    with pytest.raises(ValueError, match="Unsafe Pinnacle image set path"):
        _StubPinnacleExport([image]).export_image(image=image, export_path=str(dest))
    assert not list(dest.iterdir())


@pytest.mark.pydicom
@pytest.mark.usefixtures("pydicom_behaviour")
def test_originals_preserve_bytes_geometry_and_calibration(tmp_path):
    image = _make_image_set(tmp_path, 3, 2, pixel_size_cm=(0.1, 0.25))
    originals = _supply_originals(image)
    (originals / "auxiliary").mkdir()
    dest = tmp_path / "export"
    dest.mkdir()
    _StubPinnacleExport([image]).export_image(image=image, export_path=str(dest))
    assert {p.read_bytes() for p in dest.iterdir()} == {
        p.read_bytes() for p in originals.glob("*.dcm")
    }
    datasets = sorted(
        (pydicom.dcmread(p) for p in dest.iterdir()), key=lambda d: d.InstanceNumber
    )
    values = []
    for ds in datasets:
        assert (ds.Rows, ds.Columns) == (2, 3)
        assert list(ds.PixelSpacing) == [2.5, 1.0]
        for stored in struct.unpack("<6h", ds.PixelData):
            values.append(ds.RescaleSlope * stored + ds.RescaleIntercept)
    # Two HU per stored unit, with a stored zero at -1000 HU.
    assert values == list(range(-1000, -976, 2))
