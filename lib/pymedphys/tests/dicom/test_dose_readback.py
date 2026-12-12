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

"""Exercise RT Dose decoding through on-disk DICOM encodings."""

from decimal import Decimal
from io import BytesIO

from pymedphys._imports import numpy as np
from pymedphys._imports import pydicom, pytest

import pymedphys
from pymedphys._dicom.dose import _dose_metadata

from ._synthetic_rtdose import rtdose

pytestmark = pytest.mark.pydicom


def _encoded(implicit, *, malformed=False):
    # With an HFS origin at z = 0, the frame offsets are patient z positions.
    ds = rtdose("HFS", position=(100.0, -200.0, 0.0))
    ds.file_meta = pydicom.dataset.FileMetaDataset()
    ds.file_meta.TransferSyntaxUID = (
        pydicom.uid.ImplicitVRLittleEndian
        if implicit
        else pydicom.uid.ExplicitVRLittleEndian
    )
    ds.SOPClassUID = pydicom.uid.RTDoseStorage
    ds.SOPInstanceUID = "1.2.3.4"
    ds.SpecificCharacterSet = "ISO_IR 192"
    unit = pydicom.Dataset()
    unit.CodeValue = "Gy"
    unit.CodingSchemeDesignator = "UCUM"
    unit.CodeMeaning = "Gray"
    modifier = pydicom.Dataset()
    modifier.CodeValue = "A"
    modifier.CodeMeaning = "Α"
    kind = pydicom.Dataset()
    kind.CodeValue = "TYPE"
    kind.add_new(0x30040022, "SQ", [modifier])
    ds.add_new(0x30040020, "SQ", [unit, unit] if malformed else [unit])
    ds.add_new(0x30040021, "SQ", [kind])
    ds.add_new(0x30040024, "SQ", [modifier])
    buf = BytesIO()
    pydicom.dcmwrite(buf, ds, enforce_file_format=True)
    buf.seek(0)
    return buf


@pytest.mark.parametrize("implicit", [True, False])
@pytest.mark.usefixtures("pydicom_behaviour")
def test_rt_dose_code_sequences(implicit):
    # Future pydicom mode can reject pixel reads. Exercise the code sequences
    # separately so this check covers both dictionary behaviours.
    ds = pydicom.dcmread(_encoded(implicit))
    metadata = _dose_metadata(ds)
    assert metadata.units_code == ("Gy", "UCUM", None, "Gray")
    assert metadata.type_code.value == "TYPE"
    assert metadata.modifiers[0].meaning == metadata.intent.meaning == "Α"
    with pytest.raises(ValueError, match="one item"):
        _dose_metadata(pydicom.dcmread(_encoded(implicit, malformed=True)))


@pytest.mark.parametrize("implicit", [True, False])
@pytest.mark.parametrize("decimal", [True, False])
def test_encoded_dose_interpolation(implicit, decimal):
    buf = _encoded(implicit)
    old = pydicom.config.use_DS_decimal
    try:
        pydicom.config.DS_decimal(decimal)
        ds = pydicom.dcmread(buf)
        grid = pymedphys.dicom.dose_grid(ds)
        assert grid.dose_units_code.value == "Gy"
        assert grid.values[1, 2, 3] == pytest.approx(0.0033)
        actual = pymedphys.dicom.dicom_dose_interpolate(([2.5], [-196], [109]), ds)
        assert actual.item() == pytest.approx(0.0033)
        frames = pymedphys.dicom.dicom_dose_interpolate(
            (ds.GridFrameOffsetVector, [-200.0], [100.0]), ds
        )
        np.testing.assert_allclose(frames, [[[0.0]], [[0.002]], [[0.004]]])
        alternate = ds.GridFrameOffsetVector[::2]
        for offsets in (alternate, tuple(alternate)):
            selected = pymedphys.dicom.dicom_dose_interpolate(
                (offsets, [-200.0], [100.0]), ds
            )
            np.testing.assert_allclose(selected, [[[0.0]], [[0.004]]])
        _, writable = pymedphys.dicom.zyx_and_dose_from_dataset(ds)
        assert writable.flags.writeable
        if decimal:
            assert isinstance(writable[1, 2, 3], Decimal)
    finally:
        pydicom.config.DS_decimal(old)


def test_interpolation_accepts_a_range():
    ds = rtdose("HFS", position=(100.0, -200.0, 0.0))
    row = pymedphys.dicom.dicom_dose_interpolate(
        ([0.0], [-200.0], range(100, 113, 3)), ds
    )
    np.testing.assert_allclose(row, [[[0.0, 0.0001, 0.0002, 0.0003, 0.0004]]])


@pytest.mark.parametrize(
    "vector",
    [
        [True, False],
        [True, 302.5],
        np.array([False, True]),
        np.ma.array([300.0, 302.5], mask=[False, True]),
        pydicom.multival.MultiValue(lambda item: item, [True, 302.5]),
    ],
)
def test_interpolation_rejects_boolean_or_masked_coordinates(vector):
    with pytest.raises(TypeError):
        pymedphys.dicom.dicom_dose_interpolate((vector, [-196], [109]), rtdose("HFS"))


def test_dose_system_is_already_stated():
    grid = pymedphys.dicom.dose_grid(rtdose("HFS"))
    assert grid.with_coordinate_system(grid.coordinate_system) is grid
    assert grid.dose_units == "GY"
    with pytest.raises(ValueError):
        grid.with_coordinate_system("other")


def _surface_plan(gantry=0):
    point = pydicom.Dataset()
    point.SurfaceEntryPoint = [106, -200, 302.5]
    point.GantryAngle = gantry
    beam = pydicom.Dataset()
    beam.ControlPointSequence = [point]
    plan = pydicom.Dataset()
    plan.BeamSequence = [beam]
    return plan


@pytest.mark.parametrize("direction", ["inline", "inplane", "crossline", "crossplane"])
def test_profiles_follow_the_requested_patient_direction(direction):
    # The stored index is 20 * slice + 5 * row + column. At 3 mm depth
    # the row is 1.5 and the central point is slice 1, column 2.
    ds = rtdose("HFS")
    offsets = [2.5, -1.25, 0, -1.25]
    step = 20 / 2.5 if direction.startswith("in") else 1 / 3
    expected = 1e-4 * (29.5 + step * np.array(offsets))
    actual = pymedphys.dicom.profile(offsets, 3, direction, ds, _surface_plan())
    np.testing.assert_allclose(actual, expected)
    single = pymedphys.dicom.profile([0], 3, direction, ds, _surface_plan())
    assert single.shape == ()
    assert single.item() == pytest.approx(0.00295)


def test_depths_preserve_order_and_convert_dicom_decimals():
    ds = rtdose("HFS")
    plan = _surface_plan()
    depths = [pydicom.valuerep.DSdecimal(number) for number in ("6", "0", "1", "1")]
    actual = pymedphys.dicom.depth_dose(depths, ds, plan)
    np.testing.assert_allclose(actual, [0.0037, 0.0022, 0.00245, 0.00245])
    assert pymedphys.dicom.depth_dose([3], ds, plan).shape == ()
    assert pymedphys.dicom.depth_dose([], ds, plan).shape == (0,)


@pytest.mark.parametrize(
    "invalid, error",
    [
        ([0, True], TypeError),
        (np.ma.array([1.0], mask=[True]), TypeError),
        ([[1.0]], ValueError),
        ([float("nan")], ValueError),
        ([20.0], ValueError),
    ],
)
def test_dose_queries_reject_invalid_positions_before_sampling(invalid, error):
    ds = rtdose("HFS")
    plan = _surface_plan()
    with pytest.raises(error):
        pymedphys.dicom.depth_dose(invalid, ds, plan)
    with pytest.raises(error):
        pymedphys.dicom.profile(invalid, 3, "inline", ds, plan)


def test_dose_queries_keep_geometry_restrictions():
    with pytest.raises(ValueError):
        pymedphys.dicom.depth_dose([0], rtdose("HFP"), _surface_plan())
    with pytest.raises(ValueError, match="Gantry"):
        pymedphys.dicom.profile([0], 3, "inline", rtdose("HFS"), _surface_plan(90))
