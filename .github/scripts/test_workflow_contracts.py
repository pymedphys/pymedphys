# Copyright (C) 2026-2027 Matthew Jennings

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Protect the workflow gates and release dependency graph from regressions.

Read the small structural subset used by these workflows without adding a
runtime dependency to CI's bootstrap checks. Actionlint validates YAML and
GitHub expressions separately through pre-commit.
"""

import ast
import fnmatch
import json
import re
import unittest
from pathlib import Path

import pydicom_coverage
import run_test_parts
from select_checks import OUTPUTS, select_checks

WORKFLOWS = Path(__file__).resolve().parents[1] / "workflows"


def unit_uploads() -> dict[tuple[str, str], set[str]]:
    """Group the uploaded artefacts by the cell that should download them."""
    return {
        (os_name, python): {f"junit-py{python}-{part}-{os_name}" for part in parts}
        for os_name, parts in (
            ("ubuntu-latest", pydicom_coverage.PARTS),
            ("windows-latest", pydicom_coverage.PARTS),
            ("macos-latest", run_test_parts.MACOS_BATCHES),
        )
        for python in ("3.12", "3.13", "3.14")
    }


def jobs(filename: str) -> dict[str, str]:
    """Map each job ID in a workflow to the text of its definition."""
    text = (WORKFLOWS / filename).read_text(encoding="utf-8")
    body = text.split("\njobs:\n", 1)[1]
    starts = list(re.finditer(r"^  ([a-z][a-z0-9-]*):$", body, re.MULTILINE))
    return {
        match[1]: body[
            match.end() : starts[i + 1].start() if i + 1 < len(starts) else len(body)
        ]
        for i, match in enumerate(starts)
    }


def needs(job: str) -> set[str]:
    """Return the job IDs in a job definition's needs, inline or as a list."""
    match = re.search(
        r"^    needs: *(\[[^\]]*\]|(?:\n      - [^\n]+)+)", job, re.MULTILINE
    )
    return set(re.findall(r"[a-z][a-z0-9-]*", match[1])) if match else set()


def git_commands(job: str) -> list[str]:
    """Return each line of shell that runs Git, with continued lines joined."""
    joined = re.sub(r"\\\n\s*", " ", job)
    lines = (line.strip() for line in joined.splitlines())
    return [line for line in lines if re.search(r"\bgit\b", line) and line[0] != "#"]


class WorkflowContractTests(unittest.TestCase):
    def test_claude_checks_the_author_of_the_triggering_text(self):
        job = jobs("claude.yml")["claude"]
        condition = job.split("    runs-on:", 1)[0]
        self.assertNotIn("allowed_non_write_users:", job)
        events = re.findall(
            r"github\.event_name == '(\w+)' &&.*?contains\(fromJSON\('([^']+)'\), "
            r"github\.event\.(\w+)\.author_association\)",
            condition,
            re.DOTALL,
        )
        self.assertCountEqual(
            [(event, subject) for event, _, subject in events],
            [
                ("issue_comment", "comment"),
                ("pull_request_review_comment", "comment"),
                ("pull_request_review", "review"),
                ("issues", "issue"),
            ],
        )
        for _, associations, _ in events:
            self.assertCountEqual(
                json.loads(associations), ["OWNER", "MEMBER", "COLLABORATOR"]
            )

    def test_merge_groups_run_both_required_workflows(self):
        for filename, summary_id, name in (
            ("ci.yml", "summary", "CI Summary"),
            ("security.yml", "security-summary", "Security Summary"),
        ):
            with self.subTest(workflow=filename):
                text = (WORKFLOWS / filename).read_text(encoding="utf-8")
                triggers = text.split("\npermissions:\n", 1)[0]
                for event in ("pull_request", "merge_group"):
                    self.assertRegex(triggers, rf"(?m)^  {event}:$")
                self.assertEqual(
                    re.findall(r"(?m)^    name: (.+)$", jobs(filename)[summary_id]),
                    [name],
                )

    def test_draft_pull_requests_run_no_jobs(self):
        # Marking a PR ready for review must start a run, and converting it to
        # a draft must start one that cancels any in-flight run.
        types = (
            "    types: [opened, synchronize, reopened, labeled, unlabeled, "
            "ready_for_review, converted_to_draft]\n"
        )
        not_draft = "github.event.pull_request.draft != true"
        for filename, summary_id in (
            ("ci.yml", "summary"),
            ("security.yml", "security-summary"),
        ):
            with self.subTest(workflow=filename):
                text = (WORKFLOWS / filename).read_text(encoding="utf-8")
                self.assertIn(f"  pull_request:\n{types}", text)
                workflow = jobs(filename)
                conditions = {
                    job: re.findall(r"(?m)^    if: (.+)$", body)
                    for job, body in workflow.items()
                }
                # Jobs without needs start the run, so each must skip drafts;
                # the jobs that need them are then skipped too. The selector
                # also skips merge groups, which select every check.
                for job, body in workflow.items():
                    if not needs(body):
                        with self.subTest(job=job):
                            self.assertEqual(
                                conditions[job],
                                [f"github.event_name != 'merge_group' && {not_draft}"]
                                if job == "changes"
                                else [not_draft],
                            )
                self.assertEqual(conditions[summary_id], [f"always() && {not_draft}"])
                # A status function would run a job after its needs were
                # skipped, so only the summary, main-only jobs, and selected
                # jobs may use one. No pull request or merge group runs on
                # refs/heads/main. A selected job runs after the skipped
                # selector only in a merge group: on a draft its output is
                # empty, so it is skipped with the selector.
                selected = re.compile(
                    r"\$\{\{ !cancelled\(\) && \(github\.event_name == 'merge_group' "
                    r"\|\| needs\.changes\.outputs\.[a-z-]+ == 'true'\) \}\}"
                )
                for job, condition in conditions.items():
                    if re.search(
                        r"\b(always|cancelled|failure)\(\)", "".join(condition)
                    ):
                        with self.subTest(job=job):
                            self.assertTrue(
                                job == summary_id
                                or "github.ref == 'refs/heads/main'" in condition[0]
                                or (
                                    selected.fullmatch(condition[0]) is not None
                                    and needs(workflow[job]) == {"changes"}
                                )
                            )

    def test_merge_group_dependency_audit_is_advisory(self):
        audit = jobs("security.yml")["dependency-audit"]
        self.assertEqual(
            re.findall(r"(?m)^        continue-on-error: (.+)$", audit),
            [
                "${{ github.event_name == 'pull_request' || "
                "github.event_name == 'push' || "
                "github.event_name == 'merge_group' }}"
            ],
        )

    def test_weekly_updates_share_one_branch_and_base(self):
        # A manual run on a feature branch must not repurpose the shared PR.
        update = jobs("deps.yml")["update"]
        self.assertIn("    if: github.ref == 'refs/heads/main'", update)
        self.assertIn("          branch: deps/weekly-update", update)
        workflow = (WORKFLOWS / "deps.yml").read_text(encoding="utf-8")
        self.assertIn(
            "concurrency:\n  group: weekly-dependency-update\n"
            "  cancel-in-progress: false",
            workflow,
        )

    def test_summaries_always_cover_every_job(self):
        for filename, summary_id, name in (
            ("ci.yml", "summary", "CI Summary"),
            ("security.yml", "security-summary", "Security Summary"),
            ("release.yml", "summary", "Release Summary"),
        ):
            with self.subTest(workflow=filename):
                workflow = jobs(filename)
                summary = workflow[summary_id]
                # Only jobs that report the summary's result may follow it.
                reporters = {
                    job for job, body in workflow.items() if summary_id in needs(body)
                }
                self.assertEqual(
                    needs(summary), set(workflow) - {summary_id} - reporters
                )
                self.assertIn("    if: always()", summary)
                self.assertIn(f"    name: {name}", summary)
                self.assertIn(
                    "python .github/scripts/check_workflow_status.py", summary
                )

    def test_only_the_main_failure_report_follows_the_ci_summary(self):
        workflow = jobs("ci.yml")
        reporters = {job for job, body in workflow.items() if "summary" in needs(body)}
        self.assertEqual(reporters, {"report-main-failure"})
        report = workflow["report-main-failure"]
        # It reports only the nightly or a manual run on main, never a pull
        # request or merge group, and needs only to write issues.
        self.assertIn(
            "    if: failure() && !cancelled() && github.ref == 'refs/heads/main' && "
            "(github.event_name == 'schedule' || "
            "github.event_name == 'workflow_dispatch')\n",
            report,
        )
        self.assertIn("    permissions:\n      issues: write\n    steps:", report)
        self.assertIn('title="CI failed on main"', report)

    def test_conditional_jobs_and_gates_use_identical_selection(self):
        for filename, summary_id in (
            ("ci.yml", "summary"),
            ("security.yml", "security-summary"),
        ):
            workflow = jobs(filename)
            conditions = dict(
                re.findall(r"--conditional ([a-z-]+)=([a-z-]+)", workflow[summary_id])
            )
            selected_jobs = {
                job: re.search(r"needs.changes.outputs.([a-z-]+) == 'true'", body)[1]
                for job, body in workflow.items()
                if re.search(r"needs.changes.outputs.([a-z-]+) == 'true'", body)
            }
            self.assertEqual(conditions, selected_jobs)
            for job, output in conditions.items():
                with self.subTest(workflow=filename, job=job):
                    self.assertIn("changes", needs(workflow[job]))
                    self.assertIn(output, OUTPUTS)
                    self.assertIn(
                        f"{output}: ${{{{ steps.select.outputs.{output} }}}}",
                        workflow["changes"],
                    )
            self.assertIn("fetch-depth: 2", workflow["changes"])

    def test_selected_jobs_do_not_wait_for_pre_commit(self):
        # Selected checks start alongside pre-commit and run whatever its
        # result, so contributors get every result in one run. The summary
        # still waits for pre-commit and fails on its failure.
        workflow = jobs("ci.yml")
        selected = [
            job for job, body in workflow.items() if "needs.changes.outputs." in body
        ]
        self.assertTrue(selected)
        for job in selected:
            with self.subTest(job=job):
                self.assertEqual(needs(workflow[job]), {"changes"})
        self.assertIn("pre-commit", needs(workflow["summary"]))

    def test_pre_commit_uses_the_app_only_to_push_tracked_fixes(self):
        job = jobs("pre-commit.yml")["pre-commit"]
        self.assertNotIn("contents: write", jobs("ci.yml")["pre-commit"])
        self.assertIn("permissions:\n      contents: read", job)
        self.assertIn("persist-credentials: false", job)
        self.assertEqual(job.count("pre-commit run --all-files"), 1)
        hooks, fixes = job.split("      - name: Prepare auto-fixes", 1)
        before, push = fixes.split("      - name: Generate bot token", 1)
        self.assertIn("pre-commit run --all-files", hooks)
        self.assertNotIn("secrets.", hooks)
        self.assertIn("steps.pre-commit.outcome == 'failure' &&", before)
        self.assertIn("github.event_name == 'pull_request' &&", before)
        self.assertIn(
            "github.event.pull_request.head.repo.full_name == github.repository",
            before,
        )
        self.assertIn('if [[ "$HAS_BOT" != true ]]', before)
        self.assertIn("git add --update", before)
        self.assertIn("git diff --cached --quiet", before)
        self.assertNotIn("PUSH_TOKEN", hooks + before)
        self.assertIn("if: steps.prepare.outputs.ready == 'true'", push)
        self.assertIn("if: steps.bot-token.outcome == 'success'", push)
        self.assertIn("PUSH_TOKEN: ${{ steps.bot-token.outputs.token }}", push)
        self.assertNotIn("github.token", push)
        # Join continued lines, then list every Git command in the job. An added
        # command fails here wherever it is and however it is wrapped.
        protected = "git -c core.hooksPath=/dev/null"
        self.assertEqual(
            git_commands(before),
            [
                "git add --update",
                "if git diff --cached --quiet; then",
                'git config user.email "bot@pymedphys.com"',
                'git config user.name "PyMedPhys Bot"',
                f'{protected} commit -m "style: auto-fix pre-commit issues"',
            ],
        )
        self.assertEqual(
            git_commands(push),
            [
                f'{protected} push "https://x-access-token:${{PUSH_TOKEN}}'
                '@github.com/${REPOSITORY}.git" "HEAD:refs/heads/${PR_BRANCH}"'
            ],
        )
        self.assertEqual(git_commands(hooks), [])
        self.assertIn("if: steps.pre-commit.outcome == 'failure'", push)
        self.assertIn("exit 1", push)

    def test_opt_in_jobs_deselect_unrelated_tests_before_scheduling(self):
        self.assertIn("--slow -m slow", jobs("integration-tests.yml")["slow-tests"])
        self.assertIn(
            "--mosaiqdb -m mosaiqdb", jobs("mosaiq-db-tests.yml")["test-mosaiq-db"]
        )
        self.assertIn(
            "--dicom-validators -m dicom_validators",
            jobs("unit-tests.yml")["dicom-validators"],
        )

    def test_the_selector_alone_reads_labels_and_the_matrix_fails_closed(self):
        for filename in ("ci.yml", "security.yml"):
            with self.subTest(workflow=filename):
                text = (WORKFLOWS / filename).read_text(encoding="utf-8")
                self.assertNotIn("pull_request.labels", text)
        workflow = jobs("ci.yml")
        self.assertIn(
            "run-full-matrix: ${{ steps.select.outputs.run-full-matrix }}",
            workflow["changes"],
        )
        self.assertIn("run-full-matrix", OUTPUTS)
        # A merge group, which skips the selector, takes the quick matrix, as
        # the selector would choose for it.
        self.assertRegex(
            workflow["unit-tests"],
            r"\n      quick: \$\{\{ github\.event_name == 'merge_group' \|\| "
            r"needs\.changes\.outputs\.run-full-matrix == 'false' \}\}\n",
        )
        self.assertFalse(select_checks([], event_name="merge_group")["run-full-matrix"])

    def test_merge_groups_skip_the_selector_and_run_what_it_selects(self):
        # The selector chooses every check for a merge group, with the quick
        # matrix; the workflows encode that choice without waiting for it.
        chosen = select_checks([], event_name="merge_group")
        self.assertEqual(
            {output for output, value in chosen.items() if not value},
            {"run-full-matrix", "run-dependency-corpus", "run-integration-scripts"},
        )
        self.assertIn(
            "      dependency-corpus: ${{ github.event_name != 'merge_group' && "
            "needs.changes.outputs.run-dependency-corpus != 'false' }}\n",
            jobs("ci.yml")["unit-tests"],
        )
        self.assertIn(
            "      run-scripts: ${{ github.event_name != 'merge_group' && "
            "needs.changes.outputs.run-integration-scripts != 'false' }}\n",
            jobs("ci.yml")["integration-tests"],
        )
        for filename, summary_id in (
            ("ci.yml", "summary"),
            ("security.yml", "security-summary"),
        ):
            workflow = jobs(filename)
            conditional = dict(
                re.findall(r"--conditional ([a-z-]+)=([a-z-]+)", workflow[summary_id])
            )
            self.assertTrue(conditional)
            for job, output in conditional.items():
                with self.subTest(workflow=filename, job=job):
                    self.assertIn(
                        "    if: ${{ !cancelled() && (github.event_name == "
                        f"'merge_group' || needs.changes.outputs.{output} == "
                        "'true') }}\n",
                        workflow[job],
                    )
            # The summary then requires every job but the skipped selector.
            self.assertIn("--merge-group-runs-every-check", workflow[summary_id])
        # Integration components run unless the selector explicitly said
        # false, so a merge group, with no selector output, runs them all,
        # except the Windows and macOS tooling tests, which ci.yml leaves to
        # the nightly run as the selector chooses (pinned above).
        integration = jobs("ci.yml")["integration-tests"]
        for component in ("doctests", "slow", "packaging"):
            with self.subTest(component=component):
                self.assertRegex(
                    integration,
                    rf"run-{component}: \$\{{\{{ needs\.changes\.outputs\."
                    rf"run-[a-z-]+ != 'false' \}}\}}",
                )

    def test_dropped_merge_groups_runs_are_cancelled_by_one_job(self):
        import cancel_dropped_merge_groups as cleanup

        text = (WORKFLOWS / "merge-queue-cleanup.yml").read_text(encoding="utf-8")
        triggers = text.split("\non:\n", 1)[1].split("\npermissions:\n", 1)[0]
        self.assertEqual(
            re.findall(r"(?m)^  ([a-z_]+):", triggers),
            ["merge_group", "schedule", "workflow_dispatch"],
        )
        self.assertIn("\npermissions:\n  contents: read\n", text)
        workflow = jobs("merge-queue-cleanup.yml")
        self.assertEqual(set(workflow), {"cancel-dropped"})
        job = workflow["cancel-dropped"]
        self.assertIn(
            "    permissions:\n      actions: write\n      contents: read\n", job
        )
        self.assertIn("python .github/scripts/cancel_dropped_merge_groups.py", job)
        self.assertIn("          DEFAULT_BRANCH: main\n", job)
        # No other workflow may cancel runs.
        for path in sorted(WORKFLOWS.glob("*.yml")):
            if path.name != "merge-queue-cleanup.yml":
                with self.subTest(workflow=path.name):
                    self.assertNotIn("actions: write", path.read_text(encoding="utf-8"))
        # It watches exactly the workflows that report the required summaries.
        self.assertEqual(
            cleanup.WATCHED_PATHS,
            {f".github/workflows/{name}" for name in ("ci.yml", "security.yml")},
        )

    def test_publishing_waits_for_all_original_quality_gates(self):
        workflow = jobs("release.yml")
        pending = list(needs(workflow["publish-pypi"]))
        ancestors = set()
        while pending:
            job = pending.pop()
            if job not in ancestors:
                ancestors.add(job)
                pending.extend(needs(workflow[job]))
        self.assertTrue(
            {"lint", "type-check", "unit-tests", "integration-tests", "build"}
            <= ancestors
        )
        # Default success() is essential: never publish after a failed gate.
        self.assertNotRegex(workflow["publish-pypi"], r"(?m)^    if:")
        self.assertIn("      name: pypi", workflow["publish-pypi"])
        self.assertIn("skip-existing: true", workflow["publish-pypi"])
        self.assertIn("quick: false", workflow["unit-tests"])
        self.assertIn("run-slow: true", workflow["integration-tests"])
        self.assertIn("run-wheel-build: false", workflow["integration-tests"])
        self.assertIn("uv build", workflow["build"])
        self.assertIn(
            "check_distributions.py dist --expected-version", workflow["build"]
        )
        self.assertIn("uvx twine==7.0.0 check dist/*", workflow["build"])

    def test_integration_components_skip_only_on_explicit_false(self):
        workflow = jobs("ci.yml")
        integration = (WORKFLOWS / "integration-tests.yml").read_text(encoding="utf-8")
        for job, input_name, output in (
            ("doctests", "run-doctests", "run-doctests"),
            ("slow-tests", "run-slow", "run-slow"),
            ("script-tests", "run-scripts", "run-integration-scripts"),
            ("packaging", "run-packaging", "run-packaging"),
        ):
            # Merge groups leave the Windows and macOS tooling tests to PRs
            # that change the tooling and to the nightly run.
            guard = (
                "github.event_name != 'merge_group' && "
                if output == "run-integration-scripts"
                else ""
            )
            with self.subTest(job=job):
                self.assertIn(
                    f"      {input_name}: ${{{{ {guard}needs.changes.outputs.{output} != 'false' }}}}",
                    workflow["integration-tests"],
                )
                self.assertIn(
                    f"{output}: ${{{{ steps.select.outputs.{output} }}}}",
                    workflow["changes"],
                )
                self.assertIn(
                    f"    if: ${{{{ inputs.{input_name} }}}}",
                    jobs("integration-tests.yml")[job],
                )
                if input_name != "run-slow":
                    self.assertEqual(
                        len(
                            re.findall(
                                rf"      {input_name}:\n        type: boolean\n        default: true\n        required: false",
                                integration,
                            )
                        ),
                        2,
                    )
                    self.assertNotIn(
                        f"      {input_name}: false",
                        jobs("release.yml")["integration-tests"],
                    )

    def test_new_pr_commits_cancel_obsolete_ci_but_other_runs_queue(self):
        # A running label-change, merge-group, nightly or manual run is never
        # cancelled by a later run in its group. GitHub's replacement of a
        # waiting run by a newer one is not configurable here.
        text = (WORKFLOWS / "ci.yml").read_text(encoding="utf-8")
        condition = text.split("  cancel-in-progress: >-\n", 1)[1].split("\njobs:", 1)[
            0
        ]
        self.assertEqual(
            " ".join(condition.split()),
            "${{ github.event_name == 'pull_request' && github.event.action != 'labeled' && "
            "github.event.action != 'unlabeled' }}",
        )

    def test_main_runs_the_full_matrix_nightly_and_on_demand_not_on_push(self):
        # The merge group already tests the commit that main receives, so a
        # push to main would only repeat it; the full matrix runs nightly and
        # on demand instead. The security scan keeps its own triggers.
        text = (WORKFLOWS / "ci.yml").read_text(encoding="utf-8")
        triggers = text.split("\non:\n", 1)[1].split("\npermissions:\n", 1)[0]
        self.assertEqual(
            re.findall(r"(?m)^  ([a-z_]+):", triggers),
            ["pull_request", "merge_group", "schedule", "workflow_dispatch"],
        )
        self.assertNotRegex(text.split("\njobs:\n", 1)[0], r"(?m)^  push:")
        # One run a day, at a fixed minute and hour.
        self.assertRegex(triggers, r"(?m)^    - cron: '\d{1,2} \d{1,2} \* \* \*'")
        self.assertEqual(len(re.findall(r"(?m)^    - cron: ", triggers)), 1)
        for event in ("schedule", "workflow_dispatch"):
            with self.subTest(event=event):
                self.assertTrue(all(select_checks([], event_name=event).values()))

    def test_release_assets_require_published_verification(self):
        workflow = jobs("release.yml")
        upload = workflow["upload-release-assets"]
        self.assertIn("verify-published", needs(upload))
        self.assertIn("needs.verify-published.result == 'success'", upload)
        self.assertIn("diff built.sha256 assets.sha256", upload)
        # Published tests resolve dependencies and datasets that change outside
        # the repository. They report to the summary but never hold back assets.
        self.assertNotIn("test-published", upload)
        self.assertNotIn("--tests", workflow["verify-published"])
        self.assertIn("--tests", workflow["test-published"])
        for job in ("verify-published", "test-published"):
            with self.subTest(job=job):
                body = workflow[job]
                self.assertIn("--published", body)
                self.assertIn("--compare-with dist", body)
                self.assertIn("publish-pypi", needs(body))
                self.assertIn("os: [ubuntu-latest, windows-latest, macos-latest]", body)
                self.assertIn("fail-fast: false", body)
                # Fresh environments, as a user's installation would be.
                self.assertNotIn("setup-project", body)
                self.assertNotIn("actions/cache", body)

    def test_the_deid_matrix_reads_every_full_unit_test_report(self):
        workflow = jobs("release.yml")
        render = workflow["deid-matrix"]
        self.assertIn("unit-tests", needs(render))
        self.assertIn("    if: ${{ !cancelled() }}", render)
        pattern = re.search(r"(?m)^          pattern: (\S+)$", render)[1]
        # Each environment of the OS and Python matrix, by its parts' combined
        # report in place of theirs, but not the narrow extras', the
        # dependency floors', the parts', or the pydicom versions' reports,
        # which run only some tests or would make the others partly run.
        names = re.findall(
            r"(?m)^          name: (junit-.+|\$\{\{ env\.(?:REPORT|CELL) \}\})$",
            (WORKFLOWS / "unit-tests.yml").read_text(encoding="utf-8"),
        )
        self.assertEqual(
            names,
            [
                "${{ env.REPORT }}",
                "${{ env.CELL }}",
                "${{ env.REPORT }}",
                "junit-dependency-floors-${{ matrix.part }}",
                "junit-pydicom-${{ matrix.pydicom }}",
            ],
        )
        self.assertIn(
            "      REPORT: junit-py${{ matrix.python-version }}-${{ matrix.part }}"
            "-${{ matrix.os }}\n",
            jobs("unit-tests.yml")["test"],
        )
        self.assertIn(
            "      CELL: junit-${{ matrix.os }}-${{ matrix.python-version }}\n",
            jobs("unit-tests.yml")["combined-report"],
        )
        self.assertIn(
            "      REPORT: junit-extra-${{ matrix.extra }}"
            "${{ matrix.part && format('-{0}', matrix.part) || '' }}\n",
            jobs("unit-tests.yml")["narrow-extras"],
        )
        for os_name in ("ubuntu-latest", "windows-latest", "macos-latest"):
            with self.subTest(os=os_name):
                self.assertTrue(fnmatch.fnmatchcase(f"junit-{os_name}-3.12", pattern))
        self.assertEqual(pydicom_coverage.BASELINE_ARTIFACT, "junit-ubuntu-latest-3.14")
        self.assertTrue(
            fnmatch.fnmatchcase(pydicom_coverage.BASELINE_ARTIFACT, pattern)
        )
        for name in (
            "junit-extra-gamma",
            "junit-extra-dicom-ct-defacing",
            "junit-extra-dicom-ct-defacing-variants",
            "junit-extra-dicom-ct-defacing-reviews",
            "junit-extra-dicom-ct-defacing-doses",
            "junit-extra-dicom-corpus-runs",
            "junit-extra-dicom-corpus-end-to-end-p-z",
            "junit-extra-dicom-deidentify-a-o",
            "junit-extra-dicom-others",
            "junit-dependency-floors-ct-defacing",
            "junit-dependency-floors-ct-defacing-variants",
            "junit-dependency-floors-ct-defacing-reviews",
            "junit-dependency-floors-ct-defacing-doses",
            "junit-dependency-floors-corpus-runs",
            "junit-dependency-floors-corpus-end-to-end-p-z",
            "junit-dependency-floors-deidentify-a-o",
            "junit-dependency-floors-others",
            *(name for uploads in unit_uploads().values() for name in uploads),
            "junit-pydicom-minimum",
            "junit-pydicom-latest",
        ):
            with self.subTest(name=name):
                self.assertFalse(fnmatch.fnmatchcase(name, pattern))
        self.assertIn("merge-multiple: true", render)
        # A report that never arrived fails the check: the expected reports
        # are the unit-test matrix's operating systems and Python versions.
        unit_tests = (WORKFLOWS / "unit-tests.yml").read_text(encoding="utf-8")
        oses = re.search(
            r"\|\| fromJSON\('(\[[^\]]*\])'\) \}\}\n *python-version:",
            jobs("unit-tests.yml")["combined-report"],
        )[1]
        pythons = re.search(r"default: '(\[[^\]]*\])'", unit_tests)[1]
        for key, value in (("OSES", oses), ("PYTHONS", pythons)):
            with self.subTest(key=key):
                listed = " ".join(json.loads(value))
                self.assertIn(f"          {key}: {listed}\n", render)
        self.assertIn('[ -f "junit/junit-${os}-${python}.xml" ]', render)
        self.assertIn("pymedphys dev deid-matrix", render)
        self.assertIn("--check", render)
        # A failed check fails the job once the matrix is uploaded.
        self.assertIn("|| status=$?", render)
        self.assertIn(
            "      - name: Fail if a traced test did not pass\n"
            "        if: ${{ steps.matrix.outputs.status != '0' }}\n"
            "        run: exit 1\n",
            render,
        )
        # The job that runs the package reads only; a separate job attaches
        # the matrix to the release.
        self.assertIn("    permissions:\n      contents: read\n", render)
        self.assertNotIn(": write", render)
        upload = workflow["upload-deid-matrix"]
        self.assertEqual(needs(upload), {"build", "deid-matrix"})
        # Whenever a matrix was written, including when the check failed, for
        # a release whose tag and build passed.
        self.assertIn(
            "    if: >-\n      !cancelled() && needs.build.result == 'success' &&\n"
            "      needs.deid-matrix.outputs.written == 'true'\n",
            upload,
        )
        self.assertIn("    permissions:\n      contents: write\n", upload)
        for code in ("actions/checkout", "setup-project", "uv run"):
            with self.subTest(code=code):
                self.assertNotIn(code, upload)
        self.assertIn("gh release upload", upload)
        # Requirements evidence never holds back publishing.
        for job in ("deid-matrix", "upload-deid-matrix"):
            with self.subTest(job=job):
                self.assertNotIn(job, needs(workflow["publish-pypi"]))
                self.assertNotIn(job, needs(workflow["upload-release-assets"]))

    def test_the_split_parts_run_every_test_once(self):
        text = (WORKFLOWS / "unit-tests.yml").read_text(encoding="utf-8")
        workflow = jobs("unit-tests.yml")
        floors, test = workflow["dependency-floors"], workflow["test"]
        # The dependency floors and the dicom extra's run alone run every
        # part when the dependency corpus is selected, and otherwise only the
        # parts outside the corpus.
        everywhere = ("deidentify-a-o", "others")
        self.assertTrue(set(everywhere) < set(pydicom_coverage.PARTS))
        every_part = ", ".join(f'"{part}"' for part in pydicom_coverage.PARTS)
        kept = ", ".join(f'"{part}"' for part in everywhere)
        dependency_parts = (
            "        part: ${{ inputs.dependency-corpus && "
            f"fromJSON('[{every_part}]') || fromJSON('[{kept}]') }}}}\n"
        )
        self.assertIn(dependency_parts, floors)
        self.assertIn(
            "      dependency-corpus:\n        required: false\n"
            "        type: boolean\n        default: true\n",
            text,
        )
        # Only CI narrows it; the release runs every part.
        for caller in sorted(WORKFLOWS.glob("*.yml")):
            if caller.name not in ("unit-tests.yml", "ci.yml"):
                with self.subTest(caller=caller.name):
                    self.assertNotIn(
                        "dependency-corpus", caller.read_text(encoding="utf-8")
                    )
        # The growing corpus gets an hour in both matrices; other floor
        # parts keep thirty minutes, while Windows already gets an hour.
        self.assertIn(
            "    timeout-minutes: ${{ matrix.part == 'corpus-runs' && 60 || 30 }}\n",
            floors,
        )
        self.assertIn(
            "    timeout-minutes: ${{ (matrix.os == 'windows-latest' || "
            "matrix.part == 'corpus-runs') && 60 || 30 }}\n",
            test,
        )
        # Each cell emits one report per part, whether the parts run
        # individually or share a macOS runner.
        self.assertIn(f"        part: [{', '.join(pydicom_coverage.PARTS)}]\n", test)
        self.assertIn('["ubuntu-latest", "windows-latest"]', test)
        macos = workflow["test-macos"]
        self.assertIn("    if: ${{ !inputs.quick }}\n", macos)
        self.assertIn("      max-parallel: 4\n", macos)
        self.assertIn("        os: [macos-latest]\n", macos)
        self.assertIn(
            "        python-version: ${{ fromJSON(inputs.python-matrix) }}\n", macos
        )
        self.assertIn(
            f"        part: [{', '.join(run_test_parts.MACOS_BATCHES)}]\n", macos
        )
        self.assertIn("    steps: &unit-test-steps\n", test)
        self.assertIn("    steps: *unit-test-steps\n", macos)
        self.assertIn("matrix.part == 'others' || matrix.part == 'batch-b'", test)
        self.assertIn("          cache-data: ${{ matrix.part == 'others' }}\n", floors)
        for job in (test, macos):
            self.assertIn("      fail-fast: false\n", job)
            self.assertNotRegex(job, r"(?m)^        (exclude|include):")
            self.assertIn(
                "      REPORT: junit-py${{ matrix.python-version }}-${{ matrix.part }}-${{ matrix.os }}\n",
                job,
            )
        combined = workflow["combined-report"]
        self.assertIn(
            re.search(r"(?m)^        python-version: .+\n", test)[0], combined
        )
        self.assertIn('["ubuntu-latest", "windows-latest", "macos-latest"]', combined)
        for job in (test, combined):
            self.assertIn(
                "os: ${{ inputs.quick && fromJSON('[\"ubuntu-latest\"]')", job
            )
            self.assertIn(
                "python-version: ${{ inputs.quick && fromJSON('[\"3.14\"]')", job
            )
        self.assertIn('--part "${PART}" --cell "${CELL_OS}" "${CELL_PYTHON}"', test)
        self.assertIn(
            '"${overlay[@]}" python .github/scripts/run_test_parts.py', floors
        )
        narrow = workflow["narrow-extras"]
        self.assertIn(
            "        extra: [dicom]\n"
            + dependency_parts
            + "        marks: [not slow]\n"
            "        paths: [tests/dicom]\n",
            narrow,
        )
        # The other extras run whole; each names its own extra, so none can
        # join a dicom combination.
        included = narrow.split("        include:\n", 1)[1]
        self.assertNotIn("part:", included)
        self.assertNotIn("extra: dicom", included)
        self.assertIn(
            "cache-data: ${{ !matrix.part || matrix.part == 'others' }}", narrow
        )
        self.assertIn('--marks "${MARKS}" "${paths[@]}"', narrow)
        for job in (test, floors, narrow):
            self.assertNotIn("\n    if:", job)
            self.assertIn("python .github/scripts/run_test_parts.py", job)
            self.assertIn("          PART: ${{ matrix.part }}", job)
            self.assertIn('--part "${PART}"', job)
        # The release expects a report from every Python version that
        # python-matrix holds by default, so no caller may narrow it.
        self.assertIn('        default: \'["3.12", "3.13", "3.14"]\'\n', text)
        for caller in sorted(WORKFLOWS.glob("*.yml")):
            if caller.name != "unit-tests.yml":
                with self.subTest(caller=caller.name):
                    self.assertNotIn(
                        "python-matrix", caller.read_text(encoding="utf-8")
                    )

    def test_each_set_of_extras_keeps_its_own_data_cache(self):
        actions = WORKFLOWS.parent / "actions"
        cache = (actions / "cache-data/action.yml").read_text(encoding="utf-8")
        # The key can read only a declared input, and an empty one, as in
        # deps.yml, keeps the key per job.
        declared = cache.split("\nruns:\n", 1)[0]
        self.assertRegex(declared, r"(?m)^inputs:\n  name:\n")
        self.assertIn("\n    default: ''\n", declared.split("\n  name:\n", 1)[1])
        # An exact hit saves nothing, so combinations of one matrix that read
        # different files must not share an exact key; the prefix still lets
        # a cold combination start from any cache of the same manifest.
        self.assertIn(
            "        key: pymedphys-data-v4-${{ runner.os }}-"
            "${{ hashFiles('lib/pymedphys/_data/hashes.json') }}-"
            "${{ github.job }}${{ inputs.name && format('-{0}', inputs.name) "
            "|| '' }}\n",
            cache,
        )
        self.assertIn(
            "        restore-keys: |\n"
            "          pymedphys-data-v4-${{ runner.os }}-"
            "${{ hashFiles('lib/pymedphys/_data/hashes.json') }}-\n",
            cache,
        )
        setup = (actions / "setup-project/action.yml").read_text(encoding="utf-8")
        self.assertIn(
            "      uses: ./.github/actions/cache-data\n      with:\n",
            setup,
        )
        self.assertIn("        name: ${{ inputs.extras }}\n", setup)

    def test_pydicom_reuse_keeps_its_proof_inside_the_unit_workflow(self):
        workflow = jobs("unit-tests.yml")
        # Reuse saves suite executions; the only job it waits for combines
        # each cell's parts' reports, and runs no tests.
        self.assertEqual(
            set(workflow),
            {
                "test",
                "test-macos",
                "combined-report",
                "narrow-extras",
                "dependency-floors",
                "pydicom-versions",
                "dicom-validators",
            },
        )
        # Each Ubuntu/Python 3.14 part binds its report to the pydicom
        # version it imported.
        parts = workflow["test"]
        self.assertIn(
            "      - name: Record the pydicom version this part imported\n"
            "        if: matrix.os == 'ubuntu-latest' && "
            "matrix.python-version == '3.14'\n",
            parts,
        )
        self.assertIn("python .github/scripts/pydicom_coverage.py part", parts)
        self.assertIn("          CI_COMMIT: ${{ github.sha }}", parts)
        self.assertIn("          PART: ${{ matrix.part }}", parts)
        self.assertIn(
            "      - name: Upload test results\n"
            "        if: ${{ !cancelled() && steps.tests.outcome != 'skipped' }}\n",
            parts,
        )
        self.assertIn("          path: test-results/*\n", parts)
        # Each cell's combined report, and the Ubuntu/Python 3.14 cell's
        # evidence only when all its parts passed.
        baseline = workflow["combined-report"]
        self.assertEqual(needs(baseline), {"test", "test-macos"})
        self.assertIn("    if: ${{ !cancelled() }}\n", baseline)
        self.assertIn("    runs-on: ubuntu-latest\n", baseline)
        pattern = re.search(r"(?m)^          pattern: (.+)$", baseline)[1]
        self.assertEqual(
            pattern, "junit-py${{ matrix.python-version }}-*-${{ matrix.os }}"
        )
        self.assertIn(
            "          path: test-results/\n          merge-multiple: true\n", baseline
        )
        uploads = unit_uploads()
        all_names = set().union(*uploads.values())
        for (os_name, python), expected in uploads.items():
            cell = pattern.replace("${{ matrix.python-version }}", python).replace(
                "${{ matrix.os }}", os_name
            )
            with self.subTest(cell=cell):
                self.assertEqual(
                    {name for name in all_names if fnmatch.fnmatchcase(name, cell)},
                    expected,
                )
        self.assertIn(
            "          CELL_OS: ${{ matrix.os }}\n"
            "          CELL_PYTHON: ${{ matrix.python-version }}\n"
            "        run: python .github/scripts/pydicom_coverage.py combine\n",
            baseline,
        )
        self.assertIn(
            "      - name: Record the locked pydicom test evidence\n"
            "        if: matrix.os == 'ubuntu-latest' && "
            "matrix.python-version == '3.14'\n",
            baseline,
        )
        self.assertIn("python .github/scripts/pydicom_coverage.py baseline", baseline)
        self.assertIn("          CI_COMMIT: ${{ github.sha }}", baseline)
        self.assertNotIn("continue-on-error", baseline)
        self.assertIn(
            "      - name: Upload test results\n"
            "        if: ${{ !cancelled() && steps.combine.outcome == 'success' }}\n",
            baseline,
        )
        self.assertIn(
            "          name: ${{ env.CELL }}\n"
            "          path: |\n"
            "            test-results/${{ env.CELL }}.xml\n"
            "            test-results/pydicom-${{ matrix.os }}-"
            "${{ matrix.python-version }}.json\n",
            baseline,
        )
        self.assertEqual(
            pydicom_coverage.BASELINE_METADATA,
            f"pydicom-{pydicom_coverage.BASELINE_OS}-"
            f"{pydicom_coverage.BASELINE_PYTHON}.json",
        )
        versions = workflow["pydicom-versions"]
        self.assertEqual(needs(versions), set())
        self.assertNotIn("\n    if:", versions)
        self.assertNotIn("continue-on-error", versions)
        self.assertIn("pydicom: [minimum, latest]", versions)
        self.assertIn("          install-project: 'false'", versions)
        self.assertIn("python .github/scripts/pydicom_coverage.py minimum", versions)
        self.assertIn("uv pip compile --python-version 3.14", versions)
        # Only explicit reuse skips installation and the complete overlay suite.
        self.assertEqual(
            versions.count("if: steps.coverage.outputs.reuse != 'true'"), 2
        )
        self.assertIn("python .github/scripts/pydicom_coverage.py plan", versions)
        self.assertIn("python .github/scripts/pydicom_coverage.py record", versions)
        self.assertIn("lib/pymedphys/tests/dicom/test_deidentify_*.py", versions)
        self.assertIn("lib/pymedphys/tests/dev/test_deid_tables.py", versions)
        self.assertIn("name: pydicom-coverage-${{ matrix.pydicom }}", versions)
        self.assertIn(
            "path: test-results/pydicom-coverage-${{ matrix.pydicom }}.json", versions
        )
        self.assertIn("if-no-files-found: error", versions)
        self.assertIn("unit-tests", needs(jobs("ci.yml")["summary"]))
        self.assertIn("unit-tests", needs(jobs("release.yml")["publish-pypi"]))

    def test_validator_install_uses_the_same_ubuntu_sources_for_both_commands(self):
        action = WORKFLOWS.parent / "actions/setup-dicom-validators/action.yml"
        setup = action.read_text(encoding="utf-8")
        self.assertIn("ubuntu_sources=/etc/apt/sources.list.d/ubuntu.sources", setup)
        self.assertIn("Dir::Etc::sourcelist=${ubuntu_sources}", setup)
        self.assertIn("Dir::Etc::sourceparts=-", setup)
        self.assertIn('apt-get "${apt_options[@]}" update', setup)
        self.assertIn('apt-get "${apt_options[@]}" install', setup)

    def test_the_dicom_validators_must_run(self):
        job = jobs("unit-tests.yml")["dicom-validators"]
        # The corpus tests skip without the validators unless required.
        self.assertIn("          PYMEDPHYS_DICOM_VALIDATORS: required\n", job)
        self.assertIn("pymedphys dev tests --dicom-validators", job)
        # The policies' runs are validated in two halves on two runners, each
        # half's module run by its own cell, with reports of their own; an
        # unknown half fails rather than run nothing.
        self.assertIn("        policies: [a-o, p-z]\n", job)
        self.assertIn("      fail-fast: false\n", job)
        modules = "lib/pymedphys/tests/dicom/test_deidentify_dicom_validation_corpus"
        for line in (
            "            a-o)\n"
            "              selection=(\n"
            f"                {modules}.py\n",
            f"            p-z) selection=({modules}_p_z.py) ;;\n",
            '            *) echo "::error::Unknown policies ${POLICIES}."; exit 1 ;;\n',
            '--dicom-validators -m dicom_validators "${selection[@]}" \\\n',
            'test-results/dicom-validation-${POLICIES}.xml"\n',
            "          name: dicom-validation-${{ matrix.policies }}\n",
        ):
            with self.subTest(line=line):
                self.assertIn(line, job)
        self.assertNotIn("\n    if:", job)
        self.assertIn("uses: ./.github/actions/setup-dicom-validators", job)
        # Only the snapshot listing may fail without failing the job.
        self.assertEqual(job.count("continue-on-error: true"), 1)
        self.assertIn("unit-tests", needs(jobs("ci.yml")["summary"]))

    def test_pyright_checks_the_package_and_these_scripts(self):
        # The pyright command line always skips dot-directories below its
        # project root, so these scripts are a project of their own that
        # inherits the package's settings.
        config = json.loads(
            (Path(__file__).parent / "pyrightconfig.json").read_text(encoding="utf-8")
        )
        self.assertEqual(config, {"extends": "../../pyproject.toml", "include": ["."]})
        root = (WORKFLOWS.parents[1] / "pyproject.toml").read_text(encoding="utf-8")
        # Listing the scripts here again would only look like coverage.
        self.assertIn('\ninclude = ["lib/pymedphys"]\n', root)
        job = jobs("type-check.yml")["type-check"]
        for line in (
            "        shell: bash\n",
            "          check lib/pymedphys\n",
            "          check .github/scripts --project .github/scripts\n",
            '          exit "${status}"\n',
        ):
            with self.subTest(line=line):
                self.assertIn(line, job)
        # A project that finds fewer files than its tree holds fails the step.
        self.assertIn('if [[ "${found}" != "${expected}" ]]; then\n', job)
        self.assertIn("uv run -- pyright --stats", job)

    def test_the_type_check_job_runs_the_tests_that_need_the_ai_extra(self):
        job = jobs("type-check.yml")["type-check"]
        self.assertIn("          extras: 'tests ai'\n", job)
        step = job.split("- name: Run the tests that need the ai extra\n", 1)[1]
        # A missing package fails here, where pytest would only skip.
        self.assertIn('python -c "import anthropic, httpx2, streamlit, trio"\n', step)
        chat = "streamlit/test_mosaiq_claude_chat_security.py"
        imports = "imports/test_optional_dependencies.py"
        case = "test_modules_that_need_an_extra_import_with_it[ai]"
        tests = "            lib/pymedphys/tests"
        self.assertTrue(
            step.endswith(
                "uv run -- pytest -v \\\n"
                f"{tests}/claude \\\n"
                f"{tests}/{chat} \\\n"
                f"            'lib/pymedphys/tests/{imports}::{case}'\n"
            )
        )
        self.assertNotIn("continue-on-error", step)
        # Each other module that names one of the packages in quotes, as a skip
        # must, is in that command or works without them.
        folder = WORKFLOWS.parents[1] / "lib/pymedphys/tests"
        found = {
            path.relative_to(folder).as_posix()
            for path in folder.rglob("test_*.py")
            if re.search(
                r"[\"'](?:anthropic|httpx2|trio)[\"'.]",
                path.read_text(encoding="utf-8"),
            )
        }
        elsewhere = {name for name in found if not name.startswith("claude/")}
        # This one replaces the packages to test the app's messages.
        without_them = {"streamlit/test_ai_extra.py"}
        self.assertEqual(elsewhere, {chat, imports} | without_them)
        self.assertLess(elsewhere, found)

    def test_the_model_pin_check_reads_only_and_holds_no_secret(self):
        text = (WORKFLOWS / "text-detection-model-pins.yml").read_text(encoding="utf-8")
        triggers = text.split("\non:\n", 1)[1].split("\npermissions:\n", 1)[0]
        # Started by hand, and by no other event.
        self.assertEqual(
            re.findall(r"(?m)^  ([a-z_]+):", triggers), ["workflow_dispatch"]
        )
        self.assertIn("\npermissions:\n  contents: read\n", text)
        self.assertEqual(
            re.findall(r"(?m)^      [a-z-]+: (?:read|write)$", text),
            ["      contents: read"],
        )
        self.assertNotIn("secrets.", text)
        self.assertIn("persist-credentials: false", text)
        self.assertIn(
            "python -m pymedphys._dicom.deidentify.text_evaluation_model_pins", text
        )
        self.assertIn("set -o pipefail", text)

    def test_the_text_detector_evaluation_reads_only_and_keeps_its_tools_pinned(
        self,
    ):
        text = (WORKFLOWS / "text-detector-evaluation.yml").read_text(encoding="utf-8")
        triggers = text.split("\non:\n", 1)[1].split("\npermissions:\n", 1)[0]
        self.assertEqual(
            re.findall(r"(?m)^  ([a-z_]+):", triggers), ["workflow_dispatch"]
        )
        self.assertIn("\npermissions:\n  contents: read\n", text)
        # Runs of different models, variants, or grids go side by side, and
        # a second run of the same ones waits for the first, never cancels.
        self.assertIn(
            "\nconcurrency:\n"
            "  group: text-detector-evaluation-${{ github.ref }}-"
            "${{ inputs.model || 'PP-OCRv6 small' }}-${{ inputs.variant }}-"
            "${{ inputs.grid }}\n"
            "  cancel-in-progress: false\n",
            text,
        )
        # The model is one of the adapters, by name, so a misspelt name is
        # refused at dispatch, not after the downloads; the library's tests
        # check that the options are its adapters.
        self.assertIn(
            "\n      model:\n"
            "        description: The model's adapter, by name.\n"
            "        type: choice\n"
            "        options:\n",
            triggers,
        )
        # Each of its three jobs can only read.
        self.assertEqual(
            re.findall(r"(?m)^      [a-z-]+: (?:read|write)$", text),
            ["      contents: read"] * 3,
        )
        # One secret, the key of the shards' records, reaches only the step
        # that encrypts them and the step that decrypts them.
        self.assertEqual(
            re.findall(r"(?m)^(.*)\$\{\{ secrets\.([A-Za-z_]+) \}\}$", text),
            [("          SHARD_RECORD_KEY: ", "TEXT_EVALUATION_SHARD_KEY")] * 2,
        )
        self.assertEqual(text.count("persist-credentials: false"), 3)
        # Inputs reach commands only through the environment.
        run_blocks = re.findall(r"(?ms)^        run: \|\n(.*?)(?=^      - |\Z)", text)
        self.assertTrue(run_blocks)
        for block in run_blocks:
            self.assertNotIn("${{", block)
        self.assertIn(
            "uv pip install --require-hashes --no-deps \\\n"
            "            -r .github/text-evaluation/requirements.txt",
            text,
        )
        self.assertIn("sha256sum --check --strict -", text)
        # Only the results leave the runner; never the data or the selection's
        # series. Each patients' shard's record is kept for a day, and the
        # merged results, as the phantoms', for 90.
        self.assertEqual(
            re.findall(
                r"upload-artifact@.*\n        with:\n(?:          .*\n)*?"
                r"          path: (.*)\n",
                text,
            ),
            [
                "${{ runner.temp }}/idc/results/",
                "${{ runner.temp }}/idc/merged/",
                "${{ runner.temp }}/phantoms/results/",
            ],
        )
        self.assertEqual(
            re.findall(r"(?m)^          retention-days: (\d+)$", text),
            ["1", "90", "90"],
        )
        # The phantoms' full reports and crops come only from a selection of
        # phantom collections, on a runner of their own, and the patients'
        # jobs never run the phantom report.
        jobs = text.split("\njobs:\n", 1)[1]
        patients, phantoms = jobs.split("\n  phantoms:\n", 1)
        self.assertTrue(patients.startswith("  patients:\n"))
        self.assertNotIn("phantom-report", patients)
        self.assertNotIn("--phantoms", patients)
        # The patients' shards run no more than four at once, and every
        # shard measures with --shard, so the merge reads every case's
        # counts; the merge job reads only the shards' records.
        shards, merge = patients.split("\n  merge:\n", 1)
        self.assertIn("\n      max-parallel: 4\n", shards)
        self.assertEqual(shards.count(" idc-measure \\\n"), 2)
        self.assertEqual(shards.count('--shard "${SHARD}/${SHARDS}"'), 2)
        # Each measurement logs the runner's memory and swap alone, from
        # free, in a loop started before it measures, and kills that loop,
        # by its own process number, when the step's shell exits.
        measurements = re.findall(
            r"(?ms)^      - name: (Measure the series(?: as converted)?)\n(.*?)(?=^      - |\Z)",
            shards,
        )
        self.assertEqual(
            [name for name, _ in measurements],
            ["Measure the series", "Measure the series as converted"],
        )
        for name, step in measurements:
            with self.subTest(step=name):
                self.assertEqual(step.count("free --mebi | awk"), 1)
                self.assertEqual(step.count("watcher=$!"), 1)
                self.assertEqual(step.count("trap 'kill \"${watcher}\"' EXIT"), 1)
                self.assertRegex(
                    step,
                    r"(?s)\(\n *while sleep 300 .*?free --mebi \| awk.*?\n *\) &\n"
                    r" *watcher=\$!\n *trap 'kill \"\$\{watcher\}\"' EXIT\n"
                    r".* idc-measure \\\n",
                )
        # A shard's records are written outside the uploaded results, and
        # only their encrypted copies join them, uploaded only once every
        # record is encrypted.
        self.assertNotIn('--out "${RUNNER_TEMP}/idc/results', shards)
        self.assertEqual(shards.count('--out "${RUNNER_TEMP}/idc/private/records/'), 2)
        self.assertIn("openssl enc -aes-256-cbc -pbkdf2", shards)
        self.assertIn(
            "if: ${{ !cancelled() && steps.encrypt.outcome == 'success' }}\n"
            "        uses: actions/upload-artifact@",
            shards,
        )
        self.assertIn("openssl enc -d -aes-256-cbc -pbkdf2", merge)
        self.assertIn(" idc-merge \\\n", merge)
        for command in ("idc-select", "idc-measure", "archive-fetch", "s5cmd"):
            self.assertNotIn(command, merge)
        self.assertEqual(phantoms.count(" idc-select \\\n"), 1)
        self.assertIn("            --phantoms \\\n", phantoms)
        self.assertIn(" phantom-report \\\n", phantoms)
        self.assertNotIn("idc-measure", phantoms)
        self.assertNotIn("archive", phantoms)
        self.assertNotIn("actions/cache", text)
        requirements = (
            WORKFLOWS.parent / "text-evaluation/requirements.txt"
        ).read_text(encoding="utf-8")
        pins = re.findall(r"(?m)^([A-Za-z0-9_.-]+)==([^ ]+) \\$", requirements)
        hashes = re.findall(r"--hash=sha256:([0-9a-f]{64})$", requirements, re.M)
        self.assertEqual(
            [name for name, _ in pins], ["pyarrow", "opencv-python-headless", "s5cmd"]
        )
        self.assertEqual(len(hashes), len(pins))

    def test_the_text_detector_evaluation_offers_exactly_the_named_searches(self):
        # A tuning run's variant and grid are chosen from the names that
        # text_evaluation_search gives, read from its source so that this
        # check needs no installed package.
        source = (
            WORKFLOWS.parents[1]
            / "lib/pymedphys/_dicom/deidentify/text_evaluation_search.py"
        ).read_text(encoding="utf-8")
        names = {}
        for node in ast.parse(source).body:
            if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                found = [
                    each
                    for each in ast.walk(node.value)
                    if isinstance(each, ast.Dict)
                    or (
                        isinstance(each, ast.Call)
                        and isinstance(each.func, ast.Name)
                        and each.func.id == "_variant"
                    )
                ]
                constants = [
                    key
                    for each in found
                    for key in (
                        each.keys if isinstance(each, ast.Dict) else each.args[:1]
                    )
                    if isinstance(key, ast.Constant) and isinstance(key.value, str)
                ]
                constants.sort(key=lambda key: (key.lineno, key.col_offset))
                names[node.target.id] = [key.value for key in constants]
        self.assertEqual(names["VARIANTS"][0], "today")
        # The parse found more than the default of each.
        self.assertEqual(names["GRIDS"][0], "today")
        self.assertGreater(len(names["VARIANTS"]), 1)
        self.assertGreater(len(names["GRIDS"]), 1)
        text = (WORKFLOWS / "text-detector-evaluation.yml").read_text(encoding="utf-8")
        variant = re.search(r"\n      variant:\n(.*?)\n        default:", text, re.S)
        grid = re.search(r"\n      grid:\n(.*?)\n        default:", text, re.S)
        self.assertIsNotNone(variant)
        self.assertIsNotNone(grid)
        self.assertEqual(
            re.findall(r"\n          - (.+)", variant.group(1)), names["VARIANTS"]
        )
        (options,) = re.findall(r"options: \[(.*)\]", grid.group(1))
        self.assertEqual([each.strip() for each in options.split(",")], names["GRIDS"])

    def test_the_parametric_map_check_reads_only_and_keeps_its_tools_pinned(self):
        text = (WORKFLOWS / "parametric-map-check-idc.yml").read_text(encoding="utf-8")
        triggers = text.split("\non:\n", 1)[1].split("\npermissions:\n", 1)[0]
        self.assertEqual(
            re.findall(r"(?m)^  ([a-z_]+):", triggers), ["workflow_dispatch"]
        )
        self.assertIn("\npermissions:\n  contents: read\n", text)
        self.assertEqual(
            re.findall(r"(?m)^      [a-z-]+: (?:read|write)$", text),
            ["      contents: read"],
        )
        self.assertNotIn("secrets.", text)
        self.assertEqual(text.count("persist-credentials: false"), 1)
        run_blocks = re.findall(r"(?ms)^        run: \|\n(.*?)(?=^      - |\Z)", text)
        self.assertTrue(run_blocks)
        for block in run_blocks:
            self.assertNotIn("${{", block)
        self.assertIn(
            "uv pip install --require-hashes --no-deps \\\n"
            "            -r .github/text-evaluation/requirements.txt",
            text,
        )
        self.assertIn("sha256sum --check --strict -", text)
        # Both commands run redacted, and only the results leave the runner.
        self.assertEqual(text.count("python .github/scripts/run_redacted.py"), 2)
        self.assertEqual(
            re.findall(r"(?m)^          path: (.*)$", text),
            ["${{ runner.temp }}/maps/results/"],
        )
        self.assertNotIn("actions/cache", text)

    def test_the_clean_graphics_check_reads_only_and_runs_redacted(self):
        text = (WORKFLOWS / "clean-graphics-check.yml").read_text(encoding="utf-8")
        triggers = text.split("\non:\n", 1)[1].split("\npermissions:\n", 1)[0]
        self.assertEqual(
            re.findall(r"(?m)^  ([a-z_]+):", triggers), ["workflow_dispatch"]
        )
        self.assertIn("\npermissions:\n  contents: read\n", text)
        self.assertEqual(
            re.findall(r"(?m)^      [a-z-]+: (?:read|write)$", text),
            ["      contents: read"],
        )
        self.assertNotIn("secrets.", text)
        self.assertEqual(text.count("persist-credentials: false"), 1)
        run_blocks = re.findall(r"(?ms)^        run: \|\n(.*?)(?=^      - |\Z)", text)
        self.assertTrue(run_blocks)
        for block in run_blocks:
            self.assertNotIn("${{", block)
        # The check runs redacted, and only its results leave the runner.
        self.assertEqual(text.count("python .github/scripts/run_redacted.py"), 1)
        self.assertEqual(
            re.findall(r"(?m)^          path: (.*)$", text),
            ["${{ runner.temp }}/graphics/results/"],
        )
        self.assertNotIn("actions/cache", text)


if __name__ == "__main__":
    unittest.main()
