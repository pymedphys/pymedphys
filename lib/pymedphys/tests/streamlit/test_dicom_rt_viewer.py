# Copyright (C) 2026 Matthew Jennings
# Copyright (C) 2026 Marchant Van der Walt

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""The experimental DICOM RT viewer driven through ``AppTest``.

The viewer is a script for ``streamlit run`` that runs its app when it is
imported, so these tests run it as Streamlit does and read the Plotly figure
that it draws. The expected positions come from the DICOM definitions, not
from the viewer or the library: each pixel's position from PS3.3
C.7.6.2.1.1, and each RT Dose slice's position from its Grid Frame Offset
Vector, PS3.3 C.8.8.3.2.
"""

import base64
import json
import pathlib

from pymedphys._imports import numpy as np
from pymedphys._imports import pydicom, pytest

import pymedphys
from pymedphys._dicom import create
from pymedphys.tests.dicom._synthetic_rtdose import (
    ORIENTATIONS,
    rtdose,
    voxel_positions,
)

from . import apptest_utilities as utl

pytest.importorskip("streamlit")
pytest.importorskip("plotly")

VIEWER_PATH = pathlib.Path(pymedphys.__file__).parent.joinpath(
    "_experimental", "dicomrtvisualisation", "visualise.py"
)
# The first run in a test process imports Streamlit, Plotly and pydicom.
VIEWER_TIMEOUT_SECONDS = 120

CT_IMAGE_STORAGE = "1.2.840.10008.5.1.4.1.1.2"
RT_STRUCTURE_SET_STORAGE = "1.2.840.10008.5.1.4.1.1.481.3"
RT_DOSE_STORAGE = "1.2.840.10008.5.1.4.1.1.481.2"

# The viewer sorts the CT slices by z and opens on the middle one.
CT_SLICE_Z = (-10.0, -5.0, 0.0, 5.0, 10.0)
MIDDLE_SLICE = 2

# Off-centre grids with pixels that are not square, and with different numbers
# of rows and columns, so that swapped spacings or axes move every pixel.
# Pixel Spacing is (row spacing, column spacing), the order DICOM lists it in.
CT_POSITION_XY = (-100.0, -50.0)
CT_PIXEL_SPACING = (2.0, 5.0)
CT_ROWS, CT_COLUMNS = 4, 3

DOSE_POSITION_XY = (-90.0, -40.0)
DOSE_PIXEL_SPACING = (2.5, 4.0)
DOSE_SHAPE = (3, 3, 4)  # (slices, rows, columns)
# Each dose slice is uniform apart from one hotter voxel, at (row, column),
# in a different place in each slice, which identifies the slice drawn.
HOT_VOXELS = ((0, 0), (1, 2), (2, 3))

SAGITTAL = (0, 1, 0, 0, 0, -1)


def _uid(*parts):
    return pydicom.uid.generate_uid(entropy_srcs=["dicom-rt-viewer-test", *parts])


def _write_ct_series(directory, orientation):
    """Write one CT series and return its slices, in increasing z."""
    directory.mkdir()
    # The window sliders need pixel values that span at least 500 HU,
    # including 0.
    pixels = np.zeros((CT_ROWS, CT_COLUMNS), dtype=np.int16)
    pixels[0, 0], pixels[-1, -1] = -1000, 1000

    slices = []
    for index, z in enumerate(CT_SLICE_Z):
        ds = create.dicom_dataset_from_dict(
            {
                "Modality": "CT",
                "SOPClassUID": CT_IMAGE_STORAGE,
                "SOPInstanceUID": _uid("ct", str(index)),
                "SeriesInstanceUID": _uid("ct series"),
                "FrameOfReferenceUID": _uid("frame"),
                "ImagePositionPatient": [*CT_POSITION_XY, z],
                "ImageOrientationPatient": list(ORIENTATIONS[orientation]),
                "PixelSpacing": list(CT_PIXEL_SPACING),
                "Rows": CT_ROWS,
                "Columns": CT_COLUMNS,
                "BitsAllocated": 16,
                "BitsStored": 16,
                "HighBit": 15,
                "PixelRepresentation": 1,
                "SamplesPerPixel": 1,
                "PhotometricInterpretation": "MONOCHROME2",
                "RescaleSlope": 1,
                "RescaleIntercept": 0,
                "PixelData": pixels.tobytes(),
            }
        )
        pydicom.dcmwrite(directory / f"ct{index}.dcm", ds, enforce_file_format=True)
        slices.append(ds)

    return slices


def _write_structure_set(path):
    """Write a structure set with one small triangle on the middle CT slice."""
    ds = create.dicom_dataset_from_dict(
        {
            "Modality": "RTSTRUCT",
            "SOPClassUID": RT_STRUCTURE_SET_STORAGE,
            "SOPInstanceUID": _uid("structure set"),
            "StructureSetROISequence": [
                {
                    "ROINumber": 1,
                    "ROIName": "Target",
                    "ReferencedFrameOfReferenceUID": _uid("frame"),
                }
            ],
            "ROIContourSequence": [
                {
                    "ReferencedROINumber": 1,
                    "ROIDisplayColor": [255, 0, 0],
                    "ContourSequence": [
                        {
                            "ContourGeometricType": "CLOSED_PLANAR",
                            "NumberOfContourPoints": 3,
                            "ContourData": [
                                *(-95.0, -45.0, 0.0),
                                *(-90.0, -45.0, 0.0),
                                *(-90.0, -40.0, 0.0),
                            ],
                        }
                    ],
                }
            ],
        }
    )
    pydicom.dcmwrite(path, ds, enforce_file_format=True)


def _dose(orientation, position_z, slice_offsets):
    pixel_values = np.full(DOSE_SHAPE, 10_000)
    for index, (row, column) in enumerate(HOT_VOXELS):
        pixel_values[index, row, column] = 20_000

    ds = rtdose(
        orientation,
        position=(*DOSE_POSITION_XY, position_z),
        shape=DOSE_SHAPE,
        pixel_spacing=DOSE_PIXEL_SPACING,
        slice_offsets=slice_offsets,
        pixel_values=pixel_values,
    )
    ds.FrameOfReferenceUID = _uid("frame")
    ds.SOPClassUID = RT_DOSE_STORAGE
    ds.SOPInstanceUID = _uid("dose")

    return ds


def _open_viewer(directory, orientation, dose):
    """Write the study, enter its paths as a user would, and show the dose.

    Returns the running app and the CT slices.
    """
    from streamlit.testing.v1 import AppTest

    ct_directory = directory / "ct"
    structure_set_path = directory / "rtstruct.dcm"
    dose_path = directory / "rtdose.dcm"
    ct_slices = _write_ct_series(ct_directory, orientation)
    _write_structure_set(structure_set_path)
    pydicom.dcmwrite(dose_path, dose, enforce_file_format=True)

    app_test = AppTest.from_file(
        str(VIEWER_PATH), default_timeout=VIEWER_TIMEOUT_SECONDS
    ).run()
    for label, path in (
        ("Enter DICOM directory path", ct_directory),
        ("Enter RTSTRUCT file path", structure_set_path),
        ("Enter RTDOSE file path (optional)", dose_path),
    ):
        utl.widget(app_test.sidebar.text_input, label).input(str(path))
    app_test.run()
    utl.widget(app_test.sidebar.checkbox, "Show Dose Colorwash").check().run()
    utl.assert_no_exception(app_test)

    return app_test, ct_slices


def _figure(app_test):
    [chart] = app_test.get("plotly_chart")
    return json.loads(chart.proto.spec)


def _dose_overlays(figure):
    return [trace for trace in figure["data"] if trace.get("name") == "Dose Overlay"]


def _array(value):
    """Plotly writes NumPy arrays into its JSON as base64 typed arrays."""
    if not isinstance(value, dict):
        return np.array(value, dtype=float)

    array = np.frombuffer(base64.b64decode(value["bdata"]), dtype=value["dtype"])
    if "shape" in value:
        array = array.reshape([int(size) for size in value["shape"].split(",")])

    return array


def _drawn_positions(heatmap):
    """The (x, y) at which Plotly centres each cell of a heatmap.

    Plotly draws ``z[row][column]`` at ``(x0 + column * dx, y0 + row * dy)``.
    """
    rows, columns = _array(heatmap["z"]).shape
    x = heatmap["x0"] + heatmap["dx"] * np.arange(columns)
    y = heatmap["y0"] + heatmap["dy"] * np.arange(rows)

    yy, xx = np.meshgrid(y, x, indexing="ij")
    return np.stack((xx, yy), axis=-1)


def _pixel_positions(ds):
    """The patient position of every pixel centre, from PS3.3 C.7.6.2.1.1.

    ``P = S + X * column_spacing * i + Y * row_spacing * j`` for column ``i``
    and row ``j``, where ``S`` is Image Position (Patient), ``X`` and ``Y``
    are the row and column direction cosines of Image Orientation (Patient),
    and Pixel Spacing lists the spacing between rows first.
    """
    position = np.array(ds.ImagePositionPatient, dtype=float)
    orientation = np.array(ds.ImageOrientationPatient, dtype=float)
    row_spacing, column_spacing = (float(value) for value in ds.PixelSpacing)
    rows, columns = np.meshgrid(
        np.arange(ds.Rows), np.arange(ds.Columns), indexing="ij"
    )

    return (
        position
        + columns[..., None] * column_spacing * orientation[:3]
        + rows[..., None] * row_spacing * orientation[3:]
    )


def _dose_slice_drawn(figure):
    """The dose slice that the overlay shows, found by its hotter voxel."""
    overlays = _dose_overlays(figure)
    if not overlays:
        return None

    [overlay] = overlays
    values = _array(overlay["z"])
    hot_voxel = tuple(
        int(index) for index in np.unravel_index(np.argmax(values), values.shape)
    )

    return HOT_VOXELS.index(hot_voxel) if hot_voxel in HOT_VOXELS else hot_voxel


@pytest.mark.pydicom
@pytest.mark.parametrize("orientation", ["HFS", "HFP", "FFS", "FFP"])
def test_ct_and_dose_pixels_are_drawn_at_their_dicom_positions(tmp_path, orientation):
    """Pixel Spacing lists the row spacing first; the pixels are not square."""
    dose = _dose(orientation, 0.0, [0.0, 5.0, 10.0])
    app_test, ct_slices = _open_viewer(tmp_path, orientation, dose)

    # The viewer opens on the middle CT slice, where the first dose slice lies.
    # It draws the CT image first.
    figure = _figure(app_test)
    ct_image = figure["data"][0]
    [outline] = [trace for trace in figure["data"] if trace.get("name") == "Target"]
    assert outline["x"] == [-95, -90, -90, -95, None]
    assert outline["y"] == [-45, -45, -40, -45, None]
    [dose_overlay] = _dose_overlays(figure)

    np.testing.assert_array_equal(
        _drawn_positions(ct_image),
        _pixel_positions(ct_slices[MIDDLE_SLICE])[..., :2],
    )
    np.testing.assert_array_equal(
        _drawn_positions(dose_overlay),
        voxel_positions(dose)[0, ..., :2],
    )


@pytest.mark.pydicom
@pytest.mark.parametrize(
    "orientation, position_z, slice_offsets",
    [
        # Offsets from Image Position (Patient) along the slice normal, the
        # row cosine crossed with the column cosine: +z for head first and -z
        # for feet first orientations.
        ("HFS", 0.0, [0.0, 5.0, 10.0]),
        ("HFP", 0.0, [0.0, 5.0, 10.0]),
        ("FFS", 0.0, [0.0, 5.0, 10.0]),
        ("FFP", 0.0, [0.0, 5.0, 10.0]),
        # A first offset other than zero makes the offsets absolute z values.
        ("HFS", -10.0, [-10.0, -5.0, 0.0]),
        ("HFS", 10.0, [10.0, 5.0, 0.0]),
        ("HFS", 10.0, [0.0, -5.0, -10.0]),
        ("FFS", 0.0, [0.0, -5.0, -10.0]),
    ],
    ids=[
        "HFS",
        "HFP",
        "FFS",
        "FFP",
        "HFS-absolute",
        "HFS-absolute-reversed",
        "HFS-reversed",
        "FFS-reversed",
    ],
)
def test_each_dose_slice_is_drawn_on_the_ct_slice_at_its_position(
    tmp_path, orientation, position_z, slice_offsets
):
    """Grid Frame Offset Vector values run along the slice normal."""
    dose = _dose(orientation, position_z, slice_offsets)
    app_test, _ = _open_viewer(tmp_path, orientation, dose)

    drawn = {}
    for index, z in enumerate(CT_SLICE_Z):
        app_test.slider(key="slice_slider").set_value(index).run()
        figure = _figure(app_test)
        drawn[z] = _dose_slice_drawn(figure)
        if drawn[z] is not None:
            [overlay] = _dose_overlays(figure)
            np.testing.assert_array_equal(
                _array(overlay["z"]),
                dose.pixel_array[drawn[z]] * float(dose.DoseGridScaling),
            )

    # Every voxel of a transverse dose slice has the same z.
    dose_slice_z = voxel_positions(dose)[:, 0, 0, 2]
    expected = {}
    for z in CT_SLICE_Z:
        [matches] = np.nonzero(np.isclose(dose_slice_z, z, rtol=0, atol=1e-6))
        expected[z] = int(matches[0]) if matches.size else None

    assert drawn == expected


@pytest.mark.pydicom
@pytest.mark.parametrize(
    "orientation, image_orientation, slice_offsets",
    [
        # Sagittal dose slices cannot be drawn on transverse CT slices.
        ("HFS", SAGITTAL, [0.0, 5.0, 10.0]),
        # PS3.3 allows absolute offsets only for orientation [1, 0, 0, 0, 1, 0].
        ("FFS", ORIENTATIONS["FFS"], [123.25, 128.25, 133.25]),
    ],
    ids=["sagittal", "FFS-absolute"],
)
def test_a_dose_grid_that_cannot_be_placed_is_refused(
    tmp_path, orientation, image_orientation, slice_offsets
):
    dose = _dose(orientation, 123.25, slice_offsets)
    dose.ImageOrientationPatient = list(image_orientation)
    app_test, _ = _open_viewer(tmp_path, orientation, dose)

    errors = [element.value for element in app_test.error]
    assert len(errors) == 1 and errors[0].startswith("Error loading RTDOSE:"), errors
    assert not _dose_overlays(_figure(app_test))

    # Messages name the attributes involved, never their values.
    messages = [
        element.value
        for elements in (
            app_test.error,
            app_test.warning,
            app_test.info,
            app_test.success,
        )
        for element in elements
    ]
    assert not [message for message in messages if "123.25" in message]


@pytest.mark.pydicom
@pytest.mark.parametrize("dose_orientation", ["FFDL", "HFDR"])
def test_a_dose_grid_with_exchanged_axes_is_refused_and_the_ct_is_still_drawn(
    tmp_path, dose_orientation
):
    """The heatmap cannot draw rows that run along patient x.

    The dose planes lie at z = 10, 5 and 0 mm (feet first) or 10, 15 and 20 mm
    (head first), so for the feet first grid they match CT slices.
    """
    dose = _dose(dose_orientation, 10.0, [0.0, 5.0, 10.0])
    app_test, ct_slices = _open_viewer(tmp_path, "HFS", dose)

    errors = [element.value for element in app_test.error]
    assert len(errors) == 1 and errors[0].startswith("Error loading RTDOSE:"), errors
    assert "rows and columns exchanged" in errors[0], errors
    assert not [
        element.value for element in app_test.success if "RTDOSE" in element.value
    ]

    # Step through every CT slice: the CT is drawn and no dose overlay is.
    for index in range(len(CT_SLICE_Z)):
        app_test.slider(key="slice_slider").set_value(index).run()
        figure = _figure(app_test)
        assert not _dose_overlays(figure)
        np.testing.assert_allclose(
            _drawn_positions(figure["data"][0]),
            _pixel_positions(ct_slices[index])[..., :2],
            rtol=0,
            atol=1e-4,
        )


@pytest.mark.pydicom
def test_a_multi_slice_dose_without_offsets_is_refused_without_assuming_one_slice(
    tmp_path,
):
    dose = _dose("HFS", 0.0, [0.0, 5.0, 10.0])
    del dose.GridFrameOffsetVector
    app_test, _ = _open_viewer(tmp_path, "HFS", dose)

    errors = [element.value for element in app_test.error]
    assert len(errors) == 1 and errors[0].startswith("Error loading RTDOSE:"), errors
    assert not [
        element.value for element in app_test.warning if "Assuming" in element.value
    ]
    assert not _dose_overlays(_figure(app_test))


@pytest.mark.pydicom
def test_display_only_draws_defined_connections_on_the_matching_ct_slice(tmp_path):
    dose = _dose("HFS", 0.0, [0.0, 5.0, 10.0])
    app, _ = _open_viewer(tmp_path, "HFS", dose)
    path = tmp_path / "rtstruct.dcm"
    ds = pydicom.dcmread(path)
    contour = ds.ROIContourSequence[0].ContourSequence[0]
    contour.ContourGeometricType = "OPEN_PLANAR"
    ds.save_as(path, enforce_file_format=True)
    app.run()
    [trace] = [item for item in _figure(app)["data"] if item.get("name") == "Target"]
    assert trace["x"] == [-95, -90, -90, None]
    assert trace["y"] == [-45, -45, -40, None]

    contour.ContourData[-1] = 5
    ds.save_as(path, enforce_file_format=True)
    for index in (MIDDLE_SLICE, MIDDLE_SLICE + 1):
        app.slider(key="slice_slider").set_value(index).run()
        assert all(item.get("name") != "Target" for item in _figure(app)["data"])
        assert any("contour" in item.value for item in app.warning)

    contour.ContourData[-1] = 0
    ds.StructureSetROISequence.append(ds.StructureSetROISequence[0])
    ds.save_as(path, enforce_file_format=True)
    app.slider(key="slice_slider").set_value(MIDDLE_SLICE).run()
    assert all(item.get("name") != "Target" for item in _figure(app)["data"])
    assert any("ReferencedROINumber" in item.value for item in app.warning)
