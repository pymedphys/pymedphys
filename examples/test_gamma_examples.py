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
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "lib/pymedphys"
APP = PACKAGE / "_streamlit/apps/metersetmap/config.toml"

# Study workers support older installations. The migration reference, the
# illustrated coordinate history, and the 0.37.1 site record also use old calls.
NOTEBOOKS = sorted((PACKAGE / "docs/users/howto/gamma").glob("*.ipynb"))
CURRENT = (
    ROOT / "examples/stackoverflow/gamma.py",
    ROOT / "examples/metersetmap_gamma.py",
    *NOTEBOOKS,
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


class TestGammaExamples(unittest.TestCase):
    """Check the guides, scripts, and site tables in the full examples checkout."""

    def test_active_examples_use_the_grid_interface(self):
        self.assertTrue(NOTEBOOKS)
        for path in CURRENT:
            with self.subTest(path=path):
                comparisons = 0
                for source in _sources(path):
                    for call in ast.walk(ast.parse(source, filename=str(path))):
                        if not isinstance(call, ast.Call) or not isinstance(
                            call.func, ast.Attribute
                        ):
                            continue
                        self.assertNotIn(
                            call.func.attr,
                            {
                                "zyx_and_dose_from_dataset",
                                "dicom_dose_interpolate",
                                "conform_to",
                                "mudensity",
                                "read_trf",
                            },
                        )
                        if call.func.attr == "gamma":
                            comparisons += 1
                            self.assertLessEqual(len(call.args), 4)
                            self.assertFalse(
                                OLD_OPTIONS.intersection(
                                    key.arg for key in call.keywords
                                )
                            )
                self.assertGreater(comparisons, 0)

    def test_site_tables_use_current_gamma_options(self):
        paths = [APP] + [
            ROOT / "site-specific" / site / "config.toml"
            for site in ("cancer-care-associates", "mays")
        ]
        for path in paths:
            with self.subTest(path=path), path.open("rb") as stream:
                table = tomllib.load(stream)["gamma"]
                self.assertFalse(OLD_OPTIONS.intersection(table))
                for key in ("dose_criterion_percent", "distance_criterion_mm"):
                    self.assertIsInstance(table[key], (float, int))
                    self.assertNotIsInstance(table[key], bool)
                    self.assertGreater(table[key], 0)
