# Copyright (C) 2025-2026 Matthew Jennings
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
from typing import NamedTuple, Self, Sequence

from pymedphys._imports import matplotlib, plt, pydicom
from pymedphys._imports import numpy as np

from pymedphys._coordinate_systems.transforms import DICOM_PATIENT
from pymedphys._grid.grid import Grid, _real_number
from pymedphys._grid.operations import _position
from pymedphys._grid.rearrangement import Rearrangement

from . import orientation
from .compat import ensure_transfer_syntax
from .coords import (
    _COORDINATE_ACCEPTANCE_TOLERANCE_MM,
    _NUMERICAL_TOLERANCE_MM,
    _DoseGridGeometry,
    coords_from_xyz_axes,
    coords_in_datasets_are_equal,
)
from .header import patient_ids_in_datasets_are_equal
from .rtplan import get_surface_entry_point_with_fallback, require_gantries_be_zero
from .structure import pull_structure

# pylint: disable=C0103


def _patient_dose_arrays(dataset, *, storage_order=False):
    """Read writable, contiguous dose samples and coordinates in patient order."""
    geometry = _DoseGridGeometry.from_dataset(dataset)
    x, y, z = geometry.dicom_axes()
    dose = dose_from_dataset(dataset)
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


def dose_from_dataset(ds):
    r"""Extract the dose grid from a DICOM RT Dose file."""
    ensure_transfer_syntax(ds)
    return ds.pixel_array * ds.DoseGridScaling


class _DoseCode(NamedTuple):
    """An immutable DICOM code, independent of the source dataset."""

    value: str
    scheme: str | None
    version: str | None
    meaning: str | None


def _term(item, keyword: str) -> str | None:
    value = getattr(item, keyword, None)
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"Expected a single text value for {keyword}.")
    return value.strip() or None


def _code(item) -> _DoseCode:
    values = [
        value
        for name in ("CodeValue", "LongCodeValue", "URNCodeValue")
        if (value := _term(item, name))
    ]
    if len(values) != 1:
        raise ValueError("Expected one code value in an RT Dose code sequence.")
    return _DoseCode(
        values[0],
        _term(item, "CodingSchemeDesignator"),
        _term(item, "CodingSchemeVersion"),
        _term(item, "CodeMeaning"),
    )


def _code_sequence(dataset, tag: int, encodings: list[str]):
    """Decode known SQ tags missing from older dictionaries (PS3.3 C.8.8.3)."""
    element = dataset.get_item(tag)
    if element is None:
        return None
    # A defined-length implicit sequence may still be raw or may already
    # have been exposed as UN. Never modify pydicom's global dictionary.
    if element.VR in (None, "UN") and dataset.original_encoding == (True, True):
        if isinstance(element.value, bytes):
            return pydicom.values.convert_SQ(element.value, True, True, encodings)
    element = dataset[tag]
    if element.VR != "SQ":
        raise ValueError("Expected an RT Dose code sequence.")
    return element.value


def _single_item(dataset, tag: int, encodings: list[str]):
    items = _code_sequence(dataset, tag, encodings)
    if items is None:
        return None
    if len(items) != 1:
        raise ValueError("Expected one item in the RT Dose code sequence.")
    return items[0]


class _DoseMetadata(NamedTuple):
    units: str | None
    kind: str | None
    summation: str | None
    units_code: _DoseCode | None
    type_code: _DoseCode | None
    modifiers: tuple[_DoseCode, ...]
    intent: _DoseCode | None
    normalisation_dose: float | None = None
    normalisation_units: str | None = None
    normalisation_units_code: _DoseCode | None = None


def _dose_metadata(dataset) -> _DoseMetadata:
    encodings = pydicom.charset.convert_encodings(dataset.get("SpecificCharacterSet"))
    units = _single_item(dataset, 0x30040020, encodings)
    kind = _single_item(dataset, 0x30040021, encodings)
    intent = _single_item(dataset, 0x30040024, encodings)
    modifiers = ()
    if kind is not None and 0x30040022 in kind:
        items = _code_sequence(kind, 0x30040022, encodings)
        if not items:
            raise ValueError("Expected at least one RT Dose type modifier.")
        modifiers = tuple(_code(item) for item in items)
    return _DoseMetadata(
        _term(dataset, "DoseUnits"),
        _term(dataset, "DoseType"),
        _term(dataset, "DoseSummationType"),
        _code(units) if units is not None else None,
        _code(kind) if kind is not None else None,
        modifiers,
        _code(intent) if intent is not None else None,
    )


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
        coords, values = _patient_dose_arrays(snapshot, storage_order=storage_order)
        # DSdecimal scaling produces an object array. Leave the writable
        # tuple reader unchanged and convert only at the grid boundary.
        if values.dtype.kind == "O":
            values = values.astype(np.float64)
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
        If geometry or dose metadata is malformed or the orientation is unsupported.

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


def _code_identity(code: _DoseCode | None):
    # Display text may differ, including translations of the same code.
    if code is None:
        return None
    return code.scheme, code.version, code.value


def _reference_quantity(grid: DoseGrid) -> tuple[str | None, object]:
    """Recognise common scales of gray only after division in each source unit."""
    code = grid.normalisation_units_code
    scales = {"Gy", "cGy", "mGy", "uGy"}
    if code is not None and code.scheme == "UCUM" and code.value in scales:
        return "GY", None
    return grid.normalisation_units, _code_identity(code)


def check_dose_compatibility(reference: DoseGrid, evaluation: DoseGrid) -> None:
    """Fail before comparing incompatible RT Dose quantities (PS3.3 C.8.8.3)."""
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
        if term == "CODED" and (code is None or other_code is None):
            raise ValueError(f"Gamma needs a code for each CODED {name}.")
        if (
            code is not None
            and other_code is not None
            and _code_identity(code) != _code_identity(other_code)
        ):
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


def depth_dose(depths, dose_dataset, plan_dataset):
    """Interpolates dose for defined depths within a DICOM dose dataset.

    Since the DICOM dose dataset is in CT coordinates the corresponding
    DICOM plan is also required in order to calculate the conversion
    between CT coordinate space and depth.

    Currently, `depth_dose()` only supports a `dose_dataset` for which
    the patient orientation is HFS and that any beams in `plan_dataset`
    have gantry angle equal to 0 (head up). Depth is assumed to be
    along positive patient y. Supply distances in mm.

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
        grid, or the orientation or gantry angle is unsupported.
    TypeError
        If a position is a Boolean, masked, or non-real value.
    """
    orientation.require_dicom_patient_position(dose_dataset, "HFS")
    require_gantries_be_zero(plan_dataset)
    surface = get_surface_entry_point_with_fallback(plan_dataset)
    y = surface.y + _dose_positions("depth", depths)
    return np.squeeze(dose_grid(dose_dataset).sample(x=surface.x, y=y, z=surface.z))


def profile(displacements, depth, direction, dose_dataset, plan_dataset):
    """Interpolates dose for cardinal angle horizontal profiles within a
    DICOM dose dataset.

    Since the DICOM dose dataset is in CT coordinates the corresponding
    DICOM plan is also required in order to calculate the conversion
    between CT coordinate space and depth and horizontal displacement.

    Currently, `profile()` only supports a `dose_dataset` for which
    the patient orientation is HFS and that any beams in `plan_dataset`
    have gantry angle equal to 0 (head up). Depth is assumed to be
    along positive patient y. Supply distances in mm.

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
        grid, or the orientation or gantry angle is unsupported.
    TypeError
        If a position is a Boolean, masked, or non-real value.
    """

    orientation.require_dicom_patient_position(dose_dataset, "HFS")
    require_gantries_be_zero(plan_dataset)
    surface = get_surface_entry_point_with_fallback(plan_dataset)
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


def get_dose_grid_structure_mask(
    structure_name: str,
    structure_dataset: "pydicom.Dataset",
    dose_dataset: "pydicom.Dataset",
):
    """Determines the 3D boolean mask defining whether or not a grid
    point is inside or outside of a defined structure.

    In its current implementation the dose grid and the planes upon
    which the structures are defined need to be aligned. This is due to
    the implementation only stepping through each structure plane and
    undergoing a 2D mask on the respective dose grid. In order to
    undergo a mask when the contours and dose grids do not align
    inter-slice contour interpolation would be required.

    For now, having two contours for the same structure name on a single
    slice is also not supported. The contours may be listed in any order.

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
    # An RT Structure Set may contain ROIs in different frames. Compare
    # the selected ROI with the dose, even if their numerical positions agree.
    regions = [
        roi
        for roi in structure_dataset.StructureSetROISequence
        if roi.ROIName == structure_name
    ]
    if len(regions) > 1:
        raise ValueError("The structure name matches more than one ROI.")
    if regions:
        roi_frame = regions[0].get("ReferencedFrameOfReferenceUID")
        dose_frame = dose_dataset.get("FrameOfReferenceUID")
        if roi_frame and dose_frame and roi_frame != dose_frame:
            raise ValueError(
                "The structure and dose have different frames of reference."
            )

    geometry = _DoseGridGeometry.from_dataset(dose_dataset)
    x_dose, y_dose, z_dose = geometry.dicom_axes()

    # Supported orientations are transverse, so x and y vary only within a
    # slice. The first slice gives the patient x and y of each (row, column).
    xx, yy, _ = coords_from_xyz_axes(
        (x_dose, y_dose, z_dose[:1]), geometry.xyz_to_pixel_dimensions
    )[:, 0]
    rows, columns = xx.shape
    points = np.column_stack((xx.ravel(), yy.ravel()))

    x_structure, y_structure, z_structure = pull_structure(
        structure_name, structure_dataset
    )

    if not z_structure:
        raise ValueError("The structure has no contours.")

    contour_z_values = []
    for item in z_structure:
        unique_item = np.unique(item)
        if len(unique_item) != 1:
            raise ValueError("Only one z value per contour supported")
        contour_z_values.append(unique_item[0])

    structure_z_values = np.sort(contour_z_values)

    if np.unique(structure_z_values).size != structure_z_values.size:
        raise ValueError("Only one contour per slice is currently supported")

    # The contour slices must be consecutive dose slices.
    sorted_dose_z = np.sort(z_dose)
    first_dose_index = int(np.searchsorted(sorted_dose_z, structure_z_values[0]))
    aligned_dose_z = sorted_dose_z[
        first_dose_index : first_dose_index + structure_z_values.size
    ]
    if not np.array_equal(aligned_dose_z, structure_z_values):
        raise ValueError(
            "Only contours where both, there are no gaps in the "
            "z-axis of the contours, and the contour axis and dose "
            "axis, are aligned are supported."
        )

    mask = np.zeros((len(z_dose), rows, columns), dtype=bool)

    # A ContourSequence may list its contours in any order, so apply each
    # contour to the dose slice at its own z.
    for x_contour, y_contour, z_contour in zip(
        x_structure, y_structure, contour_z_values
    ):
        dose_index = int(np.flatnonzero(z_dose == z_contour)[0])

        structure_polygon = matplotlib.path.Path(
            np.column_stack((x_contour, y_contour))
        )

        # This logical "or" here is actually in place for the case where
        # there may be multiple contours on the one slice. That's not
        # going to be used at the moment however, as that case is not
        # yet supported in the logic above.
        mask[dose_index] = mask[dose_index] | (
            structure_polygon.contains_points(points).reshape(rows, columns)
        )

    return mask


def find_dose_within_structure(structure_name, structure_dataset, dose_dataset):
    """Select scaled samples in stored pixel order, retaining decimal values."""
    mask = get_dose_grid_structure_mask(structure_name, structure_dataset, dose_dataset)
    # Keep the original numeric representation for callers using DSdecimal.
    _, values = _patient_dose_arrays(dose_dataset, storage_order=True)
    return values[mask]


def create_dvh(structure, structure_dataset, dose_dataset):
    """Plot a binned relative volume estimate for a uniform dose grid in Gy.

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
    if np.ptp(structure_dose_values) == 0:
        # NumPy would expand a constant value by half a Gy on either side,
        # inventing a range of doses that can even extend below zero.
        value = structure_dose_values[0]
        plt.plot([0, value, value], [100, 100, 0], label=structure)
    else:
        freq, edges = np.histogram(structure_dose_values, 100)
        midpoints = (edges[1:] + edges[:-1]) / 2
        cumulative = np.cumsum(freq[::-1])[::-1]
        percent = cumulative / cumulative[0] * 100
        plt.plot(np.append(0, midpoints), np.append(100, percent), label=structure)
    plt.title("DVH")
    plt.xlabel("Dose (Gy)")
    plt.ylabel("Relative Volume (%)")


def sum_doses_in_datasets(
    datasets: Sequence["pydicom.dataset.Dataset"],
) -> "pydicom.dataset.Dataset":
    """Sum two or more DICOM dose grids and save to new DICOM RT
    Dose dataset"

    Parameters
    ----------
    datasets : sequence of pydicom.dataset.Dataset
        A sequence of DICOM RT Dose datasets whose doses are to be
        summed.

    Returns
    -------
    pydicom.dataset.Dataset
        A new DICOM RT Dose dataset whose dose is the sum of all doses
        within `datasets`
    """
    for ds in datasets:
        ensure_transfer_syntax(ds)

    if not all(ds.Modality == "RTDOSE" for ds in datasets):
        raise ValueError("`datasets` must only contain DICOM RT Dose datasets.")

    if not patient_ids_in_datasets_are_equal(datasets):
        raise ValueError("Patient ID must match for all datasets")

    if not all(ds.DoseSummationType == "PLAN" for ds in datasets):
        raise ValueError(
            "Only DICOM RT Doses whose DoseSummationTypes are 'PLAN' are supported"
        )

    if not all(ds.DoseUnits == datasets[0].DoseUnits for ds in datasets):
        raise ValueError(
            "All DICOM RT Doses must have the same units ('GY or 'RELATIVE')"
        )

    if not coords_in_datasets_are_equal(datasets):
        raise ValueError(
            "All dose grids must have coincident coordinates: corresponding voxel "
            f"centres must agree within {_COORDINATE_ACCEPTANCE_TOLERANCE_MM} mm"
        )

    ds_summed = copy.deepcopy(datasets[0])

    ds_summed.BitsAllocated = 32
    ds_summed.BitsStored = 32
    ds_summed.HighBit = 31
    ds_summed.DoseSummationType = "MULTI_PLAN"
    ds_summed.DoseComment = "Summed Dose"

    if not all(ds.DoseType in ("PHYSICAL", "EFFECTIVE") for ds in datasets):
        raise ValueError(
            "Only DICOM RT Doses whose DoseTypes are 'PHYSICAL' or "
            "'EFFECTIVE' are supported"
        )
    if any(ds.DoseType == "EFFECTIVE" for ds in datasets):
        ds_summed.DoseType = "EFFECTIVE"
    else:
        ds_summed.DoseType = "PHYSICAL"

    doses = np.array([dose_from_dataset(ds) for ds in datasets])
    doses_summed = np.sum(doses, axis=0, dtype=np.float32)

    ds_summed.DoseGridScaling = np.max(doses_summed) / (2 ** int(ds_summed.HighBit))

    pixel_array_summed = (doses_summed / ds_summed.DoseGridScaling).astype(np.uint32)
    ds_summed.PixelData = pixel_array_summed.tobytes()

    return ds_summed
