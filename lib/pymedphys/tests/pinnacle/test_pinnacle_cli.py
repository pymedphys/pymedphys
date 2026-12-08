# Copyright (C) 2026 Marchant Van der Walt
# Copyright (C) 2026 Matthew Jennings
# Copyright (C) 2020 South Western Sydney Local Health District,
# University of New South Wales

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

# This work is derived from:
# https://github.com/AndrewWAlexander/Pinnacle-tar-DICOM
# which is released under the following license:

# Copyright (c) [2017] [Colleen Henschel, Andrew Alexander]

# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:

# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.

# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.

# pylint: disable = redefined-outer-name

import logging
import os
import subprocess
import tempfile
from collections import Counter
from pathlib import Path
from zipfile import ZipFile

from pymedphys._imports import numpy as np
from pymedphys._imports import pydicom, pytest

from pymedphys._data import download
from pymedphys._pinnacle import pinnacle_cli
from pymedphys._utilities import test as pmp_test_utils
from pymedphys.cli import define_parser
from pymedphys.pinnacle import PinnacleExport

working_path = tempfile.mkdtemp()
data_path = os.path.join(working_path, "data")

# The root UID that PyMedPhys generates Pinnacle export UIDs under by default.
PYMEDPHYS_UID_ROOT = "1.2.826.0.1.3680043.10.202."

# The longest prefix that PS3.5 allows, less the room for a modality component
# ("1.", "2." or "3.") and a hash of 20 digits, in a UID of 64 characters.
LONGEST_UID_PREFIX = "1." + "2" * 39 + "."
FIRST_REFUSED_UID_PREFIX = "1." + "2" * 40 + "."

# A synthetic patient: just enough of the Pinnacle 'Patient' and 'plan.Trial'
# files to select a plan and generate its UIDs. It has no image set files.
SYNTHETIC_PATIENT = """\
PatientID = 1;
LastName = "Synthetic";
FirstName = "Test";
MiddleName = "";
MedicalRecordNumber = "SYNTHETIC1";
DateOfBirth = "2000-01-01";
ImageSetList ={
  ImageSet ={
    ImageSetID = 0;
  };
};
PlanList ={
  Plan ={
    PlanID = 0;
    PlanName = "Plan_0";
    PrimaryCTImageSetID = 0;
  };
};
"""

SYNTHETIC_TRIAL = """\
Trial ={
  Name = "Trial_1";
  ObjectVersion ={
    WriteTimeStamp = "2026-01-01 10:00:00";
  };
};
"""


def get_online_data(filename):
    return download.get_file_within_data_zip("pinnacle_test_data.zip", filename)


@pytest.fixture(scope="session")
def data():
    zip_ref = ZipFile(get_online_data("pinnacle_16.0_test_data.zip"), "r")
    zip_ref.extractall(data_path)
    zip_ref.close()

    return Path(data_path)


@pytest.mark.slow
def test_pinnacle_cli_output(data):
    output_path = tempfile.mkdtemp()

    for pinn_dir in data.joinpath("Pt1").joinpath("Pinnacle").iterdir():
        command = (
            [str(pmp_test_utils.get_executable_even_when_embedded()), "-m"]
            + "pymedphys pinnacle export".split()
            + [
                "-o",
                output_path,
                "-m",
                "CT",
                "-m",
                "RTSTRUCT",
                "-m",
                "RTDOSE",
                "-m",
                "RTPLAN",
                "-t",
                "Trial_1",
                pinn_dir.as_posix(),
            ]
        )

        subprocess.check_call(command)

    # Just check that the number of output files is what we expect
    # The output itself is checked in the other function tests
    assert len(os.listdir(output_path)) == 119


@pytest.mark.slow
def test_pinnacle_cli_list(data):
    for pinn_dir in data.joinpath("Pt1").joinpath("Pinnacle").iterdir():
        command = (
            [str(pmp_test_utils.get_executable_even_when_embedded()), "-m"]
            + "pymedphys pinnacle export".split()
            + ["-l", pinn_dir.as_posix()]
        )

        cli_output = str(subprocess.check_output(command))
        cli_output_parts = cli_output.split("\\n")
        assert "Plans and Trials" in cli_output_parts[0]
        assert "Plan_0" in cli_output_parts[1]
        assert "Trial_1" in cli_output_parts[2]
        assert "Images" in cli_output_parts[3]
        assert (
            "CT: 1.2.826.0.1.3680043.9.7225.3631975141391052922211556418733774032"
            in cli_output_parts[4]
        )


@pytest.mark.slow
def test_pinnacle_cli_missing_trial(data):
    output_path = tempfile.mkdtemp()

    for pinn_dir in data.joinpath("Pt1").joinpath("Pinnacle").iterdir():
        command = (
            [str(pmp_test_utils.get_executable_even_when_embedded()), "-m"]
            + "pymedphys pinnacle export".split()
            + ["-o", output_path, "-t", "nonexistenttrial", pinn_dir.as_posix()]
        )

        cli_output = str(subprocess.check_output(command))
        assert "No Trial: nonexistenttrial found in Plan" in cli_output


@pytest.mark.slow
@pytest.mark.pydicom
def test_pinnacle_cli_skip_roi(data):
    output_path = tempfile.mkdtemp()

    skip_roi_name = "Target"

    for pinn_dir in data.joinpath("Pt1").joinpath("Pinnacle").iterdir():
        command = (
            [str(pmp_test_utils.get_executable_even_when_embedded()), "-m"]
            + "pymedphys pinnacle export".split()
            + [
                "-o",
                output_path,
                "-m",
                "RTSTRUCT",
                "-r",
                skip_roi_name,
                "-t",
                "Trial_1",
                pinn_dir.as_posix(),
            ]
        )

        subprocess.check_call(command)

    # Check that the ROI excluded is not in the resulting RTStruct
    rts_dcm = os.listdir(output_path)[0]
    ds = pydicom.dcmread(os.path.join(output_path, rts_dcm))
    for roi in ds.StructureSetROISequence:
        assert roi.ROIName != skip_roi_name


@pytest.mark.slow
@pytest.mark.pydicom
def test_pinnacle_cli_native_tar(tmp_path):
    """Export the original Pinnacle TAR and compare its reference plan and dose."""
    # Chlap Phillip (2020), CC BY 4.0: https://doi.org/10.5281/zenodo.3900946.
    # Keep the native TAR unchanged, including its 33 names containing colons.
    paths = download.zip_data_paths("pinnacle_tar_test_data.zip")
    archive = next(path for path in paths if path.name == "test_pinnacle_16.0.tar.gz")
    output_path = tmp_path / "dicom"
    # Plan_2 is the plan used by the original Pinnacle export example.
    # Confine the CLI's extracted files to the test's temporary directory.
    result = subprocess.run(
        [
            str(pmp_test_utils.get_executable_even_when_embedded()),
            "-m",
            "pymedphys",
            "pinnacle",
            "export",
            str(archive),
            "-o",
            str(output_path),
            "-p",
            "Plan_2",
        ],
        env={
            **os.environ,
            **{name: str(tmp_path) for name in ("TMPDIR", "TMP", "TEMP")},
        },
        capture_output=True,
        check=False,
    )
    if result.returncode:
        # The CLI logs source identifiers; do not include its output in a failure.
        pytest.fail("The native Pinnacle TAR export command failed")

    datasets = [pydicom.dcmread(path) for path in output_path.iterdir()]
    assert Counter(dataset.Modality for dataset in datasets) == {
        "CT": 72,
        "RTSTRUCT": 1,
        "RTPLAN": 1,
        "RTDOSE": 1,
    }
    exported = {dataset.Modality: dataset for dataset in datasets}
    reference = {
        dataset.Modality: dataset
        for path in (archive.parent.parent / "dcm").glob("*.dcm")
        for dataset in [pydicom.dcmread(path)]
    }
    assert set(reference) == {"RTPLAN", "RTDOSE"}

    actual_dose = exported["RTDOSE"]
    reference_dose = reference["RTDOSE"]
    for attribute in (
        "ImageOrientationPatient",
        "ImagePositionPatient",
        "PixelSpacing",
        "GridFrameOffsetVector",
    ):
        assert np.allclose(
            getattr(actual_dose, attribute), getattr(reference_dose, attribute)
        )
    actual_values = actual_dose.pixel_array.astype(float) * actual_dose.DoseGridScaling
    reference_values = (
        reference_dose.pixel_array.astype(float) * reference_dose.DoseGridScaling
    )
    assert actual_values.shape == reference_values.shape
    assert np.allclose(actual_values, reference_values, atol=0.01, rtol=0)

    actual_beams = exported["RTPLAN"].BeamSequence
    reference_beams = reference["RTPLAN"].BeamSequence
    assert len(actual_beams) == len(reference_beams)
    assert [len(beam.ControlPointSequence) for beam in actual_beams] == [
        len(beam.ControlPointSequence) for beam in reference_beams
    ]


@pytest.fixture
def synthetic_patient(tmp_path):
    patient = tmp_path / "Patient_1"
    (patient / "Plan_0").mkdir(parents=True)
    (patient / "Patient").write_text(SYNTHETIC_PATIENT)
    (patient / "Plan_0" / "plan.Trial").write_text(SYNTHETIC_TRIAL)

    return patient


@pytest.fixture
def restore_cli_logger():
    """Remove the handler that each export_cli run adds to its logger."""
    logger = logging.getLogger(pinnacle_cli.__name__)
    original_handlers = list(logger.handlers)
    original_level = logger.level
    yield
    for handler in list(logger.handlers):
        if handler not in original_handlers:
            logger.removeHandler(handler)
            handler.close()
    logger.setLevel(original_level)


@pytest.mark.pydicom
@pytest.mark.usefixtures("restore_cli_logger")
@pytest.mark.parametrize(
    "uid_options, prefix",
    [
        pytest.param(["-u", "1.2.3.4."], "1.2.3.4.", id="uid-prefix"),
        pytest.param(
            ["-u", LONGEST_UID_PREFIX], LONGEST_UID_PREFIX, id="longest-uid-prefix"
        ),
        pytest.param([], PYMEDPHYS_UID_ROOT, id="default"),
    ],
)
def test_pinnacle_cli_uid_prefix(
    tmp_path, monkeypatch, synthetic_patient, uid_options, prefix
):
    """The RTPLAN, RTDOSE and RTSTRUCT instance UIDs start with the UID prefix.

    The exports write these UIDs and refer to one another by them. The synthetic
    patient has too little data to convert, so each conversion here records the
    three UIDs instead.
    """
    written = {}

    def record(modality):
        def convert(plan, *_):
            written[modality] = (
                plan.plan_inst_uid,
                plan.dose_inst_uid,
                plan.struct_inst_uid,
            )

        return convert

    for modality in ("struct", "plan", "dose"):
        monkeypatch.setattr(
            f"pymedphys._pinnacle.pinnacle.convert_{modality}", record(modality)
        )

    args = define_parser().parse_args(
        ["pinnacle", "export", str(synthetic_patient), "-o", str(tmp_path / "out")]
        + ["-m", "RTSTRUCT", "-m", "RTPLAN", "-m", "RTDOSE"]
        + uid_options
    )
    args.func(args)

    uids = written["struct"]
    assert written["plan"] == written["dose"] == uids
    assert len(set(uids)) == 3
    for uid in uids:
        assert uid.startswith(prefix)
        assert pydicom.uid.UID(uid).is_valid


@pytest.mark.pydicom
def test_setting_uid_prefix_regenerates_plan_uids(synthetic_patient):
    plan = PinnacleExport(str(synthetic_patient), logging.getLogger(__name__)).plans[0]
    assert plan.uid_prefix == PYMEDPHYS_UID_ROOT
    for uid in (plan.plan_inst_uid, plan.dose_inst_uid, plan.struct_inst_uid):
        assert uid.startswith(PYMEDPHYS_UID_ROOT)

    plan.uid_prefix = "1.2.3.4."

    assert plan.uid_prefix == "1.2.3.4."
    for uid in (plan.plan_inst_uid, plan.dose_inst_uid, plan.struct_inst_uid):
        assert uid.startswith("1.2.3.4.")


# A prefix must end with a full stop, and no component may have a leading zero.
@pytest.mark.pydicom
@pytest.mark.parametrize("prefix", ["1.2.3", "1.02.3."])
def test_invalid_uid_prefix_is_refused(synthetic_patient, prefix):
    plan = PinnacleExport(str(synthetic_patient), logging.getLogger(__name__)).plans[0]

    with pytest.raises(ValueError, match="UID prefix"):
        plan.uid_prefix = prefix

    assert plan.uid_prefix == PYMEDPHYS_UID_ROOT


def _generated_uids(plan):
    return (plan.plan_inst_uid, plan.dose_inst_uid, plan.struct_inst_uid)


@pytest.mark.pydicom
def test_longest_uid_prefix_leaves_room_for_distinct_uids(synthetic_patient):
    plan = PinnacleExport(str(synthetic_patient), logging.getLogger(__name__)).plans[0]

    plan.uid_prefix = LONGEST_UID_PREFIX
    first = _generated_uids(plan)
    plan.trial_info["Name"] = "Trial_2"
    plan.uid_prefix = LONGEST_UID_PREFIX
    second = _generated_uids(plan)

    for uid in first + second:
        assert uid.startswith(LONGEST_UID_PREFIX)
        assert len(uid) == 64
        assert pydicom.uid.UID(uid).is_valid
    # Two plans differ in each UID, within the 20 digits that are left
    assert all(a != b for a, b in zip(first, second))
    assert len(set(first + second)) == 6


# PS3.5 section 9: digits and full stops, no leading zero, 64 characters at most.
# A prefix that ends in a line feed is not one, nor is one in the namespace
# that DICOM reserves for the UIDs it defines.
@pytest.mark.pydicom
@pytest.mark.parametrize(
    "prefix",
    [
        pytest.param(FIRST_REFUSED_UID_PREFIX, id="first-too-long"),
        pytest.param("1." + "2" * 49 + ".", id="52-characters"),
        pytest.param("1." + "2" * 50 + ".", id="53-characters"),
        pytest.param("1.2.3.4.\n", id="line-feed"),
        pytest.param("1.2.3", id="no-final-full-stop"),
        pytest.param("1.02.3.", id="leading-zero"),
        pytest.param("", id="empty"),
        pytest.param("1.2.840.10008.", id="dicom-root"),
        pytest.param("1.2.840.10008.3.1.", id="inside-dicom-root"),
        pytest.param(None, id="not-a-string"),
    ],
)
def test_unusable_uid_prefix_is_refused_and_changes_nothing(synthetic_patient, prefix):
    plan = PinnacleExport(str(synthetic_patient), logging.getLogger(__name__)).plans[0]
    before = _generated_uids(plan)

    with pytest.raises(ValueError, match="UID prefix"):
        plan.uid_prefix = prefix

    assert plan.uid_prefix == PYMEDPHYS_UID_ROOT
    assert _generated_uids(plan) == before


@pytest.mark.pydicom
def test_prefix_that_only_resembles_the_dicom_root_is_accepted(synthetic_patient):
    plan = PinnacleExport(str(synthetic_patient), logging.getLogger(__name__)).plans[0]

    plan.uid_prefix = "1.2.840.100081."

    assert plan.uid_prefix == "1.2.840.100081."


@pytest.mark.pydicom
@pytest.mark.usefixtures("restore_cli_logger")
@pytest.mark.parametrize(
    "prefix",
    [
        pytest.param(FIRST_REFUSED_UID_PREFIX, id="too-long"),
        pytest.param("1.2.3.4.\n", id="line-feed"),
        pytest.param("1.2.840.10008.", id="dicom-root"),
    ],
)
def test_pinnacle_cli_refuses_an_unusable_uid_prefix_before_writing(
    tmp_path, monkeypatch, synthetic_patient, prefix
):
    """A refused prefix stops a CT and RT export before any file is written."""
    called = []
    for name in ("export_image", "export_struct", "export_plan", "export_dose"):
        monkeypatch.setattr(
            PinnacleExport, name, lambda *_, name=name, **__: called.append(name)
        )
    output = tmp_path / "out"
    args = define_parser().parse_args(
        ["pinnacle", "export", str(synthetic_patient), "-o", str(output)]
        + ["-m", "CT", "-m", "RTSTRUCT", "-m", "RTPLAN", "-m", "RTDOSE"]
        + ["-u", prefix]
    )

    with pytest.raises(SystemExit) as stopped:
        args.func(args)

    assert stopped.value.code == 1
    assert not called
    assert not output.exists()
