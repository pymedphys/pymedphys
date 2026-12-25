# PyMedPhys CI/CD Workflows

## Overview

PyMedPhys uses GitHub Actions for continuous integration and deployment. The workflow architecture follows a modular design with separated concerns for better visibility and maintainability.

## Workflow Architecture

```text
ci.yml <- ready pull request (selective; drafts run nothing), merge_group (all checks, quick units), nightly schedule and manual run (all checks, full units)
  |-- pre-commit.yml
  |-- lint.yml
  |-- type-check.yml
  |-- unit-tests.yml
  |-- integration-tests.yml (selected PRs; every merge group)
  |-- mosaiq-db-tests.yml (selected PRs; every merge group)
  |-- docs.yml (selected PRs; every merge group)
  `-- CI Summary

Manual run -> docs.yml
security.yml <- schedule, manual run, main push, ready PR, merge_group
  |-- dependency audit / Bandit / zizmor (selected PRs; every merge group)
  `-- Security Summary
merge_group / hourly schedule / manual run -> merge-queue-cleanup.yml
Schedule / manual run -> deps.yml
Schedule / manual run -> deid-edition-check.yml
Schedule / manual run -> tg263-edition-check.yml
Schedule / manual run / PR changing it or labelled check-upstream -> tcia-edition-check.yml
Manual run -> clean-graphics-check.yml
Manual run -> face-validation.yml
Manual run -> face-validation-visible-human.yml
Manual run -> face-validation-keating.yml
Manual run -> face-validation-pddca.yml
Manual run -> parametric-map-check-idc.yml
Manual run -> pixel-text-validation.yml
Manual run -> text-detection-model-pins.yml
Manual run -> text-detector-evaluation.yml
Published release -> release.yml -> quality checks, publishing, verification, and published-package tests
Issue comment -> claude.yml

Outside GitHub Actions:
Main push / PR labelled rtd-preview -> Read the Docs (see "Read the Docs" below)
```

## Workflow Structure

### Pull request checks

#### `ci.yml` - Main Orchestrator
Coordinates all CI checks based on file changes, labels, and event types.

- **Triggers**: Pull requests that are not drafts (including label changes,
  which queue behind an in-flight run rather than cancelling it), merge groups,
  a nightly schedule on `main` (15:37 UTC), and manual runs on any branch. A
  push to `main` starts no run, as "Main Branch Workflow" below explains. See
  "Draft pull requests" below
- **Jobs**:
  - `changes`: Tests the selection/gating policy and reads the tested merge diff;
    skipped in merge groups, as "Merge Queue Workflow" below explains
  - `pre-commit`: Auto-formatting and basic checks
  - `lint`: Code quality
  - `type-check`: Static type checking
  - `unit-tests`: Fast unit tests when selected
  - `script-tests`: Distribution/tooling regression tests when their inputs change
  - `integration-tests`: Extended tests (conditional)
  - `mosaiq-db-tests`: Database tests (conditional)
  - `docs-check`: Documentation build and artefact (conditional)
  - `summary`: Requires policy checks, pre-commit and every selected check to succeed

`.github/scripts/select_checks.py` owns selection for both CI and security,
including the `full-test` and `database` labels, which it matches
case-insensitively as GitHub's `contains()` does. For PRs it compares the tested
merge tree with its base parent. It verifies both parents against the event,
reads NUL-delimited raw diff records, and disables rename detection so deletions
and both sides of renames count. It needs only two checkout generations and has
no API file-list limit. If the merge cannot be verified, every check that a
changed path can select runs. The step summary gives each check's reason (the
event, a label, or the first path that selected it) and names the path behind
any fallback.

| PR changes | Selected checks, in addition to policy checks and pre-commit |
|------------|-------------------------------------------------------------|
| Known documentation prose, notebooks and rendered assets only | Documentation |
| Package Python modules | Lint, type checks, unit tests, generated documentation and all security scans |
| Python tests only | Lint, type checks, unit tests and all security scans |
| Other CI configuration or any unclassified path | Every standard check: lint, type checks, unit tests, script tests, documentation and all security scans |
| Dependency or build metadata (`pyproject.toml`, `uv.lock`, the exported requirements, `pyproject.hash`, `dependency-extra.txt`, `_version.py`), `ci.yml` or `.github/actions/` | Standard checks, plus integration and database tests and the dependency corpus |
| `unit-tests.yml`, `_extras.py`, `_imports/` or `_vendor/` | Adds the dependency corpus (`_imports/` and `_extras.py` also add integration and database tests) |
| Reviewed `.github/scripts/` tooling | Standard checks, plus Windows/macOS tooling tests; `check_distributions.py` also selects packaging |
| `examples/` | Adds doctests and example tests |
| Modules with doctests | Adds doctests, example tests and slow regressions |
| Slow-test modules | Adds slow tests |
| Packaging filters (`.gitignore`, `.gitattributes`, `.hgignore`, including nested files) | Standard checks, plus packaging |
| `integration-tests.yml`, unknown `.github/scripts/` tooling, or non-Python test fixtures | Adds every integration component |
| Any path naming Mosaiq or a database (except documentation) | Adds database tests |
| `conftest.py`, top-level package modules, or `_imports/`, `_data/`, `_utilities/` and `_base/` | Adds integration and database tests |
| A symlink, a submodule or an unverifiable merge diff | Every check a changed path can select, including integration and database tests |
| `full-test` label | Every check, the full unit-test matrix and the dependency corpus |
| `database` label | Adds database tests |

Only recognised documentation inputs under `lib/pymedphys/docs/` are exempt
from Python checks; a Python file or new configuration format inside the docs
tree is not exempt. The repository-root `docs` is a symlink to that directory,
so git reports only the link itself, which selects every check that a changed
path can select. A symlink or submodule is never exempt, whatever its name,
because it can stand in for any content. Package modules still select
documentation because autodoc and notebooks import them. The full OS/Python
matrix runs nightly on `main`, on manual runs, on releases and on full-test
PRs. Merge groups use the quick unit matrix and retain every integration
check. Read the Docs publishes main documentation independently, as "Read the
Docs" below describes.

Integration tests, database tests and the full unit-test matrix are too costly
for every PR. Apart from merge groups, nightly and manual runs and the labels,
integration and database tests run only when a PR changes an input that no standard check
validates, as the table lists: an input of the generated-file drift check, the wheel build, the
Windows and macOS tooling tests, the example scripts, the slow tests, the
doctests and their shared inputs, or the database code and its locked drivers.
An unclassified path selects every standard check, but not these. Unit tests
use the quick matrix unless the PR has the `full-test` label.

The selector chooses the integration components independently and enables the
`integration-tests` wrapper when any is selected. Shared package and test
inputs, dependency metadata, shared CI configuration, and unknown tooling keep
every component. Only an explicit `false` output skips a component; missing
outputs retain coverage. Merge groups, nightly and manual runs, `full-test`,
links and unverifiable diffs enable every component.

Unit runs skip the slow tests and never run doctests. `SLOW_TEST_FILES` and
`DOCTEST_FILES` in `select_checks.py` list the package modules that apply the
slow marker or hold doctests. The policy tests in the `changes` job, which
every pull request runs, and in `script-tests` scan the package and fail unless each list equals what they find, naming
each module to add or remove, so update the list in the PR that adds, removes
or renames such a module. Shared test data, including `_data/urls.json` and
`_data/hashes.json`, also selects integration tests because ordinary unit runs
exclude the slow tests that consume some datasets.

Changes outside the integration and database inputs listed above, such as
TRF decoding, Pinnacle export or gamma implementation code, leave those tests
unselected on a pull request. Add `full-test` to request both suites and the
full unit-test matrix; `database` requests only the database suite. Modules
with doctests, including `_metersetmap/metersetmap.py`, already select
integration tests through the existing path rules. Every merge group and the
nightly run on `main` run both suites, and the release workflow runs the slow
tests before publishing. Add `full-test` to a pull request that substantially
changes code exercised by slow tests. When the nightly run, or a manual run,
on `main` fails, the `report-main-failure` job opens or comments on the issue
titled "CI failed on main", linking to the run. Close the issue once `main` is
green again.

Selected jobs need only `changes`, so they start alongside pre-commit and run
whatever its result, and one run reports every result. The summary waits for
pre-commit and fails when it fails. An auto-fix pushed with the bot's token
starts a new run, which cancels the run for the superseded commit; either way,
the summary fails until a fresh run passes on the new commit. The summaries
reject unexpected skips and empty dependency results. If a summary has no
results, check the dependencies declared for its job. Integration jobs run
alongside unit tests.

#### Draft pull requests

CI and the security scan run no jobs on a draft pull request, so pushing work
in progress uses no runners. Marking the pull request ready for review starts
both workflows on its current commit, and every later push runs them as usual.
Converting a pull request back to a draft starts a run that skips every job and
cancels any run still in progress for that pull request. Labels such as
`full-test` take effect once the pull request is ready.

Only the jobs that start a run (`changes` and `pre-commit` in `ci.yml`,
`changes` in `security.yml`) and the two summaries carry the draft condition;
every other job needs `changes`, so it is skipped with it. A selected job also
runs in a merge group, where `changes` is skipped, so it carries
`!cancelled()`; on a draft its selection output is empty and it is skipped
all the same. The selector and
the summaries' conditional checks are unchanged. GitHub counts a skipped
required check as passing, so a draft shows `CI Summary` and `Security Summary`
as skipped rather than pending. When a draft is marked ready without a new
push, those skipped summaries stay the latest checks of their names on that
commit until the new run's summary jobs start, which is after every check they
need has finished. Until then the pull request can look as if its required
checks passed, so read the run started by "ready for review" rather than the
summary names, and do not request review or enable auto-merge before it
finishes. This cannot let untested code merge: a draft can neither merge nor
enter the merge queue, and the merge queue runs both workflows in full before
anything reaches `main`. The cost of entering the queue early is a wasted queue
build.

#### `pre-commit.yml`
Runs pre-commit hooks for code formatting and basic checks.

- **Features**:
  - Applies the configured hooks, including Ruff, actionlint, and offline zizmor
  - Can push fixes on same-repository PRs when bot credentials are available
  - Fork PR authors must apply and push their fixes themselves
  - Caches pre-commit environments
  - Installs only the `pre-commit` dependency group, hash-checked from
    `uv.lock`, in its own step, without the project or its scientific
    dependencies. An installation failure therefore fails that step instead
    of being reported as a hook failure
  - Checks out the event's exact head commit before applying auto-fixes
  - Repeats the hooks and commits any changes without the push token.
    Only a prepared commit triggers the push. Both Git operations disable
    repository hooks. The steps still share the runner and checkout.

#### `lint.yml`
Dedicated linting workflow for code quality.

- **Jobs**:
  - `lint`: Comprehensive Python linting with Pylint, in one process
    (`jobs = 1` in `lib/pymedphys/.pylintrc`) over the package's files sorted
    by path, so that a run's messages do not depend on how files reach
    workers or on file-system order
- Ruff linting and formatting run through pre-commit
- Runs when the selector chooses the Python checks, even if pre-commit fails

#### `type-check.yml`
Static type checking for type safety.

- **Jobs**:
  - `type-check`: Pyright, the blocking type checker, then MyPy, a secondary
    checker run from the locked `lint` dependency group, with the `tests` and `ai` extras so that both checkers see every import. MyPy is optional: its step uses
    `continue-on-error`, so a MyPy failure marks the step and adds a run
    annotation but leaves the job green. It runs even when Pyright fails.
    Pyright checks two projects: `lib/pymedphys`, configured in
    `pyproject.toml`, and `.github/scripts`, whose `pyrightconfig.json`
    extends those settings. The Pyright command line always skips
    dot-directories below its project root, whatever `exclude` says, so the
    scripts cannot be part of the root project. Each run fails unless it
    checks every Python file in its tree, so a project that stops finding its
    files cannot pass silently.
- Runs when the selector chooses the Python checks, even if pre-commit fails

#### `unit-tests.yml`
Fast unit tests with smart matrix strategy.

- **Features**:
  - Full OS and Python matrix nightly on `main`, on manual runs and on
    releases (Ubuntu, Windows, macOS; Python 3.12, 3.13, 3.14)
  - Quick mode for merge groups and other PRs (Ubuntu + Python 3.14). The selector's
    `run-full-matrix` output decides, and only an explicit `false` keeps the
    quick matrix
  - Installs the `tests` extra, which includes `user`, so the headless Streamlit GUI tests run
  - Full OS and Python matrix for PRs labelled `full-test`
  - Excludes slow tests for rapid feedback
  - Runs the full, dependency-floor, pydicom-version and narrow DICOM suites
    with two pytest workers using `worksteal` scheduling; smaller narrow-extra
    suites run serially. The `ct-defacing-variants` part uses `loadscope`
    scheduling instead: its module puts every test in one of two classes, by
    the module-scoped defacing runs the tests share, so each worker builds
    only its own class's runs, and only the defaced run that both classes need
    is built twice
  - Keeps Numba's parallel kernels on two threads per worker and other
    numerical thread pools on one thread, bounding contention on the runner
  - Reports the 15 slowest tests to help investigate future runtime growth
  - DICOM test listeners bind port 0 and report the assigned port before
    clients connect, so workers never release a port reservation during startup
  - JUnit XML report generation

The `dependency-floors` job runs the unit tests (`-m "not slow"`) at the
declared minimum versions of NumPy (2.0.2) and pandas
(2.2.2), alongside both the quick and full matrices. It runs on Ubuntu with
Python 3.12, the only supported version with wheels for both: neither has any
for Python 3.13 or later. It installs the same locked environment as the unit
tests and overlays the two packages with
`uv run --no-sync --with numpy==2.0.2 --with pandas==2.2.2`. The overlay also
takes tifffile, whose locked version requires NumPy 2.1, at its latest release
that accepts NumPy 2.0. The job fails first if the overlay did not take effect,
and then if any installed package's requirements are missing or not met,
including those of the extras the job installs PyMedPhys with and of the
extras that those requirements request; when a newly locked package requires a
newer NumPy or pandas, add it to the overlay. Each part uploads its JUnit
report as `junit-dependency-floors-<part>`. A
failure fails the unit-test workflow and therefore the required CI or release
summary.

Every cell of the unit-test matrix runs in eight parts on eight runners, since
a slow runner could take the 30-minute limit (60 minutes on Windows and for
`corpus-runs`) to run the
whole suite at once, the corpus modules together, or the rest of the suite. The workflow's
`CORPUS_RUN_TESTS` lists the modules that run the synthetic collection through
the engine, which take about half the suite's time, and `CT_DEFACING_RUN_TEST`,
`CT_DEFACING_VARIANT_TEST`, `CT_DEFACING_REVIEW_TEST`, `CT_DEFACING_DOSE_TEST`, and
`CORPUS_END_TO_END_P_Z_TEST` name the five of them that each run alone. The
first four share the CT defacing runs, and their helpers in
`tests/dicom/_ct_defacing_runs.py`: the variants module runs the head CT's
variants (two defaced series in one Frame of Reference, two time points, a
multi-frame series, and eyes drawn away from the globes), and compares each
with the defaced run that the first module also reviews, so both make that
run; the review module runs a target in the face block, Clean Pixel Data
reviewed with the option, and an RT Dose that a block whose eyes disagree with
the ROIs drawn cleaned; and the dose
module runs an RT Dose with too much dose in the face block to set to zero,
the reviewer's choice for it, and the RT Doses that cannot be placed or hold
no grid. Each CT defacing run writes the whole synthetic collection beside the
head, so each corpus file that is added lengthens all four parts. The fifth is the second half of the policies' end-to-end runs:
`test_deidentify_corpus_end_to_end.py` runs each policy in
`tests/dicom/corpus_runs` whose name begins with a letter from `a` to `o`
through every check of a policy's run, and
`test_deidentify_corpus_end_to_end_p_z.py` runs the others through the same
checks. Each test of the second module calls the first module's test of the
same name and cites the same requirements, so the requirements register names
both, and a test there fails when a check of the first module has no
counterpart in the second. The `ct-defacing` part runs
`test_deidentify_ct_defacing_run.py`, the `ct-defacing-variants` part runs
`test_deidentify_ct_defacing_variant_runs.py`, the `ct-defacing-reviews` part runs
`test_deidentify_ct_defacing_review_runs.py`, the `ct-defacing-doses` part runs
`test_deidentify_ct_defacing_dose_runs.py`, the `corpus-end-to-end-p-z` part
runs `test_deidentify_corpus_end_to_end_p_z.py`, the `corpus-runs` part runs the
other listed modules, with the first half of the policies' runs, the `deidentify-a-o` part runs every other
`tests/dicom/test_deidentify_*.py` module whose name goes on with a letter from
`a` to `o`, and the `others` part runs every other test by passing each module
of the other parts to `--ignore`. One glob, `test_deidentify_[abcdefghijklmno]*.py`,
gives `deidentify-a-o` its modules and `others` its ignores, so a new
de-identification module runs in the part its name gives it, any other new
module runs in `others` until it is listed, and every test runs in exactly one
of the eight parts. The letters are listed rather than written as a range, which
can match capitals under some locales. The cut at `p` halved the remaining
time: on 7 November 2026, locally, the remaining modules' summed test time was
1,133 seconds in `deidentify-a-o` and 1,167 seconds in `others`. A listed
module that no longer exists, a module named to run alone that is not in the
list, the same module named for two of the parts that run one alone, or an
empty remaining corpus
or `deidentify-a-o` selection fails every part before pytest starts, and a
contract test checks that each listed module exists and is listed once. The
five corpus parts and `deidentify-a-o` read no downloaded data, as the
`pydicom-versions` job's de-identification tests do not, so they skip the data
cache. Its key ends in the job's ID,
so every part and cell of a job on one OS shares it, and a part that saved it
without the data would leave the others re-downloading. Move a module between
the corpus parts, or a group of runs between the three CT defacing modules,
when the `--durations` reports show one part taking much longer than another;
each CT defacing module makes the runs that its own tests review, so that no
run is made in two, but for the defaced run that the variants are compared
with. The corpus selection was split this way on 5 November 2026,
when more Structured Reports in the synthetic corpus took the combined
corpus part past 30 minutes on Ubuntu, the CT defacing runs were halved on
6 November 2026, when they alone reached 30 minutes on Ubuntu, and the
`others` part was halved on 7 November 2026, when it took 23 to 25 minutes on
Ubuntu, and 29:38 at the dependency floors on a pull request. Move the cut to
another letter when the `--durations` reports show one of these two parts
taking much longer than the other. The policies' end-to-end runs take most of
the corpus modules' time, more than any grouping of whole modules can balance,
so they are halved by the first letter of each policy's name; change
`FIRST_LETTERS` in `tests/dicom/corpus_runs/__init__.py` to move the cut when
the `--durations` reports show `corpus-runs` and `corpus-end-to-end-p-z`
drifting apart. The same cut halves the policies' runs in the `DICOM
validation of de-identified output` job.

The run at the dependency floors runs in the same eight parts. Each part
retains its job limit (60 minutes for `corpus-runs`, 30 for the others), two
pytest workers and the 900-second
per-test limit. Only `others` uses the data cache. Every part that runs must
upload its JUnit report and pass; the required summary continues to depend
on the whole reusable unit-test workflow.

#### The dependency corpus

The dependency floors and the `dicom` extra's run alone each run six parts of
de-identification corpus tests (the four CT defacing shares, `corpus-runs` and
`corpus-end-to-end-p-z`), as the Ubuntu/Python 3.14 matrix does. Those twelve
jobs took about 316 of a merge group's roughly 500 runner-minutes in November
2026, while the risks they add to the Python 3.14 run, a package missing from
the `dicom` extra and a behaviour that differs at the declared minimum
versions, change mainly with dependency inputs. The `dependency-corpus` input
of `unit-tests.yml` (default true) therefore decides whether they run, and
`ci.yml` sets it from the selector's `run-dependency-corpus` output:

- the nightly and manual runs, releases, `full-test` pull requests, and pull
  requests that change dependency or build metadata, `ci.yml`,
  `unit-tests.yml`, `.github/actions/`, `_extras.py`, `_imports/` or
  `_vendor/` run them; so do links and unverifiable diffs;
- merge groups and other pull requests run only the `deidentify-a-o` and
  `others` parts of both jobs, so the de-identification modules outside the
  corpus still run at the floors and with the `dicom` extra alone.

A change that relies on a package outside the `dicom` extra, or on behaviour
newer than the declared minimum versions, in code that only the corpus
reaches, can therefore merge and fail first in the nightly run. Two things
narrow that gap. `tests/imports/test_dicom_extra.py`, which every unit-test run
includes, fails when a module under `pymedphys._dicom` imports an optional
package that neither the `dicom` extra nor the base install provides, unless
it is one of the reviewed packages whose features work without it
(`dicom-validator`, `imagecodecs`, `matplotlib` and `pypdfium2`). And a pull
request that changes what is installed runs the whole corpus at the floors and
with the extra alone before it merges.

Each cell's parts upload their reports as `junit-py<python>-<part>-<os>`, such
as `junit-py3.14-corpus-runs-ubuntu-latest`, which the release's
`junit-*-latest-*` pattern leaves out, since `-latest` ends them. Once the
unit-test matrix has finished, even after failed tests, the `combined-report`
job combines each cell's parts into `junit-<os>-<python>`, such as
`junit-ubuntu-latest-3.14`, the report that the release's requirements matrix
reads for that environment. It writes no report for a cell if one of its
parts' reports is missing or a test case ran in two parts. Since every cell
runs eight jobs, a full-matrix run starts twenty-four macOS unit-test jobs, and GitHub
runs at most five macOS jobs at once on its Free, Pro, and Team plans, so some
parts may queue for a runner; the queue does not count towards a job's time
limit.

The `pydicom-versions` job runs the de-identification tests (the
`test_deidentify_*` modules in `tests/dicom` and `tests/dev/test_deid_tables.py`,
without the slow tests) with two versions of pydicom, alongside both the quick
and full matrices: `minimum`, 3.0.2, the lowest release that `pydicom>=3.0.2` in
`pyproject.toml` allows, and `latest`, the newest release, which it resolves
from the package index with `uv pip compile` each time it runs. Raise the
minimum in the job when the declared one is raised. Both jobs use Ubuntu and
Python 3.14. A requested version already covered by the normal Ubuntu/Python
3.14 cell reuses that evidence when there are no extra pytest arguments and
the lock has exactly one matching registry entry. Otherwise the job installs
the frozen test environment and overlays pydicom alone with
`uv run --no-sync --with pydicom==<version>`. The
job pins the latest release by its number because `uv run --with` keeps the
locked version whenever that satisfies the requirement, even with
`--upgrade-package`. It prints the version that Python imports and fails first
if that is not the one requested. Actual executions upload JUnit reports as
`junit-pydicom-minimum` and `junit-pydicom-latest`; reused evidence has no copied
or synthetic JUnit. Each role uploads a coverage manifest naming its requested
version and evidence source. The normal reference cell records its imported
versions and checkout revision: each of its eight parts records the pydicom and
Python versions it imported, and the `combined-report` job records the
combined evidence only when all eight parts passed on the checked-out commit and
imported the same pydicom, which must match the lock, under Python 3.14. The
parts may run different 3.14 patch releases, since each runner image carries
its own while GitHub rolls out a new one, and the evidence records each part's.
It explicitly requires both metadata and JUnit before upload. Reuse is
established only when the whole unit-test workflow succeeds, including every
part, the `combined-report` jobs, and both compatibility jobs.
Lookup, planning, metadata and upload failures fail the workflow. Reuse adds
no test run: `combined-report`, the only job after the test jobs, combines
reports and runs no tests.
A failure fails the
unit-test workflow and therefore the required CI or release summary, so a
pydicom release that breaks the de-identification tests fails every unit-test
run, on pull requests and releases alike, until PyMedPhys is fixed or its
declared range excludes that release.

The `narrow-extras` job checks that each narrow feature extra (`gamma`,
`dicom`, `mosaiq`, `icom`, and `trf`) holds every package its feature needs.
For each, on Ubuntu with Python 3.14, it installs only that extra and the
`test-runner` dependency group, then runs the feature's non-slow tests with
`uv run --no-sync`, so nothing else is installed. Tests there that exercise
another feature skip themselves when its packages are missing. The `dicom`
extra's tests run in the same eight parts as the unit-test matrix, on eight
runners, since together they can reach the time limit on a slow runner;
`corpus-runs` has 60 minutes and the other parts 30. Its `others` part holds
only `tests/dicom`, but the de-identification modules alone bring it near the
limit, so it is halved as in the unit-test matrix. Its six corpus parts follow
the dependency corpus selection above. It uploads a JUnit report per extra as `junit-extra-<extra>`, and
per part for `dicom` as `junit-extra-dicom-<part>`, and runs alongside both the
quick and full matrices.

### Extended Workflows (Conditional)

#### `integration-tests.yml`
Comprehensive testing beyond unit tests.

- **Test Types**:
  - `doctests`: Documentation code examples, the StackOverflow example, and
    the unit tests of the gamma benchmark tooling in `examples/`
  - `slow-tests`: Long-running integration tests, run in parallel with
    pytest-xdist (`-n auto`). Processes that share the data cache take turns
    with each file, and with each archive from downloading or repairing it to
    extracting it, so parallel workers never replace an open file or read a
    partly written one
  - `script-tests`: Runs the `.github/scripts` unit tests on Windows and
    macOS; `ci.yml` runs the full script suite on Ubuntu when selected,
    and the selection, summary and workflow-contract tests on every PR. The
    full suite runs in parallel with pytest-xdist, installed with pytest from
    the locked `script-tests` dependency group without the project
  - `packaging`: One job for two checks that each take seconds. The wheel
    build, skipped when the release calls this workflow, builds the sdist and
    then the wheel from it, and runs `.github/scripts/check_distributions.py`:
    both archives must contain the package, and the wheel must install into a
    fresh virtual environment, import, and report its version through
    `pymedphys --version`. Then `pymedphys dev propagate` must leave the
    generated files unchanged (exported requirements, `dependency-extra.txt`,
    `pyproject.hash`, `_version.py`); this check reports even when the wheel
    checks fail
- **Triggers**: Merge groups, nightly and manual runs, `full-test`, or a PR
  that changes dependency or build metadata, `ci.yml`, `.github/actions/`, `.github/scripts/`,
  `integration-tests.yml` or `examples/`, or a symlink or submodule
  select integration checks. On PRs, doctests/examples, slow tests, tooling and
  packaging follow their own inputs as listed in the selection table above;
  releases and manual runs retain their default coverage.

#### `mosaiq-db-tests.yml`
SQL Server integration tests for Mosaiq database functionality.

- **Service**: SQL Server 2022 container
- **Triggers**: Merge groups, nightly and manual runs, database or shared code changes,
  dependency metadata or shared CI configuration, or `database` / `full-test`
  labels
- **Features**: Waits for SQL Server to accept connections, then runs the tests once;
  test failures are not hidden by retries. The CSV-backed tests load the mimic
  tables once per module through a read-only connection
- **Matrix**: one leg installs the `tests` extra and runs every database test;
  the other installs only the `mosaiq` extra with the `test-runner` and
  `mosaiq-db-fixtures` groups and runs the tests in `tests/mosaiq`, to check
  that the extra holds everything `pymedphys.mosaiq` needs

#### `docs.yml`
Builds documentation on PRs that change documentation sources, package modules, or any unclassified input. It is the only documentation check on pull requests.

- **HTML build**: Sphinx warnings and unexpected notebook errors fail the build.
  The executed-notebook store (`_build/.jupyter_cache`) is cached between runs
  under an exact key over everything notebook execution can read: every
  tracked file under `lib/pymedphys` except documentation prose,
  `pyproject.toml`, `uv.lock`, the interpreter, and the runner image
  (`.github/scripts/notebook_cache_key.py`). A prose-only change reuses the
  outputs; any other change executes every notebook again
- **Link check**: Advisory external-link check with downloadable reports, in
  its own job alongside the HTML build (`pymedphys dev docs --linkcheck`). It
  reads the sources without executing notebooks, so it needs no data and
  finishes before the build
- **Artefact**: Built HTML is uploaded as `docs-html` for inspection, and the
  link-check report as `docs-linkcheck`
- **Manual run**: Someone with write access can run the `Documentation`
  workflow on any branch of this repository from the Actions tab
  (`workflow_dispatch`), for example when a PR's changes do not select the
  documentation check. The run builds and uploads the same artefacts
- **Publishing**: Read the Docs publishes the public site independently
  using `.readthedocs.yml`, as "Read the Docs" below describes

### Release & Maintenance

#### `release.yml`

Publishes to PyPI behind quality gates.

- **Trigger**: A published GitHub release, including a pre-release, is the
  only trigger and the only way to publish. There is no manual run and no
  TestPyPI route; a development release rehearses changes to the pipeline
- **Before publishing**: Lint, type checks, the full unit-test matrix,
  integration tests, and one distribution build run in parallel. The release
  build replaces the integration workflow's duplicate wheel build and retains
  its archive/install checks, plus Twine and tag/version validation. Publishing
  directly depends on every quality job succeeding. The tag must be `v` followed
  by the canonical PEP 440 package version; no checks are reused from earlier CI
- **Publishing**: PyPI trusted publishing through the `pypi` environment,
  with no stored API token. Files already on PyPI are skipped, so a re-run
  after a partial upload is safe
- **After publishing**: `verify-published` installs the wheel and the sdist
  from PyPI, separately on Linux, Windows, and macOS, with
  `check_distributions.py --published`, and requires both to match the files
  built in the run. The verifier refuses an incomplete PyPI index reply or
  a JSON listing over 4 MiB. Check the index before retrying a failed
  verification. `test-published` runs alongside it on each OS. It repeats
  that verification in its own fresh environments, adds the `user` and `tests`
  extras to the published wheel's environment, and runs the test suite
  (`--tests`), with dependencies resolved afresh from PyPI rather than from
  `uv.lock` and no restored cache. After verification, `upload-release-assets`
  attaches the files to the GitHub release and reads them back to confirm the
  release offers exactly those files. The assets do not wait for the published
  tests, whose dependencies and datasets change outside the repository; a
  failure there turns the Release Summary red
- **Requirements evidence**: `deid-matrix` runs after the unit tests, whatever
  their result, and renders the de-identification requirements-to-tests matrix
  with `pymedphys dev deid-matrix --check` from the JUnit report of every
  environment in the unit-test matrix; each environment reports through its
  eight parts' combined report. It fails when a traced test failed, was
  skipped, or did not run in every environment, or when an environment's
  report is missing, and still writes the matrix. Once the build has passed,
  `upload-deid-matrix`, which runs no repository code, attaches the matrix to
  the GitHub release as `deidentification-requirements-matrix.md` and reads it
  back. Neither holds back publishing; a failure turns the Release Summary red
- **Concurrency**: Attempts for the same tag are serialised; publishing is
  never cancelled automatically by a newer attempt
- **Recovery**: The original `dist` artefact is retained for 30 days. Retry
  failed jobs using those files; rebuilding an existing release need not
  reproduce its archive hashes. Never replace a published version's tag
- **Release Summary**: Fails unless every job succeeded, and ends with a
  record to paste on the release pull request. It is not a pull request check
- **Limitation**: Assets are attached after the release is published, which
  GitHub's [immutable releases](https://docs.github.com/en/code-security/concepts/supply-chain-security/immutable-releases)
  forbid. Before enabling immutable releases, change the workflow to attach the
  assets while the release is still a draft

The [release procedure](release-guide.md) covers the release pull request,
tagging, the next development version, and recovery.

#### `security.yml`
Security scanning with pinned tools run through `uvx`, so nothing is installed
into the project environment.

- **Scans**:
  - `dependency-audit`: pip-audit over an export of `uv.lock` containing all
    extras and dependency groups. The audit runs on Ubuntu/Python 3.12 and evaluates dependency
    markers for that environment; it is not a separate audit of every
    OS/Python combination. Advisory on pull requests, pushes and merge groups
    so a newly published advisory cannot turn an unrelated change red;
    blocking on scheduled and manual runs, where a failure opens or updates the
    issue labelled `security-audit`
  - `python-security`: Bandit, configured in `[tool.bandit]` in
    `pyproject.toml`. Blocking when selected; SARIF is uploaded as an artefact and to
    code scanning when the event has permission (fork PRs cannot upload there)
  - `workflow-audit`: zizmor over `.github` and over any workflow files staged
    in `claude_created_workflows_preview/`, blocking at medium severity and
    above. The offline audits also run through pre-commit; the online ones,
    including the check that each pin's version comment names the tag that
    carries the pinned commit, run only here
- **Triggers**: Weekly, manually, on main pushes, on merge groups, and on every
  PR that is not a draft (including label changes); job-level selection
  chooses scans while `Security Summary` runs on every event except a draft
  PR's. Python changes retain all three scans: online
  audits can discover new vulnerabilities without a lockfile or workflow edit. Unknown inputs also
  select all scans
- **Coverage**: Change selection applies only to PRs; merge groups, main pushes,
  scheduled and manual runs scan even when the last commit did not change
  security-related files
- **Summary**: Requires every selected scan to succeed
- **Not in the workflow**: CodeQL code scanning uses GitHub's default setup for Python and GitHub Actions with the default query suite. It runs on pushes to `main`, on pull requests from branches of this repository (not forks), and weekly, and its pull request check is not required for merging. Secret scanning with push protection, and Dependabot alerts, malware alerts, and security updates, are also repository settings (Settings, then Advanced Security); Dependabot raises its alerts from the same lockfiles

#### `deps.yml`
Automated dependency updates for Python packages.

- **Schedule**: Weekly (Mondays), or manually on `main`; runs are serialised
  because they share one update branch
- **Steps**: `uv lock --upgrade`, then (only if the lockfile changed)
  `uv sync` and `pymedphys dev propagate` (so
  the exported `requirements.txt`, `dependency-extra.txt`, and `pyproject.hash`
  stay current), then the unit tests, the docs build, and a wheel build and
  install before a PR is opened. The data cache is restored only after the
  lockfile changes, because only those runs read data
- **PR**: creates or updates `deps/weekly-update` with the `dependencies` and
  `full-test` labels, selecting the full unit-test matrix, slow tests and
  database tests. The CI bot's app token is generated after validation,
  immediately before creating or updating the PR, so CI runs on the update
- **Failures**: a failed scheduled run opens or comments on the issue titled
  "Weekly dependency update failed", linking to the run. Close the issue after
  a successful update; a later failure opens a new one
- **Dependabot** (`.github/dependabot.yml`) owns the GitHub Actions pins (one
  grouped weekly PR) and raises security-fix PRs for Python packages; it does
  not open version-update PRs for Python packages

#### `deid-edition-check.yml`

Checks whether NEMA has published a new edition of the DICOM standard, or
whether its current edition would change the de-identification tables
generated from the pinned edition, including the paragraphs of PS3.15 Annex E
that the requirements register records, as the
[de-identification design](deidentification-design.md) requires. Each table
names its edition in its attribution, so a new edition needs the tables
regenerated even when no row changes.

- **Schedule**: Monthly (the 3rd), or manually
- **Steps**: installs the project with the `user` extra and runs
  `pymedphys dev deid-tables --check-current`, which downloads the pinned
  pages from NEMA's `current/` directory and compares the tables generated from
  them with the committed ones, without writing them. It reports a change
  when the pages name an edition other than the pinned one, or a table would
  change. Its check job can only read the repository
- **Failures**: when the pages name a new edition, a table would change, a
  page cannot be fetched, a table cannot be generated from the pages (as also happens when the pin's named
  corrections or its list of IODs with Functional Group Macros no longer match
  a new edition), or the check stops without a result, a separate job, the only one that can
  write issues and which runs no repository code, opens or comments on the
  issue titled "DICOM edition check: the de-identification tables need
  attention" with the check's report and a link to the run. Regenerate the
  tables as
  [Regenerate the DICOM tables for a new edition](deidentification-dicom-tables.md)
  describes, and close the issue once the pin has moved; a later finding opens
  a new one

#### `tg263-edition-check.yml`

Checks whether AAPM has published a TG-263 Structure Spreadsheet other than
the edition that PyMedPhys pins and downloads as the default vocabulary for
cleaning ROI names.

- **Schedule**: Monthly (the 4th), or manually
- **Steps**: installs the project with the `user` extra and runs
  `pymedphys dev tg263-check`, which lists the downloads (spreadsheets and
  archives) that AAPM's Radiation Oncology Nomenclature Resource Page links to,
  compares them with the pinned edition and the reviewed downloads in
  `REVIEWED`, and downloads the pinned spreadsheet to compare its SHA-256 with
  the pin. An edition published only on another page is not seen. Its check
  job can only read the repository
- **Failures**: when the page links to a download not yet reviewed, no longer
  links to the pinned spreadsheet, or the pinned file has changed or is gone,
  or the page or the file cannot be fetched, the page links to no download, or
  the check stops without a result, a separate job, the only one that can write
  issues and which runs no repository code, opens or comments on the issue
  titled "TG-263 edition check: the pinned spreadsheet needs attention" with
  the check's report and a link to the run. Once each new download is
  reviewed, the pin moved or the download added to `REVIEWED`, close the issue;
  a later finding opens a new one

#### `tcia-edition-check.yml`

Checks the TCIA Private Tag Dictionary that PyMedPhys ships for the Retain
Safe Private Option against TCIA's original.

- **Triggers**: monthly (the 5th), manually, and on ready pull requests that
  change the dictionary in `lib/pymedphys/_dicom/deidentify/_tcia/`, its
  loader, the check, the downloader, or this workflow, or that carry the
  `check-upstream` label. Merge groups do not run it, so TCIA's availability
  cannot block them
- **Steps**: installs the project with the `user` extra and runs
  `pymedphys dev tcia-check`, which downloads the file at the pinned URL and
  compares its length and SHA-256, and the shipped copy's, with `PIN` in
  `tcia_private_tags.py`, and lists the editions that TCIA's page links to and
  whether it still links to the CC BY 3.0 licence that the shipped notice
  relies on. Its check job can only read the repository
- **Failures**: on a pull request, the check job fails. The result is
  advisory: the workflow is not a required check, because TCIA's site does
  not always answer GitHub's runners, so a reviewer of a change to the
  dictionary reads the result rather than the merge queue enforcing it. On a
  scheduled or manual run, when the shipped copy or the pinned file differs from the pin,
  the page links to an edition not yet reviewed, or no longer links to the
  pinned file or the licence, or the page or the file cannot be fetched, the
  page links to no edition, or the check stops without a result, a separate
  job, the only one that can write issues and which runs no repository code,
  opens or comments on the issue titled "TCIA edition check: the Private Tag
  Dictionary needs attention" with the check's report and a link to the run.
  Once each new edition is reviewed, the pin moved or the edition added to
  `REVIEWED` in `lib/pymedphys/_dev/tcia_edition_check.py`, close the issue; a
  later finding opens a new one

#### `clean-graphics-check.yml`

Runs the Clean Graphics Option on fourteen public instances, and counts what it does: six softcopy Presentation States of the iHEALTH 0.55 T cardiac and knee MRI of consented volunteers on Zenodo (CC BY 4.0), four of them with Graphic Annotation Sequences that hold text and graphic objects, and two without annotations, whose overlay groups hold only Overlay Activation Layer (60xx,1001), which places no overlay in them; four RT Images of the BRAVEHeart trial's patients in the University of Sydney's research data store (CC BY 4.0), each with four curve groups; three PET images of the ACRIN-FLT-Breast trial's patients in NCI's Imaging Data Commons (CC BY 3.0), each with an overlay group that holds Overlay Data; and dcm4che's test pattern `ovly_p01.dcm`, a Secondary Capture of no patient, read at a pinned commit of dcm4che's repository (MPL 1.1, GPL 2.0 or later, or LGPL 2.1 or later), with two overlays in unused bits of Pixel Data. MIDI-B's instances hold no graphics, so this is the option's own public check.

- **Triggers**: manually only
- **Steps**: installs the project with the `user` and `text-detection` extras and runs `python -m pymedphys._dicom.deidentify.clean_graphics_check check` through `.github/scripts/run_redacted.py`. The command reads each archive's instances over HTTP ranges, refuses an archive unless its size and central directory are those that `text_evaluation_archives` pins, and an instance unless its CRC-32, SHA-256, and SOP Class are those that the check pins, and reads each other instance whole from IDC's public bucket or from GitHub, refusing it unless its size, SHA-256, and SOP Class are those that the check pins. It runs each under Modified Dates, alone and with Clean Graphics, with reviewed annotations lists built from its own annotations where it has any, and the test pattern also with Clean Graphics and Clean Pixel Data, whose text detector downloads its pinned model, and fails unless every expectation is met. Its job can only read the repository
- **Results**: the job summary shows `clean-graphics-check.md`, and the `clean-graphics-check-results` artefact, kept for 90 days, holds it with `clean-graphics-check.json` and `commit.txt`. They hold only counts, codes, tag numbers, digests, versions, the text detector's method, and the data sets' public identifiers. All the instances but the test pattern are of real people, so every instance is held in memory only and never written, cached, or uploaded, and nothing else read from them leaves the runner

Both Clean Graphics and Text Detector Evaluation refuse a Zenodo record
catalogue larger than 4 MiB, even if it lists the expected ZIP. They
discard redirect bodies and check each range response against its requested
length, reading at most one extra byte. If a run stops at a catalogue or
range check, verify the record size and the server's range support before
retrying. Leave the archive pins in place.

#### `face-validation.yml`

Checks the face block that the de-identification engine finds in head CT, and
the air that it writes there, under the Clean Recognizable Visual Features
Option, against the eye and organ masks of the HaN-Seg data set (see
[Check the face block against HaN-Seg](deidentification-face-validation.md)).

- **Triggers**: manually only
- **Steps**: installs the project with the `user` extra, downloads HaN-Seg
  version 1.0 from Zenodo, checks its size and MD5 against the record's, and
  runs `python -m pymedphys._dicom.deidentify.face_validation_command hanseg`
  through `.github/scripts/run_redacted.py`, which reports a crash by its type
  and code locations alone. The command's standard output and standard error
  stay in files on the runner. Its job can only read the repository
- **Results**: the job summary shows `face-validation.md`, and the
  `face-validation-results` artefact, kept for 90 days, holds it with
  `face-validation.json` and `commit.txt`. They hold only counts, codes,
  digests, versions, and the engine's settings. HaN-Seg's images are of real
  patients, so the data set is never cached or uploaded, and nothing else read
  from it leaves the runner

#### `face-validation-visible-human.yml`

Checks the face block finder and CT defacing of the Clean Recognizable Visual
Features Option on the NLM Visible Human Project's CT, from NCI Imaging Data
Commons (see
[Check the face block against HaN-Seg](deidentification-face-validation.md)).
Courtesy of the U.S. National Library of Medicine.

- **Triggers**: manually only
- **Steps**: installs the project with the `user` extra, downloads the
  collection's 11 CT series from IDC's public bucket with
  `.github/scripts/fetch_idc_series.py`, and runs
  `python -m pymedphys._dicom.deidentify.face_validation_command visible-human`,
  which refuses the set unless each series' file count and digest are those
  that the check pins. Each listing page may contain up to 8 MiB of XML.
  The downloader checks all filenames before it downloads any files of
  that series. Use a fresh output directory after a failed attempt.
  Its job can only read the repository
- **Results**: the job summary shows `face-validation-vhp.md`, and the
  `face-validation-vhp-results` artefact, kept for 90 days, holds it with
  `face-validation-vhp.json`, `commit.txt`, and renders of each head.
  The series themselves are never cached or uploaded

#### `face-validation-keating.yml`

Checks the face block finder and CT defacing of the Clean Recognizable Visual
Features Option on Steven Keating's cranial CT, which he released on Zenodo
under CC0 1.0 with his approval (see
[Check the face block against HaN-Seg](deidentification-face-validation.md)).

- **Triggers**: manually only
- **Steps**: installs the project with the `user` extra, downloads the
  record's ZIP file from Zenodo, checks its size and MD5 against the
  record's, and runs
  `python -m pymedphys._dicom.deidentify.face_validation_command keating`,
  which refuses the file unless its SHA-256 and each axial series' file count
  and digest are those that the check pins. Its job can only read the
  repository
- **Results**: the job summary shows `face-validation-keating.md`, and the
  `face-validation-keating-results` artefact, kept for 90 days, holds it with
  `face-validation-keating.json`, `commit.txt`, and renders of each series.
  The ZIP file itself is never cached or uploaded

#### `face-validation-pddca.yml`

Checks the face block and the air written there against the optic nerve and
organ masks of the PDDCA 1.4.1 data set, re-hosted on Zenodo in three parts
(see
[Check the face block against HaN-Seg](deidentification-face-validation.md)).

- **Triggers**: manually only
- **Steps**: installs the project with the `user` extra, downloads the three
  ZIP files from Zenodo, checks each one's size and MD5 against its record's,
  and runs
  `python -m pymedphys._dicom.deidentify.face_validation_command pddca`
  through `.github/scripts/run_redacted.py`, as `face-validation.yml` runs
  the HaN-Seg check; the command also checks each file's SHA-256. Its job can
  only read the repository
- **Results**: the job summary shows `face-validation.md`, and the
  `face-validation-pddca-results` artefact, kept for 90 days, holds it with
  `face-validation.json` and `commit.txt`. They hold only counts, codes,
  digests, versions, and the engine's settings. PDDCA's images are of real
  patients, so the data set is never cached or uploaded, and nothing else read
  from it leaves the runner

#### `parametric-map-check-idc.yml`

Runs the Clean Pixel Data and Clean Recognizable Visual Features Options on
the 691 floating-point Parametric Maps of the `tcga_gbm360` analysis results
in NCI's Imaging Data Commons (collection TCGA-GBM, CC BY 4.0), and counts
what each does.

- **Triggers**: manually only
- **Steps**: installs the project with the `user` and `text-detection`
  extras and the pinned pyarrow and s5cmd of
  `.github/text-evaluation/requirements.txt`, downloads the pinned wheel of
  idc-index-data and checks its SHA-256, runs
  `python -m pymedphys._dicom.deidentify.parametric_map_check select`, which
  refuses the index unless its Parametric Maps are those 691 under that
  licence and DOI, downloads them from IDC's public bucket with s5cmd, and
  runs `python -m pymedphys._dicom.deidentify.parametric_map_check check`,
  which refuses them unless the SHA-256 of their files' SHA-256s is the one
  it pins, both through `.github/scripts/run_redacted.py`. Its job can only
  read the repository
- **Results**: the job summary shows `parametric-map-check.md`, and the
  `parametric-map-check-idc-results` artefact, kept for 90 days, holds it
  with `parametric-map-check.json` and `commit.txt`. They hold only counts,
  codes, digests, versions, the text finder's method, and the data set's
  public identifiers. The maps are of real patients, so they are never
  cached or uploaded, and nothing else read from them leaves the runner

#### `pixel-text-validation.yml`

Counts the regions that the text detector of the Clean Pixel Data Option finds
in the slices of the HaN-Seg data set's CT and MR volumes, which hold no
burned-in text, so that each region is one that a run would black out in error
(see
[Check the text detector against HaN-Seg](deidentification-pixel-text-validation.md)).

- **Triggers**: manually only
- **Steps**: one job for each image, `CT` and `MR_T1`, side by side, each with
  almost the six hours that a hosted runner allows. Each installs the project
  with the `user` and `text-detection` extras, downloads HaN-Seg version 1.0
  from Zenodo, checks its size and MD5 against the record's, and runs
  `python -m pymedphys._dicom.deidentify.pixel_text_validation_command hanseg`
  with a worker process for each CPU through `.github/scripts/run_redacted.py`,
  which reports a crash by its type and code locations alone. The command's
  standard output and standard error stay in files on the runner. Its jobs can
  only read the repository
- **Results**: each job's summary shows `pixel-text-validation.md`, and its
  `pixel-text-validation-results-<image>` artefact, kept for 90 days, holds it
  with `pixel-text-validation.json` and `commit.txt`. They hold only counts,
  codes, digests, versions, and the detector's method. As for the face block
  check, the data set is never cached or uploaded, and nothing else read from
  it leaves the runner

#### `text-detection-model-pins.yml`

Checks that a GitHub-hosted runner can download each pinned text detection
model, today's and each candidate for the text detector's evaluation, and that
each file has its pinned SHA-256.

- **Triggers**: manually only
- **Steps**: one job, which installs the project with the `user` extra and
  runs `python -m pymedphys._dicom.deidentify.text_evaluation_model_pins`. It
  downloads each pin's file into memory, never to disk, checks its SHA-256
  and, for a model inside a wheel, the model's, and runs nothing it
  downloads. Its job can only read the repository and holds no secret
- **Results**: the job's summary shows a table of each pin's URL, host, size
  in bytes, and hash result, `unreachable` with only the kind of failure where
  a download fails. The job fails unless every pin matches

#### `text-detector-evaluation.yml`

Measures the text detector of the Clean Pixel Data Option, or a candidate
model, on openly licensed series of real patients in NCI's Imaging Data
Commons, among them the seven collections that D-056 takes from TCIA, and on
folders of pinned archives on Zenodo and in the University of Sydney's data
store, with synthetic text burned into copies of their frames in memory; and
reports the synthetic phantoms and IDC's allow-listed phantom collections in
full, with crops.

- **Triggers**: manually only, with the jobs to run (`all`, `patients`, or
  `phantoms`), the model, today's settings or its publishers', for a tuning
  run a detector variant and a post-processing grid named in
  `text_evaluation_search`, the part of the split, and the most series or
  folders from one collection and in all for each source; runs of different
  models, variants, and grids run side by side
- **Steps**: two jobs, each of which installs the project with the `user`
  and `text-detection` extras, then pyarrow, OpenCV, and s5cmd from
  `.github/text-evaluation/requirements.txt` with `--require-hashes
  --no-deps`; none is a dependency of PyMedPhys. Each downloads the pinned
  wheel of idc-index-data, checks its SHA-256, selects series from IDC's
  index, downloads them from IDC's public buckets with s5cmd, and runs
  `python -m pymedphys._dicom.deidentify.text_evaluation_command` through
  `.github/scripts/run_redacted.py`, with its standard output and error, and
  s5cmd's, in files on the runner. The patients' job selects by the vetted
  collections, licences, and image modalities, fetches the archive folders,
  measures them all as received and as converted to Legacy Converted
  Enhanced images, and, at a model's publishers' settings, counts what
  OpenCV's resize alone changes. The phantoms' job selects IDC's phantom
  collections alone and runs `phantom-report`, which refuses any other
  collection. Each job can only read the repository and holds no secret
- **Results**: each job's summary shows its counts-only summary. The
  `text-detector-evaluation-patients` artefact, kept for 90 days, holds it
  with the per-case report of each IDC series by its public identifiers,
  licence, and DOI, the assessment against the chosen criteria, the
  selection's and the archives' counts by collection, and `commit.txt`; no
  image, crop, or pixel value of a patient is written, and the series are
  never cached or uploaded. The `text-detector-evaluation-phantoms`
  artefact, kept for 90 days, holds the phantoms' summary, each case's full
  report with PNG previews under `phantoms/`, its index and
  `ATTRIBUTION.md`, the selection's counts, and `commit.txt`

### Benchmark output

Run the benchmark wrapper in a private directory and keep standard error
private. With `--private-stdout`, `run_redacted.py` applies mode `0600` to
new and reused files on POSIX. On Windows, restrict access to the directory.
Where the system supports `O_NOFOLLOW`, the output file cannot be a
symbolic link. A refusal containing text produces a fixed notice and status
1. Diagnose it locally without posting the private files.

This also applies while the module loads. An unexpected failure during
import or execution returns 2. The public report lists exception types
and code locations, omits messages and local values, and stops at a
repeated exception. The wrapper cannot remove output a library has
already written. Use `--private-stdout` whenever that output might
contain sensitive details.

### AI Assistance

#### `claude.yml`
Claude Code integration for automated code assistance.

A mention of `@claude` can start the job on an issue being opened or
assigned, a new issue or review comment, or a submitted review. The author
of the issue, comment, or review must have the GitHub association `OWNER`,
`MEMBER`, or `COLLABORATOR`. On assignment this is the original issue
author, who can differ from the person assigning it. The pinned action
separately checks that the human triggering the workflow has write or
admin access before starting a session. A maintainer can make a request
in a new comment on an outside contributor's issue.

- **Capabilities**: Code review, issue analysis, and commits to a branch with a link to open the pull request; it cannot change `.github/workflows/`
- **Tools**: The action's defaults: file operations in the workspace, and git commits and pushes through the action's wrapper. It does not run tests or other repository code; CI tests the commits it pushes

## Composite Actions

### `actions/setup-project/action.yml`
Standardised project setup for all workflows.

- **Features**:
  - Python setup with configurable version
  - uv package manager with caches separated by extras and dependency groups
    (jobs that install neither use their job ID), so a small tool cache cannot claim the dependency cache
    needed by scientific jobs. setup-uv's own key adds the OS and the full
    Python version
  - PyMedPhys data caching, through `actions/cache-data`, only for jobs that
    consume data
  - Dependency installation with the requested extras and dependency groups,
    always without the default `dev` group, which holds every extra and tool.
    After successful installation it sets `UV_NO_SYNC=1` and
    `UV_NO_DEFAULT_GROUPS=1` for the rest of the job. Commands reuse that frozen
    environment; `uv run --with` still applies dependency-version overlays
  - Tool-only setup for jobs that do not need an installed project

### `actions/cache-data/action.yml`

Restores and saves the PyMedPhys data cache. Keys are per job, per `name`, and
per manifest, and never restore across a change to `hashes.json`. `setup-project`
passes its extras as the `name`, so the combinations of one matrix that install
different extras, such as the narrow-extras job's, each keep the files they
read. An exact hit saves nothing, so with a shared key every combination but
the first to save would download its files on each run. The key hashes
`lib/pymedphys/_data/hashes.json` by its exact path: the step runs after
`uv sync`, so a `**` pattern would walk the whole virtual environment and also
match pydicom's own `hashes.json`. Jobs that decide later whether they need
data, such as `deps.yml`, use it directly.

## PR Workflow

For a typical pull request:

```
Always:
├── changes          # Selection, summary and workflow-contract regression tests
├── pre-commit       # All configured hooks
├── CI Summary       # Requires every selected CI job to succeed
└── Security Summary # Requires every selected scan to succeed

Selected from the complete merge diff and labels:
├── lint / type-check / unit-tests
├── script-tests / integration-tests / mosaiq-db-tests
├── docs-check
└── dependency-audit / python-security / workflow-audit
```

## Merge Queue Workflow

An approved PR with passing ordinary checks and resolved review conversations
can enter the merge queue without first merging the latest `main` into its
branch. Contributors should normally add it to the queue instead of updating
the branch solely because another PR landed.

GitHub builds a prospective integrated state against the current `main` and
earlier queued PRs, then starts `ci.yml` and `security.yml` on `merge_group`.
The selector uses the quick Ubuntu/Python 3.14 unit matrix and enables every
other check, including integration and database tests, the documentation build,
and all security scans, except the dependency corpus, which "The dependency
corpus" above describes, and the Windows and macOS tooling tests. Those test
only `.github/scripts`, which the PRs that change it test on both platforms
before they merge, and a shortage of macOS runners on 23 Nov 2026 dropped a
merge group whose macOS job never got a runner; Ubuntu's tooling tests still
run in every merge group. The nightly run on `main` and releases run the full
12-environment unit matrix and the Windows and macOS tooling tests. Platform failures first discovered on main can be
reverted or corrected there; the maintainers accept that cost to avoid
running the full matrix before each merge and to keep it from delaying the
merges after it.
`CI Summary` and `Security Summary` must pass on that state before it merges.
The queue may test up to three prospective states concurrently and merges PRs
individually with merge commits.

A merge group skips the `changes` job of both workflows. The selector would
choose every check, with the quick unit matrix, whatever the group changes, so
each selected job runs on the `merge_group` event instead and the summaries,
given `--merge-group-runs-every-check`, require `changes` to be skipped and
every other job to succeed. This matters when runners are scarce: the
repository's account runs at most 20 jobs at once, a job that waits for
another joins the back of the runner queue when it is ready, and on 22 Nov
2026 the selector alone waited about an hour for a runner in each merge group.
A merge group's CI run therefore has three stages that each wait for runners
(the checks with pre-commit, the combined reports of the unit-test parts, and
`CI Summary`) and its security scan two (the scans, and `Security Summary`).

When the queue drops a group, because a group ahead of it failed or timed out
or its pull request left the queue, it deletes the group's
`gh-readonly-queue/` branch and builds the groups behind it again. The dropped
group's runs carry on, since each group's ref is its own concurrency group and
GitHub does not cancel them. `merge-queue-cleanup.yml` runs for each new merge
group, hourly, and on demand, and cancels every queued or in-progress
`ci.yml` and `security.yml` run of a merge group whose branch no longer
exists. Its one job holds `actions: write`, which no other workflow has. It
keeps any run whose branch lookup fails, and cancels nothing if it cannot see
`main`. Only the initial API request carries the cleanup credential. If a
redirect needs authentication, check the configured endpoint.

## Main Branch Workflow

A push to `main` starts no CI run. The merge queue updates `main` to the very
commit its merge group tested, so a run on push would repeat every check of
that run except the full unit-test matrix. Each merge used to start such a
run, with the full matrix, and its jobs took runners ahead of the next merge
group, which then reached the queue's two-hour limit for its checks. The
security scan still runs on each push to `main`.

Instead, `ci.yml` runs on the latest commit of `main` every night at 15:37 UTC
(02:37 in Sydney during daylight saving), whether or not `main` changed, so
changes to runner images and other outside inputs also show in the next
nightly run. GitHub can start a scheduled run late when Actions is busy, and
can drop it under heavy load, so the schedule is a nightly target rather than
a deadline; start a manual run when a result is needed sooner. Each nightly
run starts:

```
Every job of ci.yml, including:
├── unit-tests         # Full matrix (all OS + Python versions)
├── integration-tests  # All extended tests
├── mosaiq-db-tests    # Database tests
└── docs-check         # Documentation build
```

A failure opens or comments on the issue titled "CI failed on main". To run the
same checks at another time, start the CI workflow manually from the
**Actions** tab, on `main` or on any branch; a run on another branch reports
no issue. A running nightly or manual run is never cancelled by a later one:
the later run waits. GitHub keeps only the newest waiting run in a
concurrency group, though, so a third run on the same branch replaces the one
already waiting. Merge groups test the quick unit matrix, so a platform
failure can reach `main` and show first in the next nightly run; correct or
revert it there.

## Required Secrets

| Secret | Description | Used By |
|--------|-------------|---------|
| `ANTHROPIC_API_KEY` | Claude AI API access | claude.yml |
| `GITHUB_TOKEN` | GitHub API access (automatic) | All workflows |
| `PYMEDPHYS_CI_BOT_ID` | Bot app ID for auto-commits and update PRs | pre-commit.yml (optional), deps.yml |
| `PYMEDPHYS_CI_BOT_TOKEN` | Bot private key | pre-commit.yml (optional), deps.yml |

## Environments

| Environment | Purpose | Required setup |
|-------------|---------|----------------|
| `pypi` | Publishing releases | Configure trusted publishing, release approvers, and the allowed `v*` tag refs |

Environment protection is configured in GitHub Settings, not by the workflow's
`environment` field. Create and verify the environment before releasing;
referencing an absent environment can create it without protection rules.
The trusted publisher registered with PyPI must match this repository,
`release.yml`, and the environment name; the
[release guide](release-guide.md) lists the settings.

## Read the Docs

Read the Docs builds and hosts
[docs.pymedphys.com](https://docs.pymedphys.com/), outside GitHub Actions. It
reads `.readthedocs.yml`, which installs the same locked environment as the
`Documentation` workflow, with `uv sync` from `uv.lock` (the project and the
`docs` dependency group). Read the Docs does not pass `--no-default-groups`, so
it also installs the default `dev` group, which holds every extra and tool,
unless `UV_NO_DEFAULT_GROUPS=1` is set in the project's Read the Docs settings, runs `pymedphys dev docs --prep`,
and fails on Sphinx warnings. Automation rules in the Read the Docs dashboard,
not this repository, decide which pushes and pull requests it builds:

| Event | GitHub Actions | Read the Docs |
|-------|----------------|---------------|
| Pull request | `docs-check` when selected, with the `docs-html` artefact | No build |
| Pull request labelled `rtd-preview` | The same | A hosted preview of each new commit |
| Push to `main` | No documentation build | Builds and publishes `latest` |
| Other branches and tags | No documentation build | Builds active versions |

A Read the Docs status on a pull request is informational and never a
required check. Without the rules below, Read the Docs builds every pull
request, and each build waits for and occupies one of the project's
concurrent build slots. The rules decide before a build exists, so an
unlabelled pull request never enters the queue. Filtering inside the build,
such as a `build.jobs` command that exits with code 183 to cancel it, runs
only once the build has been queued and started, so do not use it to limit
pull request builds.

### Dashboard configuration

A maintainer of the Read the Docs project sets this up once:

1. Connect the project to `pymedphys/pymedphys` through the Read the Docs
   GitHub App. Rules can filter on pull request labels only through it; with
   the older webhook integration, every pull request builds regardless of the
   rules.
2. Under **Settings**, **Pull request builds**, keep **Build pull requests for
   this project** enabled.
3. Under **Settings**, **Automation rules**, add these two rules. Set
   **Version predefined match pattern** to **Any version** and **Action** to
   **Trigger build for version** in both, and leave every field not listed
   here empty:

   | Description | Version types | Webhook labels match pattern |
   |-------------|---------------|------------------------------|
   | Build branches and tags | Branch, Tag | (empty) |
   | Build labelled pull request previews | Pull request | `^rtd-preview$` |

4. Create the `rtd-preview` label in the GitHub repository.

Read the Docs documents that once any rule with this action is enabled, only
events a rule matches trigger builds, so the first rule keeps `main` and tag
builds. It builds only active versions, as Read the Docs does without rules.
Keep its version pattern at **Any version**: rules match the Read the Docs
version name, and the version that tracks `main` is named `latest`, so a
custom pattern such as `^main$` would stop publishing it. Keep the label pattern off the first
rule: pushes carry no labels, so a label pattern there would stop every
branch and tag build. The label pattern is a regular expression that may
match anywhere in a label's name, so keep both anchors.

To confirm the setup, check that a pull request without the label adds
nothing to the project's build list and gets no Read the Docs status, and
that the next merge to `main` builds `latest`.

If the project cannot use the GitHub App, disable **Build pull requests for
this project** instead; hosted previews are then unavailable.

### Requesting a hosted preview

Anyone who can label pull requests (triage access or above) can request a
preview:

1. Add the `rtd-preview` label to the pull request.
2. Push a commit to the pull request. Read the Docs evaluates the rules only
   when a pull request is opened, reopened, or receives commits, so adding
   the label alone does not start a build.
3. Follow the Read the Docs status on the pull request to the preview.

While the label remains, every new commit builds a preview; remove it to
stop. Adding or removing any label also re-runs CI and the security workflow.

## Required checks and pull request reviews

### Why the summaries are required

The required GitHub Actions check names for `main` are **`CI Summary`** (from
`ci.yml`) and **`Security Summary`** (from `security.yml`). Select GitHub Actions
as their expected source in the `main-integrity` ruleset. The release workflow's
**`Release Summary`** shows whether a release completed; it is not a merge gate
and must not be required on pull requests.

| Required check | Checks it covers |
|----------------|------------------|
| `CI Summary` | Change-selection policy, pre-commit, and selected lint, type, unit, script, integration, database and documentation checks |
| `Security Summary` | Change selection and selected dependency, Python security, and workflow security audits |

These are executable gates, not just reports. Both use `if: always()` and
`.github/scripts/check_workflow_status.py` to inspect their dependencies. The policy and pre-commit
checks must succeed. A selected conditional check must also succeed; a skipped
conditional check is accepted only when its selection output explicitly says
`false`. Missing selection outputs, failures, cancellations, and unexpected skips
fail the summary. A pre-commit auto-fix must pass a fresh run on its new commit.

GitHub can accept a skipped individual job as a successful required check. The
summaries close that gap and apply one consistent policy to conditional tests.
They also provide stable required-check names when the OS/Python matrix or
internal job names change. Requiring every constituent check separately does not
add test coverage and can leave outdated names blocking otherwise valid PRs.
See [GitHub's required-check troubleshooting guide](https://docs.github.com/en/pull-requests/how-tos/merge-and-close-pull-requests/troubleshooting-required-status-checks).

### Seeing every constituent check

Making only the summaries required does **not** hide, combine, or stop the other
jobs. Expand the checks list in the PR's merge section to see individual results,
including non-required checks. GitHub controls how that list is grouped or
collapsed; the PR's **Checks** tab also lets you inspect each workflow and job.
Open a check's details for its logs. The CI and security workflow run summaries
include a table showing which checks were required for that run and their result.

A skipped integration or database job can be expected on a small PR. The summary
explains whether it was selected. The `full-test` and `database` labels below
request broader coverage and trigger another CI run.

### What a successful summary means

- Ordinary PRs use Ubuntu and Python 3.14 when unit tests are selected. The
  full OS/Python matrix runs nightly on `main`, on manual runs, on releases
  and on `full-test` PRs. Merge groups use the quick unit matrix, without the
  dependency corpus, and run every integration and database check but the
  Windows and macOS tooling tests. Integration tests also run on PRs that
  change their inputs. A green merge-group summary therefore establishes the
  selected unit suite on Ubuntu/Python 3.14; the nightly run on `main`
  supplies the comprehensive platform validation.
- Pyright is blocking. MyPy remains optional through `continue-on-error`.
- Dependency vulnerabilities are advisory on PRs, pushes and merge groups.
  Requiring either `Dependency Audit` or `Security Summary` does not turn
  pip-audit findings into a blocking policy; scheduled/manual scans handle them
  as described above.
- Bandit and zizmor findings at the configured threshold are blocking when
  selected. Documentation builds are blocking when selected; external link
  failures remain advisory if the link checker produces its report.

### The two main-branch rulesets

| Ruleset | Policy | Bypass |
|---------|--------|--------|
| `main-integrity` | Require `CI Summary` and `Security Summary` on the prospective merge, use the merge queue instead of requiring PR branches to contain the latest `main`, block force pushes and branch deletion | None, including admins |
| `main-reviews` | Require a PR, one approval by an eligible reviewer, and resolution of review conversations | Repository admins, for pull requests only |

Contributors with Write access may queue a PR once its PR checks and review
requirements pass. GitHub merges it after the merge-group checks pass. Review is
encouraged for admin-authored PRs too, but an admin may explicitly bypass the
review ruleset. GitHub grants bypass to the person merging, regardless of the
PR author. The bypass does not waive the separate CI ruleset or the scientific evidence
check that the contributor guide requires for some changes, and it does not
permit direct pushes to main.

By maintainer choice, **Dismiss stale approvals when new commits are pushed**
and **Require approval of the most recent reviewable push** remain **off**.
An approval can therefore remain valid after later commits; authors should
request another review for substantive changes. Required checks still need to
pass for the current PR commit and the prospective queued merge. Code Owner
approval is not required. Keep the additional-approval setting for unattributed
Copilot PRs enabled.

### Maintaining the gates

1. Add each new blocking job to the appropriate summary's `needs`. The helper
   cannot inspect jobs omitted from that list. Existing dependencies are
   required to succeed unless explicitly configured as conditional.
2. For a conditional job, use the same selection output for the job's `if` and
   the summary's `--conditional JOB=OUTPUT` argument. Add regression coverage
   when changing the selection policy.
3. Keep each required check name unique across workflows. `CI Summary` is the
   displayed CI check name; `summary` remains its internal YAML job ID.
4. If renaming a required check, first produce the new check on the change PR,
   then replace the old required context in GitHub Settings before merging.
   Update older PRs to use the new workflow. Never remove all required gates
   just to merge a naming change.
5. Run `python -m unittest discover -s .github/scripts -p 'test_*.py'` after
   changing the summary policy, then verify the PR's CI and security results.

Remove obsolete standalone requirements, such as the former Actionlint check;
actionlint now runs through pre-commit. Do not add required checks for advisory
review bots or for workflows that do not run on every PR.

Historical branches are managed separately from main. The `legacy-read-only`
ruleset freezes `master`, the existing `0.6.x` through `0.39.x` branches, and
`revert-1460-0.36.x` using explicit targets and no bypass. It prevents updates,
force pushes, and deletion. To resume maintenance, deliberately remove the
specific branch from that ruleset and configure working branch-specific CI and
review requirements first. Do not apply main's check names to an old branch
whose workflows do not emit them. Publishing branches such as `docs` and
`streamlit-app-staging` need a separate deployment review before retirement.

## Labels for Manual Triggers

- `full-test` - Run the full unit-test matrix, slow integration tests, and database tests on a PR
- `database` - Force database tests to run
- `rtd-preview` - Build a Read the Docs preview of each later commit on a PR. Read the Docs reads this label, not GitHub Actions; see "Read the Docs" above


## Testing Workflows Locally

Prefer the local commands below for reproducing individual checks.
[act](https://nektosact.com/) can help investigate Linux jobs, but it does not
reproduce GitHub-hosted Windows/macOS runners, repository permissions, secrets,
or environment approvals. A local run does not replace GitHub CI.

```bash
# Install act
brew install act  # or appropriate for your OS

# Test CI workflow
act push -W .github/workflows/ci.yml

# Test PR workflow
act pull_request -W .github/workflows/ci.yml
```

### Local Development Commands

```bash
# Install with dev dependencies
uv sync --python 3.14 --locked

# Run all pre-commit hooks
uv run pre-commit run --all-files

# Run specific checks matching CI
uv run ruff check
uv run ruff format --check
uv run pyright
uv run pyright --project .github/scripts
uv run pymedphys dev lint
uv run pymedphys dev tests -m "not slow"

# Run only the slow tests locally
uv run pymedphys dev tests --slow

# Run the default tests plus the slow tests
uv run pymedphys dev tests --include-slow

# Build docs locally
uv run pymedphys dev docs
```


## Security Considerations

- **Never commit secrets**: Use GitHub Secrets
- **Review permissions**: Minimum required for each job; write permissions
  belong at the job level, never at the workflow level
- **Dependabot**: `.github/dependabot.yml` keeps the action pins current and
  raises security-fix PRs for Python packages
- **Audit third-party actions**: Pin to commit SHAs with the exact upstream tag
  name as the comment (`# v6.0.2`, never `# 6.0.2`); zizmor resolves the
  comment as a ref and fails when it does not exist or points elsewhere
- **Keep zizmor clean**: Pass inputs, matrix values, and step outputs to `run:`
  blocks through `env:`, set `persist-credentials: false` on checkouts that do
  not push, and pin every action to a commit SHA. The pre-commit hook cannot
  run the online audits, so confirm a pin's tag with
  `git ls-remote --tags https://github.com/<owner>/<repo> | grep <sha>`
- **Rotate keys periodically**: Especially API keys
- **Review security alerts**: Weekly scan results
- **Limit workflow triggers**: Avoid `pull_request_target` misuse


## Version Compatibility

- **Python**: 3.12, 3.13, 3.14 (all in the full unit-test matrix; 3.14 runs the quick matrix and every other job except the NumPy and pandas minimum-version check, which uses 3.12; 3.12 reaches end of life in October 2028)
- **uv**: 0.13.4, pinned in CI (`setup-uv`) and in the pre-commit `uv-lock` hook
- **GitHub Actions**: Latest Ubuntu, Windows, and macOS runner images
- **SQL Server**: 2022 Latest (for Mosaiq tests)
