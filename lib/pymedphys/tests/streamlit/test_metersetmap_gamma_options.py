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
from types import SimpleNamespace

from pymedphys._imports import pytest

import pymedphys

pytest.importorskip("streamlit")

# pylint: disable = wrong-import-position
from pymedphys._streamlit.apps.metersetmap import _config  # noqa: E402

GAMMA_OPTION_NAMES = set(inspect.signature(pymedphys.gamma).parameters) - {
    "reference",
    "evaluation",
}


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

    assert _config.GAMMA_OPTIONS == GAMMA_OPTION_NAMES
    options = _config.get_gamma_options({"gamma": table}, advanced_mode=False)
    grid = pymedphys.Grid([[1, 2], [3, 4]], {"jaw": [-1, 0], "mlc": [0, 1]})
    result = pymedphys.gamma(grid, grid, **options)
    assert result.counts.passed == result.counts.analysed == 4


@pytest.mark.parametrize("advanced_mode", [False, True])
@pytest.mark.parametrize(
    "overrides, message",
    [
        ({"dose_criterion_percent": [3]}, "dose_criterion_percent"),
        ({"distance_criterion_mm": [1, 2]}, "distance_criterion_mm"),
        ({"dose_criterion_percent": []}, "one positive"),
        ({"distance_criterion_mm": True}, "one positive"),
        ({"distance_criterion_mm": 0}, "one positive"),
        ({"dose_criterion_percent": float("nan")}, "one positive"),
        ({"normalisation": "invalid"}, "normalisation"),
        ({"gamma_cap": 1}, "gamma_cap"),
        ({"random_subset": [3]}, "random_subset"),
        ({"random_state": True}, "random_state"),
        ({"normalisation_dose": 0}, "normalisation_dose"),
        ({"memory_budget_bytes": 0}, "memory_budget_bytes"),
        ({"search_step_fraction": 1.1}, "search_step_fraction"),
        ({"lower_dose_cutoff_percent": "20"}, "lower_dose_cutoff_percent"),
        ({"exclude_nan_reference": 1}, "exclude_nan_reference"),
        ({"skip_once_passed": "true"}, "skip_once_passed"),
        ({"interpolator": "linear"}, "interpolator"),
        ({"reference": "input"}, "reference"),
        ({"evaluation": "input"}, "evaluation"),
        ({"max_gamma": 3}, "gamma_cap"),
        ({"gamma_typo": 3}, "gamma_typo"),
    ],
)
def test_invalid_gamma_table_is_rejected_before_widgets(
    monkeypatch, advanced_mode, overrides, message
):
    monkeypatch.setattr(_config.st, "sidebar", object())
    table = {"dose_criterion_percent": 3, "distance_criterion_mm": 2, **overrides}
    with pytest.raises(ValueError, match=message):
        _config.get_gamma_options({"gamma": table}, advanced_mode)


@pytest.mark.parametrize("config", [{}, {"gamma": False}, {"gamma": {}}])
def test_missing_gamma_configuration(config):
    with pytest.raises(ValueError, match=r"\[gamma\]"):
        _config.get_gamma_options(config, advanced_mode=False)


def test_advanced_mode_preserves_an_uncapped_comparison_and_validates_edits(
    monkeypatch,
):
    table = {
        "dose_criterion_percent": 3,
        "distance_criterion_mm": 2,
        "normalisation": "local",
        "random_subset": 10,
    }

    def input_value(label, value):
        return edits[label] if label in edits else value

    edits = {}
    sidebar = SimpleNamespace(
        markdown=lambda *_: None,
        number_input=input_value,
        checkbox=lambda _label, value: value,
    )
    monkeypatch.setattr(_config.st, "sidebar", sidebar)

    assert _config.get_gamma_options({"gamma": table}, advanced_mode=True) == table
    edits["Gamma cap"] = 0.5
    with pytest.raises(ValueError, match="gamma_cap"):
        _config.get_gamma_options({"gamma": table}, advanced_mode=True)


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
    with pytest.raises(ValueError, match="dose_percent_threshold"):
        _config.get_default_gamma_options(_config.get_config("Config on Disk"))

    edited = old.replace(b"= 2\n", b"= 3\n")
    path.write_bytes(edited)
    with pytest.raises(ValueError, match="dose_percent_threshold"):
        _config.get_default_gamma_options(_config.get_config("Demo Data"))
    assert path.read_bytes() == edited
    path.write_text("[gamma]\ndose_criterion_percent = 3\ndistance_criterion_mm = 2\n")
    updated = _config.get_default_gamma_options(_config.get_config("Demo Data"))
    assert updated == {"dose_criterion_percent": 3, "distance_criterion_mm": 2}
