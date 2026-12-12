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

"""Guard conventions on the installed public interfaces and library code."""

import ast
import inspect
import pathlib

import pymedphys


def test_library_meshgrids_follow_array_dimension_order():
    """NumPy defaults to swapping the first two dimensions."""
    package = pathlib.Path(pymedphys.__file__).parent
    violations = []
    for path in sorted(package.rglob("*.py")):
        relative = path.relative_to(package)
        if relative.parts[0] in {"docs", "tests"}:
            continue
        source = path.read_bytes()
        if b"meshgrid" not in source:
            continue
        for node in ast.walk(ast.parse(source, filename=str(relative))):
            # Grid.meshgrid() takes no arguments and uses named dimensions.
            if not isinstance(node, ast.Call) or not node.args:
                continue
            if not (
                (isinstance(node.func, ast.Attribute) and node.func.attr == "meshgrid")
                or (isinstance(node.func, ast.Name) and node.func.id == "meshgrid")
            ):
                continue
            if not any(
                keyword.arg == "indexing"
                and isinstance(keyword.value, ast.Constant)
                and keyword.value.value == "ij"
                for keyword in node.keywords
            ):
                violations.append(f"{relative}:{node.lineno}")
    assert not violations, (
        f'Use explicit indexing="ij" in dimension order at {violations}'
    )


# These existing paths keep their old contracts through the release of their
# replacements. Review the entries again when deprecating the array interfaces.
_ARRAY_NAMES = {
    ("pymedphys.dicom", "zyx_and_dose_from_dataset"),
    ("pymedphys.metersetmap.calculate", "grid_resolution"),
    ("pymedphys.metersetmap.display", "grid_resolution"),
    ("pymedphys.metersetmap.grid", "grid_resolution"),
    ("Delivery.metersetmap", "grid_resolution"),
    ("Delivery.mudensity", "grid_resolution"),
}


def test_grid_interfaces_use_the_coordinate_vocabulary():
    """Check public names, including inherited delivery methods and aliases."""
    exposed = set()
    for owner in (
        pymedphys,
        pymedphys.dicom,
        pymedphys.metersetmap,
        pymedphys.interpolate,
        pymedphys.Grid,
        pymedphys.GammaGrid,
        pymedphys.dicom.DoseGrid,
        pymedphys.Delivery,
    ):
        for name, member in inspect.getmembers(owner):
            if name.startswith("_"):
                continue
            exposed.add((owner.__name__, name))
            if inspect.isfunction(member) or inspect.ismethod(member):
                path = f"{owner.__name__}.{name}"
                exposed.update(
                    (path, key) for key in inspect.signature(member).parameters
                )

    exceptions = {
        (path, name)
        for path, name in exposed
        if {"axes", "zyx", "mesh", "resolution"}.intersection(name.split("_"))
    }
    assert exceptions == _ARRAY_NAMES
