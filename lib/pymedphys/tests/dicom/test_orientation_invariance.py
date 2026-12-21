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

"""Physical results must not depend on how an RT Dose grid is stored.

The fixture starts with known patient coordinates and dose values. A manually
worked table encodes that same grid in each orientation, independently of both
the production geometry helper and the matrix oracle in _synthetic_rtdose.
"""

from pymedphys._imports import numpy as np
from pymedphys._imports import pytest

import pymedphys
from pymedphys._dicom import collection, create, dose

from ._synthetic_rtdose import DOSE_GRID_SCALING, rtdose, voxel_positions

# Raw (slice, row, column) dimensions expressed as patient (z, y, x)
# dimensions, followed by the direction of travel along each raw dimension.
# For example HFDL stores +z slices, +x rows and -y columns.
STORAGE_ORDER = {
    "HFS": ((0, 1, 2), (1, 1, 1)),
    "HFP": ((0, 1, 2), (1, -1, -1)),
    "FFS": ((0, 1, 2), (-1, 1, -1)),
    "FFP": ((0, 1, 2), (-1, -1, 1)),
    "HFDL": ((0, 2, 1), (1, 1, -1)),
    "HFDR": ((0, 2, 1), (1, -1, 1)),
    "FFDL": ((0, 2, 1), (-1, 1, 1)),
    "FFDR": ((0, 2, 1), (-1, -1, -1)),
}

# One patient-space rectangle (x_min, x_max, y_min, y_max) per slice of the
# physical grid, with edges halfway between voxel centres, followed by the
# (y, x) indices of the voxels it contains. Each slice selects different
# voxels, so applying a contour to the wrong slice changes the mask.
SLICE_BOXES = (
    ((98.5, 104.5, -212.0, -210.0), (slice(1, 2), slice(1, 3))),
    ((101.5, 107.5, -212.0, -206.0), (slice(1, 4), slice(2, 4))),
    ((95.5, 98.5, -214.0, -208.0), (slice(0, 3), slice(0, 1))),
)

# The order in which a ContourSequence lists the contours of each slice.
CONTOUR_ORDERS = {
    "ascending": (0, 1, 2),
    "descending": (2, 1, 0),
    "shuffled": (1, 2, 0),
}


def _physical_grid():
    axes = (
        311.0 + 2.5 * np.arange(3),
        -213.0 + 2.0 * np.arange(4),
        97.0 + 3.0 * np.arange(5),
    )
    k, i, j = np.indices((3, 4, 5))
    # Unequal dimensions, unequal spacing, an off-centre origin, and an
    # asymmetric dose field expose sign, permutation and registration errors.
    pixels = 20000 + 1301 * k + 311 * i + 71 * j + 31 * i * j + 67 * i * k
    return axes, pixels


def _encode_grid(orientation, axes, pixels, reverse_slices=False):
    dimensions, signs = STORAGE_ORDER[orientation]
    raw = pixels.transpose(dimensions)
    raw_axes = []
    for dimension, (patient_dimension, sign) in enumerate(zip(dimensions, signs)):
        axis = axes[patient_dimension]
        if sign < 0:
            raw = np.flip(raw, axis=dimension)
            axis = axis[::-1]
        raw_axes.append(axis)
    if reverse_slices:
        raw = raw[::-1]
        raw_axes[0] = raw_axes[0][::-1]

    position = np.empty(3)
    for dimension, axis in zip(dimensions, raw_axes):
        position[2 - dimension] = axis[0]
    return rtdose(
        orientation,
        position=position,
        shape=raw.shape,
        pixel_spacing=(
            abs(raw_axes[1][1] - raw_axes[1][0]),
            abs(raw_axes[2][1] - raw_axes[2][0]),
        ),
        slice_offsets=(raw_axes[0] - raw_axes[0][0]) * signs[0],
        pixel_values=raw,
    )


def _box_contour(z, box):
    x_min, x_max, y_min, y_max = box
    corners = ((x_min, y_min), (x_max, y_min), (x_max, y_max), (x_min, y_max))
    return _polygon_contour(z, corners)


def _polygon_contour(z, corners):
    return {
        "ContourData": [value for x, y in corners for value in (x, y, z)],
        "ContourGeometricType": "CLOSED_PLANAR",
        "NumberOfContourPoints": len(corners),
    }


def _box_structure(contours):
    return create.dicom_dataset_from_dict(
        {
            "StructureSetROISequence": [{"ROINumber": 1, "ROIName": "box"}],
            "ROIContourSequence": [
                {"ReferencedROINumber": 1, "ContourSequence": contours}
            ],
        }
    )


def _skip_without_other_feature(module):
    """Skip where a package that DICOM itself does not need is missing.

    CI runs these tests with only the dicom extra. Gamma's default
    interpolation needs numba, from the gamma extra, and the private DVH
    plot uses matplotlib, which no public DICOM function needs.
    """
    pytest.importorskip(module)


@pytest.mark.pydicom
@pytest.mark.parametrize("orientation", sorted(STORAGE_ORDER))
@pytest.mark.parametrize("reverse_slices", [False, True])
def test_all_encodings_recover_the_same_physical_grid(orientation, reverse_slices):
    axes, pixels = _physical_grid()
    dataset = _encode_grid(orientation, axes, pixels, reverse_slices)

    labelled = pymedphys.dicom.dose_grid(dataset)
    assert labelled.dims == ("z", "y", "x")
    assert labelled.coordinate_system == pymedphys.coordinate_systems.DICOM_PATIENT
    for name, expected in zip(labelled.dims, axes, strict=True):
        np.testing.assert_array_equal(labelled.coords[name], expected)
    np.testing.assert_array_equal(labelled.values, pixels * DOSE_GRID_SCALING)
    assert not labelled.values.flags.writeable

    stored = pymedphys.dicom.dose_grid(dataset, storage_order=True)
    np.testing.assert_array_equal(
        stored.values, dataset.pixel_array * DOSE_GRID_SCALING
    )
    target = stored.with_values(np.zeros_like(stored.values))
    np.testing.assert_array_equal(labelled.reorder_like(target).values, stored.values)
    target = labelled.with_values(np.zeros_like(labelled.values))
    np.testing.assert_array_equal(stored.reorder_like(target).values, labelled.values)
    positions = voxel_positions(dataset)
    for axis, name in enumerate(("x", "y", "z")):
        points = np.broadcast_to(stored.meshgrid()[name], stored.values.shape)
        np.testing.assert_allclose(points, positions[..., axis], rtol=0, atol=1e-12)


@pytest.mark.pydicom
@pytest.mark.parametrize("orientation", sorted(STORAGE_ORDER))
@pytest.mark.parametrize("reverse_slices", [False, True])
def test_tuple_loader_returns_writable_patient_arrays(orientation, reverse_slices):
    axes, pixels = _physical_grid()
    dataset = _encode_grid(orientation, axes, pixels, reverse_slices)
    coords, values = pymedphys.dicom.zyx_and_dose_from_dataset(dataset)

    assert isinstance(coords, tuple)
    for actual, expected in zip(coords, axes, strict=True):
        np.testing.assert_array_equal(actual, expected)
        actual[0] += 1
    np.testing.assert_array_equal(values, pixels * DOSE_GRID_SCALING)
    values[0, 0, 0] = 0
    # Editing a returned array must leave the dataset intact.
    grid = pymedphys.dicom.dose_grid(dataset)
    np.testing.assert_array_equal(grid.values, pixels * DOSE_GRID_SCALING)
    for name, expected in zip(grid.dims, axes, strict=True):
        np.testing.assert_array_equal(grid.coords[name], expected)
        assert not grid.coords[name].flags.writeable


@pytest.mark.pydicom
@pytest.mark.parametrize("z", [(313.5,), (311.0, 313.5, 317.0)])
def test_dose_grid_preserves_single_and_uneven_slices(z):
    axes, pixels = _physical_grid()
    axes = (np.array(z), *axes[1:])
    pixels = pixels[: len(z)]
    dataset = _encode_grid("FFDL", axes, pixels, reverse_slices=True)

    labelled = pymedphys.dicom.dose_grid(dataset)

    np.testing.assert_array_equal(labelled.coords["z"], z)
    np.testing.assert_array_equal(labelled.values, pixels * DOSE_GRID_SCALING)


@pytest.mark.pydicom
def test_dose_grid_rejects_oblique_geometry():
    axes, pixels = _physical_grid()
    dataset = _encode_grid("HFS", axes, pixels)
    diagonal = 2**-0.5
    dataset.ImageOrientationPatient = [diagonal, diagonal, 0, -diagonal, diagonal, 0]

    with pytest.raises(ValueError, match="(?i)orient"):
        pymedphys.dicom.dose_grid(dataset)


@pytest.mark.pydicom
@pytest.mark.parametrize("reference_orientation", sorted(STORAGE_ORDER))
@pytest.mark.parametrize("evaluation_orientation", sorted(STORAGE_ORDER))
@pytest.mark.parametrize("interpolator", ["pymedphys", "scipy"])
def test_gamma_is_invariant_for_every_orientation_pair(
    reference_orientation, evaluation_orientation, interpolator
):
    if interpolator == "pymedphys":
        _skip_without_other_feature("numba")
    axes, pixels = _physical_grid()
    reference = _encode_grid(reference_orientation, axes, pixels)
    options = {
        "dose_criterion_percent": 3,
        "distance_criterion_mm": 3,
        "lower_dose_cutoff_percent": 0,
        "gamma_cap": 2,
        "interpolator": interpolator,
    }
    # Check equality AND a dose discrepancy. Self-comparisons alone can pass
    # even when both grids have the same incorrect coordinate mapping.
    for difference in (0, 1400):
        evaluation = _encode_grid(
            evaluation_orientation, axes, pixels + difference, reverse_slices=True
        )
        coords = dict(zip(("z", "y", "x"), axes, strict=True))
        expected = pymedphys.gamma(
            pymedphys.Grid(pixels * DOSE_GRID_SCALING, coords),
            pymedphys.Grid((pixels + difference) * DOSE_GRID_SCALING, coords),
            **options,
        ).values
        actual = pymedphys.gamma(
            pymedphys.dicom.dose_grid(reference),
            pymedphys.dicom.dose_grid(evaluation),
            **options,
        ).values
        assert np.all(np.isfinite(actual))
        np.testing.assert_allclose(actual, expected, rtol=0, atol=1e-12)
        if difference == 0:
            np.testing.assert_allclose(actual, 0, rtol=0, atol=1e-12)
        else:
            assert np.any(expected > 1)


@pytest.mark.pydicom
@pytest.mark.parametrize("orientation", sorted(STORAGE_ORDER))
@pytest.mark.parametrize("dimension", range(3))
@pytest.mark.parametrize("end", ["first", "last"])
def test_same_orientation_crop_retains_physical_registration(
    orientation, dimension, end
):
    _skip_without_other_feature("numba")
    axes, pixels = _physical_grid()
    selection = [slice(None)] * 3
    selection[dimension] = slice(1, None) if end == "first" else slice(None, -1)
    cropped_axes = tuple(axis[item] for axis, item in zip(axes, selection))
    cropped = _encode_grid(
        orientation, cropped_axes, pixels[tuple(selection)], reverse_slices=True
    )
    full = _encode_grid(orientation, axes, pixels)

    # Every reference voxel is also in the full evaluation grid. No search
    # outside the crop is needed, so the exact gamma is zero everywhere.
    result = pymedphys.gamma(
        pymedphys.dicom.dose_grid(cropped),
        pymedphys.dicom.dose_grid(full),
        1,
        1,
        lower_dose_cutoff_percent=0,
        gamma_cap=2,
    ).values
    assert result.shape == pixels[tuple(selection)].shape
    assert np.all(np.isfinite(result))
    np.testing.assert_allclose(result, 0, rtol=0, atol=1e-12)


@pytest.mark.pydicom
def test_interpolation_and_profiles_in_patient_coordinates():
    # For this HFS volume, dose in units of DoseGridScaling is 100*k + 10*i + j.
    k, i, j = np.indices((3, 4, 5))
    dataset = rtdose("HFS", shape=k.shape, pixel_values=100 * k + 10 * i + j)
    coords = ([301.25, 303.75], [-199, -197], [101.5, 104.5])
    expected = np.array(
        [[[55.5, 56.5], [65.5, 66.5]], [[155.5, 156.5], [165.5, 166.5]]]
    )
    actual = pymedphys.dicom.dicom_dose_interpolate(coords, dataset)
    assert actual.shape == (2, 2, 2)
    np.testing.assert_allclose(actual, expected * DOSE_GRID_SCALING)

    point = {"GantryAngle": 0, "SurfaceEntryPoint": [103, -200, 302.5]}
    plan = create.dicom_dataset_from_dict(
        {"BeamSequence": [{"ControlPointSequence": [point]}]}
    )
    depths = pymedphys.dicom.depth_dose([1, 3], dataset, plan)
    inline = pymedphys.dicom.profile([-1.25, 1.25], 2, "inline", dataset, plan)
    crossline = pymedphys.dicom.profile([-1.5, 1.5], 2, "crossline", dataset, plan)
    np.testing.assert_allclose(depths, np.array([106, 116]) * DOSE_GRID_SCALING)
    np.testing.assert_allclose(inline, np.array([61, 161]) * DOSE_GRID_SCALING)
    np.testing.assert_allclose(crossline, np.array([110.5, 111.5]) * DOSE_GRID_SCALING)


@pytest.mark.pydicom
@pytest.mark.parametrize("dimension", ["z", "y", "x"])
def test_interpolation_reports_out_of_bounds_dimension(dimension, capsys):
    coords = {"z": [300], "y": [-200], "x": [100]}
    coords[dimension] = [999]
    with pytest.raises(ValueError, match=rf"{dimension}.*outside"):
        pymedphys.dicom.dicom_dose_interpolate(tuple(coords.values()), rtdose("HFS"))
    assert not capsys.readouterr().out


@pytest.mark.pydicom
@pytest.mark.parametrize("orientation", sorted(STORAGE_ORDER))
def test_dicom_interpolation_uses_physical_coordinates(orientation):
    axes, pixels = _physical_grid()
    dataset = _encode_grid(orientation, axes, pixels, reverse_slices=True)
    # The field is multilinear in the voxel indices, so its value halfway
    # between all adjacent voxels is exactly the mean of the eight corners.
    query_axes = tuple((axis[:-1] + axis[1:]) / 2 for axis in axes)
    expected = (
        sum(pixels[k : k + 2, i : i + 3, j : j + 4] for k, i, j in np.ndindex(2, 2, 2))
        / 8
        * DOSE_GRID_SCALING
    )

    actual = pymedphys.dicom.dicom_dose_interpolate(query_axes, dataset)

    np.testing.assert_allclose(actual, expected, rtol=0, atol=1e-12)


@pytest.mark.pydicom
@pytest.mark.parametrize("orientation", sorted(STORAGE_ORDER))
@pytest.mark.parametrize("square", [False, True])
@pytest.mark.parametrize("reverse_slices", [False, True])
def test_structure_mask_matches_raw_dose(orientation, square, reverse_slices):
    axes, pixels = _physical_grid()
    if square:
        axes = (*axes[:2], axes[2][:-1])
        pixels = pixels[..., :-1]
    dataset = _encode_grid(orientation, axes, pixels, reverse_slices)
    contours = [_box_contour(z, (99, 105, -212, -210)) for z in axes[0]]
    structure = create.dicom_dataset_from_dict(
        {
            "StructureSetROISequence": [{"ROINumber": 1, "ROIName": "box"}],
            "ROIContourSequence": [
                {"ReferencedROINumber": 1, "ContourSequence": contours}
            ],
        }
    )
    # A rectangle containing two columns and one row in patient space. Its
    # transpose differs even when rows and columns have the same length.
    selected = np.zeros_like(pixels)
    selected[:, 1, 1:3] = 1
    expected = _encode_grid(
        orientation, axes, selected, reverse_slices
    ).pixel_array.astype(bool)

    actual = dose.get_dose_grid_structure_mask("box", structure, dataset)

    np.testing.assert_array_equal(actual, expected)
    # The mask selects the same physical voxels, and so the same dose values,
    # whatever the storage order.
    np.testing.assert_array_equal(
        np.sort(dose.find_dose_within_structure("box", structure, dataset)),
        np.sort(pixels[selected.astype(bool)] * DOSE_GRID_SCALING),
    )


@pytest.mark.pydicom
@pytest.mark.parametrize("orientation", sorted(STORAGE_ORDER))
@pytest.mark.parametrize("reverse_slices", [False, True])
@pytest.mark.parametrize("contour_order", sorted(CONTOUR_ORDERS))
def test_structure_mask_applies_each_contour_to_its_own_slice(
    orientation, reverse_slices, contour_order
):
    axes, pixels = _physical_grid()
    dataset = _encode_grid(orientation, axes, pixels, reverse_slices)
    structure = _box_structure(
        [
            _box_contour(axes[0][k], SLICE_BOXES[k][0])
            for k in CONTOUR_ORDERS[contour_order]
        ]
    )
    selected = np.zeros_like(pixels)
    for k, (_, (rows, columns)) in enumerate(SLICE_BOXES):
        selected[k, rows, columns] = 1
    expected = _encode_grid(
        orientation, axes, selected, reverse_slices
    ).pixel_array.astype(bool)

    actual = dose.get_dose_grid_structure_mask("box", structure, dataset)

    np.testing.assert_array_equal(actual, expected)
    np.testing.assert_array_equal(
        np.sort(dose.find_dose_within_structure("box", structure, dataset)),
        np.sort(pixels[selected.astype(bool)] * DOSE_GRID_SCALING),
    )


@pytest.mark.pydicom
@pytest.mark.parametrize("orientation", sorted(STORAGE_ORDER))
def test_structure_mask_and_dose_on_a_single_slice(orientation):
    axes, pixels = _physical_grid()
    axes = (axes[0][1:2], *axes[1:])
    pixels = pixels[1:2]
    box, (rows, columns) = SLICE_BOXES[1]
    dataset = _encode_grid(orientation, axes, pixels)
    # pydicom drops the slice dimension of a single-slice pixel array.
    assert dataset.pixel_array.ndim == 2
    structure = _box_structure([_box_contour(axes[0][0], box)])
    selected = np.zeros_like(pixels)
    selected[0, rows, columns] = 1
    expected = _encode_grid(orientation, axes, selected).pixel_array.astype(bool)

    actual = dose.get_dose_grid_structure_mask("box", structure, dataset)

    np.testing.assert_array_equal(actual, expected[np.newaxis])
    np.testing.assert_array_equal(
        np.sort(dose.find_dose_within_structure("box", structure, dataset)),
        np.sort(pixels[selected.astype(bool)] * DOSE_GRID_SCALING),
    )


@pytest.mark.pydicom
@pytest.mark.parametrize("orientation", sorted(STORAGE_ORDER))
@pytest.mark.parametrize("reverse_slices", [False, True])
@pytest.mark.parametrize(
    "contour_z, message",
    [
        ((313.5, 311.0, 313.5), "one contour per slice"),
        ((316.0, 311.0), "no gaps"),
        ((311.0, 312.0), "no gaps"),
        ((308.5, 311.0), "no gaps"),
        ((316.0, 318.5), "no gaps"),
    ],
    ids=["two on one slice", "gap", "between slices", "below grid", "above grid"],
)
def test_structure_mask_rejects_contours_off_consecutive_slices(
    orientation, reverse_slices, contour_z, message
):
    # The physical grid's slices are at z = 311, 313.5 and 316 mm.
    axes, pixels = _physical_grid()
    dataset = _encode_grid(orientation, axes, pixels, reverse_slices)
    structure = _box_structure([_box_contour(z, SLICE_BOXES[0][0]) for z in contour_z])

    with pytest.raises(ValueError, match=message):
        dose.get_dose_grid_structure_mask("box", structure, dataset)


@pytest.mark.pydicom
def test_structure_mask_rejects_non_planar_contour():
    axes, pixels = _physical_grid()
    dataset = _encode_grid("HFS", axes, pixels)
    contour = _box_contour(axes[0][0], SLICE_BOXES[0][0])
    contour["ContourData"][-1] = axes[0][1]
    structure = _box_structure([contour])

    with pytest.raises(ValueError, match="one z value per contour"):
        dose.get_dose_grid_structure_mask("box", structure, dataset)


@pytest.mark.pydicom
@pytest.mark.parametrize("orientation", sorted(STORAGE_ORDER))
@pytest.mark.parametrize("square", [False, True])
@pytest.mark.parametrize("reverse_slices", [False, True])
def test_collection_coordinates_match_raw_dose(orientation, square, reverse_slices):
    axes, pixels = _physical_grid()
    if square:
        axes = (*axes[:2], axes[2][:-1])
        pixels = pixels[..., :-1]
    dataset = _encode_grid(orientation, axes, pixels, reverse_slices)
    # Use the independent matrix oracle to verify each raw voxel's position.
    expected = voxel_positions(dataset).transpose(3, 0, 1, 2)

    actual = collection.DicomDose(dataset).coords

    np.testing.assert_array_equal(actual, expected)


@pytest.mark.pydicom
@pytest.mark.parametrize("orientation", sorted(STORAGE_ORDER))
def test_dvh_counts_samples_in_the_stored_layout(orientation):
    _skip_without_other_feature("matplotlib")
    axes, pixels = _physical_grid()
    dataset = _encode_grid(orientation, axes, pixels, reverse_slices=True)
    structure = _box_structure(
        [_box_contour(z, box) for z, (box, _) in zip(axes[0], SLICE_BOXES)]
    )
    expected = (
        np.concatenate(
            [
                pixels[k][selection].ravel()
                for k, (_, selection) in enumerate(SLICE_BOXES)
            ]
        )
        * DOSE_GRID_SCALING
    )

    # Check the plotted value at every distinct physical dose directly.
    figure = dose.plt.figure()
    try:
        dose.create_dvh("box", structure, dataset)
        line = figure.axes[0].lines[0]
        thresholds = np.unique(expected)
        np.testing.assert_array_equal(line.get_xdata()[1::2], thresholds)
        np.testing.assert_array_equal(line.get_xdata()[2::2], thresholds)
        np.testing.assert_allclose(
            line.get_ydata()[1::2],
            [100 * np.mean(expected >= value) for value in thresholds],
        )
        np.testing.assert_allclose(
            line.get_ydata()[2::2],
            [100 * np.mean(expected > value) for value in thresholds],
        )
        assert line.get_ydata()[0] == pytest.approx(100)
        assert np.all(np.diff(line.get_ydata()) <= 0)
    finally:
        dose.plt.close(figure)


@pytest.mark.pydicom
@pytest.mark.parametrize(
    "attribute, value, message",
    [
        ("DoseUnits", "RELATIVE", "in Gy"),
        ("DoseType", "ERROR", "in Gy"),
        ("DoseGridScaling", 0, "DoseGridScaling"),
        ("GridFrameOffsetVector", [0, 2, 5], "equal slice spacing"),
    ],
)
def test_dvh_refuses_an_unjustified_unit_or_volume(attribute, value, message):
    dataset = rtdose("HFS")
    setattr(dataset, attribute, value)
    with pytest.raises(ValueError, match=message):
        dose.create_dvh("box", None, dataset)


@pytest.mark.pydicom
def test_dvh_rejects_a_contour_with_no_grid_centres():
    _skip_without_other_feature("matplotlib")
    dataset = rtdose("HFS")
    structure = _box_structure([_box_contour(300, (0, 1, 0, 1))])
    with pytest.raises(ValueError, match="no dose grid centres"):
        dose.create_dvh("box", structure, dataset)


@pytest.mark.pydicom
@pytest.mark.parametrize("sample", [0, 1, 400])
def test_constant_dvh_drops_at_the_only_dose(sample):
    _skip_without_other_feature("matplotlib")
    dataset = rtdose("HFS", pixel_values=np.full((3, 4, 5), sample))
    structure = _box_structure([_box_contour(300, (99, 120, -201, -190))])
    figure = dose.plt.figure()
    try:
        dose.create_dvh("box", structure, dataset)
        line = figure.axes[0].lines[0]
        expected = sample * DOSE_GRID_SCALING
        np.testing.assert_allclose(line.get_xdata(), [0, expected, expected])
        np.testing.assert_array_equal(line.get_ydata(), [100, 100, 0])
    finally:
        dose.plt.close(figure)


@pytest.mark.pydicom
def test_mask_rejects_conflicting_roi_and_dose_frames():
    dataset = rtdose("HFS")
    dataset.FrameOfReferenceUID = "1.2.3"
    structure = _box_structure([_box_contour(300, (99, 120, -201, -190))])
    structure.StructureSetROISequence[0].ReferencedFrameOfReferenceUID = "1.2.4"
    with pytest.raises(ValueError, match="different frames"):
        dose.find_dose_within_structure("box", structure, dataset)


@pytest.mark.pydicom
def test_mask_rejects_ambiguous_names_and_empty_contours():
    dataset = rtdose("HFS")
    structure = _box_structure([])
    with pytest.raises(ValueError, match="no contours"):
        dose.find_dose_within_structure("box", structure, dataset)
    structure.StructureSetROISequence.append(structure.StructureSetROISequence[0])
    with pytest.raises(ValueError, match="more than one ROI"):
        dose.find_dose_within_structure("box", structure, dataset)


@pytest.mark.pydicom
@pytest.mark.parametrize(
    "geometric_type",
    ["OPEN_PLANAR", "OPEN_NONPLANAR", "POINT", "CLOSEDPLANAR_XOR", None],
)
@pytest.mark.parametrize("mixed", [False, True])
def test_non_polygon_contours_cannot_select_volume(geometric_type, mixed):
    _skip_without_other_feature("matplotlib")
    ds = rtdose("HFS")
    box = (99, 120, -201, -190)
    item = _box_contour(300, box)
    if geometric_type is None:
        del item["ContourGeometricType"]
    else:
        item["ContourGeometricType"] = geometric_type
    contours = [item]
    if mixed:
        contours.insert(0, _box_contour(302.5, box))
    structure = _box_structure(contours)
    for operation in (
        dose.get_dose_grid_structure_mask,
        dose.find_dose_within_structure,
        dose.create_dvh,
    ):
        with pytest.raises(ValueError, match="CLOSED_PLANAR"):
            operation("box", structure, ds)


@pytest.mark.pydicom
@pytest.mark.parametrize("count", [None, 0, 3, 5])
def test_polygon_point_count_must_match_triplets(count):
    contour = _box_contour(300, (99, 120, -201, -190))
    contour["NumberOfContourPoints"] = count
    with pytest.raises(ValueError, match="NumberOfContourPoints"):
        dose.get_dose_grid_structure_mask(
            "box", _box_structure([contour]), rtdose("HFS")
        )


@pytest.mark.pydicom
@pytest.mark.parametrize(
    "samples,thresholds,volumes",
    [
        ([0] * 99 + [10], [0, 0, 0, 10, 10], [100, 100, 1, 1, 0]),
        (
            [0] * 25 + [2] * 50 + [5] * 25,
            [0, 0, 0, 2, 2, 5, 5],
            [100, 100, 75, 75, 25, 25, 0],
        ),
    ],
)
def test_dvh_is_inclusive_at_ties_and_drops_after_each_dose(
    samples, thresholds, volumes
):
    _skip_without_other_feature("matplotlib")
    ds = rtdose("HFS", shape=(1, 10, 10), pixel_values=samples)
    ds.DoseGridScaling = 1
    structure = _box_structure([_box_contour(300, (99, 129, -201, -181))])
    figure = dose.plt.figure()
    try:
        dose.create_dvh("box", structure, ds)
        line = figure.axes[0].lines[0]
        x, y = line.get_data()
        np.testing.assert_array_equal(x, thresholds)
        np.testing.assert_array_equal(y, volumes)
        # Evaluate the left-continuous step at and between the thresholds.
        for threshold in [0.0, 0.05, 2.0, 5.0, 10.0]:
            expected = sum(sample >= threshold for sample in samples)
            assert y[min(np.searchsorted(x, threshold), len(y) - 1)] == expected
    finally:
        dose.plt.close(figure)


@pytest.mark.pydicom
@pytest.mark.parametrize("orientation", sorted(STORAGE_ORDER))
@pytest.mark.parametrize("shape", [(4, 4, 4), (4, 3, 5)])
def test_irregular_reversed_voxel_values_by_physical_position(orientation, shape):
    # Address each stored voxel at its PS3.3 position, independently of
    # any assumption about which dimension maps to which patient axis.
    pixels = np.arange(np.prod(shape)).reshape(shape)
    ds = rtdose(
        orientation, shape=shape, slice_offsets=[0, -2, -3, -7], pixel_values=pixels
    )
    positions = voxel_positions(ds)
    for stored in [False, True]:
        grid = pymedphys.dicom.dose_grid(ds, storage_order=stored)
        samples = grid.sample(
            x=positions[..., 0], y=positions[..., 1], z=positions[..., 2]
        )
        np.testing.assert_array_equal(samples, pixels * DOSE_GRID_SCALING)


@pytest.mark.pydicom
def test_absolute_positions_preserve_every_sample_on_irregular_slices():
    ds = rtdose("HFS", slice_offsets=[300, 296, 295])
    positions = voxel_positions(ds)
    grid = pymedphys.dicom.dose_grid(ds)
    np.testing.assert_array_equal(grid.coords["z"], [295, 296, 300])
    sampled = grid.sample(x=positions[..., 0], y=positions[..., 1], z=positions[..., 2])
    np.testing.assert_array_equal(
        sampled, np.arange(60).reshape(3, 4, 5) * DOSE_GRID_SCALING
    )


@pytest.mark.pydicom
def test_zero_area_closed_contour_cannot_enclose_dose():
    contour = _box_contour(300, (105, 105, -201, -190))
    with pytest.raises(ValueError, match="non-zero area"):
        dose.get_dose_grid_structure_mask(
            "box", _box_structure([contour]), rtdose("HFS")
        )


@pytest.mark.pydicom
@pytest.mark.parametrize("orientation", sorted(STORAGE_ORDER))
@pytest.mark.parametrize("reverse_slices", [False, True])
def test_closed_polygon_includes_edges_and_vertices(orientation, reverse_slices):
    axes, pixels = _physical_grid()
    ds = _encode_grid(orientation, axes, pixels, reverse_slices)
    # x = 97, 100, 103, 106, 109 and y = -213, -211, -209, -207.
    # Include the 3 x 3 block on the first slice, with eight boundary
    # centres and one interior centre. Every centre has a distinct dose.
    vertices = [(100, -213), (106, -213), (106, -209), (100, -209)]
    expected = np.zeros_like(pixels)
    expected[0, :3, 1:4] = 1
    stored = _encode_grid(orientation, axes, expected, reverse_slices)
    for order in (vertices, vertices[::-1]):
        for start in range(4):
            contour = _box_contour(311, (100, 106, -213, -209))
            contour["ContourData"] = [
                value for x, y in order[start:] + order[:start] for value in (x, y, 311)
            ]
            structure = _box_structure([contour])
            mask = dose.get_dose_grid_structure_mask("box", structure, ds)
            np.testing.assert_array_equal(mask, stored.pixel_array.astype(bool))
            samples = dose.find_dose_within_structure("box", structure, ds)
            np.testing.assert_array_equal(
                np.sort(samples), np.sort(pixels[expected > 0]) * DOSE_GRID_SCALING
            )


@pytest.mark.pydicom
@pytest.mark.parametrize("reverse", [False, True])
def test_dvh_includes_boundary_centres_in_both_directions(reverse):
    _skip_without_other_feature("matplotlib")
    ds = rtdose("HFS", position=(7, -2, 11), shape=(1, 3, 4), pixel_spacing=(3, 2))
    ds.DoseGridScaling = 1
    contour = _box_contour(11, (7, 11, -2, 4))
    if reverse:
        contour["ContourData"] = (
            np.reshape(contour["ContourData"], (-1, 3))[::-1].ravel().tolist()
        )
    figure = dose.plt.figure()
    try:
        dose.create_dvh("box", _box_structure([contour]), ds)
        x, y = figure.axes[0].lines[0].get_data()
        # Pixel counts 0 through 11 in row order, excluding the last column.
        np.testing.assert_array_equal(x[1::2], [0, 1, 2, 4, 5, 6, 8, 9, 10])
        np.testing.assert_array_equal(y[1::2], np.arange(9, 0, -1) / 9 * 100)
    finally:
        dose.plt.close(figure)


@pytest.mark.pydicom
def test_polygon_boundary_is_stable_against_decimal_round_off():
    # -150.3 + 22.5 rounds to -127.80000000000001. The first two
    # columns are outside, the last is on x = -127.8.
    ds = rtdose(
        "HFS", position=(-150.3, 0, 1), shape=(1, 2, 3), pixel_spacing=(2, 11.25)
    )
    for left, hit in [(-127.8, True), (-127.799999, False)]:
        structure = _box_structure([_box_contour(1, (left, -124, -1, 1))])
        mask = dose.get_dose_grid_structure_mask("box", structure, ds)
        np.testing.assert_array_equal(
            mask, [[[False, False, hit], [False, False, False]]]
        )


@pytest.mark.pydicom
@pytest.mark.parametrize("reverse", [False, True])
def test_keyhole_channel_must_not_retrace_itself(reverse):
    # PS3.3 C.8.8.6.3. Join a 10 mm square to a 4 mm cavity at y = 5 mm.
    def keyhole(half_width):
        top, bottom = 5 + half_width, 5 - half_width
        vertices = [
            (0, 0),
            (10, 0),
            (10, 10),
            (0, 10),
            (0, top),
            (3, top),
            (3, 7),
            (7, 7),
            (7, 3),
            (3, 3),
            (3, bottom),
            (0, bottom),
        ]
        if reverse:
            vertices.reverse()
        return _box_structure([_polygon_contour(0, vertices)])

    shape = (1, 11, 13)
    ds = rtdose("HFS", position=(0, 0, 0), shape=shape, pixel_spacing=(1, 1))
    # Include both boundaries. Exclude the nine cavity centres and the
    # four centres along the open channel, including its two mouths.
    expected = np.zeros(shape, dtype=bool)
    expected[0, :, :11] = True
    expected[0, 4:7, 4:7] = False
    expected[0, 5, :4] = False
    actual = dose.get_dose_grid_structure_mask("box", keyhole(0.1), ds)
    np.testing.assert_array_equal(actual, expected)

    retraced = keyhole(0)
    for operation in (
        dose.get_dose_grid_structure_mask,
        dose.find_dose_within_structure,
        dose.create_dvh,
    ):
        with pytest.raises(ValueError, match="retraced"):
            operation("box", retraced, ds)


@pytest.mark.pydicom
def test_self_intersection_with_nonzero_signed_area_is_refused():
    contour = _box_contour(300, (0, 3, 0, 2))
    contour["ContourData"] = [0, 0, 300, 3, 2, 300, 0, 2, 300, 2, 0, 300]
    with pytest.raises(ValueError, match="simple"):
        dose.get_dose_grid_structure_mask(
            "box", _box_structure([contour]), rtdose("HFS")
        )
