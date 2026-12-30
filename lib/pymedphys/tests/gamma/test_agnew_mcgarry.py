# Copyright (C) 2026 Matthew Jennings
# Copyright (C) 2018 Simon Biggs

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.


"""The tests given here are replicated using pymedphys.gamma from the
method given within the following paper:

> C. Agnew, C. McGarry, A tool to include gamma analysis software into a
> quality assurance program. Radiotherapy and Oncology (2016), >
http://dx.doi.org/10.1016/j.radonc.2015.11.034
"""

from pymedphys._imports import numpy as np
from pymedphys._imports import pydicom, pytest

import pymedphys
from pymedphys._data import download

# pylint: disable=C0103,C1801


def get_data_file(filename):
    return download.get_file_within_data_zip("gamma_test_data.zip", filename)


RANDOM_SUBSET = 50000


def dose_from_dataset(ds):
    pixels = ds.pixel_array
    dose = pixels * ds.DoseGridScaling

    return dose


def load_yx_from_dicom(ds):
    # The independent planar reader below is specific to these axial files.
    # DICOM PS3.3 C.7.6.2 gives row spacing before column spacing.
    assert tuple(ds.ImageOrientationPatient) == (1, 0, 0, 0, 1, 0)
    row_spacing, column_spacing = map(float, ds.PixelSpacing)
    x = float(ds.ImagePositionPatient[0]) + np.arange(ds.Columns) * column_spacing
    y = float(ds.ImagePositionPatient[1]) + np.arange(ds.Rows) * row_spacing
    return {"y": y, "x": x}


@pytest.mark.pydicom
def test_planar_reader_distinguishes_row_and_column_spacing():
    ds = pydicom.Dataset()
    ds.Rows, ds.Columns = 2, 3
    ds.ImagePositionPatient = [-10, 4, 6]
    ds.ImageOrientationPatient = [1, 0, 0, 0, 1, 0]
    ds.PixelSpacing = [2.5, 0.5]
    coords = load_yx_from_dicom(ds)
    np.testing.assert_array_equal(coords["y"], [4, 6.5])
    np.testing.assert_array_equal(coords["x"], [-10, -9.5, -9])


def run_gamma(
    filepath_ref,
    filepath_eval,
    random_subset=None,
    gamma_cap=1.1,
    dose_criterion=1,
    distance_criterion=1,
):
    if random_subset is not None:
        np.random.seed(42)

    ds_ref = pydicom.dcmread(filepath_ref)
    ds_eval = pydicom.dcmread(filepath_eval)

    reference = pymedphys.Grid(dose_from_dataset(ds_ref), load_yx_from_dicom(ds_ref))
    evaluation = pymedphys.Grid(dose_from_dataset(ds_eval), load_yx_from_dicom(ds_eval))
    return pymedphys.gamma(
        reference,
        evaluation,
        dose_criterion,
        distance_criterion,
        lower_dose_cutoff_percent=20,
        search_step_fraction=0.1,
        gamma_cap=gamma_cap,
        normalisation="local",
        skip_once_passed=True,
        random_subset=random_subset,
    )


def local_gamma(
    filepath_ref,
    filepath_eval,
    expected_percent_passed,
    random_subset=None,
    gamma_cap=1.1,
    dose_criterion=1,
    distance_criterion=1,
):
    result = run_gamma(
        filepath_ref,
        filepath_eval,
        random_subset,
        gamma_cap,
        dose_criterion,
        distance_criterion,
    )

    assert np.round(result.percent_passed, decimals=1) == expected_percent_passed


@pytest.mark.pydicom
def test_gamma_cap():
    local_gamma(
        get_data_file("H&N_VMAT_Reference_1mmPx.dcm"),
        get_data_file("H&N_VMAT_Evaluated_1mmPx.dcm"),
        93.6,
        random_subset=RANDOM_SUBSET,
        gamma_cap=1.4,
    )

    local_gamma(
        get_data_file("H&N_VMAT_Reference_1mmPx.dcm"),
        get_data_file("H&N_VMAT_Evaluated_1mmPx.dcm"),
        93.6,
        random_subset=RANDOM_SUBSET,
        gamma_cap=1.0001,
    )


@pytest.mark.pydicom
def test_local_gamma_1mm():
    local_gamma(
        get_data_file("H&N_VMAT_Reference_1mmPx.dcm"),
        get_data_file("H&N_VMAT_Evaluated_1mmPx.dcm"),
        93.6,
        random_subset=RANDOM_SUBSET,
    )


LOCAL_GAMMA_0_25_BASELINE = 96.9


@pytest.mark.pydicom
def test_local_gamma_0_25mm():
    local_gamma(
        get_data_file("H&N_VMAT_Reference_0_25mmPx.dcm"),
        get_data_file("H&N_VMAT_Evaluated_0_25mmPx.dcm"),
        LOCAL_GAMMA_0_25_BASELINE,
        random_subset=RANDOM_SUBSET,
    )


@pytest.mark.slow
@pytest.mark.pydicom
def test_multi_inputs():
    files = (
        get_data_file("H&N_VMAT_Reference_0_25mmPx.dcm"),
        get_data_file("H&N_VMAT_Evaluated_0_25mmPx.dcm"),
    )
    options = {"random_subset": RANDOM_SUBSET, "gamma_cap": 1.0001}
    results = run_gamma(
        *files, dose_criterion=[1, 0.2], distance_criterion=[1, 4], **options
    )

    # Each pair is searched at its own step, the distance criterion times
    # search_step_fraction, so a list gives what separate calls give. The
    # 1 mm pairs are unchanged. The 4 mm pairs were 99.8 and 99.2 while a list
    # searched them at a finer step than they get alone. With
    # search_step_fraction=0.025 the four pairs give 97.1, 99.9, 94.3 and
    # 99.6.
    baseline = {
        (1, 1): LOCAL_GAMMA_0_25_BASELINE,
        (1, 4): 99.4,
        (0.2, 1): 91.8,
        (0.2, 4): 90.4,
    }

    assert len(results) == len(baseline)
    for result, pair in zip(results, baseline, strict=True):
        settings = result.settings
        assert (settings.dose_criterion_percent, settings.distance_criterion_mm) == pair
        assert result.analysed == RANDOM_SUBSET
        assert np.round(result.percent_passed, decimals=1) == baseline[pair]

        alone = run_gamma(
            *files, dose_criterion=pair[0], distance_criterion=pair[1], **options
        )
        np.testing.assert_array_equal(result.values, alone.values, err_msg=str(pair))
