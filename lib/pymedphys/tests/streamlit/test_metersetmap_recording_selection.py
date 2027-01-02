# Copyright (C) 2026 Matthew Jennings

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""A MetersetMap selection must never lose a recording without a message."""

import lzma
import sys

from pymedphys._imports import pytest

from pymedphys.tests.icom.test_patients import _delivery_point

SELECTION_APP = """
import streamlit as st
from pymedphys._streamlit.apps.metersetmap import _utilities

for side in ("reference", "evaluation"):
    available = st.session_state[side]
    selected = _utilities.select_deliveries(
        side,
        available,
        patient_id=st.session_state["patient"],
        key=f"{side}_recordings",
    )
    st.write(f"{side}: {len(selected)}")
"""

ICOM_APP = """
import streamlit as st
from pymedphys._streamlit.apps.metersetmap import _icom

config = {"icom": {"patient_directories": [st.session_state["root"]]}}
results = _icom.icom_input_method(
    config, patient_id="SYNTHETIC", key_namespace="reference"
)
if st.button("Run Calculation"):
    total = sum(delivery.mu[-1] for delivery in results["deliveries"])
    st.success(f"Compared {total:g} MU")
"""


@pytest.fixture(name="load")
def fixture_load(monkeypatch):
    testing = pytest.importorskip("streamlit.testing.v1")
    # Streamlit replaces __main__ with its app script. Restore the test
    # runner afterwards so a later multiprocessing forkserver starts it.
    monkeypatch.setitem(sys.modules, "__main__", sys.modules["__main__"])

    def load(script, **state):
        app = testing.AppTest.from_string(script, default_timeout=60)
        for key, value in state.items():
            app.session_state[key] = value
        return app.run()

    return load


@pytest.mark.parametrize("remaining", (["3", "1"], ["1"]))
def test_losing_one_recording_clears_only_that_side(load, remaining):
    app = load(SELECTION_APP, reference=["3", "2", "1"], evaluation=["1"], patient="A")
    app.multiselect[0].set_value(["1", "2"]).run()
    assert app.markdown.values == ["reference: 2", "evaluation: 1"]

    app.session_state["reference"] = remaining
    # The message stays until the user chooses again.
    for _ in range(2):
        app.run()
        assert app.markdown.values == ["reference: 0", "evaluation: 1"]
        (message,) = app.error.values
        assert "1 of the 2 selected" in message
        assert not app.warning and not app.exception

    app.multiselect[0].set_value(["1"]).run()
    assert not app.error
    assert app.markdown.values == ["reference: 1", "evaluation: 1"]


def test_restored_recording_still_needs_a_new_selection(load):
    app = load(SELECTION_APP, reference=["2", "1"], evaluation=[], patient="A")
    app.multiselect[0].set_value(["1", "2"]).run()
    app.session_state["reference"] = ["1"]
    app.run()
    assert app.error

    app.session_state["reference"] = ["2", "1"]
    app.run()
    assert not app.error
    assert app.markdown.values[0] == "reference: 0"


def test_each_patient_keeps_their_own_selection(load):
    app = load(SELECTION_APP, reference=["1"], evaluation=[], patient="A")
    assert app.markdown.values[0] == "reference: 1"

    # A new recording or another patient is no loss.
    app.session_state["reference"] = ["2", "1"]
    app.run()
    assert not app.error
    app.session_state["patient"] = "B"
    app.session_state["reference"] = ["9", "8"]
    app.run()
    assert not app.error
    assert app.markdown.values[0] == "reference: 0"


MOSAIQ_APP = """
import pandas as pd
import streamlit as st
from pymedphys._streamlit.apps.metersetmap import _deliveries, _mosaiq

fields = st.session_state["fields"]
_mosaiq.get_patient_name = lambda *_: "SYNTHETIC"
_mosaiq.get_patient_fields = lambda *_: pd.DataFrame(
    {"field_id": list(fields), "monitor_units": list(fields.values())}
)
_deliveries.cached_deliveries_loading = lambda items, _: [
    fields[field_id] for _, field_id in items
]
results = _mosaiq._select_fields(None, "site", "SYNTHETIC", "reference")
st.success(f"{sum(results['deliveries'])} MU")
"""


def test_mosaiq_field_that_disappears_clears_the_selection(load, monkeypatch):
    from pymedphys._streamlit.apps.metersetmap import _deliveries, _mosaiq

    # The app script replaces these for the synthetic database.
    for name in ("get_patient_name", "get_patient_fields"):
        monkeypatch.setattr(_mosaiq, name, getattr(_mosaiq, name))
    monkeypatch.setattr(
        _deliveries,
        "cached_deliveries_loading",
        _deliveries.cached_deliveries_loading,
    )
    app = load(MOSAIQ_APP, fields={101: 10})
    assert app.success.values == ["0 MU"]
    app.session_state["fields"] = {101: 10, 102: 5}
    app.run()
    app.multiselect[0].set_value([101, 102]).run()
    assert app.success.values == ["15 MU"]

    # Mosaiq now reports no monitor units for one selected field.
    app.session_state["fields"] = {101: 10, 102: 0}
    app.run()
    assert app.success.values == ["0 MU"]
    assert "1 of the 2 selected" in app.error.values[0]


def test_run_calculation_stops_when_a_selected_recording_has_gone(tmp_path, load):
    folder = tmp_path / "SYNTHETIC_TEST"
    folder.mkdir()
    paths = [folder / f"20261219_11000{index}.xz" for index in range(2)]
    for path, total in zip(paths, (b"10.0", b"5.0")):
        points = [
            _delivery_point(i, b"SYNTHETIC", mu) for i, mu in enumerate((b"0.0", total))
        ]
        path.write_bytes(lzma.compress(b"".join(points)))

    app = load(ICOM_APP, root=str(tmp_path))
    app.multiselect[0].set_value(app.multiselect[0].options).run()
    app.button[0].click().run()
    assert app.success.values == ["Compared 15 MU"]

    # Remove a part after it was selected, then ask for the calculation.
    paths[1].unlink()
    app.button[0].click().run()
    assert not app.success
    (message,) = app.error.values
    assert "1 of the 2 selected" in message
    assert str(tmp_path) not in message
