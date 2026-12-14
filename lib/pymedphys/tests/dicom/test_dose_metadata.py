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

"""Dose interpretation is independent of the storage layout and sample scale."""

import copy
import pickle

from pymedphys._imports import numpy as np
from pymedphys._imports import pydicom, pytest

import pymedphys

from ._synthetic_rtdose import DOSE_GRID_SCALING, rtdose

pytestmark = pytest.mark.pydicom


@pytest.mark.parametrize("stored", [False, True])
@pytest.mark.parametrize(
    "units,kind,summation",
    [
        ("GY", "PHYSICAL", "PLAN"),
        ("RELATIVE", "EFFECTIVE", "BEAM"),
        ("GY", "ERROR", "FRACTION"),
        ("RELATIVE", "ERROR", "PLAN"),
    ],
)
def test_dose_interpretation_survives_selection_and_copy(
    stored, units, kind, summation
):
    ds = rtdose("FFDL")
    ds.DoseUnits, ds.DoseType, ds.DoseSummationType = units, kind, summation
    ds.PixelRepresentation = 1
    ds.PixelData = (np.arange(60, dtype="<i4") - 40).tobytes()
    grid = pymedphys.dicom.dose_grid(ds, storage_order=stored)
    ds.DoseUnits = "CODED"
    assert grid.values.min() == pytest.approx(-40 * DOSE_GRID_SCALING)
    plane = grid.isel(z=1).transpose("x", "y").ascending()
    for item in [
        grid,
        plane,
        plane.drop_fixed("z"),
        plane.conform_to(plane),
        copy.copy(plane),
        copy.deepcopy(plane),
        pickle.loads(pickle.dumps(plane)),
    ]:
        assert isinstance(item, pymedphys.dicom.DoseGrid)
        assert (item.dose_units, item.dose_type, item.summation_type) == (
            units,
            kind,
            summation,
        )
        with pytest.raises(AttributeError):
            item.dose_units = "GY"
    mask = plane.with_values(plane.values > 0)
    assert mask.__class__ is pymedphys.Grid
    assert mask.fixed_coords == plane.fixed_coords


def test_unspecified_terms_are_not_inferred_from_the_pixels():
    ds = rtdose("HFS")
    del ds.DoseUnits
    ds.DoseType = ""
    ds.DoseSummationType = None
    grid = pymedphys.dicom.dose_grid(ds)
    assert grid.dose_units is grid.dose_type is grid.summation_type is None


def _item(code):
    item = pydicom.Dataset()
    item.CodeValue = code
    item.CodingSchemeDesignator = "99TEST"
    item.CodeMeaning = "Example"
    return item


def test_coded_dose_is_a_snapshot_including_interpretation_modifiers():
    ds = rtdose("HFS")
    ds.DoseUnits = ds.DoseType = "CODED"
    kind = _item("TYPE")
    kind.add_new(0x30040022, "SQ", [_item("A"), _item("B")])
    ds.add_new(0x30040020, "SQ", [_item("UNIT")])
    ds.add_new(0x30040021, "SQ", [kind])
    ds.add_new(0x30040024, "SQ", [_item("INTENT")])
    dose = pymedphys.dicom.dose_grid(ds).isel(z=0)
    kind.CodeValue = "CHANGED"
    assert dose.dose_units_code.value == "UNIT"
    assert dose.dose_type_code == ("TYPE", "99TEST", None, "Example")
    assert [code.value for code in dose.dose_type_modifiers] == ["A", "B"]
    assert dose.dose_intent_code.value == "INTENT"
    ds.add_new(0x30040020, "SQ", [_item("A"), _item("B")])
    with pytest.raises(ValueError, match="one item"):
        pymedphys.dicom.dose_grid(ds)
