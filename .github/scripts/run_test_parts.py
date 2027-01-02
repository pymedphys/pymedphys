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

"""Run the same unit-test partitions in each CI environment."""

import argparse
import os
import subprocess
import sys
from pathlib import Path

from pydicom_coverage import PARTS, RESULTS, check_junit, part_artifact

DICOM = Path("lib/pymedphys/tests/dicom")
# Each of these modules or groups exercises the synthetic collection. Run
# expensive modules alone, even if their names also match deidentify-a-o.
CORPUS = {
    "ct-defacing": ("test_deidentify_ct_defacing_run.py",),
    "ct-defacing-variants": ("test_deidentify_ct_defacing_variant_runs.py",),
    "ct-defacing-reviews": ("test_deidentify_ct_defacing_review_runs.py",),
    "ct-defacing-doses": ("test_deidentify_ct_defacing_dose_runs.py",),
    "corpus-runs": (
        "test_deidentify_corpus_end_to_end.py",
        "test_deidentify_conformance.py",
        "test_deidentify_project_key_runs.py",
        "test_deidentify_redaction_review.py",
    ),
    "corpus-end-to-end-p-z": ("test_deidentify_corpus_end_to_end_p_z.py",),
}

# Balance the long corpus runs with shorter CT reviews and dose tests.
MACOS_BATCHES = {
    "batch-a": (
        "corpus-runs",
        "ct-defacing",
        "ct-defacing-doses",
        "ct-defacing-reviews",
    ),
    "batch-b": (
        "corpus-end-to-end-p-z",
        "others",
        "deidentify-a-o",
        "ct-defacing-variants",
    ),
}


def selections(root: Path, paths: list[str]) -> dict[str, list[str]]:
    """Give every module to one part. Restrict 'others' to the feature if set."""
    dicom = root / DICOM
    parts = {
        part: [str(dicom / name) for name in names] for part, names in CORPUS.items()
    }
    listed = set()
    for modules in parts.values():
        for module in modules:
            if not Path(module).is_file():
                raise FileNotFoundError(module)
            if module in listed:
                raise ValueError(f"More than one part runs {module}")
            listed.add(module)
    parts["deidentify-a-o"] = sorted(
        str(path)
        for path in dicom.glob("test_deidentify_[a-o]*.py", case_sensitive=True)
        if path.is_file() and str(path) not in listed
    )
    if not all(parts.values()):
        raise ValueError("Every dedicated test part must have at least one module.")
    # dev tests changes directory before pytest reads --ignore.
    ignored = [f"--ignore={path}" for modules in parts.values() for path in modules]
    parts["others"] = [*paths, *ignored]
    return parts


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--part", required=True, choices=(*PARTS, *MACOS_BATCHES, ""))
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--cell", nargs=2, metavar=("OS", "PYTHON"))
    target.add_argument("--report")
    parser.add_argument("--marks", default="not slow")
    parser.add_argument("paths", nargs="*")
    args = parser.parse_args()

    if args.part in MACOS_BATCHES and (not args.cell or args.cell[0] != "macos-latest"):
        parser.error("Only macOS matrix jobs run batches.")
    if not args.part and (args.cell or not args.paths):
        parser.error("An unsplit feature needs explicit test paths.")

    selected = selections(Path.cwd(), args.paths) if args.part else {"": args.paths}
    RESULTS.mkdir(exist_ok=True)
    status = 0
    for index, part in enumerate(MACOS_BATCHES.get(args.part, (args.part,))):
        report = part_artifact(part, *args.cell) if args.cell else args.report
        junit = RESULTS.absolute() / f"{report}.xml"
        # Each class of variant tests shares an expensive module fixture.
        dist = "loadscope" if part == "ct-defacing-variants" else "worksteal"
        command = [
            sys.executable,
            "-m",
            "pymedphys",
            "dev",
            "tests",
            "-m",
            args.marks,
            *selected[part],
            "-n",
            "2" if part else "0",
            "--dist",
            dist,
            "--durations=15",
            f"--junitxml={junit}",
        ]
        if args.cell:
            # Keep Windows release paths short and isolate successive runs.
            temp = Path(os.environ["RUNNER_TEMP"]) / (
                "p" if index == 0 else f"p{index}"
            )
            command.append(f"--basetemp={temp}")
        print(f"Running {report}", flush=True)
        # A failing part must fail the job without suppressing later reports.
        result = subprocess.run(command, check=False)
        if result.returncode:
            status = 1
        elif not args.cell:
            # Extras and dependency floors have no combined-report job.
            check_junit(junit)
    return status


if __name__ == "__main__":
    sys.exit(main())
