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

"""Identity and sensitive content of saved, derived doses."""

import pickle

from pymedphys._imports import numpy as np
from pymedphys._imports import pydicom, pytest

import pymedphys
from pymedphys._dicom import dose

from .test_dose_sum import _only_item, _plan_dose, _round_trip, _sequence_items

pytestmark = pytest.mark.pydicom
SENSITIVE = 0x0008001D
SYNTAXES = (pydicom.uid.ExplicitVRLittleEndian, pydicom.uid.ImplicitVRLittleEndian)


def _code(value, scheme="99SITE"):
    item = pydicom.Dataset()
    item.CodingSchemeDesignator = scheme
    item.CodeValue = value
    item.CodeMeaning = "Example"
    return item


def _source(index, syntax, identity, *, registry=False):
    ds = _plan_dose(index, pixel_values=np.full((3, 4, 5), 100))
    ds.file_meta.TransferSyntaxUID = syntax
    ds.DoseGridScaling = 1
    if identity:
        definition = pydicom.Dataset()
        definition.CodingSchemeDesignator = "99SITE"
        if registry:
            definition.CodingSchemeRegistry = "Example"
            definition.CodingSchemeExternalID = identity
        else:
            definition.CodingSchemeUID = identity
        ds.CodingSchemeIdentificationSequence = [definition]
    return ds


@pytest.mark.parametrize("left", SYNTAXES)
@pytest.mark.parametrize("right", SYNTAXES)
@pytest.mark.parametrize("registry", [True, False])
@pytest.mark.parametrize("identity", [None, "2.25.3", "2.25.4"])
def test_quantity_requires_the_same_dictionary(left, right, registry, identity):
    a = _source(1, left, "2.25.3", registry=registry)
    b = _source(2, right, identity, registry=registry)
    for ds in (a, b):
        ds.DoseUnits = "CODED"
        unit = _code("Q")
        unit.CodingSchemeVersion = "1"
        ds.add_new(0x30040020, "SQ", [unit])
    b[0x30040020].value[0].CodeMeaning = "Translation"
    ref, eva = [pymedphys.dicom.dose_grid(_round_trip(ds)) for ds in (a, b)]
    a.DoseUnits = b.DoseUnits = "RELATIVE"
    inputs = [_round_trip(ds) for ds in (a, b)]
    if identity == "2.25.3":
        assert pymedphys.gamma(ref, eva, 3, 2, interpolator="scipy").counts.passed == 60
        summed = _round_trip(dose.sum_doses_in_datasets(inputs))
        np.testing.assert_allclose(
            dose.dose_from_dataset(summed),
            200,
            rtol=0,
            atol=float(summed.DoseGridScaling) / 2,
        )
        return

    # 100 Q could mean 2 Gy in one scheme and 0.2 Gy in the other.
    # An identical spelling cannot justify a 60/60 pass or adding to 200.
    for first, second in [(ref, eva), (eva.relative_to(100), ref.relative_to(100))]:
        with pytest.raises(ValueError, match="coding scheme"):
            pymedphys.gamma(first, second, 3, 2, interpolator="scipy")
    with pytest.raises(ValueError, match="coding scheme"):
        dose.sum_doses_in_datasets(inputs)


def test_explicit_scheme_cannot_redefine_gray():
    ds = _source(1, SYNTAXES[0], "2.25.3")
    ds.CodingSchemeIdentificationSequence[0].CodingSchemeDesignator = "UCUM"
    ds.add_new(0x30040020, "SQ", [_code("Gy", "UCUM")])
    with pytest.raises(ValueError, match="coding scheme"):
        pymedphys.dicom.dose_grid(ds)


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("syntax", SYNTAXES)
@pytest.mark.parametrize("case", ["negative", "positive", "unknown", "visual"])
def test_negative_assessment_only_describes_the_source(reverse, syntax, case):
    a, b = _source(1, syntax, None), _source(2, syntax, None)
    a.add_new(SENSITIVE, "SQ", [_code("131390", "DCM")])
    if case == "visual":
        b.RecognizableVisualFeatures = "YES"
    elif case != "unknown":
        b.add_new(
            SENSITIVE,
            "SQ",
            [_code("131390" if case == "negative" else "131393", "DCM")],
        )
    sources = [_round_trip(ds) for ds in ((b, a) if reverse else (a, b))]
    result = dose.sum_doses_in_datasets(sources)
    result.file_meta.TransferSyntaxUID = pydicom.uid.ExplicitVRLittleEndian
    saved = _round_trip(result)
    if case in ("negative", "unknown"):
        assert SENSITIVE not in saved
    else:
        assert [item.CodeValue for item in saved[SENSITIVE].value] == ["131393"]


@pytest.mark.parametrize("nested", [False, True])
@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("identity", ["2.25.3", "2.25.4", None])
def test_imported_codes_keep_their_definitions(nested, reverse, identity):
    a = _source(1, SYNTAXES[0], "2.25.3")
    b = _source(2, SYNTAXES[1], identity)
    for ds, name in ((a, "X"), (b, "Y")):
        code = _code(name)
        if nested:
            parent = _code("131393", "DCM")
            parent.EquivalentCodeSequence = [code]
            code = parent
        ds.add_new(SENSITIVE, "SQ", [code])
    if identity is None:
        # This source does not use the scheme. The other supplies it.
        del b[SENSITIVE]
    sources = [_round_trip(ds) for ds in ((b, a) if reverse else (a, b))]
    if identity == "2.25.4":
        with pytest.raises(ValueError, match="coding scheme"):
            dose.sum_doses_in_datasets(sources)
        return
    result = dose.sum_doses_in_datasets(sources)
    result.file_meta.TransferSyntaxUID = pydicom.uid.ExplicitVRLittleEndian
    saved = _round_trip(result)
    (definition,) = saved.CodingSchemeIdentificationSequence
    assert definition.CodingSchemeUID == "2.25.3"
    items = saved[SENSITIVE].value
    if nested:
        items = [i.EquivalentCodeSequence[0] for i in items]
    assert {item.CodeValue for item in items} == ({"X", "Y"} if identity else {"X"})


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("version", ["1", "2"])
def test_sensitivity_version_must_match_its_dictionary(reverse, version):
    a, b = _source(1, SYNTAXES[0], "2.25.3"), _source(2, SYNTAXES[1], None)
    a.CodingSchemeIdentificationSequence[0].CodingSchemeVersion = "1"
    item = _code("A")
    item.CodingSchemeVersion = version
    a.add_new(SENSITIVE, "SQ", [item])
    sources = [_round_trip(ds) for ds in ((b, a) if reverse else (a, b))]
    if version == "2":
        with pytest.raises(ValueError, match="coding scheme"):
            dose.sum_doses_in_datasets(sources)
    else:
        assert dose.sum_doses_in_datasets(sources)[SENSITIVE].value[0].CodeValue == "A"


@pytest.mark.parametrize("reverse", [False, True])
def test_registered_dcm_identity_is_implicit_in_the_standard(reverse):
    a, b = (
        _source(1, SYNTAXES[0], "1.2.840.10008.2.16.4"),
        _source(2, SYNTAXES[1], None),
    )
    a.CodingSchemeIdentificationSequence[0].CodingSchemeDesignator = "DCM"
    for ds in (a, b):
        ds.add_new(SENSITIVE, "SQ", [_code("131393", "DCM")])
    sources = [_round_trip(ds) for ds in ((b, a) if reverse else (a, b))]
    (item,) = dose.sum_doses_in_datasets(sources)[SENSITIVE].value
    assert item.CodeValue == "131393"


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("identity", ["2.25.3", "2.25.4"])
def test_algorithm_family_requires_same_dictionary(reverse, identity):
    a, b = _source(1, SYNTAXES[0], "2.25.3"), _source(2, SYNTAXES[1], identity)
    for ds in (a, b):
        algorithm = pydicom.Dataset()
        algorithm.AlgorithmFamilyCodeSequence = [_code("X")]
        model = pydicom.Dataset()
        model.add_new(0x30040081, "SQ", [algorithm])
        ds.add_new(0x30040080, "SQ", [model])
    sources = [_round_trip(ds) for ds in ((b, a) if reverse else (a, b))]
    if identity == "2.25.4":
        with pytest.raises(ValueError, match="coding scheme"):
            dose.sum_doses_in_datasets(sources)
    else:
        assert 0x30040080 in dose.sum_doses_in_datasets(sources)


def test_new_sensitivity_dictionary_cannot_rebind_other_retained_codes():
    a = _source(1, SYNTAXES[0], None)
    b = _source(2, SYNTAXES[1], "2.25.3")
    a.ProcedureCodeSequence = [_code("A")]
    b.add_new(SENSITIVE, "SQ", [_code("B")])
    with pytest.raises(ValueError, match="coding scheme"):
        dose.sum_doses_in_datasets([_round_trip(a), _round_trip(b)])


def _unit_source(number, syntax, scale, *, uid=None, direct=False, relative=False):
    ds = _source(number, syntax, uid)
    ds.DoseUnits = "RELATIVE" if relative else "CODED"
    standard = _code(scale, "UCUM")
    local = _code("Q")
    local.EquivalentCodeSequence = [standard]
    # Code Meaning is display text, even when it looks like a unit.
    local.CodeMeaning = "Gy" if number == 1 else "Translation"
    ds.add_new(0x30040020, "SQ", [standard if direct else local])
    return ds


@pytest.mark.parametrize("left", SYNTAXES)
@pytest.mark.parametrize("right", SYNTAXES)
@pytest.mark.parametrize("direct", [True, False])
@pytest.mark.parametrize(
    "scale,reference", [("Gy", 100), ("cGy", 10000), ("mGy", 100000)]
)
def test_gamma_respects_explicit_equivalent_scales(
    left, right, direct, scale, reference
):
    a = _unit_source(1, left, "Gy", direct=direct)
    b = _unit_source(2, right, scale)
    first, second = (pymedphys.dicom.dose_grid(_round_trip(ds)) for ds in (a, b))
    for pair in ((first, second), (second, first)):
        if scale == "Gy":
            assert pymedphys.gamma(*pair, 3, 2, interpolator="scipy").passed == 60
        else:
            with pytest.raises(ValueError, match="DoseUnits"):
                pymedphys.gamma(*pair, 3, 2, interpolator="scipy")

    # Each field is constant. No non-zero separation can reduce gamma.
    result = pymedphys.gamma(
        first.relative_to(100),
        second.relative_to(reference),
        3,
        2,
        interpolator="scipy",
        search_step_fraction=1,
    )
    expected = (1 - 100 / reference) / 0.03
    np.testing.assert_allclose(result.values, expected, rtol=1e-14, atol=0)
    assert (result.passed, result.analysed) == (60 if scale == "Gy" else 0, 60)


@pytest.mark.parametrize("scale", ["1", "%"])
def test_relative_arithmetic_checks_equivalents_even_with_the_same_uid(scale):
    a, b = (
        _unit_source(i, syntax, unit, uid="2.25.101", relative=True)
        for i, syntax, unit in ((1, SYNTAXES[0], "1"), (2, SYNTAXES[1], scale))
    )
    for pair in ((a, b), (b, a)):
        sources = list(map(_round_trip, pair))
        grids = list(map(pymedphys.dicom.dose_grid, sources))
        if scale == "%":
            with pytest.raises(ValueError, match="relative units"):
                dose.sum_doses_in_datasets(sources)
            with pytest.raises(ValueError, match="DoseUnits"):
                pymedphys.gamma(*grids, 3, 2, interpolator="scipy")
        else:
            summed = _round_trip(dose.sum_doses_in_datasets(sources))
            np.testing.assert_allclose(
                dose.dose_from_dataset(summed),
                200,
                rtol=0,
                atol=float(summed.DoseGridScaling) / 2,
            )
            assert pymedphys.gamma(*grids, 3, 2, interpolator="scipy").passed == 60


def test_equivalent_code_and_definition_survive_grid_operations():
    source = _unit_source(1, SYNTAXES[1], "Gy", uid="2.25.101")
    unit = source[0x30040020].value[0]
    unit.EquivalentCodeSequence.append(_code("secondary", "99ALT"))
    definition = pydicom.Dataset()
    definition.CodingSchemeDesignator = "99ALT"
    definition.CodingSchemeUID = "2.25.123"
    source.CodingSchemeIdentificationSequence.append(definition)
    first = pymedphys.dicom.dose_grid(_round_trip(source))
    unit.EquivalentCodeSequence[0].CodeValue = "cGy"
    second = pymedphys.dicom.dose_grid(source)
    definition.CodingSchemeUID = "2.25.124"
    third = pymedphys.dicom.dose_grid(source)

    def transform(grid):
        plane = grid.isel(z=1).transpose("x", "y").ascending()
        return pickle.loads(
            pickle.dumps(plane.resample_like(plane).reorder_like(plane))
        )

    first, second, third = map(transform, (first, second, third))
    assert len(first.dose_units_code) == 4
    with pytest.raises(ValueError, match="DoseUnits"):
        pymedphys.gamma(first, second, 3, 2)
    with pytest.raises(ValueError, match="coding scheme"):
        pymedphys.gamma(first.relative_to(100), third.relative_to(10000), 3, 2)


def test_equivalents_cannot_contradict_a_single_declaration():
    ds = _unit_source(1, SYNTAXES[1], "Gy")
    unit = ds[0x30040020].value[0]
    unit.EquivalentCodeSequence.append(_code("cGy", "UCUM"))
    with pytest.raises(ValueError, match="DoseUnits"):
        pymedphys.dicom.dose_grid(_round_trip(ds))
    unit.EquivalentCodeSequence.pop()
    kind = _code("kind")
    kind.EquivalentCodeSequence = [_code("131401", "DCM")]
    ds.add_new(0x30040021, "SQ", [kind])
    with pytest.raises(ValueError, match="DoseType"):
        pymedphys.dicom.dose_grid(_round_trip(ds))


def test_equivalent_modifiers_are_compared_per_item():
    ds = _source(1, SYNTAXES[1], None)
    kind = _code("131400", "DCM")
    modifiers = [_code("A"), _code("B")]
    kind.add_new(0x30040022, "SQ", modifiers)
    ds.add_new(0x30040021, "SQ", [kind])

    def grid(values):
        for item, value in zip(modifiers, values, strict=True):
            item.EquivalentCodeSequence = [_code(value, "DCM")]
        return pymedphys.dicom.dose_grid(_round_trip(ds))

    with pytest.raises(ValueError, match="modifiers"):
        pymedphys.gamma(grid(["131406", "131407"]), grid(["131407", "131406"]), 3, 2)


def _diagnosis_sources(tag, left, right, *, nested, identity=None, undefined=False):
    a = _source(1, left, identity)
    b = _source(2, right, "2.25.101")
    diagnosis = _code("A")
    diagnosis.is_undefined_length_sequence_item = undefined
    a.add_new(tag, "SQ", [diagnosis])
    a[tag].is_undefined_length = undefined
    category = _code("X")
    category.DigitalSignaturesSequence = [pydicom.Dataset()]
    category.MACParametersSequence = [pydicom.Dataset()]
    if nested:
        parent = _code("131393", "DCM")
        parent.EquivalentCodeSequence = [category]
        category = parent
    b.add_new(SENSITIVE, "SQ", [category])
    b[SENSITIVE].is_undefined_length = undefined
    return a, b


@pytest.mark.parametrize("left", SYNTAXES)
@pytest.mark.parametrize("right", SYNTAXES)
@pytest.mark.parametrize("nested", [False, True])
@pytest.mark.parametrize("undefined", [False, True])
@pytest.mark.parametrize(
    "tag", [0x00081301, 0x00081302, 0x00081303, 0x00081304, 0x00081032]
)
def test_retained_codes_cannot_acquire_an_imported_definition(
    tag, left, right, nested, undefined
):
    a, b = _diagnosis_sources(tag, left, right, nested=nested, undefined=undefined)
    first, second = map(_round_trip, (a, b))
    for accessed in (False, True):
        if accessed:
            _ = first[tag].value, second[SENSITIVE].value
        original = first.get_item(tag)
        with pytest.raises(ValueError, match="coding scheme"):
            dose.sum_doses_in_datasets([first, second])
        assert first.get_item(tag) is original
        assert "CodingSchemeIdentificationSequence" not in first
    # In reverse order the diagnosis is not retained.
    result = _round_trip(dose.sum_doses_in_datasets([second, first]))
    assert tag not in result
    assert result.CodingSchemeIdentificationSequence[0].CodingSchemeUID == "2.25.101"


@pytest.mark.parametrize("identity,scheme", [("2.25.101", "99SITE"), (None, "99OTHER")])
@pytest.mark.parametrize("syntax", SYNTAXES)
def test_import_keeps_compatible_diagnoses_and_drops_only_output_signatures(
    tmp_path, identity, scheme, syntax
):
    tag = 0x00081301
    a, b = _diagnosis_sources(tag, syntax, SYNTAXES[1], nested=True, identity=identity)
    a[tag].value[0].CodingSchemeDesignator = scheme
    first, second = map(_round_trip, (a, b))
    result = dose.sum_doses_in_datasets([first, second])
    path = tmp_path / "result.dcm"
    result.save_as(path, enforce_file_format=True)
    saved = pydicom.dcmread(path)
    assert _only_item(saved, tag).CodingSchemeDesignator == scheme
    assert _only_item(saved, SENSITIVE).EquivalentCodeSequence[0].CodeValue == "X"
    assert saved.CodingSchemeIdentificationSequence[0].CodingSchemeUID == "2.25.101"
    for marker in (b"\xfa\xff\xfa\xff", b"\xfe\x4f\x01\x00"):
        assert marker not in path.read_bytes()
    original = _only_item(second, SENSITIVE).EquivalentCodeSequence[0]
    assert (
        "DigitalSignaturesSequence" in original and "MACParametersSequence" in original
    )


def test_model_translation_preserves_original_code_meaning():
    sources = []
    for i, syntax in enumerate(SYNTAXES, 1):
        ds = _source(i, syntax, "2.25.101")
        algorithm = pydicom.Dataset()
        code = _code("X")
        code.CodeMeaning = "Example" if i == 1 else "Exemple"
        algorithm.AlgorithmFamilyCodeSequence = [code]
        model = pydicom.Dataset()
        model.add_new(0x30040081, "SQ", [algorithm])
        ds.add_new(0x30040080, "SQ", [model])
        sources.append(_round_trip(ds))
    saved = _round_trip(dose.sum_doses_in_datasets(sources))
    algorithm = _only_item(_only_item(saved, 0x30040080), 0x30040081)
    assert algorithm.AlgorithmFamilyCodeSequence[0].CodeMeaning == "Example"


def _model_parameters(ds, units):
    parameters = []
    for value, name, unit in zip([1, 2], ["Width", "Depth"], units, strict=True):
        parameter = pydicom.Dataset()
        parameter.ValueType = "NUMERIC"
        parameter.ConceptNameCodeSequence = [_code(name)]
        parameter.NumericValue = value
        parameter.MeasurementUnitsCodeSequence = [unit]
        parameters.append(parameter)
    model = pydicom.Dataset()
    model.add_new(0x30040083, "SQ", parameters)
    ds.add_new(0x30040080, "SQ", [model])


@pytest.mark.parametrize("syntax", SYNTAXES)
@pytest.mark.parametrize("sharing", ["same", "shallow", "equivalent"])
def test_model_parameters_can_share_a_unit(syntax, sharing):
    first, second = [_source(i, syntax, None) for i in (1, 2)]
    mm = _code("mm", "UCUM")
    mm.CodeMeaning = "millimetre"
    units = [mm, mm.copy() if sharing == "shallow" else mm]
    if sharing == "equivalent":
        units = [_code("length"), _code("length")]
        for unit in units:
            unit.EquivalentCodeSequence = [mm]
    _model_parameters(first, units)
    # Serialisation makes the two occurrences independent.
    _model_parameters(second, units)
    second = _round_trip(second)
    saved = _round_trip(dose.sum_doses_in_datasets([first, second]))
    assert mm.CodeMeaning == "millimetre"
    model = _only_item(saved, 0x30040080)
    parameters = _sequence_items(model, 0x30040083)
    assert [item.NumericValue for item in parameters] == [1, 2]
    for item in parameters:
        unit = item.MeasurementUnitsCodeSequence[0]
        if sharing == "equivalent":
            unit = unit.EquivalentCodeSequence[0]
        assert (unit.CodeValue, unit.CodeMeaning) == ("mm", "millimetre")

    del mm.CodeMeaning
    with pytest.raises(ValueError, match="CodeMeaning"):
        dose.sum_doses_in_datasets([second, first])


@pytest.mark.parametrize("identity", [None, "2.25.101"])
@pytest.mark.parametrize("syntax", SYNTAXES)
def test_sum_leaves_deferred_source_data_unread(tmp_path, syntax, identity):
    tag = 0x00081301
    a, b = _diagnosis_sources(tag, syntax, SYNTAXES[1], nested=False, identity=identity)
    path = tmp_path / "deferred.dcm"
    a.save_as(path, enforce_file_format=True)
    first = pydicom.dcmread(path, defer_size=32)
    original = {
        key: first.get_item(key, keep_deferred=True) for key in (tag, 0x7FE00010)
    }
    assert all(item.value is None for item in original.values())
    if identity:
        result = dose.sum_doses_in_datasets([first, b])
        assert result[tag].value[0].CodeValue == "A"
    else:
        with pytest.raises(ValueError, match="coding scheme"):
            dose.sum_doses_in_datasets([first, b])
    for key, item in original.items():
        assert first.get_item(key, keep_deferred=True) is item


@pytest.mark.parametrize("tag", [0x00089215, 0x0008103F, 0x00080082])
def test_discarded_source_attributes_do_not_block_sensitivity_import(tag):
    a, b = _diagnosis_sources(tag, *SYNTAXES, nested=False)
    result = _round_trip(dose.sum_doses_in_datasets([a, b]))
    assert result[SENSITIVE].value[0].CodeValue == "X"
    assert result.CodingSchemeIdentificationSequence[0].CodingSchemeUID == "2.25.101"
    assert tag not in result or result[tag].value[0].CodingSchemeDesignator == "DCM"
    assert a[tag].value[0].CodeValue == "A"
