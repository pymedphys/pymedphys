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

"""RT Dose summation boundaries and plan references."""

import warnings
from io import BytesIO
from decimal import Decimal

from pymedphys._imports import numpy as np
from pymedphys._imports import pydicom, pytest

from pymedphys._dicom import dose

from ._synthetic_rtdose import DOSE_GRID_SCALING, rtdose


def _plan_dose(number, *, shift_mm=0.0, pixel_values=None):
    dataset = rtdose("HFS", position=(shift_mm, -20, 30), pixel_values=pixel_values)
    dataset.PatientID = "SYNTHETIC"
    dataset.FrameOfReferenceUID = "2.25.900"
    dataset.SOPClassUID = pydicom.uid.RTDoseStorage
    dataset.SOPInstanceUID = f"2.25.{100 + number}"
    plan = pydicom.Dataset()
    plan.ReferencedSOPClassUID = pydicom.uid.RTPlanStorage
    plan.ReferencedSOPInstanceUID = f"2.25.{number}"
    dataset.ReferencedRTPlanSequence = [plan]
    return dataset


@pytest.mark.pydicom
@pytest.mark.parametrize(
    "attribute, value, message",
    [
        ("PatientID", "OTHER", "Patient ID"),
        ("Modality", "CT", "DICOM RT Dose"),
        ("DoseSummationType", "BEAM", "PLAN"),
        ("DoseUnits", "RELATIVE", "same units"),
        ("DoseType", "ERROR", "DoseTypes"),
        ("DoseGridScaling", np.nan, "DoseGridScaling"),
        ("DoseGridScaling", -1, "DoseGridScaling"),
        ("DoseGridScaling", 0, "DoseGridScaling"),
        ("DoseGridScaling", None, "DoseGridScaling"),
        ("FrameOfReferenceUID", "2.25.901", "FrameOfReferenceUID"),
        ("FrameOfReferenceUID", "", "FrameOfReferenceUID"),
    ],
)
def test_sum_rejects_incompatible_input(attribute, value, message):
    first, second = _plan_dose(1), _plan_dose(2)
    setattr(second, attribute, value)
    with pytest.raises(ValueError, match=message):
        dose.sum_doses_in_datasets([first, second])


@pytest.mark.pydicom
@pytest.mark.parametrize("shift_mm", [0.009, 0.01, 0.011, 0.099, 0.1])
def test_sum_accepts_small_displacements_without_resampling(shift_mm):
    datasets = [_plan_dose(1), _plan_dose(2, shift_mm=shift_mm)]
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", UserWarning)
        summed = dose.sum_doses_in_datasets(datasets)

    if shift_mm > 0.01:
        assert len(caught) == 1
        assert "without resampling" in str(caught[0].message)
    else:
        assert not caught
    expected = 2 * np.arange(60).reshape(3, 4, 5) * DOSE_GRID_SCALING
    np.testing.assert_allclose(dose.dose_from_dataset(summed), expected, rtol=1e-6)


@pytest.mark.pydicom
def test_sum_rejects_displacement_above_acceptance_limit():
    datasets = [_plan_dose(1), _plan_dose(2, shift_mm=0.11)]
    with pytest.raises(ValueError, match=r"coincident coordinates.*within 0\.1 mm"):
        dose.sum_doses_in_datasets(datasets)


@pytest.mark.pydicom
def test_sum_keeps_the_reference_to_a_single_plan():
    summed = dose.sum_doses_in_datasets([_plan_dose(1)])
    assert summed.DoseSummationType == "PLAN"
    (plan,) = summed.ReferencedRTPlanSequence
    assert plan.ReferencedSOPInstanceUID == "2.25.1"


@pytest.mark.pydicom
def test_zero_sum_saves_all_plan_references_and_a_positive_scale(tmp_path):
    zeros = np.zeros((3, 4, 5), dtype=np.uint32)
    datasets = [_plan_dose(i, pixel_values=zeros) for i in (1, 2, 3)]
    datasets[1].ReferencedRTPlanSequence[
        0
    ].ReferencedSOPClassUID = pydicom.uid.RTIonPlanStorage
    with np.errstate(divide="raise", invalid="raise"):
        summed = dose.sum_doses_in_datasets(datasets)

    path = tmp_path / "sum.dcm"
    summed.save_as(path, enforce_file_format=True)
    saved = pydicom.dcmread(path)
    assert float(saved.DoseGridScaling) > 0
    decoded = saved.pixel_array * float(saved.DoseGridScaling)
    np.testing.assert_array_equal(decoded, zeros)
    assert saved.DoseSummationType == "MULTI_PLAN"
    assert saved.FrameOfReferenceUID == "2.25.900"
    assert len(saved.ReferencedRTPlanSequence) == 3
    for source, reference, copied in zip(
        datasets, saved.ReferencedRTPlanSequence, summed.ReferencedRTPlanSequence
    ):
        (original,) = source.ReferencedRTPlanSequence
        assert reference == original
        assert copied is not original


@pytest.mark.pydicom
@pytest.mark.parametrize("problem", ["missing", "empty", "multiple", "incomplete"])
def test_sum_rejects_partial_plan_references(problem):
    first, second = _plan_dose(1), _plan_dose(2)
    if problem == "missing":
        del second.ReferencedRTPlanSequence
    elif problem == "empty":
        second.ReferencedRTPlanSequence = []
    elif problem == "multiple":
        second.ReferencedRTPlanSequence.append(first.ReferencedRTPlanSequence[0])
    else:
        del second.ReferencedRTPlanSequence[0].ReferencedSOPInstanceUID
    with pytest.raises(ValueError, match="PLAN dose"):
        dose.sum_doses_in_datasets([first, second])


@pytest.mark.pydicom
def test_sum_rejects_repeated_plans():
    with pytest.raises(ValueError, match="distinct plans"):
        dose.sum_doses_in_datasets([_plan_dose(1), _plan_dose(2), _plan_dose(2)])


@pytest.mark.pydicom
def test_sum_refuses_unverified_coded_units():
    first, second = _plan_dose(1), _plan_dose(2)
    first.DoseUnits = second.DoseUnits = "CODED"
    with pytest.raises(ValueError, match="GY or RELATIVE"):
        dose.sum_doses_in_datasets([first, second])


@pytest.mark.pydicom
def test_source_dvh_is_neither_inherited_nor_modified():
    first, second = _plan_dose(1), _plan_dose(2)
    first.DVHSequence = [pydicom.Dataset()]
    first.DVHNormalizationPoint = [0, 0, 0]
    first.DVHNormalizationDoseValue = 70
    summed = dose.sum_doses_in_datasets([first, second])
    for keyword in (
        "DVHSequence",
        "DVHNormalizationPoint",
        "DVHNormalizationDoseValue",
    ):
        assert keyword in first
        assert keyword not in summed


def _round_trip(ds):
    buffer = BytesIO()
    ds.save_as(buffer, enforce_file_format=True)
    buffer.seek(0)
    return pydicom.dcmread(buffer)


@pytest.mark.pydicom
@pytest.mark.parametrize("both", [False, True])
@pytest.mark.parametrize("reverse", [False, True])
def test_sum_rebuilds_plan_and_source_references_without_overviews(both, reverse):
    datasets = [_plan_dose(1), _plan_dose(2)]
    for ds in datasets if both else datasets[:1]:
        overview = pydicom.Dataset()
        overview.PlanOverviewIndex = 1
        ds.PlanOverviewSequence = [overview]
        ds.ReferencedRTPlanSequence[0].ReferencedPlanOverviewIndex = 1
        ds.NormalizationPoint = [1, 2, 3]
        ds.ReferencedInstanceSequence = [pydicom.Dataset()]
        ds.DerivationCodeSequence = [pydicom.Dataset()]
        ds.add_new(0x30040016, "SQ", [pydicom.Dataset()])

    if reverse:
        datasets.reverse()
    summed = _round_trip(dose.sum_doses_in_datasets(datasets))
    assert summed.DoseSummationType == "MULTI_PLAN"
    assert summed.SOPInstanceUID == summed.file_meta.MediaStorageSOPInstanceUID
    assert summed.SOPInstanceUID not in {ds.SOPInstanceUID for ds in datasets}
    assert summed.DerivationCodeSequence[0].CodeValue == "121370"
    assert "PlanOverviewSequence" not in summed
    assert "NormalizationPoint" not in summed
    assert 0x30040016 not in summed
    for ds, plan, source in zip(
        datasets,
        summed.ReferencedRTPlanSequence,
        summed.ReferencedInstanceSequence,
        strict=True,
    ):
        assert (
            plan.ReferencedSOPInstanceUID
            == ds.ReferencedRTPlanSequence[0].ReferencedSOPInstanceUID
        )
        assert plan.ReferencedSOPClassUID == pydicom.uid.RTPlanStorage
        assert "ReferencedPlanOverviewIndex" not in plan
        assert source.ReferencedSOPClassUID == pydicom.uid.RTDoseStorage
        assert source.ReferencedSOPInstanceUID == ds.SOPInstanceUID
        assert source.PurposeOfReferenceCodeSequence[0].CodeValue == "121372"
        if "PlanOverviewSequence" in ds:
            assert ds.ReferencedRTPlanSequence[0].ReferencedPlanOverviewIndex == 1


@pytest.mark.pydicom
@pytest.mark.parametrize("decimal", [False, True])
@pytest.mark.parametrize("scaling", ["0.0001", "1e-120", "1e+120", "0.0000987654321"])
@pytest.mark.parametrize("zero", [False, True])
def test_saved_scale_quantises_to_the_nearest_code(decimal, scaling, zero):
    pixels = np.arange(60, dtype=np.uint32).reshape(3, 4, 5)
    if zero:
        pixels.fill(0)
    datasets = [_plan_dose(i, pixel_values=pixels) for i in (1, 2)]
    for ds in datasets:
        ds.DoseGridScaling = scaling

    previous = pydicom.config.use_DS_decimal
    try:
        pydicom.config.DS_decimal(decimal)
        sources = [_round_trip(ds) for ds in datasets]
        saved = _round_trip(dose.sum_doses_in_datasets(sources))
        # Inspect the file bytes before pydicom converts the DS value.
        raw = saved.get_item(0x3004000E).value
        assert len(raw) <= 16
        step = Decimal(raw.decode("ascii"))
        assert isinstance(saved.DoseGridScaling, Decimal) == decimal
        assert step.is_finite() and step > 0
        # Independent of both pydicom's pixel decoder and float arithmetic.
        for code, original in zip(
            np.frombuffer(saved.PixelData, dtype="<u4"), pixels.flat, strict=True
        ):
            expected = Decimal(scaling) * 2 * int(original)
            assert abs(int(code) * step - expected) <= step / 2
    finally:
        pydicom.config.DS_decimal(previous)


@pytest.mark.pydicom
@pytest.mark.parametrize("implicit", [False, True])
@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("difference", ["medium", "model", "heterogeneity", "absent"])
def test_sum_requires_compatible_calculation_metadata(implicit, reverse, difference):
    datasets = [_plan_dose(1), _plan_dose(2)]
    for ds in datasets:
        ds.file_meta.TransferSyntaxUID = (
            pydicom.uid.ImplicitVRLittleEndian
            if implicit
            else pydicom.uid.ExplicitVRLittleEndian
        )
        ds.add_new(0x30040084, "CS", "DOSE_TO_WATER")
        model = pydicom.Dataset()
        model.AlgorithmName = "A"
        ds.add_new(0x30040080, "SQ", [model])
        ds.TissueHeterogeneityCorrection = "WATER"

    # Matching media and models must also work on file-backed datasets
    # when pydicom's dictionary does not contain the 2026 attributes.
    summed = dose.sum_doses_in_datasets([_round_trip(ds) for ds in datasets])
    assert 0x30040084 in summed and 0x30040080 in summed
    if difference == "medium":
        datasets[1][0x30040084].value = "DOSE_TO_MEDIUM"
    elif difference == "model":
        datasets[1][0x30040080].value[0].AlgorithmName = "B"
    elif difference == "heterogeneity":
        datasets[1].TissueHeterogeneityCorrection = "IMAGE"
    else:
        del datasets[1][0x30040084]
    if reverse:
        datasets.reverse()
    with pytest.raises(ValueError, match="matching.*(medium|model|heterogeneity)"):
        dose.sum_doses_in_datasets([_round_trip(ds) for ds in datasets])


@pytest.mark.pydicom
def test_sum_rejects_mixed_types_of_identified_plans():
    first, second = _plan_dose(1), _plan_dose(2)
    second.DoseType = "EFFECTIVE"
    for pair in ((first, second), (second, first)):
        with pytest.raises(ValueError, match="matching DoseTypes"):
            dose.sum_doses_in_datasets(pair)


@pytest.mark.pydicom
def test_sum_rejects_an_overflowing_dose():
    ds = _plan_dose(1)
    ds.DoseGridScaling = "1e308"
    with pytest.raises(ValueError, match="finite"):
        dose.sum_doses_in_datasets([ds])


@pytest.mark.pydicom
def test_different_plan_references_cannot_make_a_duplicate_dose_distinct():
    first, second = _plan_dose(1), _plan_dose(2)
    second.SOPInstanceUID = first.SOPInstanceUID
    with pytest.raises(ValueError, match="instances must be distinct"):
        dose.sum_doses_in_datasets([first, second])


@pytest.mark.pydicom
def test_sum_rejects_a_contradictory_unit_in_either_order():
    first, second = _plan_dose(1), _plan_dose(2)
    unit = pydicom.Dataset()
    unit.CodingSchemeDesignator = "UCUM"
    unit.CodeValue = "cGy"
    unit.CodeMeaning = "Centigray"
    second.add_new(0x30040020, "SQ", [unit])
    for pair in ((first, second), (second, first)):
        with pytest.raises(ValueError, match="DoseUnits"):
            dose.sum_doses_in_datasets(pair)


@pytest.mark.pydicom
@pytest.mark.parametrize("padding", [65535, 0])
@pytest.mark.parametrize("use_range", [False, True])
def test_padding_never_contributes_to_physical_dose(padding, use_range):
    # With a common 65535 padding pixel and 0.01 Gy per count, a 20%
    # cutoff previously left only the padding and reported a false pass
    # for a 1 Gy reference against a 2 Gy field.
    pixels = np.full((3, 4, 5), 100, dtype="<u2")
    pixels.flat[0] = padding
    dataset = _plan_dose(1)
    dataset.BitsAllocated = dataset.BitsStored = 16
    dataset.HighBit = 15
    dataset.DoseGridScaling = "0.01"
    dataset.PixelPaddingValue = padding
    if use_range:
        dataset.PixelPaddingRangeLimit = 65534 if padding else 1
        pixels.flat[0] = dataset.PixelPaddingRangeLimit
    dataset.PixelData = pixels.tobytes()
    padded = _round_trip(dataset)
    unpadded = _plan_dose(2)
    for read in (
        dose.dose_grid,
        dose.dose_from_dataset,
        dose.zyx_and_dose_from_dataset,
    ):
        with pytest.raises(ValueError, match="PixelPadding"):
            read(padded)
    with pytest.raises(ValueError, match="PixelPadding"):
        dose.create_dvh("ROI", pydicom.Dataset(), padded)
    for pair in ([padded, unpadded], [unpadded, padded]):
        with pytest.raises(ValueError, match="PixelPadding"):
            dose.sum_doses_in_datasets(pair)


@pytest.mark.pydicom
def test_padding_range_without_value_is_rejected():
    dataset = _plan_dose(1)
    dataset.PixelPaddingRangeLimit = 1
    with pytest.raises(ValueError, match="PixelPaddingRangeLimit"):
        dose.dose_grid(dataset)


@pytest.mark.pydicom
@pytest.mark.parametrize("image_type", [None, ["ORIGINAL", "PRIMARY"]])
def test_saved_composition_has_its_own_provenance(image_type):
    sources = [_plan_dose(1), _plan_dose(2)]
    for i, source in enumerate(sources, start=1):
        ref = pydicom.Dataset()
        ref.ReferencedSOPClassUID = pydicom.uid.RTStructureSetStorage
        ref.ReferencedSOPInstanceUID = f"2.25.{200 + i}"
        source.ReferencedStructureSetSequence = [ref]
        source.DVHSequence = [pydicom.Dataset()]
        source.SOPInstanceStatus = "AO"
        source.DigitalSignaturesSequence = [pydicom.Dataset()]
        source.MACParametersSequence = [pydicom.Dataset()]
        if image_type:
            source.ImageType = image_type
        source.PixelData = (np.arange(60, dtype="<u4") + i).tobytes()
        source.DoseGridScaling = "0.01"

    saved = _round_trip(dose.sum_doses_in_datasets(sources))
    # PS3.3 C.7.6.1.1.2 and C.8.8.4. Keep neither ORIGINAL pixels nor
    # half of a DVH module. Each source refers to a different structure set.
    assert "ImageType" not in saved
    for keyword in (
        "ReferencedStructureSetSequence",
        "DVHSequence",
        "SOPInstanceStatus",
        "DigitalSignaturesSequence",
        "MACParametersSequence",
    ):
        assert keyword not in saved
        assert all(keyword in source for source in sources)
    assert [source.get("ImageType") for source in sources] == [image_type] * 2
    assert [s.ReferencedSOPInstanceUID for s in saved.ReferencedRTPlanSequence] == [
        "2.25.1",
        "2.25.2",
    ]
    assert [s.ReferencedSOPInstanceUID for s in saved.ReferencedInstanceSequence] == [
        "2.25.101",
        "2.25.102",
    ]
    assert saved.DerivationCodeSequence[0].CodeValue == "121370"
    step = Decimal(str(saved.DoseGridScaling))
    for i, code in enumerate(np.frombuffer(saved.PixelData, dtype="<u4")):
        expected = Decimal(2 * i + 3) / 100
        assert abs(int(code) * step - expected) <= step / 2


@pytest.mark.pydicom
def test_saved_scale_rounding_carry_fits_decimal_string():
    # A 16-byte input can yield a scale just below 10, rounded to
    # '10.00000000000000' (17 bytes) by pydicom 3.0.2.
    ds = _plan_dose(1, pixel_values=np.full((3, 4, 5), 24))
    ds.DoseGridScaling = "894784853.333333"
    saved = _round_trip(dose.sum_doses_in_datasets([ds]))
    raw = saved.get_item(0x3004000E).value
    assert len(raw) <= 16
    step = Decimal(raw.decode("ascii"))
    code = int(np.frombuffer(saved.PixelData, dtype="<u4")[0])
    assert abs(code * step - Decimal("894784853.333333") * 24) <= step / 2


@pytest.mark.pydicom
@pytest.mark.parametrize("reverse", [False, True])
def test_sum_refuses_to_drop_all_sources_when_only_one_lacks_an_identifier(reverse):
    sources = [_plan_dose(1), _plan_dose(2)]
    del sources[1].SOPInstanceUID
    with pytest.raises(ValueError, match="SOPInstanceUID"):
        dose.sum_doses_in_datasets(sources[::-1] if reverse else sources)


@pytest.mark.pydicom
@pytest.mark.parametrize("implicit", [True, False])
def test_sum_preserves_calculation_model_without_inheriting_its_signature(implicit):
    source = _plan_dose(1)
    source.file_meta.TransferSyntaxUID = (
        pydicom.uid.ImplicitVRLittleEndian
        if implicit
        else pydicom.uid.ExplicitVRLittleEndian
    )
    model = pydicom.Dataset()
    model.AlgorithmName = "Model"
    model.MACParametersSequence = [pydicom.Dataset()]
    model.DigitalSignaturesSequence = [pydicom.Dataset()]
    source.add_new(0x30040080, "SQ", [model])
    source.add_new(0x30040084, "CS", "DOSE_TO_MEDIUM")
    source = _round_trip(source)
    saved = _round_trip(dose.sum_doses_in_datasets([source]))
    # pydicom 3.0.2 lacks (3004,0080). Decode the actual implicit SQ
    # even if it has been read as UN in the older dictionary.
    for ds, signed in ((source, True), (saved, False)):
        raw = ds.get_item(0x30040080).value
        items = (
            pydicom.values.convert_SQ(raw, True, True)
            if implicit and isinstance(raw, bytes)
            else ds[0x30040080].value
        )
        (item,) = items
        assert item.AlgorithmName == "Model"
        assert ("DigitalSignaturesSequence" in item) == signed
        assert ("MACParametersSequence" in item) == signed
        medium = ds.get_item(0x30040084).value
        if isinstance(medium, bytes):
            medium = medium.decode("ascii").strip()
        assert medium == "DOSE_TO_MEDIUM"
