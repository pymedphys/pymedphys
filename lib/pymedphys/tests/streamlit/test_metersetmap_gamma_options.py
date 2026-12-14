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

"""How the MetersetMap app uses the ``[gamma]`` table of its configuration.

The app passes the table to ``pymedphys.gamma`` as written, so the table
takes that function's option names.
"""

import inspect
import pathlib
import tomllib

from pymedphys._imports import pytest

import pymedphys

pytest.importorskip("streamlit")

# pylint: disable = wrong-import-position
from pymedphys._streamlit.apps.metersetmap import _config  # noqa: E402

GAMMA_OPTION_NAMES = set(inspect.signature(pymedphys.gamma).parameters)


def test_the_gamma_table_is_passed_on_as_written():
    table = {
        "dose_criterion_percent": 3,
        "distance_criterion_mm": 2,
        "normalisation": "global",
        "random_subset": 100,
    }

    options = _config.get_gamma_options({"gamma": table}, advanced_mode=False)

    assert options == table


def test_the_bundled_configuration_uses_the_option_names_of_gamma():
    path = pathlib.Path(_config.HERE, "config.toml")
    table = tomllib.loads(path.read_text(encoding="utf-8"))["gamma"]

    assert set(table) <= GAMMA_OPTION_NAMES


def test_demo_recovery_preserves_files_and_rechecks_edits(tmp_path, monkeypatch):
    import hashlib

    old = b"""[gamma]
dose_percent_threshold = 2
distance_mm_threshold = 0.5
local_gamma = true
max_gamma = 5
lower_percent_dose_cutoff = 20
quiet = true
"""
    path = tmp_path / "config.toml"
    path.write_bytes(old)
    monkeypatch.setattr(_config, "_LEGACY_DEMO_SHA256", hashlib.sha256(old).hexdigest())
    monkeypatch.setitem(_config.CONFIG_OPTIONS, "Demo Data", lambda: tmp_path)
    monkeypatch.setitem(_config.CONFIG_OPTIONS, "Config on Disk", lambda: tmp_path)
    expected = {
        "dose_criterion_percent": 2,
        "distance_criterion_mm": 0.5,
        "normalisation": "local",
        "gamma_cap": 5,
        "lower_dose_cutoff_percent": 20,
    }
    assert _config.get_config("Demo Data")["gamma"] == expected
    assert path.read_bytes() == old
    assert _config.get_config("Config on Disk")["gamma"]["dose_percent_threshold"] == 2

    edited = old.replace(b"= 2\n", b"= 3\n")
    path.write_bytes(edited)
    assert _config.get_config("Demo Data")["gamma"]["dose_percent_threshold"] == 3
    assert path.read_bytes() == edited
    path.write_text("[gamma]\ndose_criterion_percent = 3\ndistance_criterion_mm = 2\n")
    updated = _config.get_default_gamma_options(_config.get_config("Demo Data"))
    assert updated == {"dose_criterion_percent": 3, "distance_criterion_mm": 2}
