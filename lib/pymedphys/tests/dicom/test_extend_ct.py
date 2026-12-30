# Copyright (C) 2026 Matthew Jennings
# Copyright (C) 2019 Cancer Care Associates

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.


from copy import deepcopy
from decimal import Decimal, localcontext

from pymedphys._imports import pydicom, pytest

from pymedphys._dicom import uid as _uid
from pymedphys._dicom.create import dicom_dataset_from_dict
from pymedphys._dicom.ct.extend import (
    _convert_datasets_to_deque,
    _extend_datasets,
    _generate_uids,
    extend,
)


def _read_reversed_stack(
    tmp_path, read_with_ds_mode, locations, implicit, relative=None
):
    slices = _make_datasets(
        _uid.generate_uid(), _generate_uids(len(locations)), locations
    )
    paths = []
    for index, ds in enumerate(slices):
        if relative is not None:
            if relative[index] is None:
                del ds.SliceLocation
            else:
                ds.SliceLocation = relative[index]
        ds.SOPClassUID = pydicom.uid.CTImageStorage
        ds.file_meta.TransferSyntaxUID = (
            pydicom.uid.ImplicitVRLittleEndian
            if implicit
            else pydicom.uid.ExplicitVRLittleEndian
        )
        path = tmp_path / f"{ds.InstanceNumber}.dcm"
        ds.save_as(path, enforce_file_format=True)
        paths.append(path)

    return [read_with_ds_mode(path) for path in reversed(paths)]


@pytest.mark.pydicom
def test_extend_saved_positions(tmp_path, read_with_ds_mode):
    source = _read_reversed_stack(tmp_path, read_with_ds_mode, [1, 3, 5], implicit=True)
    extended = extend(source, 1)
    assert [list(ds.ImagePositionPatient) for ds in extended] == [
        [0, 0, z] for z in (-1, 1, 3, 5, 7)
    ]
    assert [ds.ImagePositionPatient[-1] for ds in source] == [5, 3, 1]


def _check_saved_location(added, path, read_with_ds_mode, implicit, expected):
    added.save_as(path, enforce_file_format=True)
    saved = read_with_ds_mode(path)
    assert saved.original_encoding == (implicit, True)
    # Inspect the encoded DS components before pydicom decodes them.
    position = saved.get_item(0x00200032).value.rstrip(b" ").split(b"\\")
    location = saved.get_item(0x00201041).value.rstrip(b" ")
    assert all(len(component) <= 16 for component in position), position
    assert position[2] == location
    assert Decimal(location.decode("ascii")) == Decimal(expected)
    assert Decimal(str(added.SliceLocation)) == Decimal(expected)
    assert float(saved.ImagePositionPatient[2]) == float(expected)
    assert float(saved.SliceLocation) == float(expected)


@pytest.mark.pydicom
@pytest.mark.usefixtures("pydicom_behaviour")
def test_extension_rounds_when_the_integer_part_gains_a_digit(
    tmp_path, read_with_ds_mode
):
    # Adding 1 mm gives 10.12345678901234, one byte too long for a DS.
    source = _read_reversed_stack(
        tmp_path,
        read_with_ds_mode,
        [7.12345678901234, 8.12345678901234, 9.12345678901234],
        implicit=False,
    )
    added = extend(source, 1)[-1]
    _check_saved_location(
        added, tmp_path / "upper.dcm", read_with_ds_mode, False, "10.1234567890123"
    )


@pytest.mark.pydicom
@pytest.mark.usefixtures("pydicom_behaviour")
@pytest.mark.parametrize("implicit", [False, True])
@pytest.mark.parametrize("precision", [3, 28])
def test_fractional_ct_extension(tmp_path, read_with_ds_mode, implicit, precision):
    # The step is 8 tenths of a millimetre. One step beyond -1207 and
    # -1191 tenths gives -1215 and -1183 tenths respectively.
    source = _read_reversed_stack(
        tmp_path, read_with_ds_mode, [-120.7, -119.9, -119.1], implicit
    )
    with localcontext() as ctx:
        ctx.prec = precision
        ctx.clear_flags()
        extended = extend(source, 1)

    for index, expected in [(0, "-121.5"), (-1, "-118.3")]:
        _check_saved_location(
            extended[index],
            tmp_path / f"added-{index}.dcm",
            read_with_ds_mode,
            implicit,
            expected,
        )
    assert ctx.prec == precision
    assert not any(ctx.flags.values())


@pytest.mark.pydicom
@pytest.mark.parametrize(
    "count, expected",
    [
        (0, [-120.7, -119.9, -119.1]),
        (2, [-122.3, -121.5, -120.7, -119.9, -119.1, -118.3, -117.5]),
    ],
)
def test_extension_uses_the_requested_number_of_intervals(count, expected):
    slices = _make_datasets(
        _uid.generate_uid(), _generate_uids(3), [-120.7, -119.9, -119.1]
    )
    extended = extend(list(slices), count)
    assert [float(ds.ImagePositionPatient[2]) for ds in extended] == expected


@pytest.mark.pydicom
@pytest.mark.usefixtures("pydicom_behaviour")
@pytest.mark.parametrize("implicit", [False, True])
@pytest.mark.parametrize(
    "relative, expected",
    [
        (["0", "0.8", "1.6"], ["-0.8", "2.4"]),
        ([None, None, None], None),
        (["0", None, "1.6"], None),
        (["0", "0.80001", "1.6"], None),
    ],
)
def test_relative_slice_location(
    tmp_path, read_with_ds_mode, implicit, relative, expected
):
    # The first plane is the zero of the optional relative scale. The
    # physical coordinates and the 0.8 mm spacing come from the positions.
    source = _read_reversed_stack(
        tmp_path, read_with_ds_mode, [-120.7, -119.9, -119.1], implicit, relative
    )
    original = [ds.get("SliceLocation") for ds in source]
    with localcontext() as ctx:
        ctx.prec = 3
        ctx.clear_flags()
        extended = extend(source, 1)
        assert not any(ctx.flags.values())
    assert [ds.get("SliceLocation") for ds in source] == original
    for end, z in [(0, "-121.5"), (-1, "-118.3")]:
        path = tmp_path / f"added-{end}.dcm"
        extended[end].save_as(path, enforce_file_format=True)
        saved = read_with_ds_mode(path)
        assert saved.original_encoding == (implicit, True)
        assert float(saved.ImagePositionPatient[2]) == float(z)
        if expected is None:
            assert "SliceLocation" not in saved
        else:
            raw = saved.get_item(0x00201041).value.rstrip(b" ")
            assert len(raw) <= 16
            assert Decimal(raw.decode("ascii")) == Decimal(expected[end])
            assert float(saved.SliceLocation) == float(expected[end])


@pytest.mark.pydicom
@pytest.mark.usefixtures("pydicom_behaviour")
def test_relative_location_must_fit_without_rounding(tmp_path, read_with_ds_mode):
    # The offset is +6 mm. At the upper end, 10.12345678901234 would
    # require 17 bytes even though the patient coordinate fits in 16.
    source = _read_reversed_stack(
        tmp_path,
        read_with_ds_mode,
        [1.12345678901234, 2.12345678901234, 3.12345678901234],
        implicit=False,
        relative=["7.12345678901234", "8.12345678901234", "9.12345678901234"],
    )
    extended = extend(source, 1)
    assert float(extended[0].SliceLocation) == 6.12345678901234
    path = tmp_path / "upper.dcm"
    extended[-1].save_as(path, enforce_file_format=True)
    saved = read_with_ds_mode(path)
    assert float(saved.ImagePositionPatient[2]) == 4.12345678901234
    assert "SliceLocation" not in saved


@pytest.mark.pydicom
@pytest.mark.usefixtures("pydicom_behaviour")
def test_relative_location_fits_without_a_leading_zero(tmp_path, read_with_ds_mode):
    # One 1 mm step below the first location fits exactly in 16 bytes.
    source = _read_reversed_stack(
        tmp_path,
        read_with_ds_mode,
        [1.12, 2.12, 3.12],
        implicit=True,
        relative=["0.12345678901234", "1.12345678901234", "2.12345678901234"],
    )
    path = tmp_path / "lower.dcm"
    extend(source, 1)[0].save_as(path, enforce_file_format=True)
    saved = read_with_ds_mode(path)
    assert float(saved.ImagePositionPatient[2]) == 0.12
    assert saved.get_item(0x00201041).value == b"-.87654321098766"
    assert float(saved.SliceLocation) == -0.87654321098766


@pytest.mark.pydicom
def test_out_of_order():
    initial_sop_instance_uids = _generate_uids(4)
    final_sop_instance_uids = _generate_uids(7)

    initial_series_uid = _uid.generate_uid()
    final_series_uid = _uid.generate_uid()

    number_of_slices_to_add = 3
    initial_slice_locations = [7, 3, 1, 5]
    expected_slice_locations = [-5, -3, -1, 1, 3, 5, 7]

    initial_datasets = _make_datasets(
        initial_series_uid, initial_sop_instance_uids, initial_slice_locations
    )
    expected_datasets = _make_datasets(
        final_series_uid, final_sop_instance_uids, expected_slice_locations
    )

    resulting_datasets = deepcopy(initial_datasets)

    _extend_datasets(
        resulting_datasets,
        0,
        number_of_slices_to_add,
        series_instance_uid=final_series_uid,
        sop_instance_uids=final_sop_instance_uids,
    )

    assert resulting_datasets != initial_datasets

    sorted_expected_slice_locations = sorted(expected_slice_locations)

    for eval_ds, ref_ds, slice_loc in zip(
        resulting_datasets, expected_datasets, sorted_expected_slice_locations
    ):
        assert eval_ds.ImagePositionPatient == ref_ds.ImagePositionPatient
        assert eval_ds.ImagePositionPatient[-1] == slice_loc

    assert resulting_datasets == expected_datasets


@pytest.mark.pydicom
def test_extend_datasets():
    initial_sop_instance_uids = _generate_uids(4)
    final_sop_instance_uids = _generate_uids(7)

    initial_series_uid = _uid.generate_uid()
    final_series_uid = _uid.generate_uid()

    number_of_slices_to_add = 3
    initial_slice_locations = [1, 3, 5, 7]
    expected_slice_locations_left = [-5, -3, -1, 1, 3, 5, 7]
    expected_slice_locations_right = [1, 3, 5, 7, 9, 11, 13]

    initial_datasets = _make_datasets(
        initial_series_uid, initial_sop_instance_uids, initial_slice_locations
    )
    expected_datasets_left = _make_datasets(
        final_series_uid, final_sop_instance_uids, expected_slice_locations_left
    )
    expected_datasets_right = _make_datasets(
        final_series_uid, final_sop_instance_uids, expected_slice_locations_right
    )

    resulting_datasets_left = deepcopy(initial_datasets)
    resulting_datasets_right = deepcopy(initial_datasets)

    _extend_datasets(
        resulting_datasets_left,
        0,
        number_of_slices_to_add,
        series_instance_uid=final_series_uid,
        sop_instance_uids=final_sop_instance_uids,
    )
    _extend_datasets(
        resulting_datasets_right,
        -1,
        number_of_slices_to_add,
        series_instance_uid=final_series_uid,
        sop_instance_uids=final_sop_instance_uids,
    )

    assert resulting_datasets_left != initial_datasets
    assert resulting_datasets_left == expected_datasets_left

    assert resulting_datasets_right != initial_datasets
    assert resulting_datasets_right == expected_datasets_right


def _make_datasets(series_instance_uid, sop_instance_uids, slice_locations):
    initial_datasets = [
        dicom_dataset_from_dict(
            {
                "SeriesInstanceUID": series_instance_uid,
                "SOPInstanceUID": sop_instance_uid,
                "InstanceNumber": str(i),
                "SliceLocation": str(float(slice_location)),
                "ImagePositionPatient": ["0.0", "0.0", str(float(slice_location))],
                "ImageOrientationPatient": [1, 0, 0, 0, 1, 0],
                "PatientPosition": "HFS",
            }
        )
        for i, (sop_instance_uid, slice_location) in enumerate(
            zip(sop_instance_uids, slice_locations)
        )
    ]

    return _convert_datasets_to_deque(initial_datasets)
