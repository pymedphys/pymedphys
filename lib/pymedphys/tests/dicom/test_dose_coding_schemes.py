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

from pymedphys._imports import numpy as np
from pymedphys._imports import pydicom, pytest

import pymedphys
from pymedphys._dicom import dose

from .test_dose_sum import _plan_dose, _round_trip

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
