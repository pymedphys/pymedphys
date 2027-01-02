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

from pymedphys._pinnacle import pinnacle, pinnacle_plan
from pymedphys.cli import define_parser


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


# The name of a plan or trial, and how the file writes it if that's different.
NAMES = {
    "A = B": None,
    "A : B": None,
    "A}": None,
    "A": None,
    "{ List ={": None,
    "C:\\New\\x41": None,
    'say "A"': 'say \\"A\\"',
    "it's #1; ": None,
    "/* A */ B": None,
    "": None,
}


def _export_by_name(
    tmp_path, monkeypatch, capsys, *, left_out=None, equals=" = ", **requests
):
    """Run the command on native-style files, and report what it selected."""
    names = [name for name in NAMES if name != left_out]
    written = [NAMES[name] or name for name in names]
    plans = "".join(
        f'  Plan ={{\n    PlanID = {number};\n    PlanName{equals}"{name}";\n  }};\n'
        for number, name in enumerate(written)
    )
    patient = tmp_path / "patient"
    patient.mkdir()
    (patient / "Patient").write_text(
        # A comment hides no name, before or after it.
        '/* Example */\n/*\n  A = "B";\n*/\nLastName = "Synthetic";\nFirstName = "Example";\nMiddleName = "";\n'
        'DateOfBirth = "2000-01-01";\nImageSetList = [];\n'
        f"PlanList ={{\n{plans}}};\n"
    )
    # Two trials have no name, so that a request never reaches a later one.
    trials = "Trial ={\n  Number = -1;\n};\n" + "".join(
        f'Trial ={{\n  Name{equals}"{name}";\n  Number = {number};\n}};\n'
        for number, name in enumerate(written)
    )
    for number in range(len(names)):
        folder = patient / f"Plan_{number}"
        folder.mkdir()
        (folder / "plan.Trial").write_text(trials)

    selected = []
    monkeypatch.setattr(
        pinnacle.PinnacleExport,
        "export_struct",
        lambda _self, *, plan, export_path: selected.append(
            (names[plan.plan_info["PlanID"]], plan.active_trial["Number"])
        ),
    )
    arguments = ["pinnacle", "export", str(patient), "-m", "RTSTRUCT"]
    for option, value in requests.items():
        arguments += [f"--{option}"] + ([] if value is True else [value])
    if "list" not in requests:
        arguments += ["-o", str(tmp_path / "output")]
    args = define_parser().parse_args(arguments)
    status = 0
    try:
        with pytest.warns(UserWarning, match="research purposes only"):
            args.func(args)
    except SystemExit as error:
        status = error.code
    captured = capsys.readouterr()
    return status, selected, names, captured.out + captured.err


@pytest.mark.parametrize("equals", [" = ", "=", "= ", " =", "\t=  "])
@pytest.mark.parametrize("name", list(NAMES))
def test_names_from_real_files_select_only_themselves(
    tmp_path, monkeypatch, capsys, name, equals
):
    status, selected, names, _ = _export_by_name(
        tmp_path, monkeypatch, capsys, equals=equals, plan=name, trial=name
    )
    assert status == 0
    assert selected == [(name, names.index(name))]


@pytest.mark.parametrize("equals", [" = ", "="])
@pytest.mark.parametrize("option", ["plan", "trial"])
@pytest.mark.parametrize("name", list(NAMES))
def test_an_absent_name_is_never_read_from_another(
    tmp_path, monkeypatch, capsys, option, name, equals
):
    status, selected, _, _ = _export_by_name(
        tmp_path, monkeypatch, capsys, left_out=name, equals=equals, **{option: name}
    )
    assert status == 1
    assert not selected
    assert not (tmp_path / "output").exists()


def test_listing_shows_names_as_the_files_write_them(tmp_path, monkeypatch, capsys):
    status, _, names, output = _export_by_name(tmp_path, monkeypatch, capsys, list=True)
    assert not status
    for name in names:
        shown = name or '(empty name, "")'
        assert output.count(f"### {shown} ###") == 1
        assert output.count(f"- {shown}\n") == len(names)
    # Each plan also has one trial without a name.
    assert output.count("- (no name)\n") == len(names)


def test_a_comment_or_another_assignment_on_the_same_line(tmp_path):
    source = tmp_path / "plan.Trial"
    source.write_text(
        'Name = "A /* B */"; /* say "C" */\n'
        'Other ="D"/* E */\n'
        "Number = 3; /* F */\n"
        "Count =/* a */4 /* a *//* b */;\n"
        "Path = /data/*; \n"
        "Next = 5; /* g\n h = 6;\n */\n"
        'Last = "G";   \n'
    )
    assert pinnacle_plan.pinn_to_dict(source) == {
        "Name": "A /* B */",
        "Other": "D",
        "Number": 3,
        "Count": 4,
        "Path": "/data/*",
        "Next": 5,
        "Last": "G",
    }

    # A long run of spaces is read without delay.
    source.write_text("A = 1" + " " * 50_000 + "*\nB = 2;\n")
    assert pinnacle_plan.pinn_to_dict(source)["B"] == 2


@pytest.mark.parametrize(
    "written",
    [
        # Two statements on one line.
        'Name = "A"; Other = "B";\n',
        "Number = 1; Other = 2;\n",
        'Trial ={ Name = "A"; };\n',
        'Name = "A"; ; Other = "B";\n',
        'Name = "A" Other = "B";\n',
        'Trial ={\n  Name = "A"; };\n',
        'Trial ={\n  Name = "A\nB"; };\n',
        "}; Trial ={\n};\n",
        # An object, a text, or a comment that doesn't end, or ends twice.
        'Trial ={\n  Name = "A";\n',
        'Trial ={\n  Name = "A";\n};\n};\n',
        'Trial ={\n  Name = "A;\n};\n',
        'Trial ={\n  /* Name = "A";\n};\n',
        'Trial ={\n  Name/* c */ = "A";\n};\n',
        # Something that YAML would drop, or quote in its error.
        'Trial ={\n  Name = "A";\n};\n#Trial ={\n  Name = "B";\n};\n',
        "A ={\n  #0 ={\n    B = 1;\n  };\n  #1 ={\n    C = 2;\n  };\n};\n",
        "#0 ={\n  Name = 1;\n};\nEnergy = 2;\n",
        "Trial ={\n  Other = SYNTHETIC: A;\n};\n",
        # A name that an object repeats.
        'Trial ={\n  Name = "A";\n  Name = "B";\n};\n',
        "Trial ={\n  Dose ={\n    A = 1;\n  };\n  Dose ={\n    A = 1;\n  };\n};\n",
        'Trial ={\n  A}B = "1";\n  A}B = "2";\n};\n',
        'Trial ={\n  }A = "SYNTHETIC";\n};\n',
        # Content between two trials, which would be lost.
        "Trial ={\n  A = 1;\n};\nPoi ={\n  A = 2;\n};\nTrial ={\n  A = 3;\n};\n",
        # Values that aren't YAML errors, and far too many levels.
        "Trial ={\n  Other = !!int SYNTHETIC;\n};\n",
        "Trial ={\n  Other = 2018-13-45;\n};\n",
        "A ={\n" * 101 + "};\n" * 101,
    ],
)
def test_a_layout_that_would_lose_something_is_refused(tmp_path, written):
    source = tmp_path / "plan.Trial"
    source.write_text(written)
    with pytest.raises(ValueError, match="The Pinnacle file|A line of") as error:
        pinnacle_plan.pinn_to_dict(source)
    assert "SYNTHETIC" not in str(error.value)
    assert error.value.__context__ is None


@pytest.mark.parametrize(
    "written",
    ["Trial_1", "010", "1.", "true", "A # B", "A = B", "A: B", "'A'", "A\\B", "A\xa0"],
)
def test_a_name_without_quotes_is_kept_as_written(tmp_path, written):
    source = tmp_path / "plan.Trial"
    source.write_text(
        # A byte order mark and a no-break space aren't part of the structure.
        f"\xef\xbb\xbfTrial ={{\n  Name = {written} ; \n"
        f"\xa0 PrescriptionName = {written};\n  Number = 010;\n}};\n",
        encoding="ISO-8859-1",
    )
    assert pinnacle_plan.pinn_to_dict(source) == {
        "Trial": {"Name": written, "PrescriptionName": written, "Number": 8}
    }


@pytest.mark.parametrize(
    "written, expected",
    [
        ('"2000-01-31"', "20000131"),
        ('"2000/1/3"', "20000103"),
        # YAML would read these as a date, a number, and a fault.
        ("2000-01-31", "20000131"),
        ("20000103", "20000103"),
        ("1950-13-01", ""),
        ('""', ""),
        # DICOM can't hold these, and "1/2/2000" could be either date.
        ('"31/12/1950"', ""),
        ('"1/2/2000"', ""),
        ('"1950-13-01"', ""),
        ('"1950"', ""),
    ],
)
def test_a_birth_date_needs_the_year_first(tmp_path, caplog, written, expected):
    (tmp_path / "Patient").write_text(
        f'LastName = "A";\nFirstName = "B";\nMiddleName = "";\n'
        f"DateOfBirth = {written};\n"
    )
    assert pinnacle.PinnacleExport(tmp_path, None).patient_info["DOB"] == expected
    left_out = not expected and written != '""'
    assert ("birth date isn't written" in caplog.text) is left_out
    assert not left_out or written.strip('"') not in caplog.text


def test_items_of_a_file_can_have_numbers(tmp_path):
    """Pinnacle writes machines in this way. Several aren't merged."""
    source = tmp_path / "plan.Pinnacle.Machines"
    source.write_text('#0 ={\n  Name = "A";\n  Energy = 6;\n};\n')
    assert pinnacle_plan.pinn_to_dict(source) == {"Name": "A", "Energy": 6}
    source.write_text(
        '#0 ={\n  Name = "A";\n  Energy = 6;\n};\n#1 ={\n  Name = "B";\n};\n'
    )
    assert pinnacle_plan.pinn_to_dict(source) == [
        {"Name": "A", "Energy": 6},
        {"Name": "B"},
    ]


def test_a_list_can_repeat_a_name(tmp_path):
    beam = {"Beam": None, "A": 1}
    source = tmp_path / "plan.Trial"
    source.write_text(
        "BeamList ={\n  Beam ={\n    A = 1;\n    A = 1;\n  };\n"
        "  Beam ={\n    A = 1;\n  };\n};\n"
    )
    assert pinnacle_plan.pinn_to_dict(source) == {"BeamList": [beam, beam]}


def test_names_can_repeat_with_different_spacing(tmp_path):
    """Keep each trial's own prescription, however the file spaces its name."""
    trials = [("A = B", " = ", 18, 10), ("A : B", "=", 50, 25), ("None", " =", 2, 1)]
    (tmp_path / "plan.Trial").write_text(
        "".join(
            f'Trial ={{\n  Name{equals}"{name}";\n  PrescriptionList ={{\n'
            f'    Prescription ={{\n      Name = "{name}";\n'
            f"      PrescriptionDose = {dose * 100 / fractions};\n"
            f"      NumberOfFractions = {fractions};\n    }};\n  }};\n}};\n"
            for name, equals, dose, fractions in trials
        )
        + "Trial ={\n  Number = 1;\n};\n/* checksum */\n"
    )
    *named, unnamed = pinnacle_plan.pinn_to_dict(tmp_path / "plan.Trial")
    assert "Name" not in unnamed
    for trial, (name, _, dose, _) in zip(named, trials, strict=True):
        assert trial["Name"] == name
        (prescription,) = trial["PrescriptionList"]
        assert prescription["Name"] == name
        per_fraction = prescription["PrescriptionDose"] / 100
        assert per_fraction * prescription["NumberOfFractions"] == pytest.approx(dose)


@pytest.mark.parametrize(
    "start, between",
    [
        ("", ""),
        ("/* Synthetic */\n", ""),
        ("\n\n/* Two\n lines */\n\n", "\n/* Next */\n"),
        ("/* One */ ", "  \n"),
        ("  /* One */ ", "\t/* Two */   "),
        ("    ", "/* Two\n */  "),
    ],
)
@pytest.mark.parametrize(
    "opening", ["Trial ={", "Trial={", "Trial = {", "Trial  =  { "]
)
def test_every_trial_is_read_whatever_surrounds_it(tmp_path, start, between, opening):
    source = tmp_path / "plan.Trial"
    trials = (
        'Trial ={\n  Name = "A";\n};\n',
        f'{opening}\n/* c */  Name = "B";\n  }} ;\n',
    )
    source.write_text(start + between.join(trials))
    assert pinnacle_plan.pinn_to_dict(source) == [{"Name": "A"}, {"Name": "B"}]


def test_trials_after_other_content_are_refused(tmp_path):
    """YAML would keep only the last trial."""
    source = tmp_path / "plan.Trial"
    trial = 'Trial ={\n  Name = "A";\n};\n'
    source.write_text("Version = 1;\n" + trial)
    assert pinnacle_plan.pinn_to_dict(source) == {"Version": 1, "Trial": {"Name": "A"}}
    source.write_text("Version = 1;\n" + trial + trial)
    with pytest.raises(ValueError, match="repeats a name"):
        pinnacle_plan.pinn_to_dict(source)


@pytest.mark.parametrize("equals", [" = ", "="])
@pytest.mark.parametrize("end", ["", " /* c */", " /* c\n */ /* d */"])
def test_a_line_break_in_a_name_is_not_read_as_a_space(tmp_path, equals, end):
    source = tmp_path / "Patient"
    names = ["A B", "A\nB", "A\x85B", "A\n\n B", "A\n}\nB = C", "A\xa0B"]
    plans = "".join(
        f'  Plan ={{\n    PlanID = 1 ;  \n    PlanName{equals}"{name}";{end}\n  }};\n'
        for name in names
    )
    source.write_text(f"PlanList ={{\n{plans}}};\n", encoding="ISO-8859-1")
    read = pinnacle_plan.pinn_to_dict(source)["PlanList"]
    assert [each["PlanName"] for each in read] == names
    assert [each["PlanID"] for each in read] == [1] * len(names)


def test_listing_tells_a_missing_name_from_one_that_reads_like_it():
    names = [None, "", "(no name)", '"(no name)"', '(empty name, "")', "A"]
    shown = [pinnacle._shown({"Name": name}, "Name") for name in names]  # pylint: disable=protected-access
    assert shown == [
        "(no name)",
        '(empty name, "")',
        '"(no name)"',
        '""(no name)""',
        '"(empty name, "")"',
        "A",
    ]
