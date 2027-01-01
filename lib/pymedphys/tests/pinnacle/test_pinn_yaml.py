# Copyright (C) 2026 Matthew Jennings
# Copyright (C) 2026 Marchant Van der Walt

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Read synthetic Pinnacle text files with ``pinn_to_dict``."""

import textwrap
from types import SimpleNamespace
from unittest.mock import Mock

from pymedphys._imports import pytest

from pymedphys._pinnacle.pinn_yaml import pinn_to_dict
from pymedphys._pinnacle.pinnacle_plan import PinnaclePlan

# The Store block quoted in issue #1555, from a plan.Trial file.
ISSUE_STORE_BLOCK = """\
Store = {
  At .Pm = StringKeyDict {
    At .PtvToCover = SimpleString {
      String = "None";
    };
    At .ExpansionList = SimpleString {
      String = "0, 0, 0, 0, 0, 0";
    };
  };
};
"""

# In these plan.Trial templates, each STORE line marks where a Store block goes.
ONE_TRIAL = """\
Trial ={
  Name = "Trial_1";
  Prescription ={
    Name = "rx";
    STORE
    NumberOfFractions = 25;
  };
};
"""

TWO_PRESCRIPTIONS = """\
Trial ={
  Name = "Trial_1";
  STORE
  PrescriptionList ={
    Prescription ={
      Name = "rx";
      NumberOfFractions = 25;
    };
  };
  BeamList ={
    Beam ={
      Name = "1";
      PrescriptionName = "rx";
    };
  };
};
Trial ={
  Name = "Trial_2";
  PrescriptionList ={
    Prescription ={
      Name = "rx";
      NumberOfFractions = 5;
    };
  };
  BeamList ={
    Beam ={
      Name = "2";
      PrescriptionName = "rx";
    };
  };
};
"""

TWO_TRIALS_WITH_LISTS = """\
Trial ={
  Name = "Trial_1";
  STORE
  PrescriptionList ={
    Prescription ={
      Name = "rx";
      STORE
      NumberOfFractions = 25;
    };
  };
  BeamList ={
    Beam ={
      Name = "1";
      STORE
      PrescriptionName = "rx";
    };
    Beam ={
      Name = "2";
      PrescriptionName = "rx";
    };
  };
  STORE
};
Trial ={
  Name = "Trial_2";
  BeamList ={
    Beam ={
      Name = "3";
      PrescriptionName = "rx";
    };
  };
};
"""


def _write(path, template, store_block):
    """Write ``template`` with ``store_block`` at each STORE line's indent."""
    lines = []
    for line in template.splitlines(keepends=True):
        indent, marker, _ = line.partition("STORE")
        lines.append(textwrap.indent(store_block, indent) if marker else line)
    path.write_text("".join(lines), encoding="latin-1", newline="\n")
    return path


def test_store_block_from_issue_is_skipped(tmp_path):
    path = _write(tmp_path / "plan.Trial", ONE_TRIAL, ISSUE_STORE_BLOCK)

    assert pinn_to_dict(path) == {
        "Trial": {
            "Name": "Trial_1",
            "Prescription": {"Name": "rx", "NumberOfFractions": 25},
        }
    }


@pytest.mark.parametrize(
    "store_block",
    [
        pytest.param(ISSUE_STORE_BLOCK, id="issue-1555"),
        pytest.param("Store = {\n};\n", id="empty"),
        pytest.param("Store = { };\n", id="one-line"),
        pytest.param("Store = { }; };\n", id="one-line-closing-more"),
        pytest.param(
            "Store = {\n  At .A = SimpleString {\n  }; At .B = SimpleString {\n  };\n};\n",
            id="joined-entries-within-store",
        ),
        pytest.param(
            'Store = {\n  At .Note = SimpleString {\n    String = "a { b";\n  };\n};\n',
            id="brace-in-string",
        ),
        pytest.param(
            'Store = {\n  At .Note = SimpleString {\n    String = "a \\" {";\n  };\n};\n',
            id="escaped-quote-in-string",
        ),
        pytest.param(
            "Store = {\n  /* { */\n  At .Pm = StringKeyDict {\n  };\n};\n",
            id="open-brace-in-comment",
        ),
        pytest.param(
            "Store = {\n  /* } */\n  At .Pm = StringKeyDict {\n  };\n};\n",
            id="close-brace-in-comment",
        ),
        pytest.param(
            "Store = {\n  /* {\n  } } */\n  At .Pm = StringKeyDict {\n  };\n};\n",
            id="braces-in-multiline-comment",
        ),
        pytest.param(
            "Store = {\n  At .Pm = StringKeyDict {\n  }; /* end of Pm */\n};\n",
            id="comment-after-inner-closing-brace",
        ),
        pytest.param(
            "Store = {\n  At .Pm = StringKeyDict {\n  };\n}; /* end of Store */\n",
            id="comment-after-closing-brace",
        ),
        pytest.param(
            'Store = { At .Note = "}"\n  At .Pm = StringKeyDict {\n  };\n};\n',
            id="quoted-brace-on-opening-line",
        ),
        pytest.param(
            'Store = {\n  At .Note = SimpleString {\n    String = "one {\n two";\n  };\n};\n',
            id="string-over-several-lines",
        ),
    ],
)
def test_store_blocks_leave_the_rest_unchanged(tmp_path, store_block):
    """Skipping a Store block keeps everything after it, in and out of lists."""
    with_store = _write(tmp_path / "with", TWO_TRIALS_WITH_LISTS, store_block)
    without_store = _write(tmp_path / "without", TWO_TRIALS_WITH_LISTS, "")

    trials = pinn_to_dict(with_store)

    assert trials == pinn_to_dict(without_store)
    assert [trial["Name"] for trial in trials] == ["Trial_1", "Trial_2"]
    first, second = trials
    assert first["PrescriptionList"][0]["Name"] == "rx"
    assert first["PrescriptionList"][0]["NumberOfFractions"] == 25
    assert [beam["Name"] for beam in first["BeamList"]] == ["1", "2"]
    assert [beam["PrescriptionName"] for beam in first["BeamList"]] == ["rx", "rx"]
    assert [beam["Name"] for beam in second["BeamList"]] == ["3"]


@pytest.mark.parametrize("block", ["Store = { };", "Store = {\n};"])
@pytest.mark.parametrize(
    "continued",
    [
        " /* note\nNumberOfFractions = 5;\n*/\n",
        ' "note\nNumberOfFractions = 5;\n";\n',
    ],
)
def test_text_after_store_must_end_on_the_same_line(tmp_path, block, continued):
    # The real count is 25. Removing the first line of a comment can turn
    # the next line into a duplicate YAML key, replacing the count with 5.
    template = """\
Trial ={
  Prescription ={
    NumberOfFractions = 25;
    STORE
  };
};
"""
    path = _write(tmp_path / "plan.Trial", template, block + continued)
    with pytest.raises(ValueError, match="where a Store block ends"):
        pinn_to_dict(path)


@pytest.mark.parametrize(
    "template, store_block",
    [
        # Without its closing brace, the block's braces would close at the end
        # of the Prescription and take NumberOfFractions with them.
        pytest.param(
            ONE_TRIAL,
            "Store = {\n  At .Pm = StringKeyDict {\n};\n",
            id="closing-brace-missing",
        ),
        pytest.param(
            ONE_TRIAL,
            "Store = {\n}; };\n",
            id="extra-closing-brace",
        ),
        pytest.param(
            'Trial ={\n  Name = "Trial_1";\n  STORE\n',
            "Store = {\n  At .Pm = StringKeyDict {\n",
            id="file-ends-in-block",
        ),
    ],
)
def test_store_block_without_its_end_is_refused(tmp_path, template, store_block):
    path = _write(tmp_path / "plan.Trial", template, store_block)

    with pytest.raises(ValueError, match="where a Store block ends"):
        pinn_to_dict(path)


@pytest.mark.parametrize(
    "store_block",
    [
        pytest.param(ISSUE_STORE_BLOCK, id="issue-1555"),
        pytest.param('Store = { At .Note = "}"\n};\n', id="quoted-brace"),
        pytest.param("Store = { /* note */\n};\n", id="comment"),
    ],
)
def test_file_that_starts_with_a_store_block_is_refused(tmp_path, store_block):
    # pinn_to_dict splits a file at each copy of its first line. A Store block
    # there would leave both trials in one section, which keeps only the last.
    path = _write(
        tmp_path / "plan.Trial", "STORE\n" + TWO_TRIALS_WITH_LISTS, store_block
    )

    with pytest.raises(ValueError, match="first line opens a Store block"):
        pinn_to_dict(path)


def test_one_line_store_block_on_the_first_line_is_dropped_as_before(tmp_path):
    with_store = _write(tmp_path / "with", "STORE\n" + ONE_TRIAL, "Store = { };\n")
    without_store = _write(tmp_path / "without", ONE_TRIAL, "")

    assert pinn_to_dict(with_store) == pinn_to_dict(without_store)


def test_separate_trials_keep_their_own_prescriptions(tmp_path):
    path = _write(tmp_path / "plan.Trial", TWO_PRESCRIPTIONS, ISSUE_STORE_BLOCK)
    trials = pinn_to_dict(path)

    # PinnaclePlan selects the first trial by default.
    assert [trial["Name"] for trial in trials] == ["Trial_1", "Trial_2"]
    assert [trial["BeamList"][0]["Name"] for trial in trials] == ["1", "2"]
    assert [trial["PrescriptionList"][0]["NumberOfFractions"] for trial in trials] == [
        25,
        5,
    ]


@pytest.mark.parametrize("real, hidden", [(25, 5), (5, 25)])
@pytest.mark.parametrize(
    "opening",
    ["\n/*\n", " /* ", "\n  /* ", " /*\n  "],
    ids=["separate", "joined", "indented", "indented-header"],
)
def test_named_selection_cannot_choose_a_trial_in_a_comment(
    tmp_path, real, hidden, opening
):
    first, second = TWO_PRESCRIPTIONS.split("};\nTrial ={\n")
    first += "};\n"
    second = "Trial ={\n" + second
    expected = second.replace(" = 5;", f" = {real};")
    commented = second.replace(" = 5;", f" = {hidden};")
    source = SimpleNamespace(images=[], logger=Mock())
    path = tmp_path / "plan.Trial"

    _write(path, first + expected, ISSUE_STORE_BLOCK)
    clean = PinnaclePlan(source, tmp_path, {})
    clean.active_trial = "Trial_2"
    assert clean.active_trial is clean.trials[1]
    assert clean.trials[1]["PrescriptionList"][0]["NumberOfFractions"] == real

    template = first.rstrip("\n") + opening + commented + "*/\n" + expected
    _write(path, template, ISSUE_STORE_BLOCK)
    ambiguous = PinnaclePlan(source, tmp_path, {})
    with pytest.raises(ValueError, match="separate the trials"):
        ambiguous.active_trial = "Trial_2"
    assert ambiguous.active_trial is None


def test_a_dropped_quote_cannot_expose_a_fraction_count(tmp_path):
    # The closing brace causes the rewrite to drop the opening quote.
    template = ONE_TRIAL.replace(
        "  };\n};\n",
        '  }; Note = "unused\n    NumberOfFractions = 5;\n    }";\n};\n',
    )
    path = _write(tmp_path / "plan.Trial", template, ISSUE_STORE_BLOCK)

    with pytest.raises(ValueError, match="separate the trials"):
        pinn_to_dict(path)


@pytest.mark.parametrize("separator", ["\n", "Store = { };\n"], ids=["blank", "store"])
@pytest.mark.parametrize("real, hidden", [(25, 5), (5, 25)])
@pytest.mark.parametrize("named", [False, True], ids=["default", "named"])
def test_each_selectable_section_needs_a_real_trial(
    tmp_path, separator, real, hidden, named
):
    # The splits are at the root, but one section has no live Trial.
    first, second = TWO_PRESCRIPTIONS.split("};\nTrial ={\n")
    first += "};\n"
    second = "Trial ={\n" + second
    target = second if named else first
    count = 5 if named else 25
    genuine = target.replace(f" = {count};", f" = {real};")
    hidden_trial = target.replace("  STORE\n", "").replace(
        f" = {count};", f" = {hidden};"
    )
    comment = "  /* }\n" + hidden_trial + "*/\n"
    source = SimpleNamespace(images=[], logger=Mock())
    path = tmp_path / "plan.Trial"

    def select(plan):
        if named:
            plan.active_trial = "Trial_2"
        else:
            _ = plan.trials

    sections = [first, genuine] if named else [genuine, second]
    _write(path, separator + separator.join(sections), ISSUE_STORE_BLOCK)
    plan = PinnaclePlan(source, tmp_path, {})
    select(plan)
    selected = plan.trials[1 if named else 0]
    assert plan.active_trial is selected
    assert selected["PrescriptionList"][0]["NumberOfFractions"] == real

    sections.insert(1 if named else 0, comment)
    _write(path, separator + separator.join(sections), ISSUE_STORE_BLOCK)
    plan = PinnaclePlan(source, tmp_path, {})
    with pytest.raises(ValueError, match="separate the trials"):
        select(plan)
    assert plan.active_trial is None


def test_an_unrelated_section_cannot_supply_the_default_trial(tmp_path):
    other = ONE_TRIAL.replace("Trial ={", "Other ={")
    _write(tmp_path / "plan.Trial", "\n" + other + "\n" + ONE_TRIAL, ISSUE_STORE_BLOCK)
    plan = PinnaclePlan(SimpleNamespace(images=[], logger=Mock()), tmp_path, {})
    with pytest.raises(ValueError, match="separate the trials"):
        _ = plan.trials
    assert plan.active_trial is None


def test_a_trial_section_uses_the_trial_key_even_after_another_record(tmp_path):
    other = 'Other ={\n  Name = "Unused";\n};\n'
    template = TWO_PRESCRIPTIONS.replace("Trial ={", other + "Trial ={")
    _write(tmp_path / "plan.Trial", template, ISSUE_STORE_BLOCK)
    plan = PinnaclePlan(SimpleNamespace(images=[], logger=Mock()), tmp_path, {})
    assert [trial["Name"] for trial in plan.trials] == ["Trial_1", "Trial_2"]
    assert plan.active_trial is plan.trials[0]


@pytest.mark.parametrize(
    "comment",
    [
        "/* note */\n",
        "/* note\n    Beam ={\n    };\n*/\n",
        "/* first */ /* second */\n",
        "    /* note */\n",
    ],
)
def test_a_comment_between_beams_preserves_every_beam(tmp_path, comment):
    second = '    Beam ={\n      Name = "2";'
    template = TWO_TRIALS_WITH_LISTS.replace(second, comment + second)
    _write(tmp_path / "plan.Trial", template, ISSUE_STORE_BLOCK)
    plan = PinnaclePlan(SimpleNamespace(images=[], logger=Mock()), tmp_path, {})

    first_trial, second_trial = plan.trials
    assert plan.active_trial is first_trial
    assert [(b["Name"], b["PrescriptionName"]) for b in first_trial["BeamList"]] == [
        ("1", "rx"),
        ("2", "rx"),
    ]
    plan.active_trial = "Trial_2"
    assert plan.active_trial is second_trial
    assert [beam["Name"] for beam in second_trial["BeamList"]] == ["3"]
    assert second_trial["BeamList"][0]["PrescriptionName"] == "rx"


@pytest.mark.parametrize(
    "comment", ["/* note */", "/* note\n*/", "/* nested /* note */\n*/\n", "/* note\n"]
)
def test_ambiguous_comment_cannot_hide_a_beam(tmp_path, comment):
    second = '    Beam ={\n      Name = "2";'
    first, _ = TWO_TRIALS_WITH_LISTS.split("};\nTrial ={\n")
    template = first.replace(second, comment + second) + "};\n"
    _write(tmp_path / "plan.Trial", template, ISSUE_STORE_BLOCK)
    plan = PinnaclePlan(SimpleNamespace(images=[], logger=Mock()), tmp_path, {})

    with pytest.raises(ValueError, match="separate the trials"):
        _ = plan.trials
    assert plan.active_trial is None


@pytest.mark.parametrize("named", [False, True])
@pytest.mark.parametrize("comment", ["", " /* note */"])
@pytest.mark.parametrize("after_store", [False, True])
def test_a_close_cannot_hide_the_following_beam(tmp_path, after_store, comment, named):
    second = '    Beam ={\n      Name = "2";'
    template = TWO_TRIALS_WITH_LISTS
    if after_store:
        template = template.replace(second, "    STORE\n" + second)
    path = _write(tmp_path / "plan.Trial", template, ISSUE_STORE_BLOCK)
    source = SimpleNamespace(images=[], logger=Mock())
    plan = PinnaclePlan(source, tmp_path, {})
    if named:
        plan.active_trial = "Trial_1"
    first, other = plan.trials
    assert plan.active_trial is first
    assert [(b["Name"], b["PrescriptionName"]) for b in first["BeamList"]] == [
        ("1", "rx"),
        ("2", "rx"),
    ]
    assert [(b["Name"], b["PrescriptionName"]) for b in other["BeamList"]] == [
        ("3", "rx")
    ]

    text = path.read_text(encoding="latin-1")
    joined = text.replace("};\n" + second, "};" + comment + " " + second.lstrip())
    assert joined != text
    path.write_text(joined, encoding="latin-1", newline="\n")
    plan = PinnaclePlan(source, tmp_path, {})
    with pytest.raises(ValueError, match="Store block ends|separate the trials"):
        if named:
            plan.active_trial = "Trial_1"
        else:
            _ = plan.trials
    assert plan.active_trial is None


def _assert_refused_before_selection(tmp_path, named):
    plan = PinnaclePlan(SimpleNamespace(images=[], logger=Mock()), tmp_path, {})
    with pytest.raises(ValueError, match="separate the trials"):
        if named:
            plan.active_trial = "Trial_1"
        else:
            _ = plan.trials
    assert plan.active_trial is None


@pytest.mark.parametrize("named", [False, True])
@pytest.mark.parametrize("ending", ["", "\n", "\n\n"])
def test_last_line_cannot_hide_another_beam(tmp_path, ending, named):
    first, _ = TWO_TRIALS_WITH_LISTS.split('    };\n    Beam ={\n      Name = "2";')
    last = '    }; Beam ={ Name = "2"; PrescriptionName = "rx"; }; }; };'
    _write(tmp_path / "plan.Trial", first + last + ending, ISSUE_STORE_BLOCK)
    _assert_refused_before_selection(tmp_path, named)


@pytest.mark.parametrize(
    "ending", ["}; }; };", "}; }; }; /* Beam ={ */\n", "}; }; };\n\n"]
)
def test_last_line_can_still_close_the_trial(tmp_path, ending):
    first, _ = TWO_TRIALS_WITH_LISTS.split('    };\n    Beam ={\n      Name = "2";')
    _write(tmp_path / "plan.Trial", first + ending, ISSUE_STORE_BLOCK)
    plan = PinnaclePlan(SimpleNamespace(images=[], logger=Mock()), tmp_path, {})
    (trial,) = plan.trials
    assert [(b["Name"], b["PrescriptionName"]) for b in trial["BeamList"]] == [
        ("1", "rx")
    ]
    assert trial["PrescriptionList"][0]["NumberOfFractions"] == 25


def test_final_line_can_end_a_comment_but_cannot_add_a_field(tmp_path):
    path = tmp_path / "plan.Trial"
    prefix = ONE_TRIAL + "/* end\n"
    _write(path, prefix + "Beam ={ */\n", ISSUE_STORE_BLOCK)
    assert pinn_to_dict(path)["Trial"]["Prescription"]["NumberOfFractions"] == 25

    _write(path, prefix + "*/ Beam ={ };\n", ISSUE_STORE_BLOCK)
    _assert_refused_before_selection(tmp_path, named=False)


@pytest.mark.parametrize("named", [False, True])
@pytest.mark.parametrize("first, second", [(25, 5), (5, 25)])
@pytest.mark.parametrize(
    "name, block",
    [
        ("other", "Properties ={ };"),
        ("other", "Store = { };"),
        ("other}", ""),
    ],
)
def test_a_brace_cannot_hide_another_prescription(
    tmp_path, name, block, first, second, named
):
    # Both beams use the first prescription. Dropping the second opening
    # would turn its fraction count into a duplicate key under the first.
    text = TWO_TRIALS_WITH_LISTS.replace(" = 25;", f" = {first};")
    boundary = "  };\n  BeamList ={"
    prefix, rest = text.split(boundary, 1)
    opening = ["Prescription ={", f'Name = "{name}";']
    if block:
        opening.append(block)
    prefix += "    "
    tail = f"\n      NumberOfFractions = {second};\n    }};\n" + boundary + rest
    path = tmp_path / "plan.Trial"
    _write(path, prefix + "\n      ".join(opening) + tail, ISSUE_STORE_BLOCK)
    plan = PinnaclePlan(SimpleNamespace(images=[], logger=Mock()), tmp_path, {})
    if named:
        plan.active_trial = "Trial_1"
    trial = plan.trials[0]
    assert plan.active_trial is trial
    assert [
        (rx["Name"], rx["NumberOfFractions"]) for rx in trial["PrescriptionList"]
    ] == [("rx", first), (name, second)]
    assert [b["PrescriptionName"] for b in trial["BeamList"]] == ["rx", "rx"]

    _write(path, prefix + " ".join(opening) + tail, ISSUE_STORE_BLOCK)
    _assert_refused_before_selection(tmp_path, named)


@pytest.mark.parametrize("named", [False, True])
@pytest.mark.parametrize("block", ["Properties ={ };", "Store = { };"])
def test_an_empty_block_cannot_hide_a_beam_opening(tmp_path, block, named):
    second = '    Beam ={\n      Name = "2";'
    with_block = second.replace("Beam ={", "Beam ={ " + block)
    template = TWO_TRIALS_WITH_LISTS.replace(second, with_block)
    _write(tmp_path / "plan.Trial", template, ISSUE_STORE_BLOCK)
    _assert_refused_before_selection(tmp_path, named)


@pytest.mark.parametrize("record", ["    Beam", "    Prescription", "Trial"])
def test_an_empty_record_cannot_disappear_as_an_unused_property(tmp_path, record):
    opening = record + " ={\n"
    template = TWO_TRIALS_WITH_LISTS.replace(opening, record + " ={ };\n" + opening, 1)
    _write(tmp_path / "plan.Trial", template, ISSUE_STORE_BLOCK)
    _assert_refused_before_selection(tmp_path, named=False)


@pytest.mark.parametrize(
    "first, second", [("one ={}", "one :}"), ("one = two", "one : two")]
)
def test_quoted_names_cannot_collapse_to_the_same_trial(tmp_path, first, second):
    template = TWO_PRESCRIPTIONS.replace("Trial_1", first).replace("Trial_2", second)
    _write(tmp_path / "plan.Trial", template, ISSUE_STORE_BLOCK)
    plan = PinnaclePlan(SimpleNamespace(images=[], logger=Mock()), tmp_path, {})

    plan.active_trial = second
    assert plan.active_trial["PrescriptionList"][0]["NumberOfFractions"] == 5
    plan.active_trial = first
    assert plan.active_trial["PrescriptionList"][0]["NumberOfFractions"] == 25


def test_quoted_prescription_names_are_literal_on_both_sides_of_a_link(tmp_path):
    name = "rx ={}"
    template = TWO_TRIALS_WITH_LISTS.replace('"rx"', f'"{name}"')
    path = _write(tmp_path / "plan.Trial", template, ISSUE_STORE_BLOCK)
    first, _ = pinn_to_dict(path)
    assert first["PrescriptionList"][0]["Name"] == name
    assert [beam["PrescriptionName"] for beam in first["BeamList"]] == [name, name]


def test_quoted_closing_brace_cannot_hide_a_second_beam(tmp_path):
    path = tmp_path / "plan.Trial"
    template = TWO_TRIALS_WITH_LISTS.replace('"2"', '"2}"')
    _write(path, template, ISSUE_STORE_BLOCK)
    first, _ = pinn_to_dict(path)
    assert [beam["Name"] for beam in first["BeamList"]] == ["1", "2}"]

    joined = template.replace('Beam ={\n      Name = "2}"', 'Beam ={ Name = "2}"')
    _write(path, joined, ISSUE_STORE_BLOCK)
    _assert_refused_before_selection(tmp_path, named=True)


def test_final_line_cannot_start_with_a_live_fraction_count(tmp_path):
    prefix, _ = ONE_TRIAL.split("    NumberOfFractions")
    last = "    NumberOfFractions = 5; }; };"
    _write(tmp_path / "plan.Trial", prefix + last, ISSUE_STORE_BLOCK)
    _assert_refused_before_selection(tmp_path, named=False)


def test_quoted_name_continuation_keeps_assignment_text(tmp_path):
    template = ONE_TRIAL.replace("Trial_1", "first;\n    second = third")
    path = _write(tmp_path / "plan.Trial", template, ISSUE_STORE_BLOCK)
    assert pinn_to_dict(path)["Trial"]["Name"] == "first; second = third"


@pytest.mark.parametrize("store", ["", ISSUE_STORE_BLOCK], ids=["plain", "store"])
@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("named", [False, True])
def test_folded_trial_names_cannot_select_the_wrong_prescription(
    tmp_path, store, reverse, named
):
    first, second = TWO_PRESCRIPTIONS.split("};\nTrial ={\n")
    continued = first.replace("Trial_1", "one;\n    two") + "};\n"
    single = "Trial ={\n" + second.replace("Trial_2", "one; two")
    template = single + continued if reverse else continued + single
    path = _write(tmp_path / "plan.Trial", template, store)
    plan = PinnaclePlan(SimpleNamespace(images=[], logger=Mock()), tmp_path, {})

    with pytest.raises(ValueError, match="separate the trials"):
        if named:
            plan.active_trial = "one; two"
        else:
            _ = plan.trials
    assert plan.active_trial is None

    # A failed read must not cache either trial. Retry on the same plan.
    _write(path, template.replace("one;\n    two", "one;\n    three"), store)
    assert [trial["Name"] for trial in plan.trials] == (
        ["one; two", "one; three"] if reverse else ["one; three", "one; two"]
    )
    assert plan.active_trial is plan.trials[0]
    plan.active_trial = "one; two"
    assert plan.active_trial["PrescriptionList"][0]["NumberOfFractions"] == 5
    plan.active_trial = "one; three"
    assert plan.active_trial["PrescriptionList"][0]["NumberOfFractions"] == 25


@pytest.mark.parametrize(
    "replacement", ['Name = "Trial_1";', "Name = 2;", "Name = [2];", ""]
)
def test_each_trial_needs_a_distinct_text_name(tmp_path, replacement):
    template = TWO_PRESCRIPTIONS.replace('Name = "Trial_2";', replacement)
    _write(tmp_path / "plan.Trial", template, ISSUE_STORE_BLOCK)
    _assert_refused_before_selection(tmp_path, named=True)


@pytest.mark.parametrize(
    "boundary",
    [
        "Store = { }; NumberOfFractions = 25;",
        "Store = {\n    }; NumberOfFractions = 25;",
        "Store = {\n      At .Pm = StringKeyDict {\n      }; }; NumberOfFractions = 25;",
        "NumberOfFractions = 25; };",
        "}; NumberOfFractions = 25;",
    ],
)
def test_a_discarded_close_cannot_hide_a_prescription_field(tmp_path, boundary):
    template = ONE_TRIAL.replace("    NumberOfFractions = 25;", "    " + boundary)
    _write(tmp_path / "plan.Trial", template, ISSUE_STORE_BLOCK)
    plan = PinnaclePlan(SimpleNamespace(images=[], logger=Mock()), tmp_path, {})
    with pytest.raises(ValueError, match="Store block ends|separate the trials"):
        _ = plan.trials
    assert plan.active_trial is None


def test_comment_markers_in_a_quoted_beam_name_are_literal(tmp_path):
    template = TWO_TRIALS_WITH_LISTS.replace('"2"', '"2 /* note */"')
    path = _write(tmp_path / "plan.Trial", template, ISSUE_STORE_BLOCK)
    assert pinn_to_dict(path)[0]["BeamList"][1]["Name"] == "2 /* note */"


@pytest.mark.parametrize(
    "surround",
    [
        '  Note = "first line\nHIDDEN_TRIAL\nlast line";\n',
        "  Nested ={\nHIDDEN_TRIAL\n};\n",
    ],
)
def test_a_repeated_first_line_must_be_at_a_record_boundary(tmp_path, surround):
    fake = 'Trial ={\n  Name = "Hidden";\n};'
    nested = surround.replace("HIDDEN_TRIAL", fake)
    template = ONE_TRIAL.replace("    STORE\n", "    STORE\n" + nested) + ONE_TRIAL
    path = _write(tmp_path / "plan.Trial", template, ISSUE_STORE_BLOCK)

    with pytest.raises(ValueError, match="separate the trials"):
        pinn_to_dict(path)


@pytest.mark.parametrize("prefix", ["Store = { };\n", "\n"], ids=["store", "blank"])
def test_prefix_cannot_silently_replace_the_first_trial(tmp_path, prefix):
    path = _write(
        tmp_path / "plan.Trial", prefix + TWO_PRESCRIPTIONS, ISSUE_STORE_BLOCK
    )

    with pytest.raises(ValueError, match="separate the trials"):
        pinn_to_dict(path)


def test_repeated_trial_in_one_section_of_a_split_file_is_refused(tmp_path):
    # The second header has an extra space. Only the third repeats the first
    # line exactly, so the first two trials would be loaded together.
    template = TWO_PRESCRIPTIONS.replace("};\nTrial ={\n", "};\nTrial ={ \n")
    path = _write(tmp_path / "plan.Trial", template + ONE_TRIAL, ISSUE_STORE_BLOCK)

    with pytest.raises(ValueError, match="separate the trials"):
        pinn_to_dict(path)


@pytest.mark.parametrize(
    "header",
    [
        "Trial ={ /* note */",
        "Trial /* note */ ={",
        "/* note */ Trial ={",
        "Trial ={ /* } */",
    ],
)
def test_comment_cannot_hide_the_second_trial_header(tmp_path, header):
    # Dropping the second header can put both sets of beams and prescriptions
    # under one Trial. The second set would replace the first without warning.
    template = TWO_PRESCRIPTIONS.replace("};\nTrial ={\n", f"}};\n{header}\n")
    path = _write(tmp_path / "plan.Trial", template, ISSUE_STORE_BLOCK)

    with pytest.raises(ValueError, match="separate the trials"):
        pinn_to_dict(path)


@pytest.mark.parametrize(
    "boundary",
    [
        "}; /* note */ Trial ={",
        "};Trial={",
        "}; Trial ={ /* note */",
        "}; Trial /* note\n */ ={",
        "}; Trial = /* note\n */ {",
        "}; Other = { }; Trial ={",
    ],
)
def test_trial_opening_after_a_close_cannot_replace_the_prescription(
    tmp_path, boundary
):
    # The YAML rewrite drops closing lines. Without a check on the source
    # this can leave the second prescription under the first trial.
    template = TWO_PRESCRIPTIONS.replace("};\nTrial ={", boundary)
    path = _write(tmp_path / "plan.Trial", template, ISSUE_STORE_BLOCK)

    with pytest.raises(ValueError, match="separate the trials"):
        pinn_to_dict(path)


def test_several_closing_braces_before_a_trial_opening_are_counted(tmp_path):
    template = TWO_PRESCRIPTIONS.replace("  };\n};\nTrial ={", "  }; }; Trial ={")
    path = _write(tmp_path / "plan.Trial", template, ISSUE_STORE_BLOCK)

    with pytest.raises(ValueError, match="separate the trials"):
        pinn_to_dict(path)


def test_quoted_and_commented_joins_do_not_start_a_trial(tmp_path):
    template = ONE_TRIAL.replace(
        "    STORE", '    STORE\n    Note = "}; Trial ={";\n    /* }; Trial ={ */'
    )
    path = _write(tmp_path / "plan.Trial", template, ISSUE_STORE_BLOCK)

    assert pinn_to_dict(path)["Trial"]["Prescription"]["NumberOfFractions"] == 25


@pytest.mark.parametrize("header", ["Trial ={ /* note */", "/* note */ Trial ={"])
def test_comment_cannot_hide_the_only_trial_header(tmp_path, header):
    template = ONE_TRIAL.replace("Trial ={", header)
    path = _write(tmp_path / "plan.Trial", template, ISSUE_STORE_BLOCK)

    with pytest.raises(ValueError, match="separate the trials"):
        pinn_to_dict(path)


def test_comment_before_second_trial_cannot_hide_the_rest_of_a_section(tmp_path):
    template = TWO_PRESCRIPTIONS.replace("};\nTrial ={", "};\n/* note */\nTrial ={")
    path = _write(tmp_path / "plan.Trial", "\n" + template, ISSUE_STORE_BLOCK)

    with pytest.raises(ValueError, match="separate the trials"):
        pinn_to_dict(path)


def test_trial_openings_inside_other_fields_are_not_file_boundaries(tmp_path):
    template = """\
Trial ={
  Name = "Trial_1";
  Details ={
    Trial ={
      Name = "Nested";
    };
  };
  STORE
  NumberOfFractions = 25;
};
"""
    block = 'Store = {\n  /* Trial ={ */\n  Note = "Trial ={";\n};\n'
    path = _write(tmp_path / "plan.Trial", template, block)

    trial = pinn_to_dict(path)["Trial"]
    assert trial["Name"] == "Trial_1"
    assert trial["Details"]["Trial"] == {"Name": "Nested"}
    assert trial["NumberOfFractions"] == 25


def test_trial_text_in_a_root_field_is_not_a_header(tmp_path):
    template = 'Note = "First line\nTrial ={\nLast line";\n  /* Trial ={ */\n};\n'
    path = _write(tmp_path / "text", template, "")

    assert pinn_to_dict(path) == {"Note": "First line Trial : Last line"}


def test_nested_trial_and_trial_text_are_not_file_boundaries(tmp_path):
    template = """\
Trial ={
  Name = "Trial_1";
  Comment = "Trial = example";
  Details ={
    Trial = "reference";
  };
};
"""
    path = _write(tmp_path / "plan.Trial", template, "")
    trial = pinn_to_dict(path)["Trial"]
    assert trial["Comment"] == "Trial : example"
    assert trial["Details"] == {"Trial": "reference"}


@pytest.mark.parametrize(
    "text, expected",
    [
        # pinn_to_dict leaves out a file's last line, so a file of one line
        # reads as None.
        pytest.param("Store = {\n", None, id="file-of-one-line"),
    ],
)
def test_first_lines_left_to_the_old_code_read_as_before(tmp_path, text, expected):
    path = tmp_path / "plan.Trial"
    path.write_text(text, encoding="latin-1", newline="\n")

    assert pinn_to_dict(path) == expected


def test_keys_that_only_resemble_store_are_kept(tmp_path):
    path = _write(tmp_path / "plan.Trial", ONE_TRIAL, 'StoreName = "Store";\n')

    assert pinn_to_dict(path)["Trial"]["Prescription"] == {
        "Name": "rx",
        "StoreName": "Store",
        "NumberOfFractions": 25,
    }


def test_store_block_closing_on_the_last_line_is_refused(tmp_path):
    # pinn_to_dict leaves out the last line of a file, as it did before Store
    # blocks were skipped, so a block that closes there looks cut off.
    template = 'Trial ={\n  Name = "Trial_1";\n  STORE'
    path = _write(tmp_path / "plan.Trial", template, "Store = {\n};")
    with_footer = _write(tmp_path / "footer", template + "\n};\n", "Store = {\n};\n")

    with pytest.raises(ValueError, match="where a Store block ends"):
        pinn_to_dict(path)
    assert pinn_to_dict(with_footer) == {"Trial": {"Name": "Trial_1"}}


@pytest.mark.parametrize(
    "block_line",
    [
        pytest.param("Store = {", id="store-like-line"),
        pytest.param("Store = {\n};", id="store-like-block"),
    ],
)
def test_store_looking_text_in_a_multiline_field_is_kept(tmp_path, block_line):
    # The Store-looking lines are part of a quoted value, so they are text.
    # The text keeps the reader's usual rewrite of " = " to " : ", and its
    # line holding "}" is dropped, as in every other field.
    path = tmp_path / "Patient"
    path.write_text(
        'Patient ={\n  PatientID = "1";\n  Comment = "Header\n'
        + block_line
        + '\nFooter";\n  Sex = "F";\n};\n',
        encoding="latin-1",
        newline="\n",
    )

    patient = pinn_to_dict(path)["Patient"]

    assert patient["Comment"] == "Header Store : { Footer"
    assert patient["Sex"] == "F"


def test_indented_store_ends_at_its_own_closing_line(tmp_path):
    # A comment holding a brace must not stretch the block past its end.
    path = _write(
        tmp_path / "plan.Trial",
        ONE_TRIAL,
        'Store = {\n  At .Note = SimpleString {\n    String = "x";\n'
        "    /* see { below */\n  };\n};\n",
    )

    assert pinn_to_dict(path)["Trial"]["Prescription"]["NumberOfFractions"] == 25
