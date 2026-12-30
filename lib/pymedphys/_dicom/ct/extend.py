# Copyright (C) 2026 Matthew Jennings
# Copyright (C) 2019,2021 Cancer Care Associates
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.


import collections
import copy
from decimal import Context, Decimal, Inexact, InvalidOperation, localcontext
from typing import Deque, List

from pymedphys._imports import pydicom  # pylint: disable = unused-import

from pymedphys._dicom import orientation
from pymedphys._dicom import sorting as _sorting
from pymedphys._dicom import uid as _uid
from pymedphys._dicom.compat import format_decimal_string


def extend(
    ct_series: List["pydicom.Dataset"], number_of_slices: int
) -> Deque["pydicom.Dataset"]:
    """Duplicates the superior and inferior slices of a CT Series.

    Only HFS orientations are currently supported. Each end uses the
    spacing between its two outermost slices. The added z positions
    are rounded to fit the DICOM Decimal String format (PS3.5 Table 6.2-1).
    Added slices retain the optional Slice Location only when the source
    defines a common offset from patient z (PS3.3 C.7.6.2.1.2) and
    the relative value can be encoded without changing that offset.

    Parameters
    ----------
    ct_series : List[pydicom.Dataset]
        The CT series to be extended.
    number_of_slices : int
        The number of slices to append onto both the superior and
        inferior end of the Series.

    Returns
    -------
    Deque[pydicom.Dataset]
        The extended CT series.
    """

    for ds in ct_series:
        orientation.require_dicom_patient_position(ds, "HFS")

    sorted_ct_series = _convert_datasets_to_deque(ct_series)
    _extend_datasets(sorted_ct_series, None, number_of_slices)

    return sorted_ct_series


def _extend_datasets(
    dicom_datasets,
    index_to_copy,
    number_of_slices,
    series_instance_uid=None,
    sop_instance_uids=None,
):
    # Infer the reference once, before either end contains generated planes.
    offset = _slice_location_offset(dicom_datasets)
    ends = (0, -1) if index_to_copy is None else (index_to_copy,)
    for end in ends:
        _copy_slices_and_append(dicom_datasets, end, number_of_slices, offset)
    _refresh_instance_numbers(dicom_datasets)
    _replace_uids(
        dicom_datasets,
        series_instance_uid=series_instance_uid,
        sop_instance_uids=sop_instance_uids,
    )


def _convert_datasets_to_deque(datasets) -> Deque["pydicom.Dataset"]:
    dicom_datasets: Deque[pydicom.Dataset] = collections.deque()

    for dicom_dataset in sorted(datasets, key=_sorting.stack_displacement):
        dicom_datasets.append(dicom_dataset)

    return dicom_datasets


def _slice_location_offset(datasets):
    """Return the shared Slice Location minus patient z, if established."""
    offset = None
    with localcontext(Context(prec=34)) as ctx:
        for ds in datasets:
            raw = ds.get("SliceLocation")
            if raw is None:
                return None
            try:
                location = Decimal(str(raw))
            except InvalidOperation:
                return None
            if not location.is_finite():
                return None
            difference = location - Decimal(str(ds.ImagePositionPatient[2]))
            if ctx.flags[Inexact] or (offset is not None and difference != offset):
                return None
            offset = difference
    return offset


def _relative_location(z, offset):
    """Preserve the offset from the z value actually written to the file."""
    if offset is None:
        return None
    if offset == 0:
        return z

    with localcontext(Context(prec=34)) as ctx:
        relative = Decimal(z) + offset
        # Rounding this optional field would change its reference.
        text = str(relative.normalize())
        if len(text) > 16 and text.startswith(("0.", "-0.")):
            # A DS can start with a decimal point after the optional sign.
            text = text.replace("0.", ".", 1)
        if ctx.flags[Inexact] or len(text) > 16:
            return None
        return text


def _copy_slices_and_append(dicom_datasets, index_to_copy, number_of_slices, offset):
    append_method = _get_append_method(dicom_datasets, index_to_copy)
    new_slice_locations = _generate_new_slice_locations(
        dicom_datasets, index_to_copy, number_of_slices
    )

    dataset_to_copy = copy.deepcopy(dicom_datasets[index_to_copy])
    dataset_to_copy.pop("SliceLocation", None)

    append = getattr(dicom_datasets, append_method)

    for a_slice_location in new_slice_locations:
        new_slice = copy.deepcopy(dataset_to_copy)

        z = format_decimal_string(float(a_slice_location))
        location = _relative_location(z, offset)
        if location is not None:
            new_slice.SliceLocation = location

        # pydicom can read multiple decimal strings as an array, but
        # expects a list when assigning them back to the dataset.
        position = list(new_slice.ImagePositionPatient)
        position[-1] = z
        new_slice.ImagePositionPatient = position

        append(new_slice)


def _refresh_instance_numbers(dicom_datasets):
    for i, dicom_dataset in enumerate(dicom_datasets):
        dicom_dataset.InstanceNumber = str(i)


def _replace_uids(dicom_datasets, series_instance_uid=None, sop_instance_uids=None):
    if series_instance_uid is None:
        series_instance_uid = _uid.generate_uid()

    if sop_instance_uids is None:
        sop_instance_uids = _generate_uids(len(dicom_datasets))

    for dicom_dataset, uid in zip(dicom_datasets, sop_instance_uids):
        dicom_dataset.SeriesInstanceUID = series_instance_uid
        dicom_dataset.SOPInstanceUID = uid


def _generate_new_slice_locations(dicom_datasets, index_to_copy, number_of_slices):
    if index_to_copy == 0:
        neighbour = 1
    elif index_to_copy == len(dicom_datasets) or index_to_copy == -1:
        neighbour = -2
    else:
        raise ValueError("index_to_copy must be first or last slice")

    # Use the decimal coordinates in all three pydicom reader modes.
    # Decimal128 precision leaves room beyond the 16-byte DS inputs,
    # independently of the caller's Decimal context.
    with localcontext(Context(prec=34)):
        edge = Decimal(str(dicom_datasets[index_to_copy].ImagePositionPatient[-1]))
        adjacent = Decimal(str(dicom_datasets[neighbour].ImagePositionPatient[-1]))
        step = edge - adjacent
        return [edge + i * step for i in range(1, number_of_slices + 1)]


def _get_append_method(dicom_datasets, index_to_copy):
    if index_to_copy == 0:
        return "appendleft"

    if index_to_copy == len(dicom_datasets) or index_to_copy == -1:
        return "append"

    raise ValueError("index_to_copy must be first or last slice")


def _generate_uids(number_of_uids):
    uids = [_uid.generate_uid() for _ in range(number_of_uids)]

    return uids
