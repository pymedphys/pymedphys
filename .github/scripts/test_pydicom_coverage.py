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

"""Prove that reuse cannot hide an untested version or missing source evidence."""

import json
import os
import platform
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pydicom_coverage as coverage

COMMIT = "a" * 40
LOCK = {
    "package": [
        {
            "name": "pydicom",
            "version": "3.0.2",
            "source": {"registry": "https://pypi.org/simple"},
        }
    ]
}
PASSED = '<testsuites><testsuite><testcase name="case" /></testsuite></testsuites>'
PART_REPORTS = {
    "ct-defacing": '<testsuite name="pytest"><testcase classname="c" name="one" />'
    "</testsuite>",
    "ct-defacing-variants": '<testsuite name="pytest">'
    '<testcase classname="g" name="one" /></testsuite>',
    "ct-defacing-reviews": '<testsuite name="pytest">'
    '<testcase classname="d" name="one" /></testsuite>',
    "ct-defacing-doses": '<testsuite name="pytest">'
    '<testcase classname="h" name="one" /></testsuite>',
    "corpus-runs": '<testsuites><testsuite name="pytest">'
    '<testcase classname="a" name="one" /><testcase classname="a" name="two" />'
    "</testsuite></testsuites>",
    "corpus-end-to-end-p-z": '<testsuite name="pytest">'
    '<testcase classname="f" name="one" /></testsuite>',
    "deidentify-a-o": '<testsuite name="pytest">'
    '<testcase classname="e" name="one" /></testsuite>',
    "others": '<testsuite name="pytest"><testcase classname="b" name="one">'
    '<failure /></testcase><testcase classname="a" name="three">'
    "<skipped /></testcase></testsuite>",
}


class CoveragePlanMixin:
    def plan(self, **kwargs):
        inputs = {
            "lock": LOCK,
            "role": "minimum",
            "requested": "3.0.2",
            "quick": False,
            "python_matrix": ["3.12", "3.13", "3.14"],
            "extra_args": "",
            "commit": COMMIT,
        }
        return coverage.make_plan(**(inputs | kwargs))


class CoveragePlanningTests(CoveragePlanMixin, unittest.TestCase):
    def test_both_roles_can_reference_the_complete_locked_suite(self):
        for role in ("minimum", "latest"):
            with self.subTest(role=role):
                plan = self.plan(role=role)
                self.assertEqual(plan["mode"], "reuse")
                self.assertEqual(plan["artifact"], coverage.BASELINE_ARTIFACT)
                self.assertEqual(plan["metadata"], coverage.BASELINE_METADATA)
                self.assertEqual(plan["commit"], COMMIT)

    def test_quick_always_selects_the_baseline_despite_a_custom_full_matrix(self):
        self.assertEqual(self.plan(quick=True, python_matrix=["3.12"])["mode"], "reuse")

    def test_unproven_equivalence_executes_each_requested_role(self):
        cases = (
            {"requested": "3.1.0"},
            {"python_matrix": ["3.12", "3.13"]},
            {"python_matrix": ["3.14.1"]},
            {"extra_args": "-k selected"},
            {"extra_args": " "},
            {"lock": {}},
            {"lock": {"package": LOCK["package"] * 2}},
            {"lock": {"package": [{**LOCK["package"][0], "source": {"git": "url"}}]}},
            {
                "lock": {
                    "package": [
                        {
                            **LOCK["package"][0],
                            "source": {"registry": "https://other.invalid/simple"},
                        }
                    ]
                }
            },
            {"lock": {"package": [{**LOCK["package"][0], "version": ""}]}},
        )
        for case in cases:
            for role in ("minimum", "latest"):
                with self.subTest(case=case, role=role):
                    plan = self.plan(role=role, **case)
                    self.assertEqual(plan["mode"], "execute")
                    self.assertEqual(plan["artifact"], f"junit-pydicom-{role}")

    def test_bad_inputs_cannot_select_reuse(self):
        for case in (
            {"requested": ""},
            {"requested": "3.0.2\nreuse=true"},
            {"requested": "pydicom==3.0.2"},
            {"requested": "3.0.2\nnumpy==2"},
            {"role": "other"},
            {"quick": "false"},
            {"python_matrix": "3.14"},
            {"python_matrix": [3.14]},
            {"commit": ""},
        ):
            with self.subTest(case=case), self.assertRaises(ValueError):
                self.plan(**case)

    def test_minimum_drift_in_any_declaration_blocks_planning(self):
        project = {
            "project": {"optional-dependencies": {"user": ["pydicom>=3.0.2"]}},
            "dependency-groups": {
                "docs": ["pydicom>=3.0.2", {"include-group": "other"}]
            },
        }
        self.assertEqual(coverage.minimum_version(project, "3.0.2"), "3.0.2")
        for requirement in ("pydicom>=3.1.0", "pydicom>=3.0.2,<4"):
            project["dependency-groups"]["docs"][0] = requirement
            with self.subTest(requirement=requirement), self.assertRaises(ValueError):
                coverage.minimum_version(project, "3.0.2")
        with self.assertRaises(ValueError):
            coverage.minimum_version(
                {"project": {"optional-dependencies": {}}}, "3.0.2"
            )

    def test_coverage_sha_must_be_the_actual_checkout(self):
        with mock.patch.object(
            coverage.subprocess, "check_output", return_value=COMMIT + "\n"
        ) as command:
            self.assertEqual(coverage.checked_commit(COMMIT), COMMIT)
            command.assert_called_once_with(["git", "rev-parse", "HEAD"], text=True)
        with mock.patch.object(
            coverage.subprocess, "check_output", return_value="b" * 40
        ):
            with self.assertRaises(ValueError):
                coverage.checked_commit(COMMIT)


class CoverageEvidenceTests(CoveragePlanMixin, unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.results = Path(self.temporary.name)

    def report(self, name=coverage.BASELINE_ARTIFACT, text=PASSED):
        path = self.results / f"{name}.xml"
        path.write_text(text, encoding="utf-8")
        return path

    def test_reuse_creates_a_reference_and_no_synthetic_junit(self):
        plan = coverage.record_coverage(self.plan(), None, self.results)
        self.assertEqual(list(self.results.glob("*.xml")), [])
        self.assertNotIn("actual_version", plan)
        self.assertEqual(plan["coverage_job_python_version"], platform.python_version())
        self.assertEqual(
            json.loads((self.results / "pydicom-coverage-minimum.json").read_text()),
            plan,
        )

    def test_baseline_binds_real_junit_to_the_imported_version_and_commit(self):
        self.report()
        metadata = coverage.record_baseline(LOCK, "3.0.2", COMMIT, self.results)
        self.assertEqual(metadata["actual_version"], "3.0.2")
        self.assertEqual(metadata["actual_python_version"], platform.python_version())
        self.assertEqual(metadata["commit"], COMMIT)
        self.assertEqual(
            json.loads((self.results / coverage.BASELINE_METADATA).read_text()),
            metadata,
        )

    def test_passing_cases_may_coexist_with_skipped_cases(self):
        self.report(
            text='<testsuite><testcase name="passed" />'
            '<testcase name="skipped"><skipped /></testcase></testsuite>'
        )
        metadata = coverage.record_baseline(LOCK, "3.0.2", COMMIT, self.results)
        self.assertEqual(metadata["actual_version"], "3.0.2")

    def test_baseline_mismatch_or_bad_sha_cannot_create_metadata(self):
        self.report()
        for actual, commit in (("3.1.0", COMMIT), ("3.0.2", "")):
            with (
                self.subTest(actual=actual, commit=commit),
                self.assertRaises(ValueError),
            ):
                coverage.record_baseline(LOCK, actual, commit, self.results)
            self.assertFalse((self.results / coverage.BASELINE_METADATA).exists())

    def test_missing_or_failed_baseline_cannot_create_metadata(self):
        with self.assertRaises(FileNotFoundError):
            coverage.record_baseline(LOCK, "3.0.2", COMMIT, self.results)
        for text in (
            "<testsuites />",
            "<testsuite><testcase><skipped /></testcase></testsuite>",
            "<testsuite><testcase><failure /></testcase></testsuite>",
            "<testsuite><testcase><error /></testcase></testsuite>",
            '<testsuites failures="1"><testcase /></testsuites>',
            '<testsuite errors="1"><testcase /></testsuite>',
            '<testsuite failures="invalid"><testcase /></testsuite>',
        ):
            self.report(text=text)
            with self.subTest(text=text), self.assertRaises(ValueError):
                coverage.record_baseline(LOCK, "3.0.2", COMMIT, self.results)
            self.assertFalse((self.results / coverage.BASELINE_METADATA).exists())

    def test_reports_with_a_dtd_cannot_create_metadata(self):
        for text in (
            "<!DOCTYPE testsuites><testsuites><testcase /></testsuites>",
            '<!DOCTYPE t [<!ENTITY a "a">]><testsuites><testcase name="&a;" />'
            "</testsuites>",
        ):
            self.report(text=text)
            with self.subTest(text=text), self.assertRaises(ValueError):
                coverage.record_baseline(LOCK, "3.0.2", COMMIT, self.results)
            self.assertFalse((self.results / coverage.BASELINE_METADATA).exists())

    def parts(self, *pythons):
        """Record passing evidence for every part, as each part's job does."""
        pythons = pythons or ("3.14.0",) * len(coverage.PARTS)
        for part, python in zip(coverage.PARTS, pythons, strict=True):
            with mock.patch.object(
                coverage.platform, "python_version", return_value=python
            ):
                self.report(name=coverage.part_artifact(part))
                coverage.record_part(LOCK, part, "3.0.2", COMMIT, self.results)

    def test_each_part_binds_its_passing_report_to_its_import(self):
        self.report(name="junit-py3.14-others-ubuntu-latest")
        metadata = coverage.record_part(LOCK, "others", "3.0.2", COMMIT, self.results)
        self.assertEqual(metadata["part"], "others")
        self.assertEqual(metadata["junit"], "junit-py3.14-others-ubuntu-latest.xml")
        self.assertEqual(
            json.loads(
                (self.results / "pydicom-py3.14-others-ubuntu-latest.json").read_text()
            ),
            metadata,
        )
        for part, actual, commit, text in (
            ("unknown", "3.0.2", COMMIT, PASSED),
            ("others", "3.1.0", COMMIT, PASSED),
            ("others", "3.0.2", "", PASSED),
            ("others", "3.0.2", COMMIT, "<testsuites />"),
        ):
            (self.results / "pydicom-py3.14-others-ubuntu-latest.json").unlink(
                missing_ok=True
            )
            self.report(name="junit-py3.14-others-ubuntu-latest", text=text)
            with (
                self.subTest(part=part, actual=actual, commit=commit, text=text),
                self.assertRaises(ValueError),
            ):
                coverage.record_part(LOCK, part, actual, commit, self.results)
            self.assertFalse(
                (self.results / "pydicom-py3.14-others-ubuntu-latest.json").exists()
            )

    def test_combining_keeps_every_case_of_every_part_including_failures(self):
        for part, text in PART_REPORTS.items():
            self.report(name=coverage.part_artifact(part), text=text)
        path = coverage.combine_reports(self.results)
        self.assertEqual(path, self.results / f"{coverage.BASELINE_ARTIFACT}.xml")
        root = coverage.ET.parse(path).getroot()
        self.assertEqual(root.tag, "testsuites")
        self.assertEqual(len(root.findall("testsuite")), 8)
        self.assertEqual(
            [
                (case.get("classname"), case.get("name"))
                for case in root.iter("testcase")
            ],
            [
                ("c", "one"),
                ("g", "one"),
                ("d", "one"),
                ("h", "one"),
                ("a", "one"),
                ("a", "two"),
                ("f", "one"),
                ("e", "one"),
                ("b", "one"),
                ("a", "three"),
            ],
        )
        self.assertEqual(len(list(root.iter("failure"))), 1)
        with self.assertRaises(ValueError):
            coverage.check_junit(path)

    def test_each_cell_combines_only_its_own_parts(self):
        for part, text in PART_REPORTS.items():
            self.report(
                name=coverage.part_artifact(part, "macos-latest", "3.12"), text=text
            )
            # Another cell's parts, which must not be read.
            self.report(name=coverage.part_artifact(part), text="<other />")
        path = coverage.combine_reports(self.results, "macos-latest", "3.12")
        self.assertEqual(path, self.results / "junit-macos-latest-3.12.xml")
        self.assertEqual(
            len(list(coverage.ET.parse(path).getroot().iter("testcase"))), 10
        )
        self.assertFalse((self.results / f"{coverage.BASELINE_ARTIFACT}.xml").exists())

    def test_every_cell_needs_executed_tests_in_each_part(self):
        cell = ("macos-latest", "3.12")
        for part, text in PART_REPORTS.items():
            if part not in ("ct-defacing", "others"):
                self.report(name=coverage.part_artifact(part, *cell), text=text)
        with self.assertRaisesRegex(FileNotFoundError, "ct-defacing, others"):
            coverage.combine_reports(self.results, *cell)
        self.report(
            name=coverage.part_artifact("others", *cell), text=PART_REPORTS["others"]
        )
        for empty in (
            "<testsuite/>",
            "<testsuites/>",
            "<testsuite><testcase><skipped/></testcase></testsuite>",
        ):
            self.report(name=coverage.part_artifact("ct-defacing", *cell), text=empty)
            with (
                self.subTest(empty=empty),
                self.assertRaisesRegex(ValueError, "No executed tests.*ct-defacing"),
            ):
                coverage.combine_reports(self.results, *cell)
            self.assertFalse((self.results / "junit-macos-latest-3.12.xml").exists())

    def test_reports_are_named_only_for_known_parts_and_cells(self):
        self.assertEqual(
            coverage.part_artifact("others", "windows-latest", "3.13"),
            "junit-py3.13-others-windows-latest",
        )
        self.assertEqual(
            coverage.cell_artifact(coverage.BASELINE_OS, coverage.BASELINE_PYTHON),
            coverage.BASELINE_ARTIFACT,
        )
        for args in (
            ("unknown", "ubuntu-latest", "3.14"),
            ("others", "../ubuntu-latest", "3.14"),
            ("others", "ubuntu-22.04", "3.14"),
            ("others", "ubuntu-latest", "3.14/.."),
            ("others", "ubuntu-latest", ""),
        ):
            with self.subTest(args=args), self.assertRaises(ValueError):
                coverage.part_artifact(*args)

    def test_a_missing_part_or_a_case_in_both_parts_writes_no_report(self):
        output = self.results / f"{coverage.BASELINE_ARTIFACT}.xml"
        self.report(
            name="junit-py3.14-corpus-runs-ubuntu-latest",
            text=PART_REPORTS["corpus-runs"],
        )
        with self.assertRaises(FileNotFoundError):
            coverage.combine_reports(self.results)
        self.assertFalse(output.exists())
        self.report(
            name="junit-py3.14-ct-defacing-ubuntu-latest",
            text=PART_REPORTS["ct-defacing"],
        )
        with self.assertRaises(FileNotFoundError):
            coverage.combine_reports(self.results)
        self.assertFalse(output.exists())
        self.report(
            name="junit-py3.14-ct-defacing-variants-ubuntu-latest",
            text=PART_REPORTS["ct-defacing-variants"],
        )
        with self.assertRaises(FileNotFoundError):
            coverage.combine_reports(self.results)
        self.assertFalse(output.exists())
        self.report(
            name="junit-py3.14-ct-defacing-reviews-ubuntu-latest",
            text=PART_REPORTS["ct-defacing-reviews"],
        )
        with self.assertRaises(FileNotFoundError):
            coverage.combine_reports(self.results)
        self.assertFalse(output.exists())
        self.report(
            name="junit-py3.14-ct-defacing-doses-ubuntu-latest",
            text=PART_REPORTS["ct-defacing-doses"],
        )
        with self.assertRaises(FileNotFoundError):
            coverage.combine_reports(self.results)
        self.assertFalse(output.exists())
        self.report(
            name="junit-py3.14-corpus-end-to-end-p-z-ubuntu-latest",
            text=PART_REPORTS["corpus-end-to-end-p-z"],
        )
        with self.assertRaises(FileNotFoundError):
            coverage.combine_reports(self.results)
        self.assertFalse(output.exists())
        self.report(
            name="junit-py3.14-deidentify-a-o-ubuntu-latest",
            text=PART_REPORTS["deidentify-a-o"],
        )
        for text in (
            PART_REPORTS["corpus-runs"],
            '<testsuite><testcase classname="a" name="two" /></testsuite>',
            "<!DOCTYPE testsuites><testsuites><testcase /></testsuites>",
            "<other />",
        ):
            self.report(name="junit-py3.14-others-ubuntu-latest", text=text)
            with self.subTest(text=text), self.assertRaises(ValueError):
                coverage.combine_reports(self.results)
            self.assertFalse(output.exists())

    def test_baseline_needs_every_part_to_agree_on_their_imports(self):
        self.parts()
        pythons = dict.fromkeys(coverage.PARTS, "3.14.0")
        self.assertEqual(
            coverage.part_versions(LOCK, COMMIT, self.results), ("3.0.2", pythons)
        )
        self.report(text=PASSED)
        metadata = coverage.record_baseline(
            LOCK, "3.0.2", COMMIT, self.results, pythons
        )
        self.assertEqual(metadata["actual_python_version"], "3.14.0")
        self.assertEqual(metadata["parts"], list(coverage.PARTS))
        self.assertEqual(metadata["part_python_versions"], pythons)
        path = self.results / "pydicom-py3.14-others-ubuntu-latest.json"
        recorded = json.loads(path.read_text())
        for changes in (
            {"format": "unknown"},
            {"part": "corpus-runs"},
            {"commit": "b" * 40},
            {"junit": "wrong.xml"},
            {"actual_version": "3.1.0"},
            {"actual_python_version": "3.13.5"},
            {"actual_python_version": "3.14"},
            {"actual_python_version": "3.14."},
            {"actual_python_version": "3.140.1"},
            {"actual_python_version": None},
        ):
            path.write_text(json.dumps(recorded | changes))
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                coverage.part_versions(LOCK, COMMIT, self.results)
        path.unlink()
        with self.assertRaises(FileNotFoundError):
            coverage.part_versions(LOCK, COMMIT, self.results)

    def test_parts_must_have_run_python_3_14(self):
        self.parts(*("3.13.5",) * len(coverage.PARTS))
        with self.assertRaises(ValueError):
            coverage.part_versions(LOCK, COMMIT, self.results)

    def test_parts_may_run_different_python_3_14_releases(self):
        # Runner images can carry different 3.14 patch releases during a
        # rollout, and each part runs on its own runner.
        self.parts(
            "3.14.1",
            "3.14.0",
            "3.14.1",
            "3.14.0",
            "3.14.1",
            "3.14.0",
            "3.14.1",
            "3.14.0",
        )
        actual, pythons = coverage.part_versions(LOCK, COMMIT, self.results)
        self.assertEqual(
            pythons,
            dict(
                zip(
                    coverage.PARTS,
                    (
                        "3.14.1",
                        "3.14.0",
                        "3.14.1",
                        "3.14.0",
                        "3.14.1",
                        "3.14.0",
                        "3.14.1",
                        "3.14.0",
                    ),
                    strict=True,
                )
            ),
        )
        self.report(text=PASSED)
        metadata = coverage.record_baseline(LOCK, actual, COMMIT, self.results, pythons)
        self.assertEqual(metadata["actual_python_version"], "3.14.0, 3.14.1")
        self.assertEqual(metadata["part_python_versions"], pythons)

    def test_the_parts_pythons_are_listed_in_release_order(self):
        self.parts(
            "3.14.10",
            "3.14.9",
            "3.14.10",
            "3.14.9",
            "3.14.10",
            "3.14.9",
            "3.14.10",
            "3.14.9",
        )
        actual, pythons = coverage.part_versions(LOCK, COMMIT, self.results)
        self.report(text=PASSED)
        metadata = coverage.record_baseline(LOCK, actual, COMMIT, self.results, pythons)
        self.assertEqual(metadata["actual_python_version"], "3.14.9, 3.14.10")

    def test_overlay_needs_its_real_report_and_actual_requested_version(self):
        plan = self.plan(role="latest", requested="3.1.0")
        with self.assertRaises(FileNotFoundError):
            coverage.record_coverage(plan, "3.1.0", self.results)
        self.report(name=plan["artifact"])
        with self.assertRaises(ValueError):
            coverage.record_coverage(plan, "3.0.2", self.results)
        recorded = coverage.record_coverage(plan, "3.1.0", self.results)
        self.assertEqual(recorded["actual_version"], "3.1.0")
        self.assertEqual(recorded["actual_python_version"], platform.python_version())
        self.assertEqual(recorded["artifact"], "junit-pydicom-latest")

    def test_malformed_reuse_references_fail_before_recording(self):
        for changes in (
            {"mode": "unknown"},
            {"locked_version": "3.1.0"},
            {"artifact": "wrong-report"},
            {"junit": "wrong.xml"},
            {"metadata": "wrong.json"},
            {"metadata_artifact": "wrong-artifact"},
            {"format": "unknown"},
            {"commit": ""},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                coverage.record_coverage(self.plan() | changes, None, self.results)
            self.assertFalse((self.results / "pydicom-coverage-minimum.json").exists())


class CoverageCommandTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)
        self.environment = {
            "PYDICOM": "latest",
            "PYDICOM_VERSION": "3.0.2",
            "QUICK": "false",
            "PYTHON_MATRIX": '["3.14"]',
            "EXTRA_PYTEST_ARGS": "",
            "CI_COMMIT": COMMIT,
            "GITHUB_OUTPUT": str(self.directory / "outputs"),
        }

    def run_plan(self, environment):
        with (
            mock.patch.object(coverage, "RESULTS", self.directory / "results"),
            mock.patch.object(coverage, "read_toml", return_value=LOCK),
            mock.patch.object(
                coverage, "checked_commit", side_effect=coverage.commit_sha
            ),
            mock.patch.object(coverage.sys, "argv", ["pydicom_coverage.py", "plan"]),
            mock.patch.dict(os.environ, environment, clear=True),
        ):
            coverage.main()

    def test_validated_plan_emits_only_explicit_selection_outputs(self):
        self.run_plan(self.environment)
        self.assertEqual(
            (self.directory / "outputs").read_text(), "version=3.0.2\nreuse=true\n"
        )
        manifest = json.loads(
            (self.directory / "results/pydicom-plan-latest.json").read_text()
        )
        self.assertEqual(manifest["artifact"], coverage.BASELINE_ARTIFACT)

    def test_missing_environment_fails_without_a_successful_selection(self):
        for field in self.environment:
            environment = self.environment.copy()
            del environment[field]
            with self.subTest(field=field), self.assertRaises((KeyError, ValueError)):
                self.run_plan(environment)
            self.assertFalse((self.directory / "outputs").exists())

    def test_invalid_environment_and_malformed_lookup_output_fail_closed(self):
        for changes in (
            {"QUICK": ""},
            {"QUICK": "False"},
            {"PYTHON_MATRIX": "invalid json"},
            {"PYTHON_MATRIX": "null"},
            {"PYDICOM_VERSION": "3.0.2\nreuse=true"},
            {"PYDICOM_VERSION": "pydicom==3.0.2"},
            {"PYDICOM": "unknown"},
            {"CI_COMMIT": "not a SHA"},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.run_plan(self.environment | changes)
            self.assertFalse((self.directory / "outputs").exists())


if __name__ == "__main__":
    unittest.main()
