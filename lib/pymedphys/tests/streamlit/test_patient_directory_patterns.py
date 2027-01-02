# Copyright (C) 2026 Matthew Jennings
# Copyright (C) 2026 Jeff (jdotc1)

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Reject glob injection through patient IDs in treatment-file searches."""

import os
from pathlib import Path, PureWindowsPath
from unittest.mock import Mock, call

import pytest

from pymedphys._streamlit.apps.metersetmap import (
    _config,
    _dicom,
    _icom,
    _trf,
    _utilities,
)
from pymedphys._streamlit.apps.metersetmap._patient_pattern import escape_patient_id
from pymedphys._streamlit.utilities import misc as st_misc


def test_wildcards_in_patient_ids_are_literal(tmp_path: Path):
    for filename in ("A1_plan.dcm", "A2_plan.dcm", "A[1]_plan.dcm"):
        (tmp_path / filename).touch()
    matches = list(tmp_path.glob(f"{escape_patient_id('A[1]')}_*.dcm"))
    assert [path.name for path in matches] == ["A[1]_plan.dcm"]
    assert not list(tmp_path.glob(f"{escape_patient_id('A*')}_*.dcm"))


@pytest.mark.parametrize(
    "patient_id",
    ("../else", r"..\else", ".", "..", "one/two", r"one\two", "a\x00b"),
)
def test_patient_id_cannot_supply_path_components(patient_id):
    with pytest.raises(ValueError, match="one literal path component"):
        escape_patient_id(patient_id)


def test_windows_path_model_preserves_case_matching():
    pattern = escape_patient_id("pat001")
    assert PureWindowsPath("PAT001_plan.dcm").match(f"{pattern}_*.dcm")
    assert PureWindowsPath("PAT001_A/record.xz").match(f"{pattern}_*/*.xz")
    assert PureWindowsPath("machine/PAT001_A/a/b/c/record.trf").match(
        f"*/{pattern}_*/*/*/*/*.trf"
    )


class SelectionOffered(Exception):
    """Stop at the timestamp selector, before decoding the synthetic records."""


def _search_setup(tmp_path, monkeypatch, query):
    ui = Mock()
    ui.text_input.return_value = query
    ui.radio.side_effect = [
        "Search Monaco file export location",
        "Search indexed TRF directory",
    ]
    ui.session_state = {}
    for module in (_dicom, _icom, _trf, _utilities):
        monkeypatch.setattr(module, "st", ui)
    monkeypatch.setattr(st_misc, "site_picker", lambda *a, **kw: "test")
    monkeypatch.setattr(
        _config, "get_dicom_export_locations", lambda _: {"test": tmp_path}
    )
    config = {
        "icom": {"patient_directories": [str(tmp_path)]},
        "trf_logfiles": {"root_directory": str(tmp_path)},
    }
    return ui, config


@pytest.mark.parametrize(
    ("query", "match"),
    [
        ("PAT001", "PAT001"),
        ("PAT[1]", "PAT[1]"),
        ("pat001", "PAT001" if os.name == "nt" else None),
        ("PAT*", None),
        ("PAT00?", None),
        ("PAT[0-9]", None),
    ],
)
def test_literal_patient_lookup(tmp_path, monkeypatch, query, match):
    """Offer only the matching file in each of the three real search layouts."""
    stamps = {}
    for index, patient in enumerate(("PAT001", "PAT002", "PAT[1]", "PAT1")):
        stamps[patient] = f"2026-11-22 09:30:0{index}"
        for name in (
            f"{patient}_plan.dcm",
            f"{patient}_A/20261122_09300{index}.xz",
            f"indexed/machine/{patient}_A/day/month/2026-11-22_09300{index}/one.trf",
            f"nested/{patient}_plan.dcm",
            f"{patient}_A/wrong.txt",
            f"indexed/machine/{patient}_A/day/month/2026-11-22_09300{index}/two.txt",
        ):
            path = tmp_path / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()

    ui, config = _search_setup(tmp_path, monkeypatch, query)
    read = Mock(return_value=None)
    monkeypatch.setattr(_dicom, "load_dicom_file_if_plan", read)
    _dicom.dicom_input_method({})
    assert read.call_args_list == (
        [call(tmp_path / f"{match}_plan.dcm")] if match else []
    )

    ui.multiselect.side_effect = SelectionOffered
    for search in (_icom.icom_input_method, _trf.trf_input_method):
        ui.multiselect.reset_mock()
        if match:
            with pytest.raises(SelectionOffered):
                search(config, patient_id=query)
            assert ui.multiselect.call_args.args[1] == [stamps[match]]
        else:
            assert search(config, patient_id=query) == {"patient_id": query}
            ui.multiselect.assert_not_called()
    ui.error.assert_not_called()


@pytest.mark.parametrize("query", ["../PAT002", r"..\PAT002", ".", "..", "N\x00L"])
def test_invalid_patient_id_stops_before_search(tmp_path, monkeypatch, query):
    ui, config = _search_setup(tmp_path, monkeypatch, query)
    glob = Mock(side_effect=AssertionError("Invalid ID reached the filesystem"))
    monkeypatch.setattr(Path, "glob", glob)
    for search in (
        _dicom.dicom_input_method,
        _icom.icom_input_method,
        _trf.trf_input_method,
    ):
        assert search(config, patient_id=query) == {"patient_id": query}
    assert ui.error.call_count == 3
    glob.assert_not_called()
    ui.multiselect.assert_not_called()


def test_icom_search_finds_both_patient_folders_after_name_recovery(
    tmp_path, monkeypatch
):
    # A 10-byte name can now replace None in the archive folder (#2826).
    # Only ordinary patient folders belong in the timestamp selector.
    query = "PAT0000001"
    for folder, second in [
        (f"{query}_None", 1),
        (f"{query}_SYNTHETICX", 2),
        (f"archive_path_collision/{query}_SYNTHETICX", 3),
        ("unknown_error_in_record/invalid_patient_id", 4),
        ("PAT0000002_SYNTHETICX", 5),
    ]:
        path = tmp_path / folder / f"20261122_09300{second}.xz"
        path.parent.mkdir(parents=True)
        path.touch()
    ui, config = _search_setup(tmp_path, monkeypatch, query)
    ui.multiselect.side_effect = SelectionOffered
    with pytest.raises(SelectionOffered):
        _icom.icom_input_method(config, patient_id=query)
    assert ui.multiselect.call_args.args[1] == [
        "2026-11-22 09:30:02",
        "2026-11-22 09:30:01",
    ]
