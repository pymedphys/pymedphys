# Copyright (C) 2027 Matthew Jennings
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

from pymedphys._imports import yaml


# A quoted text on a line of its own, such as: Name = "Trial_1";
# The spacing around the equals sign doesn't matter.
_QUOTED_TEXT = re.compile(r'^(\s*)([^\s"=](?:[^"=]*[^\s"=])?)\s*=\s*"(.*)"\s*;?$')
# Two assignments on one line aren't one text. YAML refuses such a line.
_SECOND_ASSIGNMENT = re.compile(r'(?<!\\)"\s*;\s*[^\s"=;][^"=;]*=')

# A quoted text that covers several lines, a quoted text, or a comment.
# The first two are matched so that a comment isn't looked for within them.
_TEXT_OR_COMMENT = re.compile(
    r'(?P<long>=[ \t]*"(?:[^"\\\n]|\\.)*\n(?:[^"\\]|\\.)*"(?=[ \t]*;?[ \t]*(?:$|/\*)))'
    r'|"(?:[^"\\\n]|\\.)*"'
    # A path such as /data/* doesn't start a comment.
    # One space after it isn't an indentation.
    r"|(?<![^\s;{}\"])(?P<comment>/\*(?s:.*?)\*/)(?: (?!\s))?",
    re.MULTILINE,
)
# Stands for a line break within a text. ISO-8859-1 doesn't have it.
_LINE_BREAK = "\u2028"


def _read_lines(filename):
    """Read the lines of a Pinnacle file, without its comments and blank lines.

    A quoted text that covers several lines is returned as one line.
    """
    with open(filename, encoding="ISO-8859-1", errors="ignore") as fp:
        data = fp.read()

    def clean(match):
        if match["comment"]:
            return "\n" if "\n" in match["comment"] else ""
        return match[0].replace("\n", _LINE_BREAK)

    data = _TEXT_OR_COMMENT.sub(clean, data)
    # Keep a no-break space, which can end a name.
    lines = (line.rstrip(" \t\f\v") for line in data.split("\n"))
    return [line + "\n" for line in lines if line]


def pinn_to_dict(filename):
    result = None
    data = _read_lines(filename)
    if not data:
        return None

    # Split data into smaller chunks, if first line appears more than one
    # Useful for plan.Trial files with more than one Trial
    first_line = data[0]
    indices = [i for i, line in enumerate(data) if line == first_line]

    for i, _ in enumerate(indices):
        next_index = len(data)

        if i + 1 < len(indices):
            next_index = indices[i + 1]

            # If there are multiple segments, return list, otherwise just the dict
            if not isinstance(result, list):
                result = []

        split_data = data[indices[i] : next_index]
        _check_objects(split_data)

        if isinstance(result, list):
            d = yaml.safe_load(convert_to_yaml(split_data))
            result.append(d[list(d.keys())[0]])
        else:
            result = yaml.safe_load(convert_to_yaml(split_data))

    return result


def _check_objects(lines):
    """Refuse objects of one name, such as two trials, that weren't split.

    YAML would keep only the last of them, without a message.
    """
    names = [
        line.split("=")[0].strip() for line in lines if re.match(r"\S.*=\s*{$", line)
    ]
    if len(set(names)) != len(names):
        raise ValueError("The Pinnacle file repeats an object after other content.")


def _quote(value):
    """Quote a value so that YAML reads it as the same text."""
    for character, escaped in (
        ("\\", "\\\\"),
        ('"', '\\"'),
        # YAML would read these two as spaces.
        (_LINE_BREAK, "\\n"),
        ("\x85", "\\N"),
    ):
        value = value.replace(character, escaped)
    return f'"{value}"'


def _read_text(value):
    """Return a quoted Pinnacle text, where only a quote or backslash is escaped.

    YAML would read more escapes than that, and turn ``A\\New`` into another
    name or refuse it.
    """
    return re.sub(r'\\(["\\])', r"\1", value)


def convert_to_yaml(data):
    out = ""
    listIndents = []
    c = 0
    for _, line in enumerate(data, 0):
        # Get the indentation of this line
        thisIndent = len(re.match(r"^\s*", line).group())

        # Keep a quoted text exactly. The rules below are for the structure of
        # the file, and would change a name such as "A = B" or drop "A}".
        text = _QUOTED_TEXT.match(line.rstrip())
        if text and not _SECOND_ASSIGNMENT.search(text[3]):
            dash = "- " if thisIndent - 2 in listIndents else ""
            value = _quote(_read_text(text[3]))
            out += f"{text[1]}{dash}{text[2]} : {value}\n"
            c += 1
            continue

        # Check for start list/array
        if re.search("Array ={", line) or re.search("List ={", line):
            listIndents.append(thisIndent)

        # Check for end list/array
        if re.search("}", line) and thisIndent in listIndents:
            listIndents.pop()

        # If this is the end of an object, discard as not needed for YAML
        if re.search("}", line):
            continue

        # If this line is one indentation in from a start of list,
        # add '-' for YAML sequence
        if thisIndent - 2 in listIndents:
            spaces = " " * thisIndent
            subbed_line = re.sub(r"^\s*", "", line)
            line = f"{spaces}- {subbed_line}"

        # Replace ={ and = with : for assignment
        line = re.sub(" ={", " :", line)
        line = re.sub(" = ", " : ", line)

        # Remove semicolons at end of lines
        line = re.sub(";$", "", line)

        # A plan's folder is named by its identifier as written. YAML would
        # read 010 as the number 8 and 1. as 1.0, so quote any unquoted
        # identifier except an ordinary whole number, which stays an integer.
        line = re.sub(
            r"^(\s*(?:- )?PlanID\s+:\s+)(?!(?:0|[1-9][0-9]*)\s*$)([^\s\"'].*?)\s*$",
            lambda match: f"{match[1]}{_quote(match[2])}\n",
            line,
            # Keep a no-break space, which the folder's name doesn't have.
            flags=re.ASCII,
        )

        out += "" + line
        c += 1

    return out


def pinn_to_yaml(filename):
    return convert_to_yaml(_read_lines(filename))
