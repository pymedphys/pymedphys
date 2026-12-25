# Copyright (C) 2026 Marchant Van der Walt
# Copyright (C) 2024, 2026 Matthew Jennings

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

import io
import pathlib
from dataclasses import dataclass
from typing import Any, Dict, List, Sequence, Tuple

import numpy as np
import plotly.graph_objects as go
import pydicom
import streamlit as st

from pymedphys._dicom.coords import xyz_axes_from_dataset
from pymedphys._dicom.dose_io import _check_dose_encoding
from pymedphys._dicom.structure.contours import get_contour_data
from pymedphys.dicom import dose_grid

DEFAULT_WINDOW_LEVEL: int = 0
DEFAULT_WINDOW_WIDTH: int = 500


class _ViewerInputError(ValueError):
    """An input diagnostic written by the viewer for display.

    Include only fixed guidance, DICOM attribute names, and slice
    numbers. Library errors can contain filenames and clinical values.
    """


@dataclass
class CTSlice:
    SeriesInstanceUID: str
    ImagePositionPatient: Tuple[float, float, float]
    ImageOrientationPatient: Tuple[float, float, float, float, float, float]
    PixelSpacing: Tuple[float, float]
    Rows: int
    Columns: int
    PixelArray: np.ndarray
    RescaleSlope: float
    RescaleIntercept: float
    Padding: tuple[int, int] | None = None
    WindowCenter: float = 0
    WindowWidth: float = 500
    BitsStored: int = 16
    FrameOfReferenceUID: str | None = None


def _read_input(path: pathlib.Path) -> bytes:
    """Use file contents as the cache key, including for in-place replacement."""
    try:
        return path.read_bytes()
    except OSError as error:
        raise _ViewerInputError("Unable to read the selected DICOM file.") from error


def _first_window_value(value):
    """DICOM permits one window or a list of alternatives."""
    return float(np.atleast_1d(value)[0])


def _ct_calibration(ds: pydicom.Dataset) -> tuple[float, float]:
    """Read the required linear transform for conventional CT (PS3.3 C.8.2)."""
    if (
        ds.get("SOPClassUID") != pydicom.uid.CTImageStorage
        or ds.get("PhotometricInterpretation") != "MONOCHROME2"
    ):
        raise _ViewerInputError("The viewer requires MONOCHROME2 CT Image Storage.")
    # Rescale Type may be absent only for HU in a single-energy acquisition.
    multi_energy = ds.get("MultienergyCTAcquisition", "NO")
    if ds.get("RescaleType", "HU") != "HU" or (
        multi_energy != "NO" and "RescaleType" not in ds
    ):
        raise _ViewerInputError(
            "The CT viewer requires RescaleType in Hounsfield units."
        )
    try:
        slope = float(ds.RescaleSlope)
        intercept = float(ds.RescaleIntercept)
    except (AttributeError, ValueError, TypeError, OverflowError):
        raise _ViewerInputError(
            "CT requires RescaleSlope and RescaleIntercept."
        ) from None
    if not np.isfinite(slope) or slope == 0 or not np.isfinite(intercept):
        raise _ViewerInputError("Invalid CT RescaleSlope or RescaleIntercept.")
    return slope, intercept


def _ct_padding(ds: pydicom.Dataset) -> tuple[int, int] | None:
    """Check the inclusive MONOCHROME2 padding range (PS3.3 C.7.5.1.1.2)."""
    if "PixelPaddingValue" not in ds and "PixelPaddingRangeLimit" not in ds:
        return None
    lower = ds.get("PixelPaddingValue")
    upper = ds.get("PixelPaddingRangeLimit", lower)
    signed = ds.PixelRepresentation == 1
    limit = 1 << (ds.BitsStored - int(signed))
    minimum = -limit if signed else 0
    if (
        not isinstance(lower, int)
        or not isinstance(upper, int)
        or not minimum <= lower <= upper < limit
    ):
        raise _ViewerInputError(
            "Invalid CT PixelPaddingValue or PixelPaddingRangeLimit."
        )
    return lower, upper


def preprocess_ct_slice_datasets(
    ct_slice_datasets: Sequence[pydicom.dataset.FileDataset],
) -> List[CTSlice]:
    """
    Preprocess and extract necessary attributes from CT slice datasets.

    Args:
        ct_slice_datasets (Sequence[pydicom.dataset.FileDataset]): Sequence of DICOM datasets representing CT slices.

    Returns:
        List[CTSlice]: A list of CTSlice dataclass instances containing preprocessed CT slice data.

    Raises:
        ValueError: If any CT slice cannot be read or calibrated.
    """
    preprocessed_data = []
    for idx, ds in enumerate(ct_slice_datasets):
        slope, intercept = _ct_calibration(ds)
        try:
            preprocessed_slice = CTSlice(
                SeriesInstanceUID=ds.SeriesInstanceUID,
                ImagePositionPatient=tuple(map(float, ds.ImagePositionPatient)),
                ImageOrientationPatient=tuple(ds.ImageOrientationPatient),
                PixelSpacing=tuple(ds.PixelSpacing),
                Rows=ds.Rows,
                Columns=ds.Columns,
                PixelArray=ds.pixel_array,  # Keep original dtype
                RescaleSlope=slope,
                RescaleIntercept=intercept,
                WindowCenter=_first_window_value(
                    getattr(ds, "WindowCenter", DEFAULT_WINDOW_LEVEL)
                ),
                WindowWidth=_first_window_value(
                    getattr(ds, "WindowWidth", DEFAULT_WINDOW_WIDTH)
                ),
                BitsStored=int(getattr(ds, "BitsStored", 16)),
                FrameOfReferenceUID=getattr(ds, "FrameOfReferenceUID", None),
            )
        except Exception as error:
            raise _ViewerInputError(
                f"Cannot read the pixels or geometry of CT slice {idx + 1}."
            ) from error
        if preprocessed_slice.PixelArray.dtype.kind not in "iu":
            raise _ViewerInputError("The viewer requires integer CT pixel data.")
        preprocessed_slice.Padding = _ct_padding(ds)
        preprocessed_data.append(preprocessed_slice)
    if not preprocessed_data:
        raise _ViewerInputError("No valid CT slices found after preprocessing.")
    return preprocessed_data


def check_only_one_ct_series(preprocessed_data: Sequence[CTSlice]) -> None:
    """
    Ensure all CT slices belong to the same series.

    Args:
        preprocessed_data (Sequence[CTSlice]): Preprocessed CT slice data.

    Raises:
        ValueError: If CT slices belong to different SeriesInstanceUIDs.
    """
    series_uid = preprocessed_data[0].SeriesInstanceUID
    for idx, data in enumerate(preprocessed_data[1:], start=2):
        if data.SeriesInstanceUID != series_uid:
            raise _ViewerInputError(
                f"CT slice {idx} has a different SeriesInstanceUID. All slices must belong to the same series."
            )


def check_all_slices_aligned(preprocessed_data: Sequence[CTSlice]) -> None:
    """
    Ensure all CT slices are aligned in position, orientation, and spacing.

    Args:
        preprocessed_data (Sequence[CTSlice]): Preprocessed CT slice data.

    Raises:
        ValueError: If CT slices are misaligned in position, orientation, or spacing.
    """
    ref_position = preprocessed_data[0].ImagePositionPatient[:2]
    ref_orientation = preprocessed_data[0].ImageOrientationPatient
    ref_spacing = preprocessed_data[0].PixelSpacing

    for idx, data in enumerate(preprocessed_data[1:], start=2):
        if data.ImagePositionPatient[:2] != ref_position:
            raise _ViewerInputError(
                f"CT slice {idx} has a different ImagePositionPatient. All slices must be aligned."
            )
        if data.ImageOrientationPatient != ref_orientation:
            raise _ViewerInputError(
                f"CT slice {idx} has a different ImageOrientationPatient. All slices must have the same orientation."
            )
        if data.PixelSpacing != ref_spacing:
            raise _ViewerInputError(
                f"CT slice {idx} has a different PixelSpacing. All slices must have the same pixel spacing."
            )


@st.cache_data(show_spinner=True, max_entries=1)
def load_ct_volume(
    files: tuple[bytes, ...],
) -> Tuple[
    np.ndarray, List[Dict[str, Any]], np.ndarray, np.ndarray, float, float, int, int
]:
    """Read current CT files and keep their pixels and coordinates together.

    An old ct_volume.dat can describe a different study in the same directory.
    Nothing is written to the input directory or read from that cache.
    """
    ct_slice_datasets = []
    for content in files:
        try:
            ds = pydicom.dcmread(io.BytesIO(content))
        except Exception as error:
            raise _ViewerInputError(
                "Cannot read a DICOM file in the CT directory."
            ) from error
        if getattr(ds, "Modality", None) == "CT":
            ct_slice_datasets.append(ds)

    if not ct_slice_datasets:
        raise _ViewerInputError("No valid CT slices found in the provided directory.")

    preprocessed_data = preprocess_ct_slice_datasets(ct_slice_datasets)

    check_only_one_ct_series(preprocessed_data)
    check_all_slices_aligned(preprocessed_data)

    # Sort slices based on ImagePositionPatient Z-coordinate
    preprocessed_data.sort(key=lambda data: data.ImagePositionPatient[2])

    first_data = preprocessed_data[0]
    if first_data.Rows < 2 or first_data.Columns < 2:
        raise _ViewerInputError("The CT image needs at least two rows and two columns.")
    if any(
        data.PixelArray.shape != (first_data.Rows, first_data.Columns)
        or not np.isfinite(data.ImagePositionPatient[2])
        for data in preprocessed_data
    ):
        raise _ViewerInputError(
            "CT slices need matching dimensions and finite positions."
        )
    if len({data.BitsStored for data in preprocessed_data}) > 1:
        raise _ViewerInputError("CT slices have differing BitsStored values.")
    if (
        len(
            {
                data.FrameOfReferenceUID
                for data in preprocessed_data
                if data.FrameOfReferenceUID
            }
        )
        > 1
    ):
        raise _ViewerInputError("CT slices have differing FrameOfReferenceUID values.")
    # PS3.3 C.7.6.2.1.1 assigns PixelSpacing[1] to the column step along
    # the first IOP direction. Keep the same convention for CT and dose.
    try:
        x, y, _ = xyz_axes_from_dataset(ct_slice_datasets[0])
    except (ValueError, TypeError, AttributeError) as error:
        raise _ViewerInputError("The CT needs valid transverse geometry.") from error
    if round(float(first_data.ImageOrientationPatient[0])) == 0:
        raise _ViewerInputError(
            "The viewer cannot draw CT with rows and columns exchanged."
        )

    # Rescaling can produce fractions or exceed the signed 16-bit range.
    volume = np.empty(
        (len(preprocessed_data), first_data.Rows, first_data.Columns), dtype=np.float64
    )
    for i, data in enumerate(preprocessed_data):
        # Identify gaps in stored units. Zero HU is a valid measurement
        # even on a CT where a stored zero denotes padding.
        plane = volume[i]
        plane[:] = data.PixelArray
        if data.Padding is not None:
            lower, upper = data.Padding
            padding = (plane >= lower) & (plane <= upper)
            if padding.all():
                raise _ViewerInputError("A CT slice contains only padding.")
            plane[padding] = np.nan
        with np.errstate(over="ignore"):
            plane *= data.RescaleSlope
            plane += data.RescaleIntercept
    pixel_min = float(np.nanmin(volume))
    pixel_max = float(np.nanmax(volume))
    if not (np.isfinite(pixel_min) and np.isfinite(pixel_max)):
        raise _ViewerInputError("CT rescaling produced non-finite values.")
    if not (
        np.isfinite(first_data.WindowCenter)
        and np.isfinite(first_data.WindowWidth)
        and first_data.WindowWidth >= 1
    ):
        raise _ViewerInputError("Invalid CT WindowCenter or WindowWidth.")
    wl_default = int(first_data.WindowCenter)
    ww_default = int(first_data.WindowWidth)
    # Streamlit serialises the slider limits as JavaScript integers. Reject
    # unrepresentable limits before a widget error can expose the values.
    if (
        max(
            abs(wl_default) + 1,
            ww_default,
            abs(pixel_min),
            abs(pixel_max),
            pixel_max - pixel_min,
        )
        >= 2**53
    ):
        raise _ViewerInputError("The CT exceeds the range of the window controls.")

    ct_headers = [
        {"ipp": data.ImagePositionPatient, "frame_uid": data.FrameOfReferenceUID}
        for data in preprocessed_data
    ]
    return volume, ct_headers, x, y, pixel_min, pixel_max, wl_default, ww_default


@st.cache_data(show_spinner=True, max_entries=1)
def load_rt_structures(
    content: bytes, ct_frame_uid: str | None
) -> Dict[str, Dict[str, Any]]:
    """
    Load RT structures from a RTSTRUCT DICOM file and cache the results.

    Args:
        content (bytes): RTSTRUCT DICOM file.
        ct_frame_uid (str or None): Common frame of all CT slices. If
            unavailable, the viewer cannot place the contours.

    Returns:
        Dict[str, Dict[str, Any]]: Dictionary containing structures with their contours and display information.

    Raises:
        ValueError: If the file is not a valid RTSTRUCT DICOM file or required sequences are missing.
    """
    try:
        ds = pydicom.dcmread(io.BytesIO(content))
    except pydicom.errors.InvalidDicomError as ide:
        raise _ViewerInputError("The provided file is not a valid DICOM file.") from ide
    except Exception as e:
        raise _ViewerInputError("Cannot read the RTSTRUCT file.") from e

    if ds.Modality != "RTSTRUCT":
        raise _ViewerInputError("File is not an RTSTRUCT DICOM file.")

    required_sequences = ["StructureSetROISequence", "ROIContourSequence"]
    for seq in required_sequences:
        if not hasattr(ds, seq):
            raise _ViewerInputError(f"RTSTRUCT file is missing the required {seq}.")

    structures = {}
    # A single RT Structure Set can define ROIs in different frames.
    # The contour's reference is by number, independent of sequence order
    # and of the ROI's display name (PS3.3 C.8.8.5 and C.8.8.6).
    regions = {}
    try:
        for roi in ds.StructureSetROISequence:
            number = roi.get("ROINumber")
            if number is not None:
                # A duplicate number cannot identify a unique frame.
                regions[number] = None if number in regions else roi
    except (TypeError, ValueError, AttributeError) as error:
        raise _ViewerInputError("Error processing StructureSetROISequence.") from error

    try:
        for roi_contour in ds.ROIContourSequence:
            if not roi_contour.get("ContourSequence"):
                continue
            roi_num = roi_contour.get("ReferencedROINumber")
            region = regions.get(roi_num)
            if region is None:
                st.warning(
                    "Cannot identify a unique ROI by ReferencedROINumber. Skipping this ROI."
                )
                continue
            frame = region.get("ReferencedFrameOfReferenceUID")
            if (
                not isinstance(frame, pydicom.uid.UID)
                or not frame.is_valid
                or frame != ct_frame_uid
            ):
                st.warning(
                    "Cannot match the ROI's ReferencedFrameOfReferenceUID to "
                    "every CT slice. Skipping this ROI."
                )
                continue
            roi_name = region.get("ROIName") or "Unknown"
            if roi_name in structures:
                st.warning("Duplicate ROI name. Skipping this ROI.")
                continue

            contours = []
            for contour in roi_contour.ContourSequence:
                try:
                    points = _contour_line(contour)
                except (KeyError, TypeError, ValueError):
                    st.warning(
                        "Invalid or unsupported transverse contour. Skipping this contour."
                    )
                    continue
                contours.append(points)

            if contours:
                try:
                    colour = f"rgb{tuple(int(c) for c in roi_contour.ROIDisplayColor)}"
                except AttributeError:
                    st.warning("ROIDisplayColor missing. Defaulting to grey.")
                    colour = "rgb(128, 128, 128)"
                structures[roi_name] = {
                    "Contours": contours,
                    "Colour": colour,
                    "Number": roi_num,
                }
    except Exception as e:
        raise _ViewerInputError("Error processing ROIContourSequence.") from e

    if not structures:
        st.warning("No valid structures found in RTSTRUCT file.")

    return structures


def _contour_line(contour: pydicom.Dataset) -> np.ndarray:
    """Draw the connections specified by C.8.8.6.1 on one axial plane."""
    kind = contour.get("ContourGeometricType")
    closed = kind in ("CLOSED_PLANAR", "CLOSEDPLANAR_XOR")
    if not closed and kind != "OPEN_PLANAR":
        raise ValueError("Expected a planar line or polygon.")
    points = np.asarray(get_contour_data(contour), dtype=float).reshape(-1, 3)
    if (
        len(points) < (3 if closed else 2)
        or len(points) != contour.get("NumberOfContourPoints")
        or not np.isfinite(points).all()
        or not np.all(points[:, 2] == points[0, 2])
    ):
        raise ValueError("Expected a transverse planar contour.")
    return np.vstack([points, points[:1]]) if closed else points


def preprocess_contours(
    structures: Dict[str, Dict[str, Any]],
) -> Dict[float, List[Tuple[str, np.ndarray]]]:
    """
    Precompute and map which contours belong to each Z-coordinate.

    Args:
        structures (Dict[str, Dict[str, Any]]): RT structure data.

    Returns:
        Dict[float, List[Tuple[str, np.ndarray]]]: Mapping of Z-coordinate to contours for each structure.
    """
    contour_map: Dict[float, List[Tuple[str, np.ndarray]]] = {}
    for structure_name, structure_data in structures.items():
        for contour in structure_data["Contours"]:
            z = float(contour[0, 2])
            contour_map.setdefault(z, []).append((structure_name, contour))
    return contour_map


@st.cache_data(show_spinner=True, max_entries=1)
def load_rt_dose(
    content: bytes, ct_headers: Sequence[Dict[str, Any]]
) -> Tuple[Dict[int, np.ndarray], str, Dict[int, np.ndarray], Dict[int, np.ndarray]]:
    """
    Load RTDOSE data and map it to CT slices based on Z-coordinate.

    A single-frame dose supplies one complete plane. Each plane contains
    scaled values in the file's DoseUnits. The CT and dose must share a
    frame of reference. A missing identifier prevents that check.

    Args:
        content (bytes): RTDOSE DICOM file.
        ct_headers (Sequence[Dict[str, Any]]): Sequence of CT slice headers with 'ipp'.

    Returns:
        Tuple[Dict[int, np.ndarray], str, Dict[int, np.ndarray], Dict[int, np.ndarray]]:
            - dose_map: Mapping of slice index to dose array.
            - dose_units: Dose label ('GY', 'RELATIVE', or the UCUM code Gy or cGy).
            - dose_X: Mapping of slice index to X coordinates arrays.
            - dose_Y: Mapping of slice index to Y coordinates arrays.

    Raises:
        ValueError: If the file is not a valid RTDOSE DICOM file, required attributes are missing,
            or the dose slices are not transverse, their rows and columns are exchanged
            (rows along patient x), or their GridFrameOffsetVector is invalid.

    The dose must come from the same frame of reference as the CT. Each dose slice is
    drawn on the CT slice within 0.001 mm of its z position, and skipped, with a warning,
    when there is none.
    """
    try:
        ds = pydicom.dcmread(io.BytesIO(content))
    except pydicom.errors.InvalidDicomError as ide:
        raise _ViewerInputError(
            "The provided RTDOSE file is not a valid DICOM file."
        ) from ide
    except Exception as e:
        raise _ViewerInputError("Cannot read the RTDOSE file.") from e

    if getattr(ds, "Modality", None) != "RTDOSE":
        raise _ViewerInputError("File is not an RTDOSE DICOM file.")

    frame_uids = [header.get("frame_uid") for header in ct_headers]
    frame_uids.append(getattr(ds, "FrameOfReferenceUID", None))
    if len({uid for uid in frame_uids if uid}) > 1:
        raise _ViewerInputError("CT and RTDOSE must share a FrameOfReferenceUID.")
    if not all(frame_uids):
        st.warning(
            "FrameOfReferenceUID missing. Check that the CT and RTDOSE "
            "share a frame of reference before interpreting the overlay."
        )

    # Preserve the original physical scale throughout display and hover.
    dose_units = getattr(ds, "DoseUnits", None)
    if dose_units not in ("GY", "RELATIVE", "CODED"):
        raise _ViewerInputError(
            "The viewer requires DoseUnits of GY, RELATIVE, or CODED."
        )

    try:
        dose_grid_scaling = float(ds.DoseGridScaling)
    except (AttributeError, TypeError, ValueError, OverflowError) as e:
        raise _ViewerInputError("A numeric DoseGridScaling is required.") from e
    if not np.isfinite(dose_grid_scaling) or dose_grid_scaling <= 0:
        raise _ViewerInputError("DoseGridScaling must be finite and positive.")

    # Give the specific encoding error before the generic geometry diagnostic.
    try:
        _check_dose_encoding(ds)
    except ValueError:
        raise _ViewerInputError(
            "Check the RTDOSE transfer syntax and padding. Big Endian, "
            "PixelPaddingValue, and PixelPaddingRangeLimit are unsupported."
        ) from None
    if ds.Rows < 2 or ds.Columns < 2:
        raise _ViewerInputError("The overlay needs at least two rows and two columns.")
    if not hasattr(ds, "ImageOrientationPatient") or not hasattr(ds, "PixelSpacing"):
        raise _ViewerInputError(
            "The overlay needs ImageOrientationPatient and PixelSpacing."
        )

    # The shared reader places complete planes using the signed normal or
    # absolute z positions (PS3.3 C.8.8.3.2), including a single-slice dose.
    try:
        with np.errstate(over="raise", invalid="raise"):
            stored = dose_grid(ds, storage_order=True)
    except FloatingPointError as error:
        raise _ViewerInputError(
            "DoseGridScaling produced non-finite dose values."
        ) from error
    except Exception as error:
        raise _ViewerInputError(
            "Cannot read RTDOSE pixels or geometry. Check NumberOfFrames, "
            "GridFrameOffsetVector, ImagePositionPatient, ImageOrientationPatient, "
            "PixelSpacing, DoseGridScaling, and DoseUnits."
        ) from error
    unit = stored.dose_units_code
    if dose_units == "CODED":
        if not unit or unit.scheme != "UCUM" or unit.value not in ("Gy", "cGy"):
            raise _ViewerInputError(
                "For CODED DoseUnits the viewer requires UCUM Gy or cGy."
            )
        dose_units = unit.value
    if stored.dims != ("z", "y", "x"):
        raise _ViewerInputError(
            "The viewer cannot draw dose with rows and columns exchanged."
        )
    if not np.all(np.isfinite(stored.values)):
        raise _ViewerInputError("DoseGridScaling produced non-finite dose values.")
    slice_z_positions = np.array(
        [header["ipp"][2] for header in ct_headers], dtype=float
    )
    dose_map = {}  # slice_idx: dose_array
    dose_X = {}  # slice_idx: X coordinates array
    dose_Y = {}  # slice_idx: Y coordinates array

    for idx, dose_z in enumerate(stored.coords["z"]):
        # The viewer never resamples, averages or picks between nearby slices.
        matches = np.flatnonzero(np.abs(slice_z_positions - dose_z) <= 0.001)
        if not matches.size:
            st.warning(
                f"Dose slice {idx + 1} has no CT slice within 0.001 mm. Skipping."
            )
            continue
        if matches.size > 1:
            raise _ViewerInputError("Multiple CT slices match the same dose plane.")
        ct_index = int(matches[0])
        if ct_index in dose_map:
            raise _ViewerInputError("Multiple dose planes match the same CT slice.")
        dose_map[ct_index] = stored.values[idx]
        dose_X[ct_index] = stored.coords["x"]
        dose_Y[ct_index] = stored.coords["y"]

    if not dose_map:
        st.warning("No valid dose slices were mapped to CT slices.")

    return dose_map, dose_units, dose_X, dose_Y


def initialize_base_figure(
    ct_image: np.ndarray,
    ct_headers: Sequence[Dict[str, Any]],
    X: np.ndarray,
    Y: np.ndarray,
    initial_slice_idx: int,
    wl_default: int,
    ww_default: int,
) -> go.Figure:
    """
    Initialize and configure the base Plotly figure for the CT viewer.

    Args:
        ct_image (np.ndarray): Array of CT image data.
        ct_headers (Sequence[Dict[str, Any]]): Sequence of CT slice headers with spatial information.
        X (np.ndarray): X coordinates array.
        Y (np.ndarray): Y coordinates array.
        initial_slice_idx (int): Index of the initial CT slice to display.
        wl_default (int): Default Window Level.
        ww_default (int): Default Window Width.

    Returns:
        go.Figure: Configured Plotly figure object.
    """
    slice_image = ct_image[initial_slice_idx, :, :]
    img_min = wl_default - (ww_default / 2)
    img_max = wl_default + (ww_default / 2)

    slice_z = ct_headers[initial_slice_idx]["ipp"][2]

    # Compute heatmap parameters
    x0 = X[0]
    dx = X[1] - X[0]
    y0 = Y[0]
    dy = Y[1] - Y[0]

    fig = go.Figure()
    heatmap = go.Heatmap(
        # Limit the colours with zmin and zmax. Hover should retain HU
        # even when a voxel is outside the selected window.
        z=slice_image,
        hoverongaps=False,
        connectgaps=False,
        colorscale="gray",
        hovertemplate="HU: %{z}<extra></extra>",
        showscale=False,
        x0=x0,
        dx=dx,
        y0=y0,
        dy=dy,
        zmin=img_min,
        zmax=img_max,
    )
    fig.add_trace(heatmap)

    # Update layout settings
    fig.update_layout(
        title=f"Z = {slice_z:.2f} mm (Slice {initial_slice_idx})",
        margin=dict(l=10, r=10, b=10, t=40),
        height=800,
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
    )

    # Set fixed aspect ratio for axes
    fig.update_xaxes(
        range=[x0 - dx / 2, X[-1] + dx / 2],
        scaleanchor="y",
        scaleratio=1,
        showgrid=False,
        zeroline=True,
        showline=True,
        linecolor="black",
        linewidth=1,
    )
    fig.update_yaxes(
        range=[Y[-1] + dy / 2, y0 - dy / 2],
        autorange=False,
        showgrid=False,
        zeroline=True,
        showline=True,
        linecolor="black",
        linewidth=1,
    )

    return fig


def update_figure(
    fig: go.Figure,
    slice_idx: int,
    slice_z: float,
    structures: Dict[str, Dict[str, Any]],
    contour_map: Dict[float, List[Tuple[str, np.ndarray]]],
    selected_structures: Sequence[str],
    dose_map: Dict[int, np.ndarray],
    show_dose: bool,
    dose_units: str,
    dose_X: Dict[int, np.ndarray],
    dose_Y: Dict[int, np.ndarray],
) -> go.Figure:
    """
    Update the existing Plotly figure with new data based on user inputs.

    Args:
        fig (go.Figure): Existing Plotly figure object.
        slice_idx (int): Index of the CT slice to display.
        slice_z (float): Patient z coordinate of the displayed slice in mm.
        structures (Dict[str, Dict[str, Any]]): Dictionary of anatomical structures.
        contour_map (Dict[float, List[Tuple[str, np.ndarray]]]): Mapping of Z-coordinate to contours.
        selected_structures (Sequence[str]): Sequence of structures selected by the user for display.
        dose_map (Dict[int, np.ndarray]): Mapping of slice index to dose array.
        show_dose (bool): Flag indicating whether to display dose colorwash.
        dose_units (str): Dose label ('GY', 'RELATIVE', or the UCUM code Gy or cGy).
        dose_X (Dict[int, np.ndarray]): Mapping of slice index to X coordinates arrays.
        dose_Y (Dict[int, np.ndarray]): Mapping of slice index to Y coordinates arrays.

    Returns:
        go.Figure: Updated Plotly figure object.
    """
    # Add new contour traces for the selected structures
    try:
        for structure_name in selected_structures:
            contours = [
                contour
                for (s, contour) in contour_map.get(slice_z, [])
                if s == structure_name
            ]
            if not contours:
                continue

            x = []
            y = []
            for contour in contours:
                x.extend(contour[:, 0].tolist())
                y.extend(contour[:, 1].tolist())
                x.append(None)  # Break between contours
                y.append(None)

            colour = structures[structure_name]["Colour"]
            fig.add_trace(
                go.Scatter(
                    x=x,
                    y=y,
                    mode="lines",
                    line=dict(color=colour, width=2),
                    name=structure_name,
                    showlegend=False,  # Legend is handled within checkboxes
                    hoverinfo="skip",
                )
            )
    except (TypeError, ValueError, KeyError, IndexError):
        st.error("Cannot display the selected contours.")

    # Add RTDOSE overlay if enabled
    if show_dose and slice_idx in dose_map:
        try:
            dose_slice = dose_map[slice_idx]
            dose_X_slice = dose_X.get(slice_idx)
            dose_Y_slice = dose_Y.get(slice_idx)

            if dose_X_slice is not None and dose_Y_slice is not None:
                # Plotly scales the colours per slice. Hover reads the dose
                # in the file's units directly from z.
                # Switch to significant digits when four decimal places
                # cannot represent a small non-zero physical reading.
                small = np.any((dose_slice != 0) & (np.abs(dose_slice) < 1e-4))
                precision = ".9g" if small else ".4f"
                dose_heatmap = go.Heatmap(
                    z=dose_slice,
                    colorscale="Jet",
                    opacity=0.5,
                    showscale=False,
                    x0=dose_X_slice[0],
                    dx=dose_X_slice[1] - dose_X_slice[0],
                    y0=dose_Y_slice[0],
                    dy=dose_Y_slice[1] - dose_Y_slice[0],
                    hovertemplate=f"Dose: %{{z:{precision}}} {dose_units}<extra></extra>",
                    name="Dose Overlay",
                )
                fig.add_trace(dose_heatmap)
            else:
                st.warning(
                    f"No spatial coordinates found for dose slice at index {slice_idx}. "
                    "Cannot overlay dose data."
                )
        except (TypeError, ValueError, KeyError, IndexError):
            st.error("Cannot display the RTDOSE overlay.")

    return fig


def _run_viewer():
    st.set_page_config(layout="wide")

    st.title("Interactive DICOM RT Viewer")
    # Invalid inputs can stop a rerun before we have a fresh figure to show.
    st.session_state.pop("base_figure", None)

    # Sidebar to input DICOM directory, RTSTRUCT file, and RTDOSE file
    st.sidebar.header("Input Files")

    dicom_dir = st.sidebar.text_input("Enter DICOM directory path")
    rtstruct_file = st.sidebar.text_input("Enter RTSTRUCT file path")
    rtdose_file = st.sidebar.text_input("Enter RTDOSE file path (optional)")

    # Checkbox to toggle RTDOSE colorwash
    show_dose = False
    if rtdose_file:
        show_dose = st.sidebar.checkbox("Show Dose Colorwash", value=False)

    if not dicom_dir or not rtstruct_file:
        st.info("Please enter both DICOM directory and RTSTRUCT file paths.")
        return

    dicom_path = pathlib.Path(dicom_dir)
    rtstruct_path = pathlib.Path(rtstruct_file)
    try:
        if not dicom_path.is_dir():
            st.error("DICOM directory path does not exist.")
            return
        if not rtstruct_path.is_file():
            st.error("RTSTRUCT file path does not exist.")
            return
        (
            ct_image,
            ct_headers,
            X,
            Y,
            pixel_min,
            pixel_max,
            wl_default,
            ww_default,
        ) = load_ct_volume(
            tuple(_read_input(path) for path in sorted(dicom_path.glob("*.dcm")))
        )
        ct_frames = {header["frame_uid"] for header in ct_headers}
        structures = load_rt_structures(
            _read_input(rtstruct_path),
            ct_frames.pop() if len(ct_frames) == 1 else None,
        )
        contour_map = preprocess_contours(structures)
        st.sidebar.success("CT and RTSTRUCT files loaded successfully.")
    except _ViewerInputError as error:
        st.error(f"Error loading CT or RTSTRUCT data: {error}")
        return
    except Exception:  # pylint: disable=broad-exception-caught
        # A decoder or filesystem error displayed by Streamlit can include
        # patient data. Only the viewer's own messages are safe to display.
        st.error("Cannot read the CT or RTSTRUCT data.")
        return

    # Extract Z-coordinates from CT headers
    z_coords = [header["ipp"][2] for header in ct_headers]

    # Load RTDOSE if provided and path exists
    dose_map: Dict[int, np.ndarray] = {}
    dose_units = ""
    dose_X: Dict[int, np.ndarray] = {}
    dose_Y: Dict[int, np.ndarray] = {}
    if rtdose_file:
        rtdose_path = pathlib.Path(rtdose_file)
        try:
            if rtdose_path.exists():
                dose_map, dose_units, dose_X, dose_Y = load_rt_dose(
                    _read_input(rtdose_path), ct_headers=ct_headers
                )
                st.sidebar.success("RTDOSE loaded successfully.")
            else:
                st.sidebar.error("Invalid RTDOSE file path.")
        except _ViewerInputError as error:
            st.sidebar.error(f"Error loading RTDOSE: {error}")
        except Exception:  # pylint: disable=broad-exception-caught
            # Keep the CT visible without exposing a reader's exception.
            st.sidebar.error("Cannot read the RTDOSE data.")

    num_slices = ct_image.shape[0]

    # Sidebar controls for dynamic updates
    with st.sidebar:
        st.header("Controls")

        # Slider to select slice index
        slice_idx = (
            0
            if num_slices == 1
            else st.slider(
                "Slice Index",
                min_value=0,
                max_value=num_slices - 1,
                value=num_slices // 2,
                step=1,
                key="slice_slider",
            )
        )

        st.write(f"**Z-Coordinate:** {z_coords[slice_idx]:.2f} mm (Slice {slice_idx})")

        # Sliders for window level and width
        wl = st.slider(
            "Window Level (WL)",
            min_value=min(wl_default - 1, int(pixel_min)),
            max_value=max(wl_default + 1, int(pixel_max)),
            value=wl_default,
        )
        ww = st.slider(
            "Window Width (WW)",
            min_value=1,
            max_value=max(2, ww_default, int(pixel_max - pixel_min)),
            value=ww_default,
        )

        # Add checkboxes for each structure to toggle visibility with color indicators
        st.markdown("---")
        st.subheader("Toggle Structures")
        selected_structures = []
        for structure_name, structure_data in structures.items():
            # Create two columns: one for color box, one for checkbox
            col1, col2 = st.columns([1, 4])
            with col1:
                color = structure_data["Colour"]
                # Create a colored square using HTML and CSS
                st.markdown(
                    f"""
                    <div style="
                        width: 20px;
                        height: 20px;
                        background-color: {color};
                        border: 1px solid #000;
                        border-radius: 3px;
                    "></div>
                    """,
                    unsafe_allow_html=True,
                )
            with col2:
                # Checkbox with the structure name
                if st.checkbox(structure_name, value=True, key=structure_name):
                    selected_structures.append(structure_name)

        # Removed separate legend as colors are now integrated with checkboxes
        st.markdown("---")

    # Always rebuild the axes for the current CT. An earlier series or an invalid
    # replacement dose must never leave a previous overlay or coordinate system.
    st.session_state.base_figure = initialize_base_figure(
        ct_image, ct_headers, X, Y, slice_idx, wl, ww
    )

    # Update the figure based on user inputs, including selected structures and dose
    updated_fig = update_figure(
        st.session_state.base_figure,
        slice_idx,
        z_coords[slice_idx],
        structures,
        contour_map,
        selected_structures,  # Pass the selected structures to the update function
        dose_map,
        show_dose,
        dose_units,
        dose_X,
        dose_Y,
    )

    # Display the updated figure
    st.plotly_chart(updated_fig, width="stretch", height=800)


_run_viewer()
