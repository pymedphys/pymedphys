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

"""Keep current gamma examples separate from historical and benchmark calls."""

import ast
import json
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PACKAGE = ROOT / "lib/pymedphys"
APP = PACKAGE / "_streamlit/apps/metersetmap/config.toml"

# Study workers support older installations. The migration reference, the
# illustrated coordinate history, and the 0.37.1 site record also use old calls.
CURRENT = (
    ROOT / "examples/stackoverflow/gamma.py",
    ROOT / "examples/metersetmap_gamma.py",
    *sorted((PACKAGE / "docs/users/howto/gamma").glob("*.ipynb")),
)
OLD_OPTIONS = {
    "axes_reference",
    "axes_evaluation",
    "dose_reference",
    "dose_evaluation",
    "dose_percent_threshold",
    "distance_mm_threshold",
    "lower_percent_dose_cutoff",
    "local_gamma",
    "global_normalisation",
    "interp_fraction",
    "interp_algo",
    "max_gamma",
    "ram_available",
    "quiet",
}


def _sources(path: Path):
    if path.suffix == ".py":
        yield path.read_text(encoding="utf-8")
        return
    for cell in json.loads(path.read_text(encoding="utf-8"))["cells"]:
        if cell["cell_type"] != "code":
            continue
        if "skip-execution" in cell["metadata"].get("tags", []):
            continue
        # Timing magics precede ordinary Python in the speed tutorial.
        yield "".join(cell["source"]).removeprefix("%%time\n").removeprefix("%time ")


def test_active_examples_use_the_grid_interface():
    for path in CURRENT:
        comparisons = 0
        for source in _sources(path):
            for call in ast.walk(ast.parse(source, filename=str(path))):
                if not isinstance(call, ast.Call) or not isinstance(
                    call.func, ast.Attribute
                ):
                    continue
                assert call.func.attr not in {
                    "zyx_and_dose_from_dataset",
                    "dicom_dose_interpolate",
                    "conform_to",
                    "mudensity",
                    "read_trf",
                }, path
                if call.func.attr == "gamma":
                    comparisons += 1
                    assert len(call.args) <= 4, path
                    assert OLD_OPTIONS.isdisjoint(key.arg for key in call.keywords), (
                        path
                    )
        assert comparisons, path


def test_site_tables_use_current_gamma_options():
    with APP.open("rb") as stream:
        bundled = tomllib.load(stream)["gamma"]
    assert OLD_OPTIONS.isdisjoint(bundled)
    for site in ("cancer-care-associates", "mays"):
        with (ROOT / "site-specific" / site / "config.toml").open("rb") as stream:
            table = tomllib.load(stream)["gamma"]
        assert OLD_OPTIONS.isdisjoint(table), site
        for key in ("dose_criterion_percent", "distance_criterion_mm"):
            assert isinstance(table[key], (float, int)) and table[key] > 0, site
