# Copyright (C) 2026 Matthew Jennings
# Copyright (C) 2026 Marchant Van der Walt
# Copyright (C) 2019 South Western Sydney Local Health District,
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


import re
from typing import NamedTuple

from pymedphys._imports import yaml

STORE_BLOCK_START = re.compile(r"^\s*Store = {")
TRIAL_ASSIGNMENT = re.compile(r"\s*Trial\s*=\s*")
CLOSING_SUFFIX = re.compile(r"[\s};]*")
EMPTY_BLOCK = re.compile(r'\s*([^\s{};="]+)\s*=\s*\{\s*\}(?:\s*;)?\s*')
QUOTED_NAME = re.compile(r'\s*(?:Name|PrescriptionName)\s*=\s*"')
AMBIGUOUS_TRIALS = "Unable to separate the trials in a Pinnacle text file"
STORE_BLOCK_WITHOUT_END = (
    "Unable to find where a Store block ends in a Pinnacle text file"
)
STORE_BLOCK_ON_FIRST_LINE = (
    "Unable to read a Pinnacle text file whose first line opens a Store block"
)


def pinn_to_dict(filename, *, require_trial=False):
    result = None
    with open(filename, encoding="ISO-8859-1", errors="ignore") as fp:
        data = fp.readlines()

        # Split data into smaller chunks, if first line appears more than one
        # Useful for plan.Trial files with more than one Trial
        first_line = data[0]
        # Splitting at a repeated Store opening could cut through a trial.
        if (
            len(data) > 1
            and STORE_BLOCK_START.search(first_line)
            and _store_depth(_scan_line(first_line, False, False).code) > 0
        ):
            raise ValueError(STORE_BLOCK_ON_FIRST_LINE)
        indices = _section_starts(data)
        trial_names = set()

        for i, _ in enumerate(indices):
            next_index = -1

            if i + 1 < len(indices):
                next_index = indices[i + 1]

                # If there are multiple segments, return list, otherwise just the dict
                if not isinstance(result, list):
                    result = []

            section = _load_section(
                data[indices[i] : next_index],
                require_trial=require_trial,
                omitted_line=data[-1] if next_index == -1 else "",
            )

            if require_trial:
                # YAML can fold a line break into a space. Check the exact
                # names used for selection before the plan caches any trial.
                trial = section["Trial"]
                name = trial.get("Name") if isinstance(trial, dict) else None
                if not isinstance(name, str) or name in trial_names:
                    raise ValueError(AMBIGUOUS_TRIALS)
                trial_names.add(name)

            if isinstance(result, list):
                key = "Trial" if require_trial else next(iter(section))
                result.append(section[key])
            else:
                result = section

    return result


def _section_starts(lines: list[str]) -> list[int]:
    """Check each proposed split before resetting the scanner for a trial."""
    first = lines[0]
    starts = [i for i, line in enumerate(lines) if line == first]
    if len(starts) == 1 or not any(re.search(r"\bTrial\b", line) for line in lines):
        return starts

    # A commented-out trial can repeat the opening line exactly. Splitting
    # there would lose the comment and make its prescription selectable by
    # name. A repeated line inside a string or another record is unsafe too.
    headers = _TrialHeaders()
    in_string = in_comment = False
    for i, line in enumerate(lines):
        if line == first and (in_string or in_comment or headers.depth):
            raise ValueError(AMBIGUOUS_TRIALS)
        if i == starts[-1]:
            break
        scan = _scan_line(line, in_string, in_comment)
        in_string, in_comment = scan.in_string, scan.in_comment
        headers.scan(scan.code)
    return starts


def _load_section(lines, *, require_trial, omitted_line):
    """Reject lost or repeated trial headers before selecting a default."""
    # The comment rewrite can discard a header but leave its prescriptions
    # under the preceding trial. Count the original declarations as well as
    # the root keys that survived, before SafeLoader collapses duplicates.
    text, declarations = _convert_section(lines, omitted_line=omitted_line)
    # A repeated separator can surround a whole commented-out trial.
    # Points and image records use this reader too, without a Trial key.
    if declarations > 1 or (require_trial and not declarations):
        raise ValueError(AMBIGUOUS_TRIALS)

    loader = yaml.SafeLoader(text)
    try:
        node = loader.get_single_node()
        trials = 0
        if isinstance(node, yaml.MappingNode):
            trials = sum(key.value == "Trial" for key, _ in node.value)
        if trials != declarations:
            raise ValueError(AMBIGUOUS_TRIALS)
        if node is None:
            return None
        return loader.construct_document(node)
    finally:
        loader.dispose()


class _LineScan(NamedTuple):
    in_string: bool
    in_comment: bool
    code: str
    has_comment: bool


def _scan_line(line: str, in_string: bool, in_comment: bool) -> _LineScan:
    """Identify structural text outside quotes and comments.

    A string or comment can span several lines, so a line starts in the
    state the previous line ended in.
    A line can contain a comment and finish outside it. Track both facts
    so the YAML rewrite resumes on the next line, even after a one-line
    comment starting in column zero.
    """
    code = []
    has_comment = in_comment
    i = 0
    while i < len(line):
        char = line[i]
        if in_comment:
            if line.startswith("*/", i):
                in_comment = False
                i += 1
        elif in_string:
            if char == "\\":
                i += 1
            elif char == '"':
                in_string = False
        elif line.startswith("/*", i):
            code.append(" ")
            has_comment = True
            in_comment = True
            i += 1
        elif char == '"':
            code.append('""')
            in_string = True
        else:
            code.append(char)
        i += 1
    return _LineScan(in_string, in_comment, "".join(code), has_comment)


def _store_depth(code: str, depth: int = 0) -> int:
    """Find the outer Store close before a following opening can mask it."""
    for brace in re.finditer(r"[{}]", code):
        depth += 1 if brace[0] == "{" else -1
        if depth == 0 and not CLOSING_SUFFIX.fullmatch(code, brace.end()):
            # Skipping the rest of this line would discard a live field.
            raise ValueError(STORE_BLOCK_WITHOUT_END)
    return depth


class _TrialHeaders:
    """Count root Trial openings before the YAML rewrite drops closing lines."""

    def __init__(self):
        self.count = 0
        self.depth = 0
        self.pending = ""

    def scan(self, code: str) -> None:
        # Quotes and comments are already masked. A line such as
        # '}; /* note */ Trial ={' returns to depth zero before opening
        # another trial, even though the line's net brace count is zero.
        if self.pending:
            code = self.pending + " " + code
            self.pending = ""
        start = 0
        for delimiter in re.finditer(r"[{};]", code):
            if delimiter[0] == "{":
                if self.depth == 0 and TRIAL_ASSIGNMENT.fullmatch(
                    code, start, delimiter.start()
                ):
                    self.count += 1
                self.depth += 1
            elif delimiter[0] == "}":
                # A one-line Store can have extra closing braces. They must
                # not put a later trial below the root of the file.
                self.depth = max(0, self.depth - 1)
            start = delimiter.end()

        # A multiline comment can separate the three parts of a header.
        # Carry only a possible prefix, even across very long comments.
        if self.depth == 0:
            tail = code[start:].strip()
            if tail == "Trial":
                self.pending = "Trial"
            elif TRIAL_ASSIGNMENT.fullmatch(tail):
                self.pending = "Trial ="


def convert_to_yaml(data):
    return _convert_section(data)[0]


def _check_trial_line(code: str) -> None:
    """Reject declarations that the line-by-line rewrite would lose."""
    # Quotes and comments are masked, so a second assignment is live.
    if code.count("=") > 1:
        raise ValueError(AMBIGUOUS_TRIALS)
    if "}" not in code or CLOSING_SUFFIX.fullmatch(code):
        return

    # The rewrite skips an empty property on its own line. Looking only
    # at the innermost braces could also skip the enclosing prescription
    # and give its fraction count to the preceding one.
    empty = EMPTY_BLOCK.fullmatch(code)
    if not empty or empty[1] in {"Beam", "Prescription", "Trial"}:
        raise ValueError(AMBIGUOUS_TRIALS)


def _convert_section(data, *, omitted_line=""):
    """Return the rewritten text and the original number of root trials."""
    out = ""
    headers = _TrialHeaders()
    listIndents = []
    store_depth = 0
    store_indent = 0
    in_string = False
    in_name = False
    in_block_comment = False
    for line in data:
        # Braces count only outside quoted strings and comments, which can run
        # over several lines. A line that starts inside a quoted value, such as
        # a line of a multiline comment field, never starts a Store block.
        line_starts_in_string = in_string
        line_starts_in_comment = in_block_comment
        scan = _scan_line(line, in_string, in_block_comment)
        in_string, in_block_comment = scan.in_string, scan.in_comment
        headers.scan(scan.code)

        # Skip Store blocks ("Store = {" followed by "At .Name = Type {"
        # entries), which the export does not use and which do not convert
        # to YAML. A block ends where its braces balance, which a comment on
        # that line does not change. A block that closes at a smaller indent
        # than its first line, that never closes, or whose count of "{" less
        # "}" falls below zero would take the lines around it with it, so such
        # a block is refused. Dropping the start of a continued comment or
        # string would expose its remaining lines as fields in the parent.
        if store_depth > 0:
            store_depth = _store_depth(scan.code, store_depth)
            indent = len(re.match(r"^\s*", line).group())
            if store_depth < 0 or (
                store_depth == 0
                and (indent < store_indent or in_string or in_block_comment)
            ):
                raise ValueError(STORE_BLOCK_WITHOUT_END)
            continue

        if not (
            line_starts_in_string or line_starts_in_comment
        ) and STORE_BLOCK_START.search(line):
            depth = _store_depth(scan.code)
            if depth > 0:
                store_depth = depth
                store_indent = len(re.match(r"^\s*", line).group())
            elif in_string or in_block_comment:
                raise ValueError(STORE_BLOCK_WITHOUT_END)
            continue

        # Dropping a line that also contains a beam header could attach
        # its fields to the previous beam. Only skip whole comment lines.
        if headers.count and "*/" in scan.code:
            raise ValueError(AMBIGUOUS_TRIALS)
        if scan.has_comment:
            continued = in_block_comment and not line_starts_in_comment
            if headers.count and (
                scan.code.strip() or (continued and not line.startswith("/*"))
            ):
                raise ValueError(AMBIGUOUS_TRIALS)
            continue

        # Dropping an opening quote can expose the next line as a field.
        if headers.count and in_string and not line_starts_in_string and "}" in line:
            raise ValueError(AMBIGUOUS_TRIALS)

        # Use the same structural text to check and skip trial lines.
        # A quoted brace in a name must not close a list or erase the name.
        structure = line
        if headers.count:
            structure = scan.code
            _check_trial_line(structure)
            if not line_starts_in_string:
                in_name = bool(QUOTED_NAME.match(structure))

        # Get the indentation of this line
        thisIndent = len(re.match(r"^\s*", line).group())

        # Check for start list/array
        if re.search("Array ={", structure) or re.search("List ={", structure):
            listIndents.append(thisIndent)

        # Check for end list/array
        if "}" in structure and thisIndent in listIndents:
            listIndents.pop()

        # If this is the end of an object, discard as not needed for YAML
        if "}" in structure:
            continue

        # A quoted name can continue at the same indent as a list item.
        # Adding a dash to the name could link a beam to another prescription.
        if thisIndent - 2 in listIndents and not (in_name and line_starts_in_string):
            spaces = " " * thisIndent
            subbed_line = re.sub(r"^\s*", "", line)
            line = f"{spaces}- {subbed_line}"

        # Trial selection and prescription links use exact names. Changing
        # an equals sign inside a name can make two records indistinguishable.
        if in_name:
            if not line_starts_in_string:
                line = line.replace("=", ":", 1)
        else:
            line = re.sub(" ={", " :", line)
            line = re.sub(" = ", " : ", line)

        if not (in_name and in_string):
            line = re.sub(";$", "", line)

        out += "" + line

    if store_depth > 0:
        raise ValueError(STORE_BLOCK_WITHOUT_END)
    if in_block_comment and headers.count and headers.depth:
        raise ValueError(AMBIGUOUS_TRIALS)

    # The last physical line is omitted from the YAML. It may close
    # records or finish a comment, but must not hide another beam or field.
    if headers.count and omitted_line:
        tail = _scan_line(omitted_line, in_string, in_block_comment)
        if in_string or not CLOSING_SUFFIX.fullmatch(tail.code):
            raise ValueError(AMBIGUOUS_TRIALS)

    return out, headers.count


def pinn_to_yaml(filename):
    with open(filename, encoding="ISO-8859-1", errors="ignore") as fp:
        data = fp.readlines()
        return convert_to_yaml(data)
