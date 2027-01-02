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

"""Clinical MOSAIQ lookup values must not be shared via global caches."""

import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from unittest.mock import Mock

from pymedphys._imports import pandas as pd
from pymedphys._imports import pytest

from pymedphys._mosaiq import connect as msq_connect
from pymedphys._mosaiq import credentials
from pymedphys._streamlit.apps.metersetmap import (
    _config,
    _deliveries,
    _mosaiq,
    _utilities,
)
from pymedphys._streamlit.utilities import mosaiq as st_mosaiq

pytest.importorskip("streamlit")


def test_patient_fields_are_queried_for_each_call(monkeypatch):
    results = iter(["patient-1", "patient-2"])
    monkeypatch.setattr(
        _mosaiq.msq_helpers, "get_patient_fields", lambda *_: next(results)
    )
    connection = object()
    assert _mosaiq.get_patient_fields(connection, "synthetic-id") == "patient-1"
    assert _mosaiq.get_patient_fields(connection, "synthetic-id") == "patient-2"


def test_patient_names_are_queried_for_each_call(monkeypatch):
    results = iter(["before", "after"])
    monkeypatch.setattr(
        _mosaiq.msq_helpers, "get_patient_name", lambda *_: next(results)
    )
    connection = object()
    assert _mosaiq.get_patient_name(connection, "synthetic-id") == "before"
    assert _mosaiq.get_patient_name(connection, "synthetic-id") == "after"


def _configure_site(monkeypatch):
    server = {"hostname": "synthetic", "port": 1433, "alias": "local"}
    ui = Mock()
    # Requests run in threads here, so keep the patient ID box of each apart.
    box = threading.local()
    ui.text_input.side_effect = lambda _label, key: box.value
    ui.multiselect.side_effect = lambda _label, choices, **_kwargs: choices
    monkeypatch.setattr(_mosaiq, "st", ui)
    monkeypatch.setattr(
        _config, "get_mosaiq_details", lambda _config: {"site": {"server": server}}
    )
    monkeypatch.setattr(_mosaiq.st_misc, "site_picker", lambda *_a, **_k: "site")
    monkeypatch.setattr(
        _mosaiq.st_misc,
        "follow_default",
        lambda _key, default: setattr(box, "value", default),
    )
    monkeypatch.setattr(credentials, "get_username", lambda **_kwargs: "test")
    return server


def test_empty_patient_id_does_not_open_a_connection(monkeypatch):
    _configure_site(monkeypatch)
    connect = Mock(side_effect=AssertionError("No patient selected"))
    monkeypatch.setattr(_mosaiq.st_mosaiq, "get_uncached_mosaiq_connection", connect)

    result = _mosaiq.mosaiq_input_method({})
    assert isinstance(result, dict)
    assert not result
    connect.assert_not_called()


def test_overlapping_requests_read_and_close_their_own_connections(monkeypatch):
    # Both requests are in progress before either receives its name. Each
    # connection has one field. Follow it through the final delivery query.
    overlap = threading.Barrier(2, timeout=20)
    active = set()
    loaded = []
    server = _configure_site(monkeypatch)

    @contextmanager
    def connect(**kwargs):
        assert kwargs == server
        connection = threading.get_ident()
        active.add(connection)
        try:
            yield connection
        finally:
            active.remove(connection)

    def name(connection, _patient_id):
        overlap.wait()
        assert connection in active
        return str(connection)

    def fields(connection, _patient_id):
        assert connection in active
        return pd.DataFrame({"field_id": [connection + 100], "monitor_units": [25]})

    def load(pair):
        connection, field_id = pair
        assert connection in active
        assert field_id == connection + 100
        loaded.append(pair)
        return f"delivery-{field_id}"

    monkeypatch.setattr(_mosaiq.st_mosaiq, "get_uncached_mosaiq_connection", connect)
    monkeypatch.setattr(_mosaiq.msq_helpers, "get_patient_name", name)
    monkeypatch.setattr(_mosaiq.msq_helpers, "get_patient_fields", fields)
    monkeypatch.setattr(_deliveries, "delivery_from_mosaiq", load)
    monkeypatch.setattr(
        _utilities,
        "select_recordings",
        lambda _label, available, **_: available,
    )

    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = [pool.submit(_mosaiq.mosaiq_input_method, {}, "test") for _ in range(2)]
        results = [job.result() for job in jobs]

    assert not active
    assert results[0]["patient_name"] != results[1]["patient_name"]
    expected = []
    for result in results:
        connection = int(result["patient_name"])
        field_id = connection + 100
        expected.append((connection, field_id))
        assert result["deliveries"] == [f"delivery-{field_id}"]
    assert sorted(loaded) == sorted(expected)


@pytest.mark.parametrize("stage", ["patient name", "fields", "delivery"])
def test_connection_closes_once_after_an_error(monkeypatch, stage):
    server = _configure_site(monkeypatch)
    events = []

    @contextmanager
    def connect(**kwargs):
        assert kwargs == server
        events.append("open")
        try:
            yield "connection"
        finally:
            events.append("close")

    def step(name, result):
        def run(*_args):
            assert events == ["open"]
            if name == stage:
                raise ConnectionError(f"Synthetic failure: {name}")
            return result

        return run

    fields = pd.DataFrame({"field_id": [1], "monitor_units": [25]})
    monkeypatch.setattr(_mosaiq.st_mosaiq, "get_uncached_mosaiq_connection", connect)
    monkeypatch.setattr(
        _mosaiq.msq_helpers, "get_patient_name", step("patient name", "SYNTHETIC")
    )
    monkeypatch.setattr(
        _mosaiq.msq_helpers, "get_patient_fields", step("fields", fields)
    )
    monkeypatch.setattr(
        _deliveries, "delivery_from_mosaiq", step("delivery", "delivery")
    )

    monkeypatch.setattr(
        _utilities,
        "select_recordings",
        lambda _label, available, **_: available,
    )

    with pytest.raises(ConnectionError, match=stage):
        _mosaiq.mosaiq_input_method({}, "synthetic-id")
    assert events == ["open", "close"]


def test_login_form_does_not_fill_in_a_saved_password(monkeypatch):
    form = Mock()
    form.text_input.return_value = ""
    form.button.return_value = False
    form.stop.side_effect = InterruptedError
    monkeypatch.setattr(st_mosaiq, "st", form)
    monkeypatch.setattr(
        credentials,
        "get_username_and_password_without_prompt_fallback",
        lambda **_kwargs: ("synthetic-user", "synthetic-saved"),
    )

    def refuse(*_args, **_kwargs):
        raise credentials.WrongUsernameOrPassword("Refused")

    monkeypatch.setattr(msq_connect, "connect_with_credentials", refuse)
    save = Mock()
    monkeypatch.setattr(credentials, "save_username", save)
    monkeypatch.setattr(credentials, "save_password", save)

    with pytest.raises(InterruptedError):
        st_mosaiq.get_uncached_mosaiq_connection("synthetic")
    assert "synthetic-saved" not in repr(form.mock_calls)
    save.assert_not_called()


def test_mosaiq_to_csv_reads_each_connections_own_columns(monkeypatch):
    # Python can give a new connection the identity of a closed one.
    mosaiq_to_csv = pytest.importorskip(
        "pymedphys._experimental.streamlit.apps.mosaiq_to_csv"
    )
    answers = iter([[("Site_A", "int")], [("Site_B", "int")]])
    monkeypatch.setattr(
        mosaiq_to_csv.pymedphys.mosaiq, "execute", lambda *_: next(answers)
    )
    connection = object()

    read_columns = getattr(mosaiq_to_csv, "_get_all_columns")
    columns = [read_columns(connection, "Ident")[0] for _ in "AB"]

    assert columns == [["Site_A"], ["Site_B"]]


def test_mosaiq_to_csv_matches_every_row_to_the_same_columns(monkeypatch):
    mosaiq_to_csv = pytest.importorskip(
        "pymedphys._experimental.streamlit.apps.mosaiq_to_csv"
    )
    schema = [("FLD_ID", "int"), ("SIT_Set_ID", "int"), ("Field_Name", "varchar")]
    rows = {"1": [(1, 10, "A"), (2, 10, "B")], "2": [(3, 20, "C")]}
    schema_reads = []

    def execute(_connection, query, parameters):
        if "INFORMATION_SCHEMA" not in query:
            return rows[parameters["column_value"]]
        schema_reads.append(query)
        # Without an order, SQL Server can list the columns in any.
        ordered = "ORDER BY ORDINAL_POSITION" in query
        return schema if ordered and len(schema_reads) == 1 else schema[::-1]

    monkeypatch.setattr(mosaiq_to_csv.pymedphys.mosaiq, "execute", execute)
    types_map = {}
    table = mosaiq_to_csv.get_filtered_table(
        object(), types_map, "TxField", "Pat_ID1", [1, 2]
    )

    assert table.to_dict("list") == {
        "FLD_ID": [1, 2, 3],
        "SIT_Set_ID": [10, 10, 20],
        "Field_Name": ["A", "B", "C"],
    }
    assert types_map == {"TxField": dict(schema)}
    assert len(schema_reads) == 1
