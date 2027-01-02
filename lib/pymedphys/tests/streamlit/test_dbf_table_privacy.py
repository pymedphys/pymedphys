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


"""Ensure clinical DBF table reads do not reuse global cached objects."""

import struct
import traceback

from pymedphys._imports import pytest

from pymedphys._experimental.streamlit.utilities import dbf


# The private Explorer DBF reader uses dbfread for table lookups.
pytest.importorskip("dbfread")


def test_clinical_dbf_tables_are_loaded_per_call(monkeypatch):
    opened = []

    def fake_dbf(_path):
        result = object()
        opened.append(result)
        return result

    monkeypatch.setattr(dbf.dbfread, "DBF", fake_dbf)
    first = dbf.get_dbf_table("clinical.DBF")
    second = dbf.get_dbf_table("clinical.DBF")
    assert first is not second
    assert opened == [first, second]


def test_missing_dbf_exception_hides_sensitive_path(monkeypatch):
    def missing(path):
        raise dbf.dbfread.DBFNotFound(path)

    monkeypatch.setattr(dbf.dbfread, "DBF", missing)
    with pytest.raises(
        FileNotFoundError, match="DBF table could not be opened"
    ) as error:
        dbf.get_dbf_table("SYNTHETIC-PRIVATE/clinical.DBF")
    assert "SYNTHETIC-PRIVATE" not in str(error.value)
    assert error.value.__cause__ is None
    assert error.value.__suppress_context__


@pytest.mark.parametrize(
    "failure", [FileNotFoundError, PermissionError, OSError, ValueError]
)
def test_table_open_error_omits_source_in_traceback(monkeypatch, failure):
    def failed_open(filename):
        raise failure(filename)

    marker = "SYNTHETIC-PRIVATE"
    monkeypatch.setattr(dbf.dbfread, "DBF", failed_open)
    with pytest.raises(failure) as error:
        dbf.get_dbf_table(marker)
    if failure is OSError:
        assert not isinstance(error.value, FileNotFoundError)
    assert marker not in "".join(traceback.format_exception(error.value))


def test_truncated_table_has_a_generic_error(tmp_path):
    path = tmp_path / "SYNTHETIC-PRIVATE.DBF"
    path.write_bytes(b"\x03\x7e")
    with pytest.raises(ValueError, match="^Invalid DBF table header$"):
        dbf.get_dbf_table(path)


def test_missing_table_lookup_omits_directory(tmp_path):
    marker = "SYNTHETIC-PRIVATE"
    directory = tmp_path / marker
    directory.mkdir()
    with pytest.raises(FileNotFoundError) as error:
        dbf.get_dbf_table(directory / "FRAME.DBF")
    assert str(error.value) == "DBF table could not be opened"
    assert marker not in "".join(traceback.format_exception(error.value))


@pytest.mark.parametrize(
    "error, expected",
    [
        (ValueError("SYNTHETIC_PRIVATE"), ValueError),
        (
            UnicodeDecodeError("ascii", b"SYNTHETIC_PRIVATE\xff", 17, 18, "bad"),
            ValueError,
        ),
        (struct.error("SYNTHETIC_PRIVATE"), ValueError),
        (OSError("SYNTHETIC_PRIVATE"), OSError),
    ],
)
def test_an_unreadable_record_is_not_quoted(error, expected):
    def records():
        yield {"NAME": "first"}
        raise error

    with pytest.raises(expected) as caught:
        dbf.read_dbf_records(records())

    shown = "".join(traceback.format_exception(caught.value))
    assert "SYNTHETIC_PRIVATE" not in shown


def test_reading_records_does_not_count_them_first():
    class Table:
        def __iter__(self):
            return iter([{"NAME": "first"}])

        def __len__(self):
            # dbfread's own count never ends for a record length of zero.
            raise AssertionError("The records were counted")

    assert dbf.read_dbf_records(Table()) == [{"NAME": "first"}]
