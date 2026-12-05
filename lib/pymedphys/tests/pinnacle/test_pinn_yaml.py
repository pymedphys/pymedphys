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

from pymedphys._imports import pytest

from pymedphys._pinnacle.pinn_yaml import pinn_to_dict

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
            'Store = {\n  At .Note = SimpleString {\n    String = "a { b";\n  };\n};\n',
            id="brace-in-string",
        ),
        pytest.param(
            'Store = {\n  At .Note = SimpleString {\n    String = "a \\" {";\n  };\n};\n',
            id="escaped-quote-in-string",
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


def test_file_that_starts_with_a_store_block_is_refused(tmp_path):
    # pinn_to_dict splits a file at each copy of its first line. A Store block
    # there would leave both trials in one section, which keeps only the last.
    path = _write(
        tmp_path / "plan.Trial", "STORE\n" + TWO_TRIALS_WITH_LISTS, ISSUE_STORE_BLOCK
    )

    with pytest.raises(ValueError, match="first line opens a Store block"):
        pinn_to_dict(path)


def test_one_line_store_block_on_the_first_line_is_dropped_as_before(tmp_path):
    with_store = _write(tmp_path / "with", "STORE\n" + ONE_TRIAL, "Store = { };\n")
    without_store = _write(tmp_path / "without", ONE_TRIAL, "")

    assert pinn_to_dict(with_store) == pinn_to_dict(without_store)


@pytest.mark.parametrize(
    "text, expected",
    [
        # pinn_to_dict leaves out a file's last line, so a file of one line
        # reads as None.
        pytest.param("Store = {\n", None, id="file-of-one-line"),
        # The converter drops a line that ends a comment before any Store check.
        pytest.param(
            "Store = { /* note */\nA = 1;\n/* end */\n", {"A": 1}, id="ends-a-comment"
        ),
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
