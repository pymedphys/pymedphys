# Copyright (C) 2025-2026 Matthew Jennings
# Copyright (C) 2026 Marchant Van der Walt
# Copyright (C) 2016-2021 Matthew Jennings and Simon Biggs

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""A DICOM RT Dose toolbox"""

import copy
from typing import Self

from pymedphys._imports import plt, pydicom, shapely
from pymedphys._imports import numpy as np

from pymedphys._coordinate_systems.transforms import DICOM_PATIENT
from pymedphys._grid.grid import Grid, _real_number
from pymedphys._grid.operations import _position
from pymedphys._grid.rearrangement import Rearrangement

from . import dose_sum, orientation
from .coords import (
    _NUMERICAL_TOLERANCE_MM,
    _DoseGridGeometry,
    coords_from_xyz_axes,
)
from .dose_io import (
    _code_identity,
    _dose_metadata,
    _is_gray_unit,
    _DoseCode,
    _DoseMetadata,
    dose_from_dataset,
)
from .rtplan import get_surface_entry_point_with_fallback
from .structure.contours import get_contour_data

# Existing callers import the summation helper from this module.
sum_doses_in_datasets = dose_sum.sum_doses_in_datasets


def _patient_dose_arrays(dataset, *, storage_order=False, as_float=False):
    """Read writable, contiguous dose samples and coordinates in patient order."""
    geometry = _DoseGridGeometry.from_dataset(dataset)
    x, y, z = geometry.dicom_axes()
    dose = dose_from_dataset(dataset, as_float=as_float)
    geometry.check_pixel_shape(dose)
    # pydicom drops the slice dimension of a single-slice pixel array.
    slices = geometry.local_axes[2].size
    dose = dose.reshape(slices, int(dataset.Rows), int(dataset.Columns))

    if storage_order:
        # The geometry gives the pixel dimension corresponding to each
        # patient direction. Name the raw dimensions without moving voxels.
        names = sorted(
            zip(
                geometry.xyz_to_pixel_dimensions,
                ("x", "y", "z"),
                (x, y, z),
                strict=True,
            )
        )
        return {name: points for _, name, points in names}, dose

    # Map pixel dimensions (slice, row, column) onto patient (z, y, x).
    dose = np.transpose(dose, geometry.xyz_to_pixel_dimensions[::-1])

    coords = {"z": z, "y": y, "x": x}
    for dimension, (name, points) in enumerate(coords.items()):
        if points[0] > points[-1]:
            points = points[::-1]
            dose = np.flip(dose, axis=dimension)
        coords[name] = np.ascontiguousarray(points)

    return coords, np.ascontiguousarray(dose)


def zyx_and_dose_from_dataset(dataset):
    """Return writable coordinates and dose arrays from a DICOM RT Dose.

    Parameters
    ----------
    dataset : pydicom.dataset.Dataset
        An RT Dose dataset supported by :func:`pymedphys.dicom.dose_grid`.

    Returns
    -------
    coords : tuple of numpy.ndarray
        Ascending patient coordinates in mm, ordered as ``(z, y, x)``.
    dose : numpy.ndarray
        Scaled dose indexed by ``[i_z, i_y, i_x]``. See
        :func:`pymedphys.dicom.dose_grid` for the mapping from stored pixels.

    Notes
    -----
    Use :func:`pymedphys.dicom.dose_grid` to keep these arrays together and
    access coordinates by name. This tuple interface remains available for
    code that modifies the arrays in place.
    """
    coords, values = _patient_dose_arrays(dataset)
    return (coords["z"], coords["y"], coords["x"]), values


class DoseGrid(Grid):
    """Scaled RT Dose with its interpretation from DICOM PS3.3 C.8.8.3.

    Created by :func:`pymedphys.dicom.dose_grid`. Selections, interpolation
    and layout changes preserve these read-only attributes. Missing or empty terms
    are None. Replacing the values produces a plain :class:`pymedphys.Grid`.

    Attributes
    ----------
    dose_units : str or None
        Dose Units, e.g. GY or RELATIVE. Relative values keep their scale.
    dose_type : str or None
        Dose Type, e.g. PHYSICAL, EFFECTIVE or ERROR. ERROR denotes the
        difference between desired and planned dose.
    summation_type : str or None
        Dose Summation Type, e.g. PLAN, FRACTION or BEAM.
    dose_units_code, dose_type_code, dose_intent_code : named tuple or None
        A supplied code with value, scheme, version and meaning.
    dose_type_modifiers : tuple
        Modifier codes in the interpreted type item, in source order.
    normalisation_dose : float or None
        Reference mapped to 1.0 by ``relative_to``. None for imported doses,
        even when their units are RELATIVE.
    normalisation_units : str or None
        Units of the reference before normalisation.
    normalisation_units_code : named tuple or None
        Original unit code, if provided for the reference.
    """

    __slots__ = ("_metadata",)
    _metadata: _DoseMetadata

    def __init__(self, dataset, *, storage_order: bool = False):
        if not isinstance(storage_order, (bool, np.bool_)):
            raise TypeError("storage_order must be a Boolean.")
        # Slice before copying to avoid copying the cached decoded pixel array.
        # The slice preserves the original encoding but omits the file meta.
        snapshot = copy.deepcopy(dataset[:])
        if hasattr(dataset, "file_meta"):
            snapshot.file_meta = copy.deepcopy(dataset.file_meta)
        metadata = _dose_metadata(snapshot)
        # Scale in float64 before any object-array multiplication can
        # round DSdecimal values to a caller's decimal precision. The
        # writable tuple reader retains its Decimal return type.
        coords, values = _patient_dose_arrays(
            snapshot, storage_order=storage_order, as_float=True
        )
        super().__init__(values, coords, coordinate_system=DICOM_PATIENT)
        self.__setstate__(metadata)

    @property
    def dose_units(self) -> str | None:
        return self._metadata.units

    @property
    def dose_type(self) -> str | None:
        return self._metadata.kind

    @property
    def summation_type(self) -> str | None:
        return self._metadata.summation

    @property
    def dose_units_code(self) -> _DoseCode | None:
        return self._metadata.units_code

    @property
    def dose_type_code(self) -> _DoseCode | None:
        return self._metadata.type_code

    @property
    def dose_type_modifiers(self) -> tuple[_DoseCode, ...]:
        return self._metadata.modifiers

    @property
    def dose_intent_code(self) -> _DoseCode | None:
        return self._metadata.intent

    @property
    def normalisation_dose(self) -> float | None:
        return self._metadata.normalisation_dose

    @property
    def normalisation_units(self) -> str | None:
        return self._metadata.normalisation_units

    @property
    def normalisation_units_code(self) -> _DoseCode | None:
        return self._metadata.normalisation_units_code

    def relative_to(self, reference: float) -> Self:
        """Express dose as a fraction of an explicit reference dose.

        Parameters
        ----------
        reference : float
            Positive finite dose in the source units. For example, a
            reference of 70 Gy maps 35 Gy to 0.5 and 70 Gy to 1.0.

        Returns
        -------
        DoseGrid
            A new grid with RELATIVE units, the original dose type and
            summation type, and the reference and its units recorded.
            Signed differences retain their sign. Values may exceed one.

        Raises
        ------
        TypeError
            If the reference is not a real number.
        ValueError
            If the reference is non-positive or outside the finite float64
            range, or the input is already relative or lacks known units.
        """
        amount = _real_number(reference, "reference")
        if amount <= 0:
            raise ValueError("The reference dose must be positive.")
        if self.dose_units == "RELATIVE":
            raise ValueError("Cannot normalise dose with DoseUnits RELATIVE again.")
        if self.dose_units != "GY" and not (
            self.dose_units == "CODED" and self.dose_units_code is not None
        ):
            raise ValueError("Expected DoseUnits GY or CODED with a unit code.")
        metadata = self._metadata._replace(
            units="RELATIVE",
            units_code=None,
            normalisation_dose=amount,
            normalisation_units=self.dose_units,
            normalisation_units_code=self.dose_units_code,
        )
        result = self._from_parts(
            values=np.asarray(self.values / amount),
            coords=self.coords,
            fixed_coords=self.fixed_coords,
            coordinate_system=self.coordinate_system,
        )
        result.__setstate__(metadata)
        return result

    def _interpolated(self, values, coords, fixed) -> Self:
        derived = self._from_parts(
            values=values,
            coords=coords,
            fixed_coords=fixed,
            coordinate_system=self.coordinate_system,
        )
        derived.__setstate__(self._metadata)
        return derived

    def _derive(self, rearrangement: Rearrangement) -> Self:
        derived = super()._derive(rearrangement)
        derived.__setstate__(self._metadata)
        return derived

    def __reduce__(self):
        return (*super().__reduce__(), self._metadata)

    def __setstate__(self, metadata: _DoseMetadata) -> None:
        object.__setattr__(self, "_metadata", metadata)


def dose_grid(dataset, *, storage_order: bool = False) -> DoseGrid:
    """Read scaled RT Dose values with named DICOM patient coordinates.

    Parameters
    ----------
    dataset : pydicom.dataset.Dataset
        An RT Dose in one of the eight transverse cardinal orientations
        (head or feet first, supine, prone or decubitus left or right).
    storage_order : bool, optional
        Keep slice, row and column order and the original coordinate
        directions. Defaults to ascending z, y and x. Use this option to
        align a result with the pixel array before writing it back.

    Returns
    -------
    pymedphys.dicom.DoseGrid
        Read-only dose values with dimensions ``("z", "y", "x")`` by default with coordinates
        in mm. A single slice keeps a z dimension of length one.
        Use ``grid.coords["x"]`` to read a coordinate vector and
        ``grid.values.copy()`` to obtain an editable dose array.

    Raises
    ------
    TypeError
        If storage_order is not a Boolean.
    ValueError
        If geometry or dose metadata is malformed, the orientation is
        unsupported, or the transfer syntax is Big Endian.

    Notes
    -----
    Keep the dataset stable while its elements are copied. If another
    thread can modify it, synchronise access during construction.
    Direction cosines within 1e-4 of a supported cardinal orientation are
    snapped to it. The positional effect grows with the grid extent.
    Rows and columns swap for decubitus orientations, and each descending
    dimension is reversed together with its coordinates. For head first
    supine, increasing slice offsets preserve the storage layout and
    decreasing offsets reverse the slices. No dose is resampled.

    A gamma array on this reference has the grid's layout. To recover
    pixel order use ``stored = dose_grid(dataset, storage_order=True)``
    and then ``result.reorder_like(stored).values``.
    DoseGridScaling is applied in the dataset's dose units. Before comparing
    doses, check the units and establish a common physical frame, applying
    any required registration. See DICOM PS3.3 C.8.8.3 for the definitions
    of dose units, dose type and summation type. No normalisation is inferred.
    """
    return DoseGrid(dataset, storage_order=storage_order)


def _reference_quantity(grid: DoseGrid) -> tuple[str | None, object]:
    """Recognise common scales of gray only after division in each source unit."""
    code = grid.normalisation_units_code
    if _is_gray_unit(code):
        return "GY", None
    return grid.normalisation_units, _code_identity(code)


def check_dose_compatibility(reference: DoseGrid, evaluation: DoseGrid) -> None:
    """Fail before comparing incompatible RT Dose quantities (PS3.3 C.8.8.3)."""
    # These identifiers are internal to the grid and survive relative_to.
    if reference._metadata.schemes != evaluation._metadata.schemes:  # pylint: disable=protected-access
        raise ValueError("Gamma requires matching RT Dose coding scheme identities.")
    for name, term, other, code, other_code in (
        (
            "DoseUnits",
            reference.dose_units,
            evaluation.dose_units,
            reference.dose_units_code,
            evaluation.dose_units_code,
        ),
        (
            "DoseType",
            reference.dose_type,
            evaluation.dose_type,
            reference.dose_type_code,
            evaluation.dose_type_code,
        ),
    ):
        if term is None or term != other:
            raise ValueError(f"Gamma requires matching RT Dose {name} on both grids.")
        if _code_identity(code) == _code_identity(other_code):
            continue
        # An omitted optional code need not obscure the unit or quantity
        # already declared by an ordinary dose. A coded relative scale,
        # such as percent, has no such equivalence to an unknown scale.
        supplied = code or other_code
        if supplied and (code is None or other_code is None):
            if term == "GY":
                continue  # The reader has verified the UCUM Gy declaration.
            if term in ("PHYSICAL", "EFFECTIVE", "ERROR") and (
                supplied.scheme,
                supplied.value,
            ) == ("DCM", "131400"):
                continue
        raise ValueError(f"Gamma requires matching RT Dose {name} codes.")
    if (reference.normalisation_dose is None) != (
        evaluation.normalisation_dose is None
    ):
        raise ValueError(
            "Gamma cannot mix imported relative dose of unknown scale with "
            "dose explicitly normalised to 1.0."
        )
    if _reference_quantity(reference) != _reference_quantity(evaluation):
        raise ValueError("Gamma requires compatible source units for relative dose.")
    if {_code_identity(c) for c in reference.dose_type_modifiers} != {
        _code_identity(c) for c in evaluation.dose_type_modifiers
    }:
        raise ValueError("Gamma requires matching RT Dose type modifiers.")


def _dose_positions(name, vector):
    """Check a vector before broadcasting or applying a physical offset."""
    # Slicing a MultiValue can leave DSdecimal entries in a list. Convert
    # just those entries so masks and Boolean flags remain visible.
    if isinstance(vector, pydicom.multival.MultiValue) or type(vector) in (list, tuple):
        vector = [
            float(item) if isinstance(item, pydicom.valuerep.DSdecimal) else item
            for item in vector
        ]
    elif isinstance(vector, range):
        vector = list(vector)

    positions = _position(name, vector)
    if positions.ndim != 1:
        raise ValueError(f"Supply a one-dimensional vector of {name} positions.")
    return positions


def dicom_dose_interpolate(interp_coords, dicom_dose_dataset):
    """Interpolate dose at every combination of three coordinate vectors.

    Parameters
    ----------
    interp_coords : tuple of array_like
        One-dimensional patient coordinates in mm, ordered as ``(z, y, x)``.
    dicom_dose_dataset : pydicom.dataset.Dataset
        An RT Dose dataset supported by :func:`pymedphys.dicom.dose_grid`.

    Returns
    -------
    numpy.ndarray
        Dose indexed ``[z, y, x]`` of shape ``(len(z), len(y), len(x))``.

    Raises
    ------
    ValueError
        If a coordinate is outside the dose grid or a vector is invalid.
    TypeError
        If a coordinate vector contains Boolean or non-real positions.
    """
    grid = dose_grid(dicom_dose_dataset)
    vectors = [
        _dose_positions(name, vector)
        for name, vector in zip(("z", "y", "x"), interp_coords, strict=True)
    ]
    z, y, x = np.ix_(*vectors)
    return grid.sample(z=z, y=y, x=x)


def _sampling_surface(dose_dataset, plan_dataset):
    """Require consistent identifiers before using the plan's coordinates."""
    for key in ("FrameOfReferenceUID", "PatientID", "IssuerOfPatientID"):
        dose_id, plan_id = dose_dataset.get(key), plan_dataset.get(key)
        if dose_id and plan_id and dose_id != plan_id:
            raise ValueError(f"The RT Dose and RT Plan have conflicting {key} values.")

    orientation.require_dicom_patient_position(dose_dataset, "HFS")
    return get_surface_entry_point_with_fallback(plan_dataset)


def depth_dose(depths, dose_dataset, plan_dataset):
    """Interpolates dose for defined depths within a DICOM dose dataset.

    Since the DICOM dose dataset is in CT coordinates the corresponding
    DICOM plan is also required in order to calculate the conversion
    between CT coordinate space and depth.

    Depth runs along positive patient y. Verify head-first supine (HFS)
    geometry, a common physical frame, and a shared treatment entrance.
    The gantry angle, gantry pitch, table pitch, and table roll must stay
    at zero. Verify any omitted tilt settings independently. Setup beams
    are ignored. Supply distances in mm.

    Parameters
    ----------
    depths : numpy.ndarray
        An array of depths to interpolate within the DICOM dose file. 0 is
        defined as the surface of the phantom using either the
        ``SurfaceEntryPoint`` parameter or a combination of
        ``SourceAxisDistance``, ``SourceToSurfaceDistance``, and
        ``IsocenterPosition``.
    dose_dataset : pydicom.dataset.Dataset
        The RT DICOM dose dataset to be interpolated
    plan_dataset : pydicom.dataset.Dataset
        The RT DICOM plan used to extract surface parameters and verify gantry
        angle 0 beams are used.

    Returns
    -------
    numpy.ndarray
        Scaled dose in the requested order, including repeated positions.
        A single position gives a zero-dimensional array.

    Raises
    ------
    ValueError
        If the position vector has the wrong rank, a point is outside the
        grid, the patient or frame identifiers conflict, or the orientation
        or gantry angle is unsupported.
    TypeError
        If a position is a Boolean, masked, or non-real value.
    """
    surface = _sampling_surface(dose_dataset, plan_dataset)
    y = surface.y + _dose_positions("depth", depths)
    return np.squeeze(dose_grid(dose_dataset).sample(x=surface.x, y=y, z=surface.z))


def profile(displacements, depth, direction, dose_dataset, plan_dataset):
    """Interpolates dose for cardinal angle horizontal profiles within a
    DICOM dose dataset.

    Since the DICOM dose dataset is in CT coordinates the corresponding
    DICOM plan is also required in order to calculate the conversion
    between CT coordinate space and depth and horizontal displacement.

    As for :func:`pymedphys.dicom.depth_dose`, verify head-first supine
    geometry, a common physical frame, and a shared treatment entrance.
    The gantry angle, gantry pitch, table pitch, and table roll must stay
    at zero. Setup beams are ignored. Depth runs along positive patient y.
    Supply distances in mm.

    Parameters
    ----------
    displacements : numpy.ndarray
        An array of displacements to interpolate within the DICOM dose
        file. 0 is defined in the DICOM z or x directions based either
        upon the ``SurfaceEntryPoint`` or the ``IsocenterPosition``
        depending on what is available within the DICOM plan file.
    depth : float
        The depth at which to interpolate within the DICOM dose file. 0 is
        defined as the surface of the phantom using either the
        ``SurfaceEntryPoint`` parameter or a combination of
        ``SourceAxisDistance``, ``SourceToSurfaceDistance``, and
        ``IsocenterPosition``.
    direction : str, one of ('inplane', 'inline', 'crossplane', 'crossline')
        Corresponds to the axis upon which to apply the displacements.
         - 'inplane' or 'inline' converts to DICOM z direction
         - 'crossplane' or 'crossline' converts to DICOM x direction
    dose_dataset : pydicom.dataset.Dataset
        The RT DICOM dose dataset to be interpolated
    plan_dataset : pydicom.dataset.Dataset
        The RT DICOM plan used to extract surface and isocentre
        parameters and verify gantry angle 0 beams are used.

    Returns
    -------
    numpy.ndarray
        Scaled dose in the requested order, including repeated positions.
        A single position gives a zero-dimensional array.

    Raises
    ------
    ValueError
        If the position vector has the wrong rank, a point is outside the
        grid, the patient or frame identifiers conflict, or the orientation
        or gantry angle is unsupported.
    TypeError
        If a position is a Boolean, masked, or non-real value.
    """

    surface = _sampling_surface(dose_dataset, plan_dataset)
    y = surface.y + _dose_positions("depth", [depth])[0]
    offsets = _dose_positions("displacement", displacements)

    if direction in ("inplane", "inline"):
        x, z = surface.x, surface.z + offsets
    elif direction in ("crossplane", "crossline"):
        x, z = surface.x + offsets, surface.z
    else:
        raise ValueError(
            "Expected direction to be equal to one of "
            "'inplane', 'inline', 'crossplane', or 'crossline'"
        )

    return np.squeeze(dose_grid(dose_dataset).sample(x=x, y=y, z=z))


def _closed_contours(structure_name, structure_dataset, dose_dataset):
    """Select one ROI and validate the contour metadata before rasterising."""
    regions = [
        roi
        for roi in structure_dataset.StructureSetROISequence
        if roi.ROIName == structure_name
    ]
    if not regions:
        raise ValueError("Structure name not found (case sensitive).")
    if len(regions) > 1:
        raise ValueError("The structure name matches more than one ROI.")
    region = regions[0]
    if (
        sum(
            roi.ROINumber == region.ROINumber
            for roi in structure_dataset.StructureSetROISequence
        )
        != 1
    ):
        raise ValueError("The selected ROI number is ambiguous.")
    # An RT Structure Set can contain ROIs in different frames.
    roi_frame = region.get("ReferencedFrameOfReferenceUID")
    dose_frame = dose_dataset.get("FrameOfReferenceUID")
    if roi_frame and dose_frame and roi_frame != dose_frame:
        raise ValueError("The structure and dose have different frames of reference.")

    items = [
        item
        for item in structure_dataset.get("ROIContourSequence", [])
        if item.ReferencedROINumber == region.ROINumber
    ]
    if len(items) > 1:
        raise ValueError("More than one contour sequence references the ROI.")
    if not items or not items[0].get("ContourSequence"):
        raise ValueError("The structure has no contours.")

    polygons = []
    for contour in items[0].ContourSequence:
        # Only explicitly closed polygons define a region (PS3.3 C.8.8.6.1).
        # Connecting the ends of an open path would invent a volume.
        if contour.get("ContourGeometricType") != "CLOSED_PLANAR":
            raise ValueError(
                "Only explicitly declared CLOSED_PLANAR contours are supported."
            )
        count = contour.get("NumberOfContourPoints")
        if "ContourData" not in contour:
            raise ValueError("The contour has no ContourData.")
        data = np.asarray(get_contour_data(contour), dtype=float)
        if count is None or count < 3 or data.size != 3 * count:
            raise ValueError(
                "NumberOfContourPoints must match at least three triplets."
            )
        vertices = data.reshape(-1, 3)
        if not np.isfinite(vertices).all():
            raise ValueError("Expected finite contour coordinates.")
        if not np.all(vertices[:, 2] == vertices[0, 2]):
            raise ValueError("Only one z value per contour supported")
        polygons.append(vertices)
    return polygons


def _contour_slices(polygons, z_dose):
    """Map polygons in any order to unique, consecutive stored slices."""
    # IPP + offset and the DS of the same position can round differently.
    # For example -150.3 + 22.5 gives -127.80000000000001 mm.
    order = np.argsort(z_dose)
    sorted_z = z_dose[order]
    indices = []
    for polygon in polygons:
        plane = polygon[0, 2]
        i = int(np.searchsorted(sorted_z, plane))
        # Check two neighbours on each side. If even one more slice
        # qualifies on either side the match is ambiguous. This avoids
        # allocating a distance matrix of all contours by all slices.
        nearby = order[max(i - 2, 0) : i + 2]
        matches = nearby[np.abs(z_dose[nearby] - plane) <= _NUMERICAL_TOLERANCE_MM]
        if matches.size != 1:
            raise ValueError(
                "Each contour must match exactly one dose slice with no gaps."
            )
        indices.append(int(matches[0]))
    if len(set(indices)) != len(indices):
        raise ValueError("Only one contour per slice is currently supported.")
    if max(indices) - min(indices) != len(indices) - 1:
        raise ValueError("The contour slices must be consecutive with no gaps.")
    return indices


def _polygon_mask(vertices, xx, yy):
    """Include interior and boundary centres in the original pixel layout."""
    polygon = shapely.geometry.Polygon(vertices[:, :2])
    if polygon.area == 0:
        raise ValueError("The contour must enclose a non-zero area.")
    if not polygon.is_valid:
        raise ValueError("The contour must be a simple polygon without crossings.")

    # Distance to a closed polygon is zero inside and on its boundary.
    # Recover coincident centres where IPP + index * spacing rounds just
    # outside the polygon. Use the same numerical allowance as z matching.
    tol = _NUMERICAL_TOLERANCE_MM
    left, bottom, right, top = polygon.bounds
    candidates = (
        (xx >= left - tol)
        & (xx <= right + tol)
        & (yy >= bottom - tol)
        & (yy <= top + tol)
    )
    x, y = xx[candidates], yy[candidates]
    if getattr(shapely, "geos_version", ()) >= (3, 10):
        shapely.prepare(polygon)
        inside = shapely.dwithin(polygon, shapely.points(x, y), tol)
    else:
        # Shapely 1.x and GEOS before 3.10 lack vectorised dwithin.
        inside = np.fromiter(
            (
                polygon.distance(shapely.geometry.Point(a, b)) <= tol
                for a, b in zip(x, y, strict=True)
            ),
            dtype=bool,
        )
    mask = np.zeros_like(candidates)
    mask[candidates] = inside
    return mask


def get_dose_grid_structure_mask(
    structure_name: str,
    structure_dataset: "pydicom.Dataset",
    dose_dataset: "pydicom.Dataset",
):
    """Determines the 3D boolean mask defining whether or not a grid
    point is inside or outside of a defined structure.

    Each contour must be an explicitly declared CLOSED_PLANAR polygon on
    exactly one transverse dose slice. Positions within 1e-9 mm agree for
    round-off. Matching must give one contour per consecutive slice, in any
    order. Include voxel centres inside the polygon or on an edge or
    vertex, with the same 1e-9 mm numerical allowance. There is no
    interpolation between contours. Points, open paths, self-intersections,
    XOR contours, and mixtures are unsupported.

    Parameters
    ----------
    structure_name
        The name of the structure for which the mask is to be created
    structure_dataset : pydicom.Dataset
        RT Structure Set in the same physical frame as the dose. Conflicting
        identifiers for the selected ROI and dose are rejected. Check
        registration independently, including when identifiers are absent.
    dose_dataset : pydicom.Dataset
        An RT Dose DICOM object from which the grid mask coordinates are
        determined.

    Returns
    -------
    mask : numpy.ndarray of bool
        Indexed ``mask[slice, row, column]`` like the dose dataset's pixel
        array in every supported orientation, including decubitus grids,
        whose rows run along x.

    Raises
    ------
    ValueError
        If an unsupported contour is provided or the dose grid does not
        align with the structure planes.

    """
    polygons = _closed_contours(structure_name, structure_dataset, dose_dataset)
    geometry = _DoseGridGeometry.from_dataset(dose_dataset)
    x_dose, y_dose, z_dose = geometry.dicom_axes()
    indices = _contour_slices(polygons, z_dose)

    # Supported orientations are transverse, so x and y vary only within a
    # slice. The first slice gives the patient x and y of each (row, column).
    xx, yy, _ = coords_from_xyz_axes(
        (x_dose, y_dose, z_dose[:1]), geometry.xyz_to_pixel_dimensions
    )[:, 0]
    rows, columns = xx.shape

    mask = np.zeros((len(z_dose), rows, columns), dtype=bool)
    for polygon, index in zip(polygons, indices, strict=True):
        mask[index] = _polygon_mask(polygon, xx, yy)

    return mask


def find_dose_within_structure(structure_name, structure_dataset, dose_dataset):
    """Select scaled samples in stored pixel order, retaining decimal values."""
    mask = get_dose_grid_structure_mask(structure_name, structure_dataset, dose_dataset)
    # Keep the original numeric representation for callers using DSdecimal.
    _, values = _patient_dose_arrays(dose_dataset, storage_order=True)
    return values[mask]


def create_dvh(structure, structure_dataset, dose_dataset):
    """Plot the relative volume receiving at least each dose on a uniform grid.

    The upper end of each drop includes all samples at that dose in Gy.
    The lower end counts only samples strictly above it.

    The structure and dose must be in the same physical frame. Check
    registration before calling. Each selected sample represents one
    equal volume. There is no contour interpolation, partial-volume
    weighting, or correction for the thickness of the end slices.
    """
    scaling = dose_dataset.get("DoseGridScaling")
    if scaling is None or not np.isfinite(float(scaling)) or float(scaling) <= 0:
        raise ValueError("The DVH needs positive, finite DoseGridScaling.")
    stored = dose_grid(dose_dataset, storage_order=True)
    if stored.dose_units != "GY" or stored.dose_type not in ("PHYSICAL", "EFFECTIVE"):
        raise ValueError("The DVH needs physical or effective dose in Gy.")

    # In-plane PixelSpacing is constant. The slice offsets can vary even
    # when the volume appears to be a regular array.
    steps = np.abs(np.diff(stored.coords["z"]))
    if steps.size and not np.allclose(
        steps, steps[0], rtol=0, atol=_NUMERICAL_TOLERANCE_MM
    ):
        raise ValueError("Counting voxels for a DVH requires equal slice spacing.")

    mask = get_dose_grid_structure_mask(structure, structure_dataset, dose_dataset)
    structure_dose_values = stored.values[mask]
    if not structure_dose_values.size:
        raise ValueError("The structure contains no dose grid centres.")
    if not np.all(np.isfinite(structure_dose_values)) or np.any(
        structure_dose_values < 0
    ):
        raise ValueError("The DVH needs finite, non-negative dose values.")
    thresholds, counts = np.unique(structure_dose_values, return_counts=True)
    # Relative volume is proportional to the number of equal-volume cells.
    # Plot both ends of each vertical step, including the final drop to zero.
    inclusive = counts[::-1].cumsum()[::-1] / structure_dose_values.size * 100
    x = np.append(0, np.repeat(thresholds, 2))
    y = np.append(np.repeat(inclusive, 2), 0)
    plt.plot(x, y, label=structure)
    plt.title("DVH")
    plt.xlabel("Dose (Gy)")
    plt.ylabel("Relative Volume (%)")
