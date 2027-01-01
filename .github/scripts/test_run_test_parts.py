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

"""Check test partitioning, batching, and the actual pytest command lines."""

import os
import sys
import unittest
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import run_test_parts as runner
from pydicom_coverage import PARTS, part_artifact

ROOT = Path(__file__).resolve().parents[2]


class PartitionTests(unittest.TestCase):
    def test_every_module_has_one_owner_and_new_modules_have_a_default(self):
        for paths in ([], ["tests/dicom"]):
            with self.subTest(paths=paths):
                parts = runner.selections(ROOT, paths)
                self.assertEqual(tuple(parts), PARTS)
                ignores = parts.pop("others")
                self.assertEqual(ignores[: len(paths)], paths)
                excluded = Counter(ignores[len(paths) :])
                selected = [path for modules in parts.values() for path in modules]
                self.assertEqual(len(selected), len(set(selected)))
                self.assertEqual(
                    excluded, Counter(f"--ignore={path}" for path in selected)
                )
                self.assertTrue(
                    all(Path(path).parent == ROOT / runner.DICOM for path in selected)
                )
                self.assertEqual(
                    set(selected),
                    {
                        str(path)
                        for path in (ROOT / runner.DICOM).glob(
                            "test_deidentify_[a-o]*.py", case_sensitive=True
                        )
                    }
                    | {
                        str(ROOT / runner.DICOM / name)
                        for group in runner.CORPUS.values()
                        for name in group
                    },
                )
                self.assertNotIn(
                    f"--ignore={ROOT / runner.DICOM / 'test_new.py'}", excluded
                )

    def test_bad_partitions_fail_before_any_tests_run(self):
        for replacement, error in (
            (("missing.py",), FileNotFoundError),
            ((), ValueError),
            (runner.CORPUS["ct-defacing"], ValueError),
        ):
            with (
                self.subTest(replacement=replacement),
                mock.patch.dict(runner.CORPUS, {"corpus-runs": replacement}),
                self.assertRaises(error),
            ):
                runner.selections(ROOT, [])

    def invoke(self, *arguments, codes=(0,)):
        with (
            mock.patch.object(sys, "argv", ["run_test_parts.py", *arguments]),
            mock.patch.dict(os.environ, RUNNER_TEMP=str(ROOT / "temp with spaces")),
            mock.patch.object(Path, "cwd", return_value=ROOT),
            mock.patch.object(Path, "mkdir"),
            mock.patch.object(
                runner.subprocess,
                "run",
                side_effect=[SimpleNamespace(returncode=code) for code in codes],
            ) as run,
        ):
            status = runner.main()
        return status, [call.args[0] for call in run.call_args_list]

    def test_batches_cover_all_parts_even_after_a_failure(self):
        reports = []
        for batch in runner.MACOS_BATCHES:
            status, commands = self.invoke(
                "--part", batch, "--cell", "macos-latest", "3.12", codes=(0, 1, 0, 0)
            )
            self.assertNotEqual(status, 0)
            self.assertEqual(len(commands), 4)
            temps = set()
            for command in commands:
                self.assertEqual(
                    command[:7],
                    [
                        sys.executable,
                        "-m",
                        "pymedphys",
                        "dev",
                        "tests",
                        "-m",
                        "not slow",
                    ],
                )
                (report,) = [arg for arg in command if arg.startswith("--junitxml=")]
                reports.append(Path(report.split("=", 1)[1]).name)
                temps.update(arg for arg in command if arg.startswith("--basetemp="))
                dist = "loadscope" if "ct-defacing-variants" in report else "worksteal"
                self.assertEqual(command[command.index("--dist") + 1], dist)
                self.assertEqual(command[command.index("-n") + 1], "2")
            self.assertEqual(len(temps), 4)
        self.assertCountEqual(
            reports,
            [part_artifact(part, "macos-latest", "3.12") + ".xml" for part in PARTS],
        )
        self.assertIn("others", runner.MACOS_BATCHES["batch-b"])

    @mock.patch.object(runner, "check_junit")
    def test_narrow_extras_keep_their_paths_and_markers(self, check):
        status, (command,) = self.invoke(
            "--part",
            "",
            "--report",
            "junit-extra-gamma",
            "--marks",
            "not slow and not pydicom",
            "tests/gamma",
            "tests/interp",
        )
        self.assertEqual(status, 0)
        check.assert_called_once_with(ROOT / "test-results/junit-extra-gamma.xml")
        self.assertEqual(
            command[6:11],
            ["not slow and not pydicom", "tests/gamma", "tests/interp", "-n", "0"],
        )
        for part in PARTS:
            status, (command,) = self.invoke(
                "--part", part, "--report", f"junit-extra-dicom-{part}", "tests/dicom"
            )
            self.assertEqual(status, 0)
            self.assertEqual("tests/dicom" in command, part == "others")
            self.assertTrue(command[-1].endswith(f"junit-extra-dicom-{part}.xml"))

    @mock.patch.object(runner, "check_junit", side_effect=ValueError("no tests ran"))
    def test_dependency_floors_require_executed_tests(self, check):
        with self.assertRaisesRegex(ValueError, "no tests ran"):
            self.invoke(
                "--part", "others", "--report", "junit-dependency-floors-others"
            )
        check.assert_called_once_with(
            ROOT / "test-results/junit-dependency-floors-others.xml"
        )
