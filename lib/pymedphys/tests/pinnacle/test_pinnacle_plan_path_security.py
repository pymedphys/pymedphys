# Copyright (C) 2026-2027 Matthew Jennings
# Copyright (C) 2026 Jeffrey D. Cooney

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.


"""Pinnacle plan IDs must not redirect the export reader outside one patient."""

import logging
import os
import subprocess
from pathlib import Path
from unittest import mock

from pymedphys._imports import pytest

from pymedphys._pinnacle import pinnacle


def _export(tmp_path, plan_ids, monkeypatch):
    def read_patient(_path):
        return {
            "FirstName": "Example",
            "MiddleName": "",
            "LastName": "Synthetic",
            "DateOfBirth": "2000-01-01",
            "PlanList": [{"PlanID": item} for item in plan_ids],
            "ImageSetList": [],
        }

    monkeypatch.setattr(pinnacle, "pinn_to_dict", read_patient)
    with pytest.warns(UserWarning, match="research purposes only"):
        export = pinnacle.PinnacleExport(
            str(tmp_path / "selected-patient"),
            logger=logging.getLogger("pinnacle-plan-path-test"),
        )
    return export


@pytest.mark.parametrize(
    "plan_id",
    [
        None,
        "",
        "1.",
        1.0,
        True,
        ["1"],
        {"1": 1},
        "1 ",
        " ",
        "N\n1",
        "bad?",
        "bad|",
        "../../outside",
        "folder/../outside",
        r"..\..\outside",
        "C:outside",
        "invalid:plan",
        "bad\x00name",
    ],
)
def test_pinnacle_export_rejects_unsafe_plan_id_before_opening_files(
    tmp_path, monkeypatch, plan_id
):
    constructed = []
    monkeypatch.setattr(
        pinnacle,
        "PinnaclePlan",
        lambda *_args: constructed.append(True),
    )
    export = _export(tmp_path, ["1", plan_id], monkeypatch)

    with pytest.raises(ValueError, match="Unsafe Pinnacle plan identifier") as error:
        _ = export.plans
    assert str(error.value) == "Unsafe Pinnacle plan identifier"
    assert not constructed


def _write_patient_file(tmp_path, *identifiers):
    plans = "".join(
        f'  Plan ={{\n    PlanID = {item};\n    PlanName = "P";\n  }};\n'
        for item in identifiers
    )
    (tmp_path / "Patient").write_text(
        'LastName = "Synthetic";\nFirstName = "Example";\nMiddleName = "";\n'
        'DateOfBirth = "2000-01-01";\nImageSetList = [];\n'
        f"PlanList ={{\n{plans}}};\n",
        encoding="latin-1",
    )
    with pytest.warns(UserWarning, match="research purposes only"):
        return pinnacle.PinnacleExport(
            str(tmp_path), logger=logging.getLogger("pinnacle-plan-path-test")
        )


@pytest.mark.parametrize(
    "written, folder",
    # Pinnacle writes 0, 1, 2, and so on. YAML alone reads 010 as 8.
    [("0", "0"), ("12", "12"), ("010", "010"), ('"010"', "010"), ("1:30", None)],
)
def test_folder_uses_the_identifier_as_the_patient_file_writes_it(
    tmp_path, monkeypatch, written, folder
):
    paths = []
    monkeypatch.setattr(
        pinnacle, "PinnaclePlan", lambda _export, path, _plan: paths.append(path)
    )
    export = _write_patient_file(tmp_path, "7", written)
    if folder is None:
        with pytest.raises(ValueError, match="^Unsafe Pinnacle plan identifier$"):
            _ = export.plans
        assert not paths
    else:
        assert export.plans == [None, None]
        assert paths == [str(tmp_path / "Plan_7"), str(tmp_path / f"Plan_{folder}")]


@pytest.mark.parametrize(
    "written, identifier",
    [
        # Ordinary whole numbers stay integers, as in 0.41.0.
        ("0", 0),
        ("12", 12),
        ("12 ", 12),
        ('"12"', "12"),
        # Each of these must keep its spelling. YAML could read some of them
        # as another value, depending on its version.
        ("010", "010"),
        ("+1", "+1"),
        ("1_0", "1_0"),
        ("0x10", "0x10"),
        ("1e3", "1e3"),
        ("true", "true"),
        ("null", "null"),
        ("2001-01-01", "2001-01-01"),
        ("A'1", "A'1"),
    ],
)
def test_identifier_type_and_text_reach_python_callers(tmp_path, written, identifier):
    export = _write_patient_file(tmp_path, written)
    (listed,) = export.patient_info["PlanList"]
    (plan,) = export.plans
    for value in (listed["PlanID"], plan.plan_info["PlanID"]):
        assert value == identifier
        assert type(value) is type(identifier)
    assert plan.path == str(tmp_path / f"Plan_{identifier}")


@pytest.mark.parametrize("identifiers", [("1.", "2"), ("[1]/x", "2"), ("3", '"3"')])
def test_patient_file_with_unusable_identifiers_stops_before_any_plan(
    tmp_path, monkeypatch, identifiers
):
    construct = mock.Mock()
    monkeypatch.setattr(pinnacle, "PinnaclePlan", construct)
    export = _write_patient_file(tmp_path, *identifiers)
    with pytest.raises(ValueError, match="Pinnacle plan identifier$"):
        _ = export.plans
    construct.assert_not_called()


@pytest.mark.parametrize("plan_ids", ([1, "1"], ["A", "2", "a"]))
def test_plans_cannot_share_a_folder(tmp_path, monkeypatch, plan_ids):
    construct = mock.Mock()
    monkeypatch.setattr(pinnacle, "PinnaclePlan", construct)
    export = _export(tmp_path, plan_ids, monkeypatch)
    with pytest.raises(ValueError, match="^Duplicate Pinnacle plan identifier$"):
        _ = export.plans
    construct.assert_not_called()


@pytest.mark.parametrize("sibling", [True, False])
def test_pinnacle_export_rejects_symlink_plan_directory(tmp_path, monkeypatch, sibling):
    root = tmp_path / "selected-patient"
    root.mkdir()
    outside = root / "Plan_8" if sibling else tmp_path / "unrelated-patient"
    outside.mkdir()
    try:
        (root / "Plan_7").symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Directory symlinks are unavailable")

    export = _export(tmp_path, ["7"], monkeypatch)
    with pytest.raises(ValueError, match="Unsafe Pinnacle plan directory"):
        _ = export.plans


def test_pinnacle_export_preserves_regular_plan_directory_names(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    root = Path("selected-patient")
    root.mkdir()
    (root / "Plan_1").mkdir()
    (root / "Plan_2").mkdir()
    export = _export(Path("."), [1, "2"], monkeypatch)
    plans = export.plans
    assert [plan.path for plan in plans] == [
        str(root / "Plan_1"),
        str(root / "Plan_2"),
    ]
    assert export.plans[0] is plans[0]


@pytest.mark.skipif(os.name != "nt", reason="Directory junctions require Windows")
def test_reject_sibling_junction(tmp_path, monkeypatch):
    root = tmp_path / "selected-patient"
    (root / "Plan_8").mkdir(parents=True)
    subprocess.run(
        ["cmd.exe", "/d", "/c", "mklink", "/J", "Plan_7", "Plan_8"],
        cwd=root,
        check=True,
        capture_output=True,
    )
    assert os.path.isjunction(root / "Plan_7")
    export = _export(tmp_path, ["7"], monkeypatch)
    with pytest.raises(ValueError, match="Unsafe Pinnacle plan directory"):
        _ = export.plans
