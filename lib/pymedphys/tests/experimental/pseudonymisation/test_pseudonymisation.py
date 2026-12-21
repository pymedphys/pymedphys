# Copyright (C) 2026 Marchant Van der Walt
# Copyright (C) 2026 Matthew Jennings
# Copyright (C) 2020 Stuart Swerdloff, Simon Biggs

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

import functools
import logging
import os
import pathlib
import subprocess
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from os.path import exists
from os.path import join as pjoin
from shutil import copyfile

from pymedphys._imports import pydicom, pytest, toml

import pymedphys._utilities.test as pmp_test_utils
from pymedphys import _config as pmp_config
from pymedphys._dicom.anonymise import (
    anonymise_dataset,
    anonymise_file,
    is_anonymised_directory,
    is_anonymised_file,
)
from pymedphys._dicom.constants.core import DICOM_SOP_CLASS_NAMES_MODE_PREFIXES
from pymedphys._dicom.utilities import remove_file
from pymedphys._experimental.pseudonymisation import strategy
from pymedphys.experimental import pseudonymisation as pseudonymisation_api
from pymedphys.tests.dicom.test_anonymise import (
    copy_test_file_into,
    dicom_dataset_from_dict,
    get_test_filepaths,
)


@pytest.mark.pydicom
def test_pseudonymise_file():
    identifying_keywords_for_pseudo = (
        pseudonymisation_api.get_default_pseudonymisation_keywords()
    )
    logging.info("Using pseudonymisation keywords")
    replacement_strategy = pseudonymisation_api.pseudonymisation_dispatch
    logging.info("Using pseudonymisation strategy")
    for test_file_path in get_test_filepaths():
        _test_pseudonymise_file_at_path(
            test_file_path,
            test_identifying_keywords=identifying_keywords_for_pseudo,
            test_replacement_strategy=replacement_strategy,
        )


def _assert_values_changed_and_not_hardcoded(test_file_path, pseudonymised_file_path):
    ds_input = pydicom.dcmread(test_file_path, force=True)
    ds_pseudo = pydicom.dcmread(pseudonymised_file_path, force=True)
    # simplistic stand-in to make sure *something* is happening
    assert ds_input["PatientID"].value != ds_pseudo["PatientID"].value
    # make sure that we are not accidentally using the hardcode replacement approach
    assert ds_pseudo["PatientID"].value not in ["", "Anonymous"]


@pytest.mark.pydicom
def test_pseudonymise_convenience_api(tmp_path):
    for source_path in get_test_filepaths():
        test_file_path = copy_test_file_into(tmp_path, source_path)
        output_file = pseudonymisation_api.pseudonymise(test_file_path)  # using facade
        assert exists(output_file)
        os.remove(output_file)

    with pytest.raises(FileNotFoundError):
        output_file = pseudonymisation_api.pseudonymise("/tmp/bogus_non_existent_file")

    with tempfile.TemporaryDirectory() as input_directory:
        for test_file_path in get_test_filepaths():
            test_base_name = os.path.basename(test_file_path)
            input_path = pathlib.Path(input_directory).joinpath(test_base_name)
            copyfile(test_file_path, input_path)

        with tempfile.TemporaryDirectory() as output_directory:
            pseudo_file_list = pseudonymisation_api.pseudonymise(
                input_directory, output_path=output_directory
            )
            assert pseudo_file_list is not None

            # just making sure that the values have changed and aren't
            # the hardcode values.
            for input_file, pseudo_file in zip(get_test_filepaths(), pseudo_file_list):
                _assert_values_changed_and_not_hardcoded(input_file, pseudo_file)


@pytest.mark.pydicom
def test_pseudonymise_leaves_patient_sex_unchanged(tmp_path):
    from pydicom.data import get_testdata_file

    # PatientSex is CS with enumerated values, so a hashed replacement would
    # break DICOM conformance. Use pydicom's bundled files to avoid downloads.
    for filename in ["rtplan.dcm", "CT_small.dcm"]:
        source_path = get_testdata_file(filename)
        ds_input = pydicom.dcmread(source_path, force=True)
        ds_input.PatientSex = "F"

        ds_pseudo = pseudonymisation_api.pseudonymise(ds_input)
        assert ds_pseudo.PatientSex == "F"
        assert ds_pseudo.PatientID != ds_input.PatientID

        input_path = tmp_path / os.path.basename(source_path)
        ds_input.save_as(input_path)
        output_file = pseudonymisation_api.pseudonymise(
            input_path, output_path=tmp_path / "output" / "pseudonymised.dcm"
        )
        ds_output = pydicom.dcmread(output_file, force=True)
        assert ds_output.PatientSex == "F"
        assert ds_output.PatientID != ds_input.PatientID


# The strategy stores these secrets in config.toml and caches them.
get_pepper = strategy._get_pepper  # pylint: disable = protected-access
get_epoch_jitter = strategy._get_epoch_jitter  # pylint: disable = protected-access


# Python's default on Western European versions of Windows, unless its UTF-8 mode
# is on, whatever the platform; a call that names an encoding overrides it.
_open_in_cp1252 = functools.partial(open, encoding="cp1252")


@pytest.fixture(name="config_dir")
def fixture_config_dir(tmp_path, monkeypatch):
    """An empty ``~/.pymedphys``, with no pepper or epoch jitter cached."""
    directory = tmp_path / ".pymedphys"
    directory.mkdir()
    monkeypatch.setattr(pmp_config, "config_dir_path", lambda: directory)

    get_pepper.cache_clear()
    get_epoch_jitter.cache_clear()
    yield directory
    get_pepper.cache_clear()
    get_epoch_jitter.cache_clear()


def test_saving_the_pepper_and_epoch_jitter_keeps_the_config_utf8(
    config_dir, monkeypatch
):
    # TOML files are UTF-8, whatever the platform's default encoding.
    monkeypatch.setattr(pmp_config, "open", _open_in_cp1252, raising=False)
    config_path = config_dir / "config.toml"
    target = config_dir / "shared.toml"
    original = "[[site]]\nname = 'Ávila'\n"
    target.write_text(original, encoding="utf-8-sig")
    config_path.write_text("redirect = 'shared.toml'\n", encoding="utf-8")

    # Both settings are saved in the per-user file, even after a redirect.

    pepper = get_pepper()
    assert pmp_config.get_config()["site"] == [{"name": "Ávila"}]
    epoch_jitter = get_epoch_jitter()
    assert target.read_text(encoding="utf-8-sig") == original

    assert toml.loads(config_path.read_text(encoding="utf-8")) == {
        "site": [{"name": "Ávila"}],
        "pseudo": {"pepper": pepper.decode("ascii"), "epoch_jitter": epoch_jitter},
    }


@pytest.mark.pydicom
def test_identifier_with_DS_vr():
    # PatientWeight is of type DS
    # Because the strategy is only applied when the identifier is found
    # in the dataset, the defect only surfaced in that circumstance
    replacement_strategy = pseudonymisation_api.pseudonymisation_dispatch
    logging.info("Using pseudonymisation strategy")
    identifying_keywords = ["PatientID", "PatientWeight"]
    ds_input = pydicom.Dataset()
    ds_input.PatientID = "ABC123"
    ds_input.PatientWeight = "73.2"
    # not expected to cause problems
    ds_pseudo = anonymise_dataset(
        ds_input,
        replacement_strategy=replacement_strategy,
        identifying_keywords=identifying_keywords,
    )
    assert ds_pseudo is not None
    assert ds_pseudo.PatientWeight != ds_input.PatientWeight
    assert ds_pseudo.PatientWeight <= (ds_input.PatientWeight * 10.0)
    assert ds_pseudo.PatientWeight >= (ds_input.PatientWeight * 0.1)


@pytest.mark.pydicom
def test_identifier_with_utc_DT_vr():
    # in the dataset, the defect only surfaced in that circumstance
    replacement_strategy = pseudonymisation_api.pseudonymisation_dispatch
    logging.info("Using pseudonymisation strategy")
    identifying_keywords = ["PatientID", "AcquisitionDateTime"]
    ds_input = pydicom.Dataset()
    ds_input.PatientID = "ABC123"
    ds_input.AcquisitionDateTime = "20161117094353+1100"
    # not expected to cause problems
    ds_pseudo = anonymise_dataset(
        ds_input,
        replacement_strategy=replacement_strategy,
        identifying_keywords=identifying_keywords,
    )
    assert ds_pseudo is not None


@pytest.mark.pydicom
def test_identifier_with_unknown_vr():
    # The fundamental feature being tested is behaviour in
    # response to a programmer error.
    # The programmer error is specification of an identifier that has a VR
    # that has not been addressed in the strategy.
    # However, because the strategy is only applied when the identifier is found
    # in the dataset, the error will only surface in that circumstance
    replacement_strategy = pseudonymisation_api.pseudonymisation_dispatch
    logging.info("Using pseudonymisation strategy")
    identifying_keywords_with_vr_unknown_to_strategy = ["CodingSchemeURL", "PatientID"]
    logging.info("Using keyword with VR = UR")

    # test the new "is_valid_strategy_for_keywords", which should indicate
    # that for the keywords supplied, the strategy will fail should it find
    # the keyword in the data (there is a VR it doesn't support)
    assert not pseudonymisation_api.is_valid_strategy_for_keywords(
        identifying_keywords_with_vr_unknown_to_strategy
    )
    ds_input = pydicom.Dataset()
    ds_input.PatientID = "ABC123"
    # not expected to cause problems if the identifier with unknown VR is not in the data
    assert (
        anonymise_dataset(
            ds_input,
            replacement_strategy=replacement_strategy,
            identifying_keywords=identifying_keywords_with_vr_unknown_to_strategy,
        )
        is not None
    )

    # should raise the error if the identifier with unknown VR is in the data
    with pytest.raises(KeyError):
        ds_input.CodingSchemeURL = "https://scheming.coders.co.nz"
        anonymise_dataset(
            ds_input,
            replacement_strategy=replacement_strategy,
            identifying_keywords=identifying_keywords_with_vr_unknown_to_strategy,
        )


@pytest.mark.pydicom
def test_identifier_is_sequence_vr():
    replacement_strategy = pseudonymisation_api.pseudonymisation_dispatch
    logging.info("Using pseudonymisation strategy")
    identifying_keywords_no_SQ = ["PatientID", "RequestedProcedureID"]
    identifying_keywords_with_SQ_vr = [
        "PatientID",
        "RequestedProcedureID",
        "RequestAttributesSequence",
    ]

    identifying_requested_procedure_id = "Tumour ID"
    non_identifying_scheduled_procedure_step_id = "Dual Energy"
    ds_input = dicom_dataset_from_dict(
        {
            "PatientID": "ABC123",
            "RequestAttributesSequence": [
                {
                    "RequestedProcedureID": identifying_requested_procedure_id,
                    "ScheduledProcedureStepID": non_identifying_scheduled_procedure_step_id,
                }
            ],
        }
    )
    # reality check.  earlier attempt at the input
    # was flawed based on a misunderstanding of dicom_dataset_from_dict
    assert ds_input.RequestAttributesSequence[0].RequestedProcedureID is not None

    ds_anon = anonymise_dataset(
        ds_input,
        replacement_strategy=replacement_strategy,
        identifying_keywords=identifying_keywords_with_SQ_vr,
    )
    # demonstrate that the entire sequence is emptied out
    # even though that might make the data fail compliance (if the sequence has type 1
    # or type 2)
    assert "RequestedProcedureID" not in ds_anon.RequestAttributesSequence[0]

    ds_anon = anonymise_dataset(
        ds_input,
        replacement_strategy=replacement_strategy,
        identifying_keywords=identifying_keywords_no_SQ,
    )
    # The sequence is not emptied out
    assert ds_anon.RequestAttributesSequence is not None
    assert ds_anon.RequestAttributesSequence[0] is not None

    assert ds_anon.RequestAttributesSequence[0].RequestedProcedureID is not None
    assert ds_anon.RequestAttributesSequence[0].ScheduledProcedureStepID is not None
    # but an element in the sequence that is an identifier has been pseudonymised
    assert (
        ds_anon.RequestAttributesSequence[0].RequestedProcedureID
        != identifying_requested_procedure_id
    )
    # and an element in the sequence that is not an identifier has been left as is
    assert (
        ds_anon.RequestAttributesSequence[0].ScheduledProcedureStepID
        == non_identifying_scheduled_procedure_step_id
    )


def _test_pseudonymise_file_at_path(
    test_file_path, test_identifying_keywords=None, test_replacement_strategy=None
):
    assert not is_anonymised_file(test_file_path)
    if test_identifying_keywords is None:
        identifying_keywords_for_pseudo = (
            pseudonymisation_api.get_default_pseudonymisation_keywords()
        )
        logging.info("Using pseudonymisation keywords")
    else:
        identifying_keywords_for_pseudo = test_identifying_keywords
    if test_replacement_strategy is None:
        replacement_strategy = pseudonymisation_api.pseudonymisation_dispatch
        logging.info("Using pseudonymisation strategy")
    else:
        replacement_strategy = test_replacement_strategy

    with tempfile.TemporaryDirectory() as output_directory:
        pseudonymised_file_path = anonymise_file(
            dicom_filepath=test_file_path,
            output_filepath=output_directory,
            delete_original_file=False,
            anonymise_filename=True,
            replace_values=True,
            # keywords_to_leave_unchanged=None,
            delete_private_tags=True,
            delete_unknown_tags=True,
            replacement_strategy=replacement_strategy,
            identifying_keywords=identifying_keywords_for_pseudo,
        )
        # debug print + Assert to force the print
        # print("Pseudonymised file at: ", pseudonymised_file_path)
        # assert False
        assert exists(pseudonymised_file_path)
        ds_input = pydicom.dcmread(test_file_path, force=True)
        ds_pseudo = pydicom.dcmread(pseudonymised_file_path, force=True)
        # simplistic stand-in to make sure *something* is happening
        assert ds_input["PatientID"].value != ds_pseudo["PatientID"].value
        # make sure that we are not accidentally using the hardcode replacement approach
        assert ds_pseudo["PatientID"].value not in ["", "Anonymous"]


@pytest.mark.slow
@pytest.mark.pydicom
@pytest.mark.skipif(
    "SUBPACKAGE" in os.environ, reason="Need to extract CLI out of subpackages"
)
def test_pseudonymise_cli(tmp_path):
    for test_file_path in get_test_filepaths():
        _test_pseudonymise_cli_for_file(tmp_path, test_file_path)


def _test_pseudonymise_cli_for_file(tmp_path, test_file_path):
    temp_filepath = pjoin(tmp_path, "test.dcm")
    try:
        logging.info("CLI test on %s", test_file_path)

        copyfile(test_file_path, temp_filepath)

        # Basic file pseudonymisation
        # Initially, just make sure it exits with zero and doesn't fail to generate output
        assert not is_anonymised_file(temp_filepath)

        # need the SOP Instance UID and SOP Class name to figure out the destination file name
        # but will also be using the dataset to do some comparisons.
        ds_input: pydicom.FileDataset = pydicom.dcmread(temp_filepath, force=True)

        pseudo_sop_instance_uid = pseudonymisation_api.pseudonymisation_dispatch["UI"](
            ds_input.SOPInstanceUID
        )

        sop_class_uid: pydicom.dataelem.DataElement = ds_input.SOPClassUID

        mode_prefix = DICOM_SOP_CLASS_NAMES_MODE_PREFIXES[
            sop_class_uid.name  # pylint: disable = no-member
        ]
        temp_anon_filepath = pjoin(
            tmp_path,
            "{}.{}_Anonymised.dcm".format(mode_prefix, pseudo_sop_instance_uid),
        )
        assert not exists(temp_anon_filepath)

        anon_file_command = (
            [pmp_test_utils.get_executable_even_when_embedded(), "-m"]
            + "pymedphys --verbose experimental dicom pseudonymise".split()
            + [temp_filepath]
        )
        logging.info("Command line: %s", anon_file_command)
        try:
            subprocess.check_call(anon_file_command)
            assert exists(temp_anon_filepath)
            # assert is_anonymised_file(temp_anon_filepath)
            assert exists(temp_filepath)

            ds_pseudo = pydicom.dcmread(temp_anon_filepath, force=True)
            assert ds_input["PatientID"].value != ds_pseudo["PatientID"].value
        finally:
            remove_file(temp_anon_filepath)

        # Basic dir anonymisation
        assert not is_anonymised_directory(tmp_path)
        assert not exists(temp_anon_filepath)

        anon_dir_command = (
            [pmp_test_utils.get_executable_even_when_embedded(), "-m"]
            + "pymedphys --verbose experimental dicom pseudonymise".split()
            + [str(tmp_path)]
        )
        try:
            subprocess.check_call(anon_dir_command)
            # assert is_anonymised_file(temp_anon_filepath)
            assert exists(temp_filepath)
        finally:
            remove_file(temp_anon_filepath)

        # anonymisation is no longer experimental, and we are no longer using an argument to it
        # So we longer need to confirm "experimental" anonymisation without --pseudo doesn't fail badly

    finally:
        remove_file(temp_filepath)


@pytest.mark.parametrize("get_setting", [get_pepper, get_epoch_jitter])
def test_partial_write_keeps_existing_settings(config_dir, monkeypatch, get_setting):
    path = config_dir / "config.toml"
    original = "name = 'Ávila'\n".encode("utf-8-sig")
    path.write_bytes(original)

    def interrupted_dump(_config, stream):
        stream.write("incomplete = ")
        raise OSError("interrupted save")

    with monkeypatch.context() as patch:
        patch.setattr(toml, "dump", interrupted_dump)
        with pytest.raises(OSError, match="interrupted save"):
            get_setting()

    assert path.read_bytes() == original
    assert not list(config_dir.glob("*.tmp"))
    get_setting()
    assert pmp_config.get_config()["name"] == "Ávila"


def test_read_failure_does_not_replace_existing_settings(config_dir, monkeypatch):
    path = config_dir / "config.toml"
    path.write_bytes(b"version = 0\n")

    def unreadable(*args, **kwargs):
        raise PermissionError("cannot read settings")

    monkeypatch.setattr(pmp_config, "open", unreadable, raising=False)
    with pytest.raises(PermissionError, match="cannot read settings"):
        get_pepper()
    assert path.read_bytes() == b"version = 0\n"


def test_simultaneous_first_use_returns_one_saved_pepper(config_dir, monkeypatch):
    path = config_dir / "config.toml"
    path.write_text("version = 0\n", encoding="utf-8")
    both_read = threading.Barrier(2)

    def read_before_update():
        snapshot = pmp_config.get_config()
        both_read.wait(timeout=10)
        return snapshot

    monkeypatch.setattr(strategy, "get_config", read_before_update)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = [pool.submit(get_pepper) for _ in range(2)]
        first, second = (result.result(timeout=10) for result in results)

    assert (
        first == second == pmp_config.get_config()["pseudo"]["pepper"].encode("ascii")
    )


def test_existing_settings_need_no_write_access(config_dir):
    target = config_dir / "shared.toml"
    target.write_text(
        "[pseudo]\npepper = 'example'\nepoch_jitter = 0\n", encoding="utf-8"
    )
    path = config_dir / "config.toml"
    path.write_text("redirect = 'shared.toml'\n", encoding="utf-8")

    assert get_pepper() == b"example"
    assert get_epoch_jitter() == 0
    assert path.read_text(encoding="utf-8") == "redirect = 'shared.toml'\n"
    assert set(config_dir.iterdir()) == {path, target}
