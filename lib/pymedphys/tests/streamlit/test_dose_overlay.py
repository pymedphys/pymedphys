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

"""Check dose scaling, frame handling, and the values reported on hover."""

import pathlib

from pymedphys._imports import numpy as np
from pymedphys._imports import pydicom, pytest

import pymedphys
from pymedphys._dicom import create
from pymedphys.tests.dicom._synthetic_rtdose import rtdose

from . import apptest_utilities as utl

# The viewer needs the GUI dependencies even when collecting DICOM tests.
pytest.importorskip("streamlit")
pytest.importorskip("plotly")
pytestmark = pytest.mark.pydicom

VIEWER = pathlib.Path(pymedphys.__file__).parent.joinpath(
    "_experimental", "dicomrtvisualisation", "visualise.py"
)
FRAME_UID = "1.2.3.4"


def _single_frame():
    dose = rtdose(
        "HFS",
        position=(0, 0, 0),
        shape=(1, 2, 3),
        pixel_spacing=(1, 1),
        pixel_values=[[[8, 10, 12], [14, 16, 9]]],
    )
    dose.DoseGridScaling = 0.25
    dose.FrameOfReferenceUID = FRAME_UID
    del dose.NumberOfFrames
    del dose.GridFrameOffsetVector
    return dose


def _write(path, dataset, sop_class):
    dataset.SOPClassUID = sop_class
    dataset.SOPInstanceUID = pydicom.uid.generate_uid(entropy_srcs=[path.name])
    pydicom.dcmwrite(path, dataset, enforce_file_format=True)


def _show_dose(tmp_path, dose):
    from streamlit.testing.v1 import AppTest

    ct_dir = tmp_path / "ct"
    ct_dir.mkdir()
    for z in (-1, 0):
        # The viewer opens on the second CT slice, at z = 0 mm.
        ct = create.dicom_dataset_from_dict(
            {
                "Modality": "CT",
                "SeriesInstanceUID": "1.2.3.5",
                "FrameOfReferenceUID": FRAME_UID,
                "ImagePositionPatient": [0, 0, z],
                "ImageOrientationPatient": [1, 0, 0, 0, 1, 0],
                "PixelSpacing": [1, 1],
                "Rows": 2,
                "Columns": 3,
                "SamplesPerPixel": 1,
                "PhotometricInterpretation": "MONOCHROME2",
                "BitsAllocated": 16,
                "BitsStored": 16,
                "HighBit": 15,
                "PixelRepresentation": 1,
                "PixelData": np.array([-1000, 0, 0, 0, 0, 1000], dtype="<i2").tobytes(),
            }
        )
        _write(ct_dir / f"ct{z}.dcm", ct, pydicom.uid.CTImageStorage)

    structures = create.dicom_dataset_from_dict(
        {
            "Modality": "RTSTRUCT",
            "StructureSetROISequence": [],
            "ROIContourSequence": [],
        }
    )
    structure_path = tmp_path / "structures.dcm"
    dose_path = tmp_path / "dose.dcm"
    _write(structure_path, structures, pydicom.uid.RTStructureSetStorage)
    _write(dose_path, dose, pydicom.uid.RTDoseStorage)

    app = AppTest.from_file(str(VIEWER), default_timeout=120).run()
    for label, path in (
        ("Enter DICOM directory path", ct_dir),
        ("Enter RTSTRUCT file path", structure_path),
        ("Enter RTDOSE file path (optional)", dose_path),
    ):
        utl.widget(app.sidebar.text_input, label).input(str(path))
    app.run()
    utl.widget(app.sidebar.checkbox, "Show Dose Colorwash").check().run()
    utl.assert_no_exception(app)
    assert len(app.get("plotly_chart")) == 1
    traces = app.session_state["base_figure"].data
    return app, [trace for trace in traces if trace.name == "Dose Overlay"]


@pytest.mark.parametrize(
    "units, explicit_frame",
    [("GY", False), ("GY", True), ("RELATIVE", False), ("CGY", False)],
)
def test_hover_uses_the_scaled_values_of_the_whole_plane(
    tmp_path, units, explicit_frame
):
    dose = _single_frame()
    dose.DoseUnits = units
    if explicit_frame:
        dose.NumberOfFrames = 1
        dose.GridFrameOffsetVector = 0
    app, overlays = _show_dose(tmp_path, dose)

    assert not app.error
    [overlay] = overlays
    # Each stored count represents 0.25 units. The middle value of 3 Gy
    # would read as 0.5 Gy if the colour scale were used for the hover text.
    np.testing.assert_array_equal(overlay.z, [[2, 2.5, 3], [3.5, 4, 2.25]])
    assert f"%{{z:.4f}} {units}" in overlay.hovertemplate


@pytest.mark.parametrize(
    "attribute, value",
    [
        ("DoseGridScaling", None),
        ("DoseGridScaling", 0),
        ("DoseGridScaling", -1),
        ("DoseGridScaling", "1e999"),
        ("DoseGridScaling", "1e308"),
        ("DoseUnits", None),
        ("DoseUnits", "UNKNOWN"),
        ("DoseUnits", "CODED"),
        ("PixelSpacing", None),
        ("ImageOrientationPatient", None),
        ("FrameOfReferenceUID", "1.2.3.6"),
        ("GridFrameOffsetVector", [0, 1]),
        ("NumberOfFrames", 2),
    ],
)
def test_invalid_dose_leaves_the_ct_visible_without_an_overlay(
    tmp_path, attribute, value
):
    dose = _single_frame()
    if value is None:
        delattr(dose, attribute)
    else:
        setattr(dose, attribute, value)
    app, overlays = _show_dose(tmp_path, dose)

    [error] = app.error
    assert attribute in error.value
    assert "1.2.3.6" not in error.value
    assert not overlays


def test_missing_frame_identifier_warns_that_registration_is_unverified(tmp_path):
    dose = _single_frame()
    del dose.FrameOfReferenceUID
    app, overlays = _show_dose(tmp_path, dose)

    assert any("FrameOfReferenceUID" in item.value for item in app.warning)
    assert len(overlays) == 1


def test_two_dose_planes_on_one_ct_slice_do_not_produce_an_average(tmp_path):
    dose = rtdose(
        "HFS",
        position=(0, 0, 0),
        shape=(2, 2, 3),
        pixel_spacing=(1, 1),
        slice_offsets=[0, 0.0005],
    )
    dose.FrameOfReferenceUID = FRAME_UID
    app, overlays = _show_dose(tmp_path, dose)
    assert any("Multiple dose planes" in item.value for item in app.error)
    assert not overlays


@pytest.mark.parametrize("shape", [(1, 1, 3), (1, 2, 1)])
def test_overlay_refuses_a_plane_without_two_spatial_steps(tmp_path, shape):
    dose = rtdose("HFS", position=(0, 0, 0), shape=shape, pixel_spacing=(1, 1))
    dose.FrameOfReferenceUID = FRAME_UID
    app, overlays = _show_dose(tmp_path, dose)
    assert any("two rows and two columns" in item.value for item in app.error)
    assert not overlays
