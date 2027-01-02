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

"""Clinical MOSAIQ lookup values must not be shared via global caches."""

import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from unittest.mock import Mock

from pymedphys._imports import pandas as pd
from pymedphys._imports import pytest

from pymedphys._mosaiq import credentials
from pymedphys._streamlit.apps.metersetmap import (
    _config,
    _deliveries,
    _mosaiq,
    _utilities,
)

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
    ui.text_input.side_effect = lambda _label, value, **_kwargs: value
    ui.multiselect.side_effect = lambda _label, choices, **_kwargs: choices
    monkeypatch.setattr(_mosaiq, "st", ui)
    monkeypatch.setattr(
        _config, "get_mosaiq_details", lambda _config: {"site": {"server": server}}
    )
    monkeypatch.setattr(_mosaiq.st_misc, "site_picker", lambda *_a, **_k: "site")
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
        _mosaiq._utilities,
        "select_deliveries",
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
