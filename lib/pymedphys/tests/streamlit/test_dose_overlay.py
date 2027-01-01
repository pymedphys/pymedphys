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
                "RescaleSlope": 1,
                "RescaleIntercept": 0,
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


def _set_unit_code(dose, code):
    item = pydicom.dataset.Dataset()
    item.CodeValue = code
    item.CodeMeaning = {"cGy": "Centigray", "Gy": "Gray", "Sv": "Sievert"}[code]
    item.CodingSchemeDesignator = "UCUM"
    dose.add_new(0x30040020, "SQ", [item])


@pytest.mark.parametrize(
    "units, explicit_frame",
    [("GY", False), ("GY", True), ("RELATIVE", False), ("Gy", False), ("cGy", False)],
)
def test_hover_uses_the_scaled_values_of_the_whole_plane(
    tmp_path, units, explicit_frame
):
    dose = _single_frame()
    if units in ("Gy", "cGy"):
        dose.DoseUnits = "CODED"
        _set_unit_code(dose, units)
    else:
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
        ("PixelPaddingValue", 0),
        ("PixelPaddingRangeLimit", 1),
        ("DoseGridScaling", 0),
        ("DoseGridScaling", -1),
        ("DoseGridScaling", "1e999"),
        ("DoseGridScaling", "1e308"),
        ("DoseUnits", None),
        ("DoseUnits", "UNKNOWN"),
        ("DoseUnits", "CGY"),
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


def _big_endian_dose():
    dose = _single_frame()
    dose.file_meta.TransferSyntaxUID = pydicom.uid.ExplicitVRBigEndian
    dose.DoseGridScaling = "1e-9"
    # PS3.5 8.2 puts the low word of each 32-bit OW sample first. Reading
    # these as a big-endian uint32 would turn 2.147483648 Gy into 0.000032768.
    dose.PixelData = bytes.fromhex("00008000") * 6
    dose["PixelData"].VR = "OW"
    return dose


def test_big_endian_dose_is_refused(tmp_path):
    app, overlays = _show_dose(tmp_path, _big_endian_dose())
    assert any("Big Endian" in error.value for error in app.error)
    assert not overlays


def test_replacing_a_dose_in_place_clears_a_previous_overlay(tmp_path):
    app, [overlay] = _show_dose(tmp_path, _single_frame())
    assert overlay.z[0, 2] == 3
    _write(tmp_path / "dose.dcm", _big_endian_dose(), pydicom.uid.RTDoseStorage)
    app.run()
    utl.assert_no_exception(app)
    assert any("Big Endian" in error.value for error in app.error)
    [ct] = app.session_state["base_figure"].data
    assert ct.name != "Dose Overlay"


def test_replacing_ct_refreshes_both_pixels_and_geometry(tmp_path):
    app, _ = _show_dose(tmp_path, _single_frame())
    for path in (tmp_path / "ct").glob("*.dcm"):
        ct = pydicom.dcmread(path)
        ct.ImagePositionPatient[0] = 100
        ct.PixelSpacing = [2, 5]
        ct.WindowCenter = "0"
        ct.WindowWidth = "500"
        ct.PixelData = np.array([-1000, 17, 0, 0, 0, 1000], dtype="<i2").tobytes()
        _write(path, ct, pydicom.uid.CTImageStorage)
    app.run()
    utl.assert_no_exception(app)
    [ct, overlay] = app.session_state["base_figure"].data
    assert (ct.x0, ct.dx, ct.dy) == (100, 5, 2)
    # Colour clipping must not change the physical readings on hover.
    np.testing.assert_array_equal(ct.z, [[-1000, 17, 0], [0, 0, 1000]])
    assert (ct.zmin, ct.zmax) == (-250, 250)
    assert overlay.z[0, 2] == 3


def test_two_ct_slices_within_tolerance_make_the_overlay_ambiguous(tmp_path):
    app, _ = _show_dose(tmp_path, _single_frame())
    path = tmp_path / "ct" / "ct-1.dcm"
    ct = pydicom.dcmread(path)
    ct.ImagePositionPatient[2] = -0.0005
    _write(path, ct, pydicom.uid.CTImageStorage)
    app.run()
    utl.assert_no_exception(app)
    assert any("Multiple CT slices" in error.value for error in app.error)
    assert all(t.name != "Dose Overlay" for t in app.session_state["base_figure"].data)


@pytest.mark.parametrize("term, code", [("GY", "cGy"), ("CODED", "Sv")])
def test_contradictory_or_unsupported_dose_labels_are_rejected(tmp_path, term, code):
    dose = _single_frame()
    dose.DoseUnits = term
    _set_unit_code(dose, code)
    app, overlays = _show_dose(tmp_path, dose)
    assert any("DoseUnits" in error.value for error in app.error)
    assert not overlays


def test_invalid_replacement_ct_clears_the_figure(tmp_path):
    app, [overlay] = _show_dose(tmp_path, _single_frame())
    assert overlay.z[0, 2] == 3
    path = tmp_path / "ct" / "ct0.dcm"
    ct = pydicom.dcmread(path)
    ct.ImageOrientationPatient = [0, 1, 0, -1, 0, 0]
    _write(path, ct, pydicom.uid.CTImageStorage)
    app.run()
    utl.assert_no_exception(app)
    assert app.error
    assert not app.get("plotly_chart")
    assert "base_figure" not in app.session_state


@pytest.mark.parametrize(
    "attributes, message",
    [
        (
            {
                "RescaleType": "EDW",
                "RescaleSlope": 0.125,
                "RescaleIntercept": 1,
                "PixelData": np.ones(6, dtype="<i2").tobytes(),
            },
            "RescaleType",
        ),
        ({"RescaleType": "HU_MOD"}, "RescaleType"),
        ({"PhotometricInterpretation": "MONOCHROME1"}, "MONOCHROME2"),
        ({"MultienergyCTAcquisition": "YES"}, "RescaleType"),
        ({"RescaleSlope": None}, "RescaleSlope"),
        ({"RescaleSlope": 0}, "RescaleSlope"),
        ({"RescaleSlope": "1e308"}, "rescaling"),
        ({"RescaleIntercept": None}, "RescaleIntercept"),
        ({"RescaleIntercept": "1e999"}, "RescaleIntercept"),
        ({"RescaleIntercept": "1e100"}, "window controls"),
        ({"WindowWidth": 0}, "WindowWidth"),
        ({"PixelPaddingRangeLimit": 1000}, "PixelPadding"),
        ({"PixelPaddingValue": 0, "PixelPaddingRangeLimit": -1}, "PixelPadding"),
        ({"BitsStored": 12, "HighBit": 11, "PixelPaddingValue": 2048}, "PixelPadding"),
        ({"PixelPaddingValue": -1000, "PixelPaddingRangeLimit": 1000}, "padding"),
        ({"PixelData": None}, "pixels"),
    ],
)
def test_unsupported_ct_stops_the_whole_display_on_replacement(
    tmp_path, attributes, message
):
    app, _ = _show_dose(tmp_path, _single_frame())
    # Replace the slice that is not currently shown. The viewer must not
    # silently omit an unreadable slice or label relative density as HU.
    path = tmp_path / "ct" / "ct-1.dcm"
    ct = pydicom.dcmread(path)
    for name, value in attributes.items():
        if value is None:
            delattr(ct, name)
        elif name.startswith("PixelPadding"):
            ct.add_new(pydicom.datadict.tag_for_keyword(name), "SS", value)
        else:
            setattr(ct, name, value)
    _write(path, ct, pydicom.uid.CTImageStorage)
    app.run()
    utl.assert_no_exception(app)
    [error] = app.error
    assert message in error.value
    assert path.name not in error.value and "EDW" not in error.value
    assert not app.get("plotly_chart")
    assert "base_figure" not in app.session_state


@pytest.mark.parametrize("use_range", [False, True])
@pytest.mark.parametrize("signed", [False, True])
def test_ct_padding_is_excluded_in_stored_units_before_hu_rescaling(
    tmp_path, use_range, signed
):
    app, _ = _show_dose(tmp_path, _single_frame())
    for path in (tmp_path / "ct").glob("*.dcm"):
        ct = pydicom.dcmread(path)
        ct.RescaleSlope = 0.5
        ct.RescaleIntercept = -1024
        ct.RescaleType = "HU"
        ct.MultienergyCTAcquisition = "YES"
        ct.PixelRepresentation = int(signed)
        vr = "SS" if signed else "US"
        start = -1024 if signed else 0
        ct.add_new(0x00280120, vr, start)
        if use_range:
            ct.add_new(0x00280121, vr, start + 2)
        padding = [start, start + 1, start + 2] if use_range else [start] * 3
        counts = np.asarray(
            [*padding, 1026, 2048, 2049], dtype="<i2" if signed else "<u2"
        )
        ct.PixelData = counts.tobytes()
        _write(path, ct, pydicom.uid.CTImageStorage)
    app.run()
    utl.assert_no_exception(app)
    assert not app.error
    [image, overlay] = app.session_state["base_figure"].data
    # PS3.3 C.7.5.1.1.2 excludes raw padding including both endpoints.
    # A measured zero HU must remain visible at stored value 2048.
    np.testing.assert_array_equal(image.z, [[np.nan] * 3, [-511, 0, 0.5]])
    assert image.hoverongaps is False
    assert image.connectgaps is False
    assert "HU" in image.hovertemplate
    assert utl.widget(app.sidebar.slider, "Window Level (WL)").min == -511
    assert overlay.z[0, 2] == 3


def test_hover_keeps_small_nonzero_values_visible(tmp_path):
    dose = _single_frame()
    dose.DoseGridScaling = "1e-9"
    app, [overlay] = _show_dose(tmp_path, dose)
    assert not app.error
    assert overlay.z[0, 0] == 8e-9
    assert "%{z:.9g} GY" in overlay.hovertemplate


def test_structure_overlay_checks_each_referenced_frame_on_rerun(tmp_path):
    app, _ = _show_dose(tmp_path, _single_frame())
    path = tmp_path / "structures.dcm"
    other = "1.2.3.9"
    structures = pydicom.dcmread(path)
    for number, frame, name in ((3, FRAME_UID, "In frame"), (7, other, "Unregistered")):
        roi = pydicom.Dataset()
        roi.ROINumber = number
        roi.ROIName = name
        roi.ReferencedFrameOfReferenceUID = frame
        structures.StructureSetROISequence.append(roi)
        contour = pydicom.Dataset()
        contour.ContourGeometricType = "CLOSED_PLANAR"
        contour.NumberOfContourPoints = 3
        contour.ContourData = [0, 0, 0, 2, 0, 0, 1, 1, 0]
        item = pydicom.Dataset()
        item.ReferencedROINumber = number
        item.ROIDisplayColor = [255, 0, 0]
        item.ContourSequence = [contour]
        # The ROI definitions and contours need not be in the same order.
        structures.ROIContourSequence.insert(0, item)

    _write(path, structures, pydicom.uid.RTStructureSetStorage)
    app.run()
    utl.assert_no_exception(app)
    traces = app.session_state["base_figure"].data
    assert [trace.name for trace in traces] == [None, "In frame", "Dose Overlay"]
    # CLOSED_PLANAR connects its last point to its first (PS3.3 C.8.8.6.1).
    assert tuple(traces[1].x) == (0, 2, 1, 0, None)
    assert tuple(traces[1].y) == (0, 0, 1, 0, None)
    assert any("ReferencedFrameOfReferenceUID" in w.value for w in app.warning)
    assert all(
        other not in w.value and "Unregistered" not in w.value for w in app.warning
    )

    # Replace the structure set at the same path, retaining numbers and
    # names, but moving the second ROI into the CT frame and losing the first.
    del structures.StructureSetROISequence[0].ReferencedFrameOfReferenceUID
    structures.StructureSetROISequence[1].ReferencedFrameOfReferenceUID = FRAME_UID
    _write(path, structures, pydicom.uid.RTStructureSetStorage)
    app.run()
    utl.assert_no_exception(app)
    traces = app.session_state["base_figure"].data
    assert [trace.name for trace in traces] == [None, "Unregistered", "Dose Overlay"]
    assert any("ReferencedFrameOfReferenceUID" in w.value for w in app.warning)

    # Change the selected CT, leaving the structure bytes untouched.
    ct_path = tmp_path / "ct" / "ct0.dcm"
    ct = pydicom.dcmread(ct_path)
    del ct.FrameOfReferenceUID
    _write(ct_path, ct, pydicom.uid.CTImageStorage)
    app.run()
    utl.assert_no_exception(app)
    assert all(
        trace.type != "scatter" for trace in app.session_state["base_figure"].data
    )
    assert any("ReferencedFrameOfReferenceUID" in w.value for w in app.warning)


@pytest.mark.parametrize("code", ["Gy", "cGy"])
def test_coded_gray_never_displays_a_dose_rate(tmp_path, code):
    dose = _single_frame()
    dose.DoseType = dose.DoseUnits = "CODED"
    _set_unit_code(dose, code)
    for tag, value, meaning in (
        (0x30040021, "131401", "Dose Rate"),
        (0x30040024, "131405", "For verification"),
    ):
        item = pydicom.Dataset()
        item.CodeValue = value
        item.CodeMeaning = meaning
        item.CodingSchemeDesignator = "DCM"
        dose.add_new(tag, "SQ", [item])
    app, overlays = _show_dose(tmp_path, dose)
    assert any("DoseUnits" in error.value for error in app.error)
    assert not overlays


@pytest.mark.parametrize(
    "relative, method, exception",
    [
        ("ct/ct-1.dcm", "read_bytes", ValueError),
        ("structures.dcm", "read_bytes", ValueError),
        ("dose.dcm", "read_bytes", ValueError),
        ("ct", "is_dir", PermissionError),
        ("structures.dcm", "is_file", PermissionError),
        ("dose.dcm", "exists", PermissionError),
        ("dose.dcm", "read_bytes", RuntimeError),
    ],
)
def test_loading_error_hides_input_and_removes_stale_data(
    tmp_path, monkeypatch, relative, method, exception
):
    app, [overlay] = _show_dose(tmp_path, _single_frame())
    # 12 stored counts at 0.25 Gy per count before the replacement.
    assert overlay.z[0, 2] == 3
    target = tmp_path / relative
    original = getattr(pathlib.Path, method)

    def fail_on_selected(path, *args, **kwargs):
        if path == target:
            raise exception(f"synthetic-decoder-message {target}")
        return original(path, *args, **kwargs)

    monkeypatch.setattr(pathlib.Path, method, fail_on_selected)
    app.run()
    utl.assert_no_exception(app)
    [error] = app.error
    kind = "RTDOSE" if relative == "dose.dcm" else "CT"
    assert kind in error.value
    for element in [*app.error, *app.warning, *app.info, *app.success]:
        assert "synthetic-decoder-message" not in element.value
        assert str(tmp_path) not in element.value
        if target.suffix:
            assert target.name not in element.value
    if relative == "dose.dcm":
        assert len(app.get("plotly_chart")) == 1
        [ct] = app.session_state["base_figure"].data
        assert ct.name != "Dose Overlay"
    else:
        assert not app.get("plotly_chart")
        assert "base_figure" not in app.session_state


def test_viewer_ignores_and_leaves_legacy_pixel_file_unchanged(tmp_path):
    app, _ = _show_dose(tmp_path, _single_frame())
    cache = tmp_path / "ct" / "ct_volume.dat"
    assert not cache.exists()
    cache.write_bytes(b"unrelated legacy data")
    app.run()
    utl.assert_no_exception(app)
    assert not app.error
    assert cache.read_bytes() == b"unrelated legacy data"
