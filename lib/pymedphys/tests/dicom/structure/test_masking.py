# Copyright (C) 2026 Matthew Jennings
# Copyright (C) 2026 Marchant Van der Walt
# Copyright (C) 2020 Cancer Care Associates

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

from decimal import Decimal

import pytest
from pymedphys._imports import numpy as np
from pymedphys._imports import pydicom
from pymedphys._imports import shapely

from pymedphys._dicom.coords import xyz_axes_from_dataset
from pymedphys._dicom.create import dicom_dataset_from_dict
from pymedphys._dicom.dose import (
    find_dose_within_structure,
    get_dose_grid_structure_mask,
)

from .._synthetic_rtdose import DOSE_GRID_SCALING, rtdose

# The structure mask is private and uses matplotlib, which no public DICOM
# function needs, so the dicom extra's CI job skips this file.
pytest.importorskip("matplotlib")


@pytest.mark.pydicom
def test_structure_dose_mask():
    dx = 0.1
    dy = 0.2

    x0 = -3
    y0 = -1

    epsilon = 0.001
    contour_name = "rectangle"

    x_grid = np.arange(x0, 2, dx)
    y_grid = np.arange(y0, 4, dy)

    yy, xx = np.meshgrid(y_grid, x_grid, indexing="ij")

    contour_x = [0, 0, 1, 1]
    contour_y = [0, 2, 2, 0]
    contour_z = [0, 1, 2]

    contour = np.vstack([contour_x, contour_y]).T

    eroded_mask = _shapely_based_masking_with_epsilon_buffer(xx, yy, contour, -epsilon)
    buffered_mask = _shapely_based_masking_with_epsilon_buffer(xx, yy, contour, epsilon)

    structure_dataset, dose_dataset = _convert_contours_to_dummy_dicom_files(
        x_grid, y_grid, contour_x, contour_y, contour_z, contour_name
    )

    x_dicom, y_dicom, z_dicom = xyz_axes_from_dataset(dose_dataset)

    assert np.allclose(x_dicom, x_grid)
    assert np.allclose(y_dicom, y_grid)
    assert np.allclose(z_dicom, contour_z)

    dicom_mask = get_dose_grid_structure_mask(
        contour_name, structure_dataset, dose_dataset
    )

    for i, _ in enumerate(contour_z):
        # Test if all points within the eroded mask are also within the dicom_mask
        logical_and_result = np.logical_and(eroded_mask, dicom_mask[i, :, :])
        assert np.array_equal(logical_and_result, eroded_mask)

        # Test if all points outside the buffered mask are also outside the dicom_mask
        not_buffered = np.logical_not(buffered_mask)
        not_dicom = np.logical_not(dicom_mask[i, :, :])
        logical_and_result = np.logical_and(not_buffered, not_dicom)
        assert np.array_equal(logical_and_result, not_buffered)


def _get_grid_spacing(array):
    dx = np.unique(np.round(np.diff(array), 4))
    assert dx.size == 1  # Changed from len(dx) to dx.size for numpy array

    return dx[0]  # Return scalar value instead of 0-d array


def _convert_contours_to_dummy_dicom_files(
    x_grid, y_grid, contour_x, contour_y, contour_z, contour_name
):
    x0 = x_grid[0]
    y0 = y_grid[0]

    dx = _get_grid_spacing(x_grid)
    dy = _get_grid_spacing(y_grid)

    contour_data = []

    for z in contour_z:
        concatenated_contours = []
        for x, y in zip(contour_x, contour_y):
            concatenated_contours.append(x)
            concatenated_contours.append(y)
            concatenated_contours.append(z)

        contour_data.append(concatenated_contours)

    structure_dataset = dicom_dataset_from_dict(
        {
            "StructureSetROISequence": [{"ROINumber": 1, "ROIName": contour_name}],
            "ROIContourSequence": [
                {
                    "ReferencedROINumber": 1,
                    "ContourSequence": [
                        {
                            "ContourData": coords,
                            "ContourGeometricType": "CLOSED_PLANAR",
                            "NumberOfContourPoints": len(coords) // 3,
                        }
                        for coords in contour_data
                    ],
                }
            ],
        }
    )

    # Here the dose grid is forced to align to the contour grid. This is
    # a special case, but as of yet this is the only case supported. In
    # the future, should "nearest neighbour" contour interpolation in
    # the z-axis be implemented, this test case will need to be adjusted
    # to have the dose grid not be aligned with the contour sequence.
    dose_dataset = dicom_dataset_from_dict(
        {
            "Columns": len(x_grid),
            "Rows": len(y_grid),
            # The order of PixelSpacing is Row, Column (dy, dx).
            # http://dicom.nema.org/medical/dicom/current/output/chtml/part03/sect_10.7.html#sect_10.7.1.3
            "PixelSpacing": [float(dy), float(dx)],  # Ensure scalar values
            "ImagePositionPatient": [
                float(x0),
                float(y0),
                float(contour_z[0]),
            ],  # Ensure scalar values
            "ImageOrientationPatient": [1, 0, 0, 0, 1, 0],  # HFS
            "GridFrameOffsetVector": [
                float(z) for z in contour_z
            ],  # Ensure scalar values
        }
    )

    return structure_dataset, dose_dataset


def _create_shapely_points(xx, yy):
    xx_flat, yy_flat = xx.ravel(), yy.ravel()
    points = shapely.geometry.MultiPoint(list(zip(xx_flat, yy_flat)))

    return points


def _shapely_based_masking_with_epsilon_buffer(xx, yy, contour, epsilon):
    shapely_points = _create_shapely_points(xx, yy)
    shapely_contour = shapely.geometry.Polygon(contour)
    with_buffer = shapely_contour.buffer(epsilon)

    points_within_contour = shapely_points.intersection(with_buffer)

    # Convert to boolean scalar
    within_result = points_within_contour.within(with_buffer)
    assert bool(within_result)  # Explicit conversion to bool

    mask = _loop_based_mask_approach(xx, yy, points_within_contour)

    return mask


def _loop_based_mask_approach(xx, yy, points_within_contour):
    mask = np.zeros_like(xx, dtype=bool)

    for point in points_within_contour.geoms:
        coord = point.coords.xy
        mask[np.logical_and(xx == coord[0], yy == coord[1])] = True

    return mask


@pytest.mark.pydicom
@pytest.mark.parametrize(
    "first_plane, descending",
    [("-150.3", False), ("-12.3", False), ("-12.3", True)],
    ids=["from -150.3 mm", "from -12.3 mm", "from -12.3 mm, decreasing offsets"],
)
def test_structure_mask_matches_contours_to_slices_despite_round_off(
    first_plane, descending
):
    planes = _planes(first_plane)
    dose_dataset = _dose_on_planes(planes, descending)
    structure_dataset = _column_structure(planes)
    # In binary, IPP z + offset misses the DS value of at least one plane, for
    # example -150.3 + 22.5 = -127.80000000000001 for the plane at -127.8.
    slice_planes = planes[::-1] if descending else planes
    assert any(
        float(slice_planes[0]) + float(plane - slice_planes[0]) != float(plane)
        for plane in slice_planes
    )
    expected = _expected_mask(descending)

    mask = get_dose_grid_structure_mask("columns", structure_dataset, dose_dataset)

    np.testing.assert_array_equal(mask, expected)
    np.testing.assert_array_equal(
        find_dose_within_structure("columns", structure_dataset, dose_dataset),
        dose_dataset.pixel_array[expected] * DOSE_GRID_SCALING,
    )


@pytest.mark.pydicom
@pytest.mark.parametrize("shift", ["0.000001", "-0.000001", "0.01", "-0.05", "0.11"])
def test_structure_mask_rejects_contours_off_every_dose_slice(shift):
    # Only round-off is matched. A contour displaced from its slice by more
    # than 1e-9 mm is rejected, not applied to the nearest slice.
    structure_dataset, dose_dataset = _with_shifted_contour(shift)

    with pytest.raises(ValueError, match="no gaps"):
        get_dose_grid_structure_mask("columns", structure_dataset, dose_dataset)


@pytest.mark.pydicom
@pytest.mark.parametrize("descending", [False, True])
def test_structure_mask_rejects_contour_halfway_between_slices(descending):
    # Slices at 0 and 0.015625 mm and a contour at 0.0078125 mm, all exactly
    # representable. Neither slice matches, whichever order the frames are in.
    planes = [Decimal("0"), Decimal("0.015625")]
    dose_dataset = _dose_on_planes(planes, descending)
    structure_dataset = _column_structure([Decimal("0.0078125")])

    with pytest.raises(ValueError, match="no gaps"):
        get_dose_grid_structure_mask("columns", structure_dataset, dose_dataset)


@pytest.mark.pydicom
def test_structure_mask_accepts_exactly_aligned_contours_in_decimal_mode():
    planes = [Decimal("0"), Decimal("2.5")]
    dose_dataset = _dose_on_planes(planes)
    previous = pydicom.config.use_DS_decimal
    pydicom.config.DS_decimal(True)
    try:
        structure_dataset = _column_structure(planes)
        mask = get_dose_grid_structure_mask("columns", structure_dataset, dose_dataset)
        doses = find_dose_within_structure("columns", structure_dataset, dose_dataset)
    finally:
        pydicom.config.DS_decimal(previous)

    expected = _expected_mask()[:2]
    np.testing.assert_array_equal(mask, expected)
    np.testing.assert_array_equal(
        doses, dose_dataset.pixel_array[expected] * DOSE_GRID_SCALING
    )


@pytest.mark.pydicom
def test_structure_mask_rejects_non_consecutive_slices():
    planes = _planes("-150.3")
    dose_dataset = _dose_on_planes(planes)
    structure_dataset = _column_structure([planes[2], planes[4]])

    with pytest.raises(ValueError, match="no gaps"):
        get_dose_grid_structure_mask("columns", structure_dataset, dose_dataset)


def _planes(first):
    """Ten contour planes 2.5 mm apart, in mm, ascending from ``first``."""
    return [Decimal(first) + Decimal("2.5") * k for k in range(10)]


def _dose_on_planes(planes, descending=False):
    """An HFS RT Dose with a slice on each plane, its geometry in DS strings.

    Slice k lies at IPP z + offset k (PS3.3 C.7.6.2.1.1, with n = +z). With
    ``descending``, IPP lies on the highest plane and the offsets decrease.
    The 11 x 11 voxels per slice are 2 mm apart, from x, y = -10 mm to 10 mm.
    """
    slice_planes = planes[::-1] if descending else planes
    return rtdose(
        "HFS",
        position=("-10", "-10", str(slice_planes[0])),
        shape=(len(planes), 11, 11),
        pixel_spacing=("2", "2"),
        slice_offsets=[str(plane - slice_planes[0]) for plane in slice_planes],
    )


def _column_structure(planes):
    """A structure whose contour on plane m contains only column m.

    Column m lies at x = -10 + 2m mm, and rows 3 to 7 at y = -4 mm to 4 mm.
    Each rectangle's edges lie halfway between voxel centres. A contour
    applied to the wrong slice therefore changes the mask.
    """
    contours = []
    for m, z in enumerate(planes):
        x = -10 + 2 * m
        corners = ((x - 1, -5), (x + 1, -5), (x + 1, 5), (x - 1, 5))
        contours.append(
            {
                "ContourData": [str(value) for xy in corners for value in (*xy, z)],
                "ContourGeometricType": "CLOSED_PLANAR",
                "NumberOfContourPoints": len(corners),
            }
        )
    return dicom_dataset_from_dict(
        {
            "StructureSetROISequence": [{"ROINumber": 1, "ROIName": "columns"}],
            "ROIContourSequence": [
                {"ReferencedROINumber": 1, "ContourSequence": contours}
            ],
        }
    )


def _expected_mask(descending=False):
    """Rows 3 to 7 of column m on the slice that lies on plane m."""
    mask = np.zeros((10, 11, 11), dtype=bool)
    for m in range(10):
        mask[9 - m if descending else m, 3:8, m] = True
    return mask


def _with_shifted_contour(shift):
    """Move the contour on the slice at -140.3 mm by ``shift`` mm."""
    planes = _planes("-150.3")
    dose_dataset = _dose_on_planes(planes)
    planes[4] += Decimal(shift)
    return _column_structure(planes), dose_dataset


@pytest.mark.pydicom
@pytest.mark.parametrize("descending", [False, True])
def test_within_round_off_of_two_slices_is_ambiguous(descending):
    planes = [Decimal("0"), Decimal("0.0000000008")]
    dose = _dose_on_planes(planes, descending)
    # Even an exact hit on one plane is also within round-off of the other.
    for plane in planes:
        with pytest.raises(ValueError, match="exactly one dose slice"):
            get_dose_grid_structure_mask("columns", _column_structure([plane]), dose)


@pytest.mark.pydicom
def test_distinct_contours_matching_one_slice_are_rejected():
    planes = [Decimal("0"), Decimal("1")]
    dose = _dose_on_planes(planes)
    structure = _column_structure([Decimal("0"), Decimal("0.0000000005")])
    with pytest.raises(ValueError, match="one contour per slice"):
        get_dose_grid_structure_mask("columns", structure, dose)


@pytest.mark.pydicom
def test_many_contour_planes_match_in_reverse_storage_order():
    from pymedphys._dicom.dose import _contour_slices

    # The plane matcher needs only the first z of each validated polygon.
    positions = np.arange(4096, dtype=float)
    polygons = np.zeros((len(positions), 3, 3))
    polygons[:, :, 2] = positions[:, None]
    assert _contour_slices(polygons, positions[::-1]) == list(reversed(range(4096)))
