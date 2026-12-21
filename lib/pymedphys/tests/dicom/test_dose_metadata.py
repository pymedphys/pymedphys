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
    minimum = 0
    if kind == "ERROR":
        minimum = -40
        ds.PixelRepresentation = 1
        ds.PixelData = (np.arange(60, dtype="<i4") + minimum).tobytes()
    grid = pymedphys.dicom.dose_grid(ds, storage_order=stored)
    ds.DoseUnits = "CODED"
    assert grid.values.min() == pytest.approx(minimum * DOSE_GRID_SCALING)
    assert grid.values.max() == pytest.approx((minimum + 59) * DOSE_GRID_SCALING)
    plane = grid.isel(z=1).transpose("x", "y").ascending()
    target = plane.transpose("y", "x").isel(x=slice(None, None, -1))
    aligned = plane.reorder_like(target.with_values(np.zeros_like(target.values)))
    assert aligned.dims == target.dims
    np.testing.assert_array_equal(aligned.values, plane.values[::-1, :].T)
    for item in [
        grid,
        plane,
        plane.drop_fixed("z"),
        aligned,
        grid.resample_like(plane),
        plane.interp(x=float(np.mean(plane.coords["x"]))),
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
    relative = dose.relative_to(1.25)
    assert relative.dose_type_code == dose.dose_type_code
    assert relative.dose_type_modifiers == dose.dose_type_modifiers
    assert relative.dose_intent_code == dose.dose_intent_code
    ds.add_new(0x30040020, "SQ", [_item("A"), _item("B")])
    with pytest.raises(ValueError, match="one item"):
        pymedphys.dicom.dose_grid(ds)


@pytest.mark.parametrize(
    "keyword,value",
    [
        ("DoseUnits", "RELATIVE"),
        ("DoseType", "ERROR"),
        ("DoseType", "EFFECTIVE"),
        ("DoseUnits", None),
        ("DoseType", None),
    ],
)
def test_gamma_rejects_different_or_missing_quantities(keyword, value):
    ds = rtdose("HFS")
    reference = pymedphys.dicom.dose_grid(ds).isel(z=0)
    setattr(ds, keyword, value)
    evaluation = pymedphys.dicom.dose_grid(ds).isel(z=0)
    with pytest.raises(ValueError, match=keyword):
        pymedphys.gamma(reference, evaluation, 3, 2, interpolator="scipy")


def test_gamma_checks_code_identity_and_allows_different_summation_context():
    ds = rtdose("HFS")
    ds.DoseUnits = "CODED"
    unit = _item("A")
    ds.add_new(0x30040020, "SQ", [unit])
    reference = pymedphys.dicom.dose_grid(ds)
    ds.DoseSummationType = "BEAM"
    unit.CodeMeaning = "Translation"
    evaluation = pymedphys.dicom.dose_grid(ds)
    assert (
        pymedphys.gamma(
            reference, evaluation, 3, 2, interpolator="scipy"
        ).percent_passed
        == 100
    )
    unit.CodeValue = "B"
    other = pymedphys.dicom.dose_grid(ds)
    with pytest.raises(ValueError, match="source units"):
        pymedphys.gamma(reference.relative_to(70), other.relative_to(70), 3, 2)
    with pytest.raises(ValueError, match="DoseUnits"):
        pymedphys.gamma(reference, pymedphys.dicom.dose_grid(ds), 3, 2)
    del ds[0x30040020]
    with pytest.raises(ValueError, match="CODED"):
        pymedphys.gamma(reference, pymedphys.dicom.dose_grid(ds), 3, 2)


def test_distinct_type_modifiers_are_not_interchangeable():
    ds = rtdose("HFS")
    ds.DoseType = "CODED"
    kind = _item("TYPE")
    kind.add_new(0x30040022, "SQ", [_item("A")])
    ds.add_new(0x30040021, "SQ", [kind])
    ds.add_new(0x30040024, "SQ", [_item("INTENT")])
    reference = pymedphys.dicom.dose_grid(ds)
    kind[0x30040022].value[0].CodeValue = "B"
    other = pymedphys.dicom.dose_grid(ds)
    with pytest.raises(ValueError, match="modifiers"):
        pymedphys.gamma(reference, other, 3, 2)
    with pytest.raises(ValueError, match="modifiers"):
        pymedphys.gamma(reference.relative_to(70), other.relative_to(70), 3, 2)


def _known_dose():
    ds = rtdose("HFS")
    ds.DoseGridScaling = 1
    ds.PixelData = np.tile(np.array([0, 35, 70, 105], dtype="<u4"), 15).tobytes()
    return ds


def test_relative_dose_has_one_scale_and_preserves_the_reference():
    dose = pymedphys.dicom.dose_grid(_known_dose())
    assert dose.normalisation_dose is dose.normalisation_units is None
    result = dose.relative_to(70)
    assert dose.dose_units == "GY"
    assert dose.max() == 105
    np.testing.assert_equal(result.values.ravel()[:4], [0, 0.5, 1, 1.5])
    assert not result.values.flags.writeable
    assert not np.shares_memory(dose.values, result.values)
    assert dose.max_point().relative_to(70).values.item() == 1.5
    for grid in [
        result,
        result.isel(z=1),
        result.interp(x=result.coords["x"][0]),
        result.resample_like(dose),
        result.transpose("x", "y", "z"),
        result.max_point(),
        copy.copy(result),
        copy.deepcopy(result),
        pickle.loads(pickle.dumps(result)),
    ]:
        assert (grid.dose_units, grid.dose_type, grid.summation_type) == (
            "RELATIVE",
            "PHYSICAL",
            "PLAN",
        )
        assert grid.normalisation_dose == 70
        assert grid.normalisation_units == "GY"
        assert grid.normalisation_units_code is None
        with pytest.raises(ValueError, match="RELATIVE"):
            grid.relative_to(1)


def test_normalising_error_keeps_signed_values_and_the_original_unit_code():
    ds = _known_dose()
    ds.PixelRepresentation = 1
    ds.PixelData = np.tile(np.array([-35, 0, 35, 70], dtype="<i4"), 15).tobytes()
    ds.DoseType, ds.DoseUnits = "ERROR", "CODED"
    ds.add_new(0x30040020, "SQ", [_item("UNIT")])
    dose = pymedphys.dicom.dose_grid(ds)
    relative = dose.relative_to(np.float64(70))
    expected = np.tile([-0.5, 0.0, 0.5, 1.0], 15)
    np.testing.assert_array_equal(relative.values.ravel(), expected)
    assert relative.dose_type == "ERROR"
    assert relative.dose_units_code is None
    assert relative.normalisation_units == "CODED"
    assert relative.normalisation_units_code == dose.dose_units_code


@pytest.mark.parametrize(
    "value", [True, np.bool_(False), "70", [70], 1j, None, np.timedelta64(70, "ns")]
)
def test_normalisation_rejects_non_numeric_or_non_scalar_reference(value):
    with pytest.raises(TypeError, match="reference"):
        pymedphys.dicom.dose_grid(_known_dose()).relative_to(value)


@pytest.mark.parametrize("value", [0, -1, np.inf, -np.inf, np.nan, 10**400])
def test_normalisation_requires_positive_finite_reference(value):
    with pytest.raises(ValueError, match="reference"):
        pymedphys.dicom.dose_grid(_known_dose()).relative_to(value)


@pytest.mark.parametrize("units", [None, "UNKNOWN", "RELATIVE", "CODED"])
def test_normalisation_requires_known_source_units(units):
    ds = _known_dose()
    ds.DoseUnits = units
    with pytest.raises(ValueError, match="DoseUnits"):
        pymedphys.dicom.dose_grid(ds).relative_to(70)


def test_gamma_distinguishes_imported_and_explicit_relative_scales():
    ds = _known_dose()
    dose = pymedphys.dicom.dose_grid(ds)
    unity = dose.relative_to(70)
    ds.DoseUnits = "RELATIVE"
    imported = pymedphys.dicom.dose_grid(ds)
    assert imported.normalisation_dose is None
    assert imported.max() == 105
    for first, second in ((unity, imported), (imported, unity)):
        with pytest.raises(ValueError, match="relative dose"):
            pymedphys.gamma(first, second, 3, 2)
    ds.DoseUnits = "GY"
    ds.DoseGridScaling = 2
    scaled = pymedphys.dicom.dose_grid(ds).relative_to(140)
    assert (
        pymedphys.gamma(unity, scaled, 3, 2, interpolator="scipy").percent_passed == 100
    )


@pytest.mark.parametrize("coded", [False, True])
def test_normalised_gamma_can_compare_equivalent_gray_scales(coded):
    ds = _known_dose()
    if coded:
        ds.DoseUnits = "CODED"
        unit = _item("Gy")
        unit.CodingSchemeDesignator = "UCUM"
        ds.add_new(0x30040020, "SQ", [unit])
    dose = pymedphys.dicom.dose_grid(ds)
    ds.DoseGridScaling = 100
    ds.DoseUnits = "CODED"
    unit = _item("cGy")
    unit.CodingSchemeDesignator = "UCUM"
    ds.add_new(0x30040020, "SQ", [unit])
    centigray = pymedphys.dicom.dose_grid(ds)
    with pytest.raises(ValueError, match="DoseUnits"):
        pymedphys.gamma(dose, centigray, 3, 2)
    first, second = dose.relative_to(70), centigray.relative_to(7000)
    assert first.values.ravel()[1] == second.values.ravel()[1] == 0.5
    assert second.normalisation_units_code.value == "cGy"
    result = pymedphys.gamma(first, second, 3, 2, interpolator="scipy")
    assert result.counts.analysed == 45
    assert result.percent_passed == 100


@pytest.mark.parametrize("scheme,code", [("UCUM", "Gy/s"), ("99TEST", "cGy")])
def test_normalisation_does_not_override_incompatible_source_units(scheme, code):
    ds = _known_dose()
    first = pymedphys.dicom.dose_grid(ds).relative_to(70)
    ds.DoseUnits = "CODED"
    unit = _item(code)
    unit.CodingSchemeDesignator = scheme
    ds.add_new(0x30040020, "SQ", [unit])
    second = pymedphys.dicom.dose_grid(ds).relative_to(70)
    for pair in ((first, second), (second, first)):
        with pytest.raises(ValueError, match="source units"):
            pymedphys.gamma(*pair, 3, 2)


@pytest.mark.parametrize("scheme,code", [("UCUM", "cGy"), ("99TEST", "Gy")])
def test_reject_conflicting_gray_declarations(scheme, code):
    ds = _known_dose()
    reference = pymedphys.dicom.dose_grid(ds)
    item = _item(code)
    item.CodingSchemeDesignator = scheme
    ds.add_new(0x30040020, "SQ", [item])
    with pytest.raises(ValueError, match="DoseUnits"):
        pymedphys.gamma(reference, pymedphys.dicom.dose_grid(ds), 3, 2)
    with pytest.raises(ValueError, match="DoseUnits"):
        pymedphys.dicom.dose_grid(ds).relative_to(70)


def test_optional_gy_code_and_uncoded_gray_agree():
    ds = _known_dose()
    reference = pymedphys.dicom.dose_grid(ds)
    unit = _item("Gy")
    unit.CodingSchemeDesignator = "UCUM"
    ds.add_new(0x30040020, "SQ", [unit])
    result = pymedphys.gamma(
        reference, pymedphys.dicom.dose_grid(ds), 3, 2, interpolator="scipy"
    )
    assert result.counts.analysed == result.counts.passed == 45


@pytest.mark.parametrize(
    "missing", ["CodingSchemeDesignator", "CodeMeaning", "CodeValue"]
)
def test_dose_codes_require_complete_basic_code_macro(missing):
    ds = _known_dose()
    ds.DoseUnits = "CODED"
    unit = _item("UNIT")
    delattr(unit, missing)
    ds.add_new(0x30040020, "SQ", [unit])
    with pytest.raises(ValueError, match="code"):
        pymedphys.dicom.dose_grid(ds)


def test_unknown_enumerated_units_do_not_define_a_quantity():
    ds = _known_dose()
    ds.DoseUnits = "CGY"
    with pytest.raises(ValueError, match="DoseUnits"):
        grid = pymedphys.dicom.dose_grid(ds)
        pymedphys.gamma(grid, grid, 3, 2)


def test_coded_interpretation_needs_type_and_intent():
    ds = _known_dose()
    ds.DoseType = "CODED"
    with pytest.raises(ValueError, match="DoseType"):
        pymedphys.dicom.dose_grid(ds)
    ds.add_new(0x30040021, "SQ", [_item("TYPE")])
    with pytest.raises(ValueError, match="intent"):
        pymedphys.dicom.dose_grid(ds)


def test_gray_dose_cannot_describe_a_dose_rate():
    ds = _known_dose()
    kind = _item("131401")
    kind.CodingSchemeDesignator = "DCM"
    kind.CodeMeaning = "Dose Rate"
    ds.add_new(0x30040021, "SQ", [kind])
    with pytest.raises(ValueError, match="DoseType"):
        pymedphys.dicom.dose_grid(ds)


def test_one_relative_scale_in_percent_and_another_unspecified():
    ds = _known_dose()
    ds.DoseUnits = "RELATIVE"
    implicit = pymedphys.dicom.dose_grid(ds)
    unit = _item("%")
    unit.CodingSchemeDesignator = "UCUM"
    unit.CodeMeaning = "Percent"
    ds.add_new(0x30040020, "SQ", [unit])
    percent = pymedphys.dicom.dose_grid(ds)
    for pair in ((implicit, percent), (percent, implicit)):
        with pytest.raises(ValueError, match="DoseUnits"):
            pymedphys.gamma(*pair, 3, 2)


@pytest.mark.parametrize("units", ["GY", "Gy", "cGy", "mGy", "uGy"])
def test_coded_dose_rate_needs_rate_units(units):
    # DICOM PS3.16 CIDs 9586, 9587 and 9589.
    ds = _known_dose()
    ds.DoseType = "CODED"
    for tag, code, meaning in (
        (0x30040021, "131401", "Dose Rate"),
        (0x30040024, "131405", "For verification"),
    ):
        item = _item(code)
        item.CodingSchemeDesignator = "DCM"
        item.CodeMeaning = meaning
        ds.add_new(tag, "SQ", [item])

    unit = _item("Gy/s")
    unit.CodingSchemeDesignator = "UCUM"
    unit.CodeMeaning = "Gray/second"
    ds.DoseUnits = "CODED"
    ds.add_new(0x30040020, "SQ", [unit])
    rate = pymedphys.dicom.dose_grid(ds)
    assert rate.dose_units_code.value == "Gy/s"
    assert rate.dose_type_code.value == "131401"

    if units == "GY":
        ds.DoseUnits = "GY"
        del ds[0x30040020]
    else:
        unit.CodeValue = units
        unit.CodeMeaning = "Dose"
    with pytest.raises(ValueError, match="DoseType"):
        pymedphys.dicom.dose_grid(ds)
