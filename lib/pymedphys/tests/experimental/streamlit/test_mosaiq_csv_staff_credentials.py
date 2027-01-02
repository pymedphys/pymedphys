# Copyright (C) 2026 Matthew Jennings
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

"""Keep source password bytes out of experimental MOSAIQ CSV exports."""

import csv

from pymedphys._imports import pandas as pd
from pymedphys._imports import pytest

# The experimental Mosaiq to CSV app is private code outside the mosaiq extra.
pytest.importorskip("streamlit")
pytest.importorskip("pandas")

from pymedphys._experimental.streamlit.apps import mosaiq_to_csv as app  # noqa: E402
from pymedphys._experimental.streamlit.apps.mosaiq_to_csv import (  # noqa: E402
    _apply_table_type_conversions_inplace,
    _get_all_tables,
    _save_tables_to_tests_directory,
)


@pytest.mark.parametrize(
    "passwords",
    [
        [b"SYNTHETIC-PASSWORD-A", b"SYNTHETIC-PASSWORD-B"],
        [None, b"SYNTHETIC-PASSWORD-C"],
    ],
)
def test_every_staff_password_is_replaced_including_unnamed_rows(
    monkeypatch, tmp_path, passwords
):
    source = {
        "Ident": pd.DataFrame({"Pat_Id1": [1]}),
        "Patient": pd.DataFrame(),
        "TxField": pd.DataFrame({"SIT_Set_ID": [1], "FLD_ID": [1]}),
        "Site": pd.DataFrame(),
        "TrackTreatment": pd.DataFrame({"Machine_ID_Staff_ID": [2]}),
        "Chklist": pd.DataFrame(
            {"TSK_ID": [1], "Rsp_Staff_ID": [1], "Com_Staff_ID": [2]}
        ),
        "QCLTask": pd.DataFrame(),
        "Staff": pd.DataFrame(
            {
                "Staff_ID": [1, 2],
                "First_Name": ["Sample", " "],
                "User_Name": ["synthetic-a", "synthetic-b"],
                "PasswordBytes": passwords,
            }
        ),
        "TxFieldPoint": pd.DataFrame(),
    }

    def get_table(_connection, types, table, _column, _values):
        types[table] = {"PasswordBytes": "binary"} if table == "Staff" else {}
        return source[table].copy(deep=True)

    monkeypatch.setattr(app, "get_filtered_table", get_table)
    monkeypatch.setattr(app.st, "write", lambda *_: None)
    monkeypatch.setattr(app, "FIRST_NAME_USERNAME_MAP", {"Sample": "test-user"})
    monkeypatch.setattr(app, "TEST_DATA_DIR", tmp_path)
    monkeypatch.setattr(app.st, "button", lambda _: True)
    tables, types = _get_all_tables(object(), ["synthetic-id"])
    assert tables["Staff"]["PasswordBytes"].tolist() == [b"\x00" * 15] * 2
    assert source["Staff"]["PasswordBytes"].tolist() == passwords

    _apply_table_type_conversions_inplace(tables, types)
    # Fifteen zero bytes encode to twenty A characters, with no padding.
    expected = ["A" * 20] * 2
    assert tables["Staff"]["PasswordBytes"].tolist() == expected
    _save_tables_to_tests_directory(tables, types)
    output = tmp_path / "Staff.csv"
    assert b"SYNTHETIC-PASSWORD" not in output.read_bytes()
    with output.open(encoding="utf-8", newline="") as staff_csv:
        assert [row["PasswordBytes"] for row in csv.DictReader(staff_csv)] == expected
