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
# Two assignments on one line aren't one text.
_SECOND_ASSIGNMENT = re.compile(
    r'(?<!\\)"(?:\s*;[\s;]*[^\s"=;][^"=;]*=|\s+[^\s"=;][^"=;]*=\s*")'
)
_OBJECT = re.compile(r'([^"={}]*[^"={}\s])\s*=\s*\{')
# The ends of names whose values are texts, also without quotes.
_TEXTS = ("Name", "DateOfBirth", "WriteTimeStamp")
_NUMBERED_ITEM = re.compile(r"#\d+ =\{$")
_ASSIGNMENT = re.compile(r'([^"={}]*[^"={}\s])\s*=\s*(.*)')

# A quoted text that covers several lines, a quoted text, or a comment.
# The first two are matched so that a comment isn't looked for within them.
_TEXT_OR_COMMENT = re.compile(
    r'(?P<long>=[ \t]*"(?:[^"\\\n]|\\.)*\n(?:[^"\\]|\\.)*"(?=[ \t]*;?[ \t]*(?:$|/\*)))'
    r'|"(?:[^"\\\n]|\\.)*"'
    # A path such as /data/* doesn't start a comment.
    r"|(?:(?<![^\s;={}\"])|(?<=\*/))(?P<comment>/\*(?s:.*?)\*/)",
    re.MULTILINE,
)
# The public exports have up to 13 levels of objects.
_DEEPEST_OBJECT = 100
# Stands for a line break within a text. ISO-8859-1 doesn't have it.
_LINE_BREAK = "\u2028"


def _read_lines(filename):
    """Read the lines of a Pinnacle file, without its comments and blank lines.

    A quoted text that covers several lines is returned as one line. Each line is
    indented by its depth in the file's objects, as Pinnacle does.
    """
    with open(filename, encoding="ISO-8859-1", errors="ignore") as fp:
        # A UTF-8 byte order mark isn't part of the first name.
        data = fp.read().removeprefix("\xef\xbb\xbf")

    def clean(match):
        if match["comment"]:
            return "\n" if "\n" in match["comment"] else ""
        return match[0].replace("\n", _LINE_BREAK)

    data = _TEXT_OR_COMMENT.sub(clean, data)
    # Keep a no-break space, which can end a name.
    lines = (line.lstrip().rstrip(" \t\f\v") for line in data.split("\n"))
    return _indent(line for line in lines if line)


def _indent(lines):
    """Indent each line by its depth, and refuse a layout that can't be read.

    The braces give the structure, so an object can't be missed because of its
    indentation or spacing. Messages don't quote the file, which can hold
    patient details.
    """
    indented = []
    depth = 0
    for line in lines:
        text = _QUOTED_TEXT.match(line)
        if "/*" in line.split("=")[0]:
            raise ValueError("The Pinnacle file has a comment that can't be read.")
        if text and _SECOND_ASSIGNMENT.search(text[3]):
            raise ValueError("A line of the Pinnacle file has two assignments.")
        code = re.sub(r'"(?:[^"\\]|\\.)*"', '""', line)
        opened = None if text else _OBJECT.fullmatch(code)
        if opened:
            line = f"{opened[1]} ={{"
        elif not text and re.fullmatch(r"\}\s*;?", code):
            depth -= 1
        elif not text and re.search(r'[{}]|=\s*"|;\s*[^\s;]', code):
            raise ValueError("The Pinnacle file has a line that can't be read.")
        elif not text and (assignment := _ASSIGNMENT.fullmatch(line)):
            name, value = assignment.groups()
            written = value.removesuffix(";").rstrip(" \t\f\v")
            # Keep a name without quotes as written, and one that refers to it,
            # such as PrescriptionName. YAML would read 010 as the number 8, and
            # drop the end of "A # B".
            # It would also refuse an impossible date with an error of its own.
            if name.endswith(_TEXTS) and written:
                value = '"' + re.sub(r'(["\\])', r"\\\1", written) + '"'
            line = f"{name} = {value}"
        if depth < 0:
            break
        indented.append("  " * depth + line + "\n")
        depth += bool(opened)
        if depth > _DEEPEST_OBJECT:
            raise ValueError("The Pinnacle file has too many nested objects.")
    if depth:
        raise ValueError("The Pinnacle file has an object that isn't complete.")
    return indented


def pinn_to_dict(filename):
    result = None
    data = _read_lines(filename)
    if not data:
        return None

    # Split data into smaller chunks, if first line appears more than one
    # Useful for plan.Trial files with more than one Trial
    first_line = data[0]
    indices = [i for i, line in enumerate(data) if line == first_line]
    # Items can have numbers instead of a name, as in plan.Pinnacle.Machines
    numbered = _NUMBERED_ITEM.match(first_line) is not None
    if numbered:
        indices = [i for i, line in enumerate(data) if _NUMBERED_ITEM.match(line)]

    for i, _ in enumerate(indices):
        next_index = len(data)

        if i + 1 < len(indices):
            next_index = indices[i + 1]

            # If there are multiple segments, return list, otherwise just the dict
            if not isinstance(result, list):
                result = []

        split_data = data[indices[i] : next_index]
        _check_names(split_data)

        if isinstance(result, list):
            d = _load(split_data)
            # Other content between two trials would be lost.
            if not numbered and not (isinstance(d, dict) and len(d) == 1):
                raise ValueError("The Pinnacle file has content between its objects.")
            result.append(d if numbered else d[list(d.keys())[0]])
        else:
            result = _load(split_data)

    return result


def _load(lines):
    """Read the lines through YAML, whose own errors quote the file."""
    try:
        return yaml.safe_load(convert_to_yaml(lines))
    except (yaml.YAMLError, ValueError):
        message = "The Pinnacle file has a value that can't be read."
    raise ValueError(message)


def _check_names(lines):
    """Refuse a name that an object repeats, such as two trials that weren't split.

    YAML would keep only the last of them, without a message. It would also drop a
    name such as ``#1``, the number of an item. That is right in a list, and for an
    object's only item, but would merge several.
    """
    # The names in each open object and their values, or None for a list.
    objects = [{}]
    for line in lines:
        if text := _QUOTED_TEXT.match(line.rstrip()):
            # A name can have a brace here.
            name, value = text[2], f'"{text[3]}"'
        elif match := _ASSIGNMENT.match(line.strip()):
            name, value = match.groups()
        else:
            if line.strip().startswith("}"):
                objects.pop()
            continue
        names = objects[-1]
        if names is not None:
            if names and (name.startswith("#") or any(n[0] == "#" for n in names)):
                raise ValueError("The Pinnacle file has items outside a list.")
            # A repeated object is refused even if it looks the same here.
            if name in names and (value == "{" or names[name] != value):
                raise ValueError("The Pinnacle file repeats a name in one object.")
            names[name] = value
        if value == "{":
            objects.append(None if name.endswith(("Array", "List")) else {})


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
