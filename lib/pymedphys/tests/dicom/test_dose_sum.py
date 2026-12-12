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
