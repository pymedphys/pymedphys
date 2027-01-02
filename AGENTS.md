# AGENTS.md

Guidance for every coding agent working in this repository. Follow it, and
the [contributor language policy](CONTRIBUTING.md#language), for every change.
Code, tests, and documentation that handle coordinates, array dimensions, or
grids also follow [Coordinates, dimensions, and grids](#coordinates-dimensions-and-grids).

## Development Commands

### Setup and Installation

```bash
# Install with uv (required for development)
uv sync --python 3.14 --locked

# Install pre-commit hooks
uv run -- pre-commit install

# Install for user use only
python -m pip install "pymedphys[user]"
```

### Testing

```bash
# Run default tests (slow/database selection has separate options)
uv run -- pymedphys dev tests

# Run specific test file or directory (relative to lib/pymedphys or the cwd)
uv run -- pymedphys dev tests tests/path/to/test.py

# Run with specific pytest options
uv run -- pymedphys dev tests -v -s -k "test_name"

# Add the slow tests to the default selection, or run only the slow tests
uv run -- pymedphys dev tests --include-slow
uv run -- pymedphys dev tests --slow

# Run tests in parallel, one worker per CPU (pytest-xdist)
uv run -- pymedphys dev tests --slow -n auto

# Run doctests
uv run -- pymedphys dev doctests
```

### Code Quality

```bash
# Run linting with ruff (automatically fixes issues)
uv run -- ruff check --fix .
uv run -- ruff format .

# Run type checking with pyright: the package, then the CI scripts, which
# are a project of their own because pyright skips dot-directories
uv run -- pyright
uv run -- pyright --project .github/scripts

# Run pre-commit on all files
uv run -- pre-commit run --all-files

# Check imports are clean
uv run -- pymedphys dev imports
```

### Documentation

```bash
# Build documentation
uv run -- pymedphys dev docs

# The docs use Jupyter Book and are located in lib/pymedphys/docs/
```

Documentation notebooks must use declared, locked dependencies rather than
installing packages while running. Add documentation dependencies to the
`docs` dependency group and regenerate `uv.lock`; CI and ReadTheDocs both
install the documentation environment from it.
Unexpected notebook errors and documentation build warnings fail the build.
An install cell kept for readers running a notebook elsewhere (for example on
Colab) must carry the `skip-execution` cell tag. Sphinx configuration is
generated into `lib/pymedphys/docs/conf.py` from `_config.yml`; the generated
file is gitignored, so edit `_config.yml`.

Write procedures as instructions with their success criteria. State each
fact once and link to it, prefer fixing a defect over documenting a workaround
for it, and keep incident history and evidence caveats on the pull request
rather than in the guide. Open a long procedure with a short checklist for
readers who already know it, and move one-time setup into an appendix.

Documents, decision logs, changelog entries, and pull request descriptions
describe the state being merged. Fold revisions made while a pull request is
open into the text; do not record them as superseded decisions, review logs,
or construction history.

Write changelog entries as informative release notes: state what changed, its effect, and what users should do, in declarative sentences. Do not phrase entries as answers to review questions or pre-empt objections ("is not limited to ...", "does not use ...", "has not been measured"); state the scope directly instead. When a fix changes results that earlier versions returned without an error, open the release section with a warning that says which inputs and functions were affected, by how much, and what to re-check, and also list the changed results and any changed return shapes or array order under (Potentially) breaking changes.

Use ordinary Markdown links in Markdown pages and notebook Markdown cells.
Follow the relative source-path and published-URL guidance in
[Writing portable links](lib/pymedphys/docs/contrib/info/docs-guide.rst#writing-portable-links).

Historical, site-specific deployment pages (for example the iCom listener,
tunnelling, and rsync how-tos) record what was done at the time. Do not
modernise, correct, or test their commands, versions, or links. Keep their text
as originally written, or at the latest as it stood before the September 2025
switch from Poetry to uv, and confine changes to a note marking the page as a
historical record.

## Architecture Overview

### Project Structure

PyMedPhys is a medical physics library organised as follows:

- **lib/pymedphys/**: Main library code
  - `_<module>/`: Private implementation modules (e.g., `_dicom/`, `_gamma/`, `_mosaiq/`)
  - `<module>.py`: Public API modules that expose the private implementations
  - `cli/`: Command-line interface implementations
  - `tests/`: Test suite organised by module
  - `_experimental/`: Experimental features not yet stable
  - `_streamlit/`: Streamlit web app components

### Project Maintainers

PyMedPhys is maintained by:

- SimonBiggs
- sjswerdloff
- Matthew-Jennings
- pchlap

Use this list wherever metadata needs the maintainers.

### Key Architectural Patterns

1. **Private/Public Module Pattern**: Implementation details are in `_module/` directories, with public APIs exposed through `module.py` files at the package root.

2. **Delivery Abstraction**: The `Delivery` class (`_base/delivery.py`) provides a unified interface for treatment delivery data from various sources (DICOM, TRF files, Mosaiq, Monaco).

3. **CLI Architecture**: The CLI is modular with subcommands defined in `cli/` subdirectory. Each major feature has its own CLI module (e.g., `dicom_cli`, `trf_cli`).

4. **Data Management**:
   - External data is managed through Zenodo with hashes stored in `_data/hashes.json`
   - The `_data` module provides utilities for downloading and caching external datasets

5. **Vendor-Specific Integrations**:
   - **Mosaiq**: SQL-based integration for Elekta's oncology information system
   - **Monaco**: Support for Elekta Monaco treatment planning system files
   - **Pinnacle**: DICOM export functionality for Philips Pinnacle
   - **iCOM**: Real-time treatment delivery monitoring for Elekta linacs

### Testing Strategy

- Unit tests are in `lib/pymedphys/tests/` mirroring the source structure
- Tests use pytest with fixtures defined in `conftest.py`
- `pymedphys dev tests` changes the working directory to `lib/pymedphys` before
  invoking pytest, so relative output paths (e.g. `--junitxml`) resolve there.
  Use absolute paths in CI. Test paths may be given relative to `lib/pymedphys`
  or to the caller's directory; the whole package is collected only when no
  path is given. Resolve positional paths after pytest parses its arguments;
  do not maintain a list of value-taking options, since plugins can add more.
  The `pymedphys._dev.pytest_paths` plugin does this in the controller and in
  every pytest-xdist worker, which parse the original arguments again.
- Tests marked `slow` (and `mosaiqdb`, `anthropic_key`, `dicom_validators`)
  are skipped by `conftest.py` unless requested. `--include-slow` (and
  `--include-mosaiqdb`, `--include-anthropic`, `--include-dicom-validators`)
  adds them to the default selection. `--slow` (and `--mosaiqdb`,
  `--anthropic`, `--dicom-validators`, `--pydicom`) runs only the tests with
  that marker; several of these select the union. `--all` runs everything.
  `pytest -m slow` alone selects the slow tests but still skips every one.
- CI runs the slow tests in parallel (`-n auto`), so keep every test
  independent of the others: no shared output paths or ordering assumptions.
  Processes that share the data cache take turns with each file, and with
  each archive from downloading or repairing it to extracting it, so
  concurrent `data_path` and `zip_data_paths` calls are safe.
- `[tool.pytest.ini_options]` in `pyproject.toml` enforces strict markers and
  strict xfail, and stops any test after 900 s (`pytest-timeout`). Register a
  new marker in `MARKER_CONFIG` in the root conftest.
- The root conftest points `HOME` and `USERPROFILE` at a temporary directory for
  the whole session, so tests never read or write the real `~/.pymedphys` or
  `~/.streamlit`. The Zenodo cache stays shared through `PYMEDPHYS_DATA_DIR`,
  which `pymedphys._data.download.get_data_dir` honours. Write test outputs to
  `tmp_path`, never beside cached data files.
- Tests must also pass from an installed wheel, because the published-release
  jobs run the installed package's suite. Read only files inside the package,
  and take the package's own requirements from `importlib.metadata`, never from
  `pyproject.toml` or other files outside `lib/pymedphys`.
- `dev tests` and `dev doctests` bypass user logging configuration during CLI
  startup, before pytest can isolate the home directory. Keep this boundary:
  opening a configured log can modify user files before any test runs.
- Data downloads require recorded hashes by default and never write to
  `hashes.json`; record the hash of every file added to `urls.json`.
  `check_hash=False` explicitly accepts unverified data. Archives extracted
  into the cache are refreshed when the archive changes, extraction metadata
  is missing or invalid, an archived member is missing, or a file's size no
  longer matches. Directories a caller chooses, such as the GUI demo's working
  directory, only gain missing files, so user edits there survive.
- Prefer small, deterministic local fixtures for regression tests. Before
  retiring download-backed tests, record the tested revisions, fixture
  provenance and results, and retain their useful coverage locally. Distinguish
  changed expectations from unchanged baselines and previously skipped tests.
- Mock data and fixtures are in `_mocks/` and test data directories
- Test coordinate and geometry code against values derived independently
  from the governing definition (for DICOM, the voxel position formula in
  PS3.3), on off-centre grids with non-square spacing and every supported
  orientation, and with the test grids that
  [Coordinates, dimensions, and grids](#coordinates-dimensions-and-grids)
  asks for. Never use a stored snapshot of the implementation's own
  output as the expected value: such snapshots can enshrine sign errors.
- Keep the mapping from array dimensions to physical coordinates explicit
  when reordering or comparing grids. Matching coordinate sets alone does
  not justify combining array elements. Validate fixed geometry once before
  repeated numerical work, while retaining validation at public boundaries.
- When replacing established geometry code, preserve its validated behaviour
  and explain every intended difference with an independently worked example.
  Test physical invariance across storage orientations and different grid
  extents; self-comparisons alone can hide a shared error. Changelog impact
  statements must distinguish expected usage frequency from error severity
  and must not imply that unmeasured incidence is known.
- For coordinate fixes, trace and document the affected public workflows.
  Distinguish physical positions from array storage order, and state which
  coordinates belong to each returned array. Include plotting and indexing
  guidance when an ordering change affects existing callers.
- Keep floating-point round-off, small physical discrepancies and clinical
  significance separate. Dose-grid equality accepts up to 0.01 mm silently,
  warns but still accepts above 0.01 mm through 0.1 mm, and rejects larger
  mismatches, with a separate 1e-9 mm numerical allowance. Apply these absolute
  limits to the maximum 3D displacement of corresponding voxel centres across
  every dataset pair. Combine origin, spacing and original encoded direction
  cosines; snapping cosines before comparison can conceal a growing edge
  error. Acceptance does not resample a grid or assess clinical significance.
  Keep orientation rounding and absolute-offset metadata validation separate.
- The Streamlit GUI is tested headlessly with `streamlit.testing.v1.AppTest` in
  `lib/pymedphys/tests/streamlit/`: apps are driven by widget label and assertions
  read the rendered markdown. Data-driven scenarios use the
  `metersetmap-gui-e2e-data.zip` demo archive and run from a temporary working
  directory because the apps extract it into the current directory. The apps
  memoise `get_config` with `st.cache_data` for the life of the pytest process,
  so a fixture that serves a different configuration must clear `st.cache_data`
  on entry and exit. The root conftest also pins `MPLBACKEND=Agg`, because the
  apps draw matplotlib figures on the AppTest worker thread and the GUI backends
  abort the interpreter off the main thread.

### Dependencies and Extras

Extras (`[project.optional-dependencies]`) are published and are for people who install PyMedPhys. Dependency groups (`[dependency-groups]`) are not published and are for working on PyMedPhys from a checkout. uv.lock pins both.

- Extras:
  - `user`: every dependency of the library, CLI, and GUI; the documented install.
  - `ai`: the experimental Mosaiq chat app's Anthropic dependencies; opt-in, never part of `user`.
  - `tests`: `user` plus what running the installed test suite needs.
  - `all`: `user`, `ai`, and `tests`.
  - `gamma`, `dicom`, `mosaiq`, `icom`, `trf`: narrow extras, one per feature. Each lists every package its feature's public functions and commands import, directly or through PyMedPhys code, not only those its dependencies happen to bring. The `narrow-extras` job in `unit-tests.yml` installs each alone with the `test-runner` group and runs its feature's tests, and `mosaiq-db-tests.yml` does the same for `mosaiq` against SQL Server. Add a new feature extra only with a matrix entry there. Every package in a feature extra must also be in `user`, which missing-package messages suggest; a test in `lib/pymedphys/tests/imports` checks this. Plotting helpers, private code, and the GUI are not part of any narrow extra; `user` covers them.
  - `cli`: an alias for `user`, because the command line spans every feature.
- Groups:
  - `dev`, the default: PyMedPhys with every extra, plus the `docs`, `lint`, and `pre-commit` groups. A plain `uv sync` installs it.
  - `docs`: the documentation build, including the packages its notebooks run.
  - `lint`: linters, type checkers, and stubs.
  - `pre-commit` and `script-tests`: the small sets their CI jobs install on their own.
  - `test-runner`: pytest and the packages the tests themselves use, without any feature's packages, for the narrow-extras jobs. `mosaiq-db-fixtures` adds what loading the test Mosaiq database needs.
- When a narrow-extras job fails because a feature's code needs a package, add the package to that extra. Skip a test with `pytest.importorskip` only when it exercises another feature, private code, or a plotting helper that shares the folder, and say which in a comment.
- Put a tool that only contributors or CI use in a group, never an extra. CI jobs install only what they need, through the `extras` and `groups` inputs of `.github/actions/setup-project`, which always passes `--no-default-groups`.

### Optional Dependencies

- Import every third-party package other than the base dependencies through `pymedphys._imports`, for example `from pymedphys._imports import numpy as np`. It imports the package on first use and, when the package is missing, names the extra that provides it. Register a new package in `lib/pymedphys/_imports/imports.py`, and add it to `DISTRIBUTION_FOR_IMPORT` in `lib/pymedphys/_extras.py` when its import name differs from its distribution name.
- Every module must import with only the base dependencies, except those listed in `REQUIRED_EXTRAS` in `lib/pymedphys/_dev/import_policy.py`: the Streamlit apps, the AI modules, and the tests. So outside those, do not use an optional package when a module is imported: not at module level, in decorators, default arguments, or class bodies, nor in annotations unless the module has `from __future__ import annotations`.
- The tests in `lib/pymedphys/tests/imports` check both rules in every unit test job, by importing each module in a fresh interpreter in which only the standard library and the base dependencies can be imported. `pymedphys dev imports` checks the same policy against real installs.
- `lib/pymedphys/docs/contrib/info/lazy-imports.md` explains the mechanism, the messages users see, and these rules with examples. Update it when they change.

### Packaging

- PyMedPhys packages are published on PyPI only. The conda-forge feedstock is
  archived; do not add conda recipes, feedstock automation, or conda CI. Direct
  conda-environment users to the
  [installation guide](lib/pymedphys/docs/users/get-started/installation-options.md#conda-environments).
- `uv build` makes the sdist and then the wheel from it, so a file missing from
  the sdist also breaks the wheel. Check a build with
  `python .github/scripts/check_distributions.py dist`, which also installs the
  wheel into a fresh virtual environment.
- Set Hatchling file selection per build target, never build-wide: a build-wide
  `include` is an allow-list that also replaces the sdist's contents. The sdist
  uses `only-include`, because a full-tree walk reaches the repository-root
  `docs` symlink first and then skips `lib/pymedphys/docs` as already seen.
- Declare the licence as a PEP 639 SPDX expression (`license = "..."`) that
  covers bundled third-party code as well as PyMedPhys's own, and list every
  licence file in `license-files`. Update both when vendoring code under a new
  licence or removing the last code under one. Treat bundled data, such as
  vocabularies, datasets, and tables generated from standards, like code:
  bundle it only under terms compatible with Apache-2.0, never under
  non-commercial or no-derivatives terms (the LOINC codes in the
  de-identification tables are the one exception), and include any required
  attribution. Keep the independent licence expectations in
  `.github/scripts/check_distributions.py` and its test fixtures in sync with
  these settings. Check declarations as well as file
  presence, so removing a metadata entry cannot bypass the release guard.
- Keep `version` in `pyproject.toml` in canonical PEP 440 form (`0.42.0.dev0`,
  not `0.42.0-dev0`); the release tag must be `v` followed by it. The build
  check fails a non-canonical version before publishing, because Hatchling
  copies it into the metadata unchanged but canonicalises the filenames.
- Distribution smoke tests must ignore the caller's Python path overrides,
  run outside the checkout, and verify that package imports come from the
  test environment. A fresh venv alone does not isolate `PYTHONPATH`, and
  `python -I` does not isolate pip configuration. Disable pip configuration
  files and inherited behavioural `PIP_*` settings for installs and their
  build subprocesses; preserve only explicit network settings such as proxy,
  certificate, time-out, and retry settings.
- Include every root-level input to documentation preparation in the sdist:
  `README.rst`, `CHANGELOG.md`, and `CONTRIBUTING.md`.
- Keep `release-guide.md` and `workflows.md` aligned with `release.yml`,
  including pre-releases, publishing destinations, and post-publication checks.
  Record release-test evidence on the release pull request.
- Verify a release from the published files, not the checkout: install the
  wheel and the sdist separately into fresh environments outside the checkout,
  force the sdist to build, and check which file pip installed and where it
  came from. `check_distributions.py --published` does this, and with
  `--tests` also runs the test suite against the published wheel; the release
  workflow runs both after publishing, and `--summary` writes the report for
  the release pull request. Extend the script or the workflow rather than
  documenting manual steps.
- `Release Summary` fails unless every release job succeeded; add each new
  release job to its `needs`.
- Publishing a GitHub release or pre-release is the only way to publish.
  There is no manual or TestPyPI route, as the maintainers decided a library
  release needs no rehearsal beyond the checks before publishing; rehearse a
  change to the release pipeline with a development release on PyPI.
- Tag a commit on `main`: for a stable release, the merge commit of its
  reviewed release pull request, which is the state of `main` that CI tested,
  never a commit from the release branch. After publishing, a separate pull
  request sets `main` to the next unpublished `.devN`, so a development
  release (`X.Y.Z.devN`, a GitHub pre-release) can be tagged from `main`
  without a release pull request. Only a stable release pull request needs the
  `full-test` label, and changelog entries stay under `## Unreleased` until
  the stable release.
- The publish job uses `skip-existing`, so a re-run after a partial upload is
  safe; `verify-published` then requires the files on the index to match the
  build. Release asset uploads must wait for that verification, so a skipped
  duplicate cannot overwrite GitHub assets with different bytes. They must not
  wait for `test-published`, whose dependencies and datasets change outside the
  repository; keep it a separate job that reports to `Release Summary`.
- Resolve PyMedPhys's published archive from PyPI's JSON Simple API and
  install its exact URL, so no other configured index can substitute it.
- Recover releases using their original distribution files. A rebuild of the
  same tag can differ when the build backend changes. A failed retry does not
  prove earlier attempts left PyPI untouched; preserve release tags and use a
  new version for changed files.

## Important Implementation Notes

1. **Beta Status**: PyMedPhys is in beta (version 0.x.x). APIs may change between releases.

2. **DICOM Handling**: The library provides extensive DICOM functionality including anonymisation, coordinate systems, dose calculations, and RT plan manipulation. Use only pydicom APIs that pydicom 4 keeps:
   - write with `enforce_file_format=True`, not `write_like_original=False`;
   - set the encoding through the file meta Transfer Syntax UID, the `implicit_vr` and `little_endian` arguments of `save_as` and `dcmwrite`, or the `FileDataset` constructor, never the `is_implicit_VR` and `is_little_endian` attributes, and read a decoded dataset's encoding from `original_encoding`.

   The test suite fails on pydicom's "will be removed in v4" deprecation warnings. Some deprecated APIs do not warn, so test new code that reads or writes DICOM encodings with the `pydicom_behaviour` fixture (`lib/pymedphys/tests/dicom/conftest.py`), which also runs the test with pydicom's future behaviour, in which they raise. Do not run the whole suite with `PYDICOM_FUTURE`: in pydicom 3.0, `Dataset.pixel_array` itself fails with the future behaviour.

3. **Gamma Analysis**: Core functionality for dose distribution comparison using efficient shell-based algorithm implementation.

4. **Anthropic Integration**: The experimental Mosaiq chat app and its SQL agent (`_ai/`) call Anthropic's API and need an API key. Their dependencies are in the opt-in `ai` extra, so import them only where they are used, and keep the rest of the GUI loadable without them.

5. **Streamlit Apps**: Web-based tools for various tasks (anonymisation, metersetmap, dose analysis) in `_streamlit/apps/`. `pymedphys gui` serves them, and is meant to be run either on one computer or on a server that other computers connect to, for example within a radiotherapy department. As the maintainers decided, it listens only on the loopback address unless `--address` is given. Keep network serving supported through that option; the GUI has no login, so document that anyone who can reach it can use its apps.

6. **Database Connections**: Mosaiq integration requires appropriate database credentials and SQL Server access.

7. **DICOM De-identification**: The replacement for `pymedphys.dicom.anonymise` and experimental pseudonymisation is specified in `lib/pymedphys/docs/contrib/info/deidentification-design.md`. Follow its decisions, and update it in any pull request that changes one. Comments, tests, and docstrings outside the public API may cite a decision by its number, such as D-024, which refers to that document; a pull request that renumbers or removes a decision updates the code that cites it. Nothing users see may cite a decision number: describe what the decision requires instead in the public API's docstrings, user documentation, command-line help, error, warning, and log messages, and every file or DICOM value that a run or command writes, such as the release report, QC pack, attestation, conformance statement, and De-identification Method (0012,0063). The design document, its requirements register, the requirements matrix generated from the register, and contributor documentation may cite numbers. In new or modified code that handles DICOM data:
   - never put source attribute values, keys, or original paths in logs, standard output or standard error, warnings, exception messages, output file or directory names, or reports. Use attribute paths and opaque identifiers. Treat every representation of a DICOM Person Name as equally identifying.
     - Only explicitly identified clinical displays and report content may show the patient and treatment identifiers needed for the documented workflow. Document those fields and advise users to handle the output as confidential patient information. This exception never covers de-identification outputs, diagnostics, file or directory names, keys, or original paths.
   - never describe output as "anonymised", or as "de-identified" without naming the PS3.15 edition, profile, and options it has been validated against;
   - claim the Clean Pixel Data Option, and set Burned In Annotation to NO, or the Clean Recognizable Visual Features Option, and set Recognizable Visual Features to NO, only in an instance that satisfies the option as the design document specifies;
   - regenerate rule tables generated from the DICOM standard, and vocabularies converted from source spreadsheets, with their generators; never edit them by hand.

### Coordinates, dimensions, and grids

PyMedPhys has one convention for the order of coordinates and of array dimensions, and one meaning for each word that names them. Follow it in new code, public and private, in what a change adds to existing code, and in tests and documentation. Its design note, [Coordinates, dimensions, and grids](lib/pymedphys/docs/contrib/info/grid-convention-design.md), is the reference for each term: it shows the problem the convention solves with worked examples, and lists what names cannot catch, the names of the stable surface that still depart from it with what replaces each, and the decisions behind it. This section repeats the rules and the vocabulary for coding agents.

Leave existing private names that depart from it to the sweep: gamma's change as gamma moves to grids, and the rest change in one pass from an inventory the maintainers review first, which stays the one record of what is renamed. Existing public names change only through the replacements in the design note's table. Correcting code that gets an order wrong is a fix of its own, in a pull request of its own.

The three rules:

1. **A position or direction is ordered (x, y, z).** An array of positions holds the components along its last dimension, shape `(..., 3)`. A position in a two-dimensional system keeps that system's two components in its order, shape `(..., 2)`, such as the (x, y) of RT Image Position, and is not padded to three.
2. **Anything with one entry per array dimension follows the array.** Coordinates, shape, spacing, index tuples, and the rows or columns of a direction matrix: entry *i* describes dimension *i* of the array it belongs to. No function returns per-dimension values in (x, y, z) order for an array that is not laid out (x, y, z).
3. **A grid carries a name for each dimension, and functions match by name.** A public function that returns a gridded array returns a grid: the array with its dimension names, its coordinates, and its coordinate system. A public function that takes two grids matches their dimensions by name and refuses grids in different coordinate systems. No public function needs its caller to know the order of a grid's dimensions, so one that acts along a dimension of a grid takes its name and not its number.

Rule 3's grid type is `pymedphys.Grid`: a new public function that takes or returns a gridded array takes or returns one. Functions comparing two grids match coordinates by name and require equal `coordinate_system` values. Use `reorder_like` to align existing samples, including fixed positions. Use `resample_like` only when interpolation to another grid is intended. `isel` and `sel` move selected positions into `fixed_coords`. Only `drop_fixed` discards them. `with_values` returns a plain grid. The migration of older array interfaces is tracked in [#2811](https://github.com/pymedphys/pymedphys/issues/2811). The existing functions of `pymedphys.interpolate` are an exception to rule 3: they take and return bare arrays. Use `coords_known`, `coord_known` (one vector), and `coords_interp` in array dimension order. Keep the previous keyword spellings as aliases, rejecting duplicates, until a separate deprecation. Do not change what they return. `Grid.sample` is a second exception: it is pointwise, and returns the value at each position it is given, shaped as the positions broadcast, and not a grid, even where the positions form one.

Use `spacing` in mm for MetersetMap grid calculation and display. Keep `grid_resolution` for the existing array interfaces. Display accepts either keyword for a grid, and rejects duplicate input. A one-cell grid needs an explicit width.

**Default layout.** A function that reads patient data into a scalar grid aligned with the axes of the DICOM patient coordinate system returns dimensions `("z", "y", "x")`, or `("y", "x")` for a transverse array that has no slice dimension, with ascending coordinates. A single-slice RT Dose keeps z as a dimension of length one. A new such function returns a `pymedphys.Grid` with those dimensions; an existing one that does not return a grid yet, such as `pymedphys.dicom.zyx_and_dose_from_dataset`, returns an array indexed `[z, y, x]`, or `[y, x]` where there is no slice dimension. Where stored coordinates descend, such as the slices of an RT Dose with Image Orientation (Patient) (1, 0, 0, 0, 1, 0) whose slice offsets decrease, reverse the values along that dimension together with its coordinates. For DICOM data, decide that from Image Orientation (Patient) and the slice offsets, never from Patient Position, which is nominal. Never resample or relabel data that no such grid represents to fit this default: refuse it, as the RT Dose loader refuses an RT Dose oblique by more than the 1e-4 within which it snaps direction cosines, or keep its geometry and name its own dimensions, as the de-identification previews do for an oblique RT Dose, and as for an array with colour samples or cine frames. The stored-layout grid returned by `dose_grid(dataset, storage_order=True)` does not follow this default either: it keeps `pixel_array` as stored, names each dimension by the patient axis it runs along, such as `("z", "x", "y")` for a decubitus RT Dose, and leaves descending coordinates descending. Under rule 3 this default is a convenience and not a contract: a function that receives a grid reads its names.

**Vocabulary.** Where NumPy or xarray already has a word, use it with their meaning:

| Word | Meaning | Whose word |
| --- | --- | --- |
| `dims` | The names of an array's dimensions, in the array's order: `("z", "y", "x")`, `("jaw", "mlc")`, `("depth",)`. | xarray |
| `coords` | For each dimension, the coordinate of every index along it: a 1D array. On a grid, `coords` maps each dimension's name to that array, in the order of the dimensions. A function that takes bare arrays takes them as a sequence in that order. | xarray |
| `values` | The array itself. | xarray |
| `axis` | The number of a dimension of a bare array, as in `axis=0`. A function that takes a grid takes the dimension's name instead. | NumPy |
| `meshgrid` | The coordinates of every grid point: for each dimension, an array that broadcasts to the grid's shape. Always with "ij" indexing. | NumPy |
| grid | Values with coords: a `Grid`. Coordinates without values are `coords`. | PyMedPhys |
| `points` | Positions, with their components along the last array dimension. In a named three-dimensional coordinate system they are (x, y, z), shape `(..., 3)`, and in a two-dimensional one they are its two components, shape `(..., 2)`. For a function that takes bare arrays they follow its coords, as `points_interp` does. | PyMedPhys |
| `coordinate_system` | Which x, y, and z are meant, such as "DICOM patient" or "IEC fixed". Spelt in full. | DICOM and IEC 61217 |
| spacing | The distance between neighbouring coordinates along a dimension. | DICOM |
| x, y, z | The directions of a named coordinate system, and the names of dimensions that run along them. Not "first, second, third". | DICOM and IEC 61217 |
| slice, row, column | The spatial dimensions of an image or dose as stored, in the order of its `pixel_array`: (slice, row, column) for a multi-frame RT Dose. Used only for storage order. | DICOM |

As names of dimensions, slice, row, and column describe storage order only. In other names and in prose, a 2D section of an image or a dose is still called a slice.

These uses end: `axes` and `axis` for coordinates; `coords` for anything else, since the coordinates of every voxel are a `meshgrid`, a list of positions is `points`, and a coordinate system is a `coordinate_system`; `grid` for coordinates without values, and for meshgrid arrays; `mesh` for a meshgrid; "DICOM order" and `zyx` for (z, y, x); and "resolution" for spacing.

Also:

- State a layout in a docstring one way: "indexed `[z, y, x]`" for an array, and "dimensions `("z", "y", "x")`" for a grid.
- Call `numpy.meshgrid` with `indexing="ij"` and its arguments in the order of the array's dimensions, as `yy, xx = np.meshgrid(y, x, indexing="ij")` for an array indexed `[y, x]`. To convert a call that uses "xy" indexing, by default or by name, also swap its first two arguments and its first two outputs: adding `indexing="ij"` alone swaps the first two dimensions of every output, which no check of shape catches on a square grid.
- Keep names that a standard or another library owns, in its meaning: DICOM attribute and module names such as Grid Frame Offset Vector and Surface Mesh, NumPy's `axis=`, Matplotlib's `Axes`, and SciPy's parameter names. Leave serialised names alone: renaming a key in a report, an input to a digest, a field of a stored format, or a fixture on disk is a format change, made in a pull request of its own that says so.
- Test code that could get an order wrong with grids that would show it: a different length along every dimension, and values that no flip or transpose preserves. On a square or cubic grid a transpose passes every check of shape and length.
- A rename never changes behaviour. A private function whose behaviour breaks rule 1 or 2 is renamed to say what it does, and its behaviour is listed as a follow-up.
- The grid tests check explicit meshgrid indexing and the public names, including inherited delivery methods. Keep the exceptions for released array interfaces in step with the table in the design note.
- Change this section and the design note together.

## Common Development Patterns

When implementing new features:

1. Place implementation in appropriate `_module/` directory
2. Expose public API through module-level `__init__.py` or dedicated public module
3. Add corresponding CLI command if user-facing
4. Include comprehensive tests following existing patterns
5. Use type hints and follow existing code style
6. Document with docstrings following NumPy style

When modifying DICOM functionality, be aware of:

- Coordinate system transformations
- Anonymisation requirements
- VR (Value Representation) handling
- RT-specific DICOM objects (RTDose, RTPlan, RTStruct)

Prefer "slices" for spatial image and dose planes in identifiers, comments,
docstrings, and documentation. Preserve official DICOM attribute names such as
`NumberOfFrames` and `GridFrameOffsetVector`.

When you find unmaintained or non-functional material, such as a packaging
recipe that no workflow builds or a CLI command whose inputs no longer exist,
remove it (and anything that exists only to support it) rather than annotating
it as a draft. Git history preserves it. Do not write documentation that hedges
around code that cannot work; fix or remove the code in the same PR, and record
contributor-facing removals in `CHANGELOG.md`. Historical documentation pages
are different: keep them as originally written, as described above.

Justify every removal in its pull request with evidence for each item: when it
was added and by whom, its last functional change (excluding formatting, lint,
renames, and other repository-wide passes), what imports or tests it, and
whether it still imports or runs. Code under `_experimental` is expected to be
unfinished, so being experimental or unfinished is not on its own a reason to
remove it; say plainly when removal is optional rather than required, and keep
anything with callers, tests, or recent functional changes.

### Copyright Headers

Most source files open with one or more `# Copyright (C) <years> <authors>` lines above the Apache 2.0 notice, one for each meaningful contribution.

- When a change is meaningful, credit its author in the header of each file it touches. For agent-assisted work, that is the person who directed it.
- Put a new line above the existing ones (newest first). If the author already has a line of their own, extend its years instead (`2025-2026`, `2021, 2025`). Leave joint lines unchanged.
- A change is meaningful when the author's net surviving contribution to the file is about 15 or more added or rewritten lines, cumulative across PRs. Mechanical edits do not count: API renames, import reordering, lint, typing-only and formatting fixes, and `nosec` comments.
- A new file starts with the full header, crediting its author and the current year. Do not add a header to an existing file that has none without the maintainers' agreement, since it must also credit the original authors.
- Every PyMedPhys copyright header must have the full Apache 2.0 licence
  notice immediately below its copyright lines, including when adding a
  header to an existing file. Preserve upstream licence and attribution
  notices in third-party code.

## Agent Workflow Guidelines

### Recording Maintainer Guidance

When maintainers give guidance that applies to future work, apply it to the
current task and record it where it belongs:

- guidance for every coding agent goes in `AGENTS.md`;
- guidance for one agent goes in that agent's file, such as `CLAUDE.md` for
  Claude Code;
- decisions for one programme of work go in its design document, and decisions
  for one change go in its pull request;
- rules for all contributors go in `CONTRIBUTING.md`, linked from here rather
  than restated;
- a maintainer's personal preferences, such as which areas they work on, stay
  in that person's own agent settings and never go in the repository.

Keep agent files to broadly applicable guidance: no one-off solutions or
detailed explanations of individual features.

### Pull Requests

- Before opening or updating a pull request, read and follow
  [Open and review a pull request](CONTRIBUTING.md#open-and-review-a-pull-request).
- Write pull request descriptions, issues, and reviews for the readers
  described there: a plain summary and concrete examples first, and the
  technical detail in a labelled section after them. When reviewing, use CI's
  results for the reviewed commit instead of repeating its checks.
- When a pull request's scope changes after it is opened, update its title and
  description to match the current diff and the validation actually run.
- Before a pull request exists, link a comparison against its actual base:
  `https://github.com/pymedphys/pymedphys/compare/<base>...<your-branch>`,
  where `<base>` is `main` unless the pull request is stacked on another
  branch. Use three dots (`...`), not two. Once the pull request exists, link
  it as `https://github.com/pymedphys/pymedphys/pull/<number>`.
- Quote branch names from `git status` or the remote, not from memory.

### CI Gates and Review Policy

- Optimise CI and releases within the agreed matrix policy: skip checks by path
  only when their inputs are known to be unaffected. Unknown paths select every
  standard check;
  symlinks, submodules and an unverifiable diff select every check a path can
  select. Integration and database tests and the full unit-test matrix are
  cost-gated on PRs, as the maintainers decided, and so are the dependency
  floors' and the `dicom` extra's de-identification corpus parts, which run
  for dependency inputs. Merge groups retain every other check with the quick
  Ubuntu/Python 3.14 unit matrix, except the Windows and macOS tooling tests,
  which run on PRs that change the tooling; a push to main runs no
  CI, since the merge group tested that commit, and main's nightly run,
  manual runs and releases run the full unit matrix. The maintainers accept
  platform failures first discovered on main to avoid repeating the full
  matrix before each merge or delaying the merges after it.
  Beyond the `full-test` and `database` labels, integration
  and database tests run on PRs only for inputs that no standard check validates,
  listed in `select_checks.py`.
  Add an input there when only a cost-gated job validates it. Packaging filters,
  slow-test modules, modules with doctests, and shared test fixtures and data are
  integration inputs. Policy tests require `SLOW_TEST_FILES` and `DOCTEST_FILES`
  to equal what a scan of the package finds, so update them in the pull request
  that adds, removes or renames such a module. `select_checks.py` alone reads
  labels, and a missing selection output must mean more validation, never less.
  Keep selection and summary conditions identical, with regression coverage for
  deletions, renames and missing outputs. Release optimisation must retain
  fresh package verification and every publishing gate.
- CI and the security scan run no jobs on draft pull requests; marking one
  ready for review starts both. Only the jobs without `needs` and the two
  summaries carry the draft condition, so every other job is skipped with
  `changes`. Give a new job without `needs` the same condition, and use a
  status function (`always()`, `cancelled()`, `failure()`) only on a summary, a
  main-only job, or a selected job's `!cancelled() && (github.event_name ==
  'merge_group' || ...)` condition: merge groups skip `changes`, and the
  summaries then require every other job to succeed.

- Main requires the GitHub Actions checks `CI Summary` and `Security Summary`.
  Keep these names unique across workflows; the release report is named
  `Release Summary`. Keep all constituent checks visible and add every new
  blocking job to the appropriate summary's `needs`.
- Document CI coverage, advisory exceptions, and check-name migrations in
  `lib/pymedphys/docs/contrib/info/workflows.md`.
- Non-admin collaborators with Write access may merge approved PRs. Admins may
  bypass the review ruleset for PR merges but not the separate CI ruleset.
- Keep stale-approval dismissal and last-push approval requirements off, as
  requested by the maintainers. Encourage renewed review for substantive
  changes without automatically discarding existing approvals.

### Security Scanning Policy

- `security.yml` runs three scanners through `uvx` at pinned versions: pip-audit
  on the exported lockfile, Bandit on the package, and zizmor on the workflows.
  The dependency audit is advisory on pull requests, pushes and merge groups,
  and blocking on scheduled and manual runs, where a failure opens or updates
  the issue labelled `security-audit`. Bandit and zizmor block on every event.
- Workflow files staged in `claude_created_workflows_preview/` are unclassified
  inputs to `.github/scripts/select_checks.py` and select every scan. Zizmor
  audits them in place, so a staged workflow must be clean before a maintainer
  moves it.
- Bandit is configured in `[tool.bandit]` in `pyproject.toml`: tests are excluded
  and a reviewed list of low-severity checks is skipped. Fix any other finding.
  Where a finding is a false positive, put the justification in a comment on the
  line above and a bare `# nosec Bxxx` on the offending line (Bandit treats words
  after the code as test names). Never widen the skip list to make a run green.
- Workflows must pass zizmor at medium severity: pass inputs, matrix values, and
  step outputs to `run:` blocks through `env:` rather than `${{ }}` expansions,
  set `persist-credentials: false` on checkouts that do not push, keep write
  permissions at the job level, and pin every action to a commit SHA with the
  exact upstream tag name as the trailing comment (`# v6.0.2`, never `# 6.0.2`).
  The online `ref-version-mismatch` audit resolves that comment as a ref in the
  action's repository and fails the Workflow Audit job when it does not exist or
  points at a different commit. The pre-commit zizmor hook runs the offline
  audits only and cannot check this, so confirm a new pin with
  `git ls-remote --tags https://github.com/<owner>/<repo> | grep <sha>` before
  pushing.
- CodeQL code scanning, secret scanning with push protection, and Dependabot alerts, malware alerts, and security updates are repository settings (Settings, then Advanced Security), not workflow jobs. CodeQL uses default setup for Python and GitHub Actions with the default query suite. Fix its findings; where a finding is intended behaviour, dismiss it as won't fix with a comment that says why.
- PyMedPhys's tools are for clinical users behind strong network protections. Do not remove information that operators rely on, such as patient identifiers in local logs, or rename code and tests to avoid CodeQL's name-based heuristics. Where a risk matters to users, document it, and dismiss the finding as intended behaviour.

### Dependency Updates

When changing dependency requirements:

1. Update version constraints in `pyproject.toml`
2. Run `uv lock --upgrade` and then `uv sync --python 3.14 --locked` to regenerate `uv.lock`
3. Run `uv run pymedphys dev propagate` to regenerate the exported
   `requirements.txt`, `dependency-extra.txt`, and `pyproject.hash`; the integration workflow
   fails when these drift from `pyproject.toml` and `uv.lock`
4. Test changes to ensure nothing breaks

Weekly dependency refreshes update the resolved versions in `uv.lock` and run
the propagation command without raising supported minimum versions. Raise a
minimum in `pyproject.toml` only when the package requires a newer version;
keep the minimum-version CI overlay aligned as described below.

Do not add tests that restate a declared dependency constraint or the locked
version. The lockfile checks and CI's locked environment already cover them.

The `dependency-floors` job in `.github/workflows/unit-tests.yml` runs the unit
tests with NumPy and pandas at their declared minimum versions, and the
`pydicom-versions` job runs the de-identification tests with pydicom at its
declared minimum. When a change needs a newer NumPy, pandas, or pydicom, or a
minimum is raised for another reason such as a security fix, raise the minimum
in `pyproject.toml` and the version pinned in that job together, rather than
working around a failure there. When `dependency-floors` fails because the
lock moved another package to a release that requires a newer NumPy or pandas,
add that package to the job's overlay instead, so that the job installs its
latest release that accepts the minimums.

### GitHub Actions Pins and Dependabot

- Every action is pinned to a commit SHA with the tag in a trailing comment
  (`uses: owner/repo@<sha> # vX.Y.Z`). Dependabot (`.github/dependabot.yml`)
  updates the SHA and the comment together in one grouped weekly PR, so the
  comment must be exactly the tag name.
- Dependabot only raises security-fix PRs for Python packages. Version updates
  come from the weekly `deps.yml` run, which regenerates the propagated files
  and opens its PR with the CI bot's token so CI runs on it.
- CI pins uv (`version` on `setup-uv`) to the same version as the pre-commit
  `uv-lock` hook. Bump both together and confirm `uv lock` leaves `uv.lock`
  unchanged under the new version.
- When CI runs a tool that `uv.lock` already pins, give it a dependency group
  and install it with `uv sync --frozen --only-group <group>`, which checks the
  lockfile's hashes without installing the project. `uvx --constraints`
  applies the versions but ignores hashes. Install in a step of its own, before
  any `continue-on-error` step, so an installation failure is not misreported.
- Ruff is one such tool. The pre-commit `ruff` and `ruff-format` hooks are
  local hooks that run the ruff pinned in `uv.lock` (from the `pre-commit`
  group in CI), so `uv run -- ruff` and pre-commit always agree. Upgrade ruff
  through `uv lock`, never with a `ruff-pre-commit` hook `rev`, and keep the
  explicit `select` in `pyproject.toml` so an upgrade does not change the rules.
  Put a repository-wide reformat in a commit of its own and add its full SHA to
  `.git-blame-ignore-revs`.

**Never hand-edit `uv.lock`.** CI installs with `uv sync --frozen`, which reads the
resolved `[package.optional-dependencies]` tables, not the `requires-dist` metadata.
`uv lock --check` only validates `requires-dist` against `pyproject.toml`, so a
hand-edited lockfile can pass the check while CI silently omits the package.
Always regenerate the lockfile with `uv lock` after touching `pyproject.toml`.

### Pre-commit Hook Exclusions

When a file added by a pull request fails a pre-commit hook only because of
its format, add the exclusion to `.pre-commit-config.yaml` in the same pull
request rather than in a separate one. This applies to template languages such
as Jinja2, generated files with non-standard syntax, and configuration formats
that standard linters do not understand.
