# Copyright (C) 2026 Matthew Jennings
# Copyright (C) 2020 Simon Biggs

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

import pathlib
import shutil
import subprocess

import pymedphys

from .paths import LIBRARY_PATH, REPO_ROOT

DOCS_PATH = LIBRARY_PATH.joinpath("docs")

DOCS_README = DOCS_PATH.joinpath("README.rst")
ROOT_README = REPO_ROOT.joinpath("README.rst")

ROOT_CHANGELOG = REPO_ROOT.joinpath("CHANGELOG.md")
DOCS_CHANGELOG = DOCS_PATH.joinpath("release-notes.md")

ROOT_CONTRIBUTING = REPO_ROOT.joinpath("CONTRIBUTING.md")
DOCS_CONTRIBUTING = DOCS_PATH.joinpath("contrib", "index.md")

# Generated from the de-identification requirements register on every build,
# without test results, and never committed.
DEID_MATRIX_PAGE = DOCS_PATH.joinpath(
    "contrib", "info", "deidentification-requirements.md"
)

FILES_TO_PRE_DOWNLOAD = [
    "original_dose_beam_4.dcm",
    "logfile_dose_beam_4.dcm",
    "dose_film_1D_z0mm.csv",
    "dose_MC_1D_z0mm.csv",
]


FILE_COPY_MAPPING = [
    # Reference document, copied-to location
    (ROOT_README, DOCS_README),
    (ROOT_CHANGELOG, DOCS_CHANGELOG),
    (ROOT_CONTRIBUTING, DOCS_CONTRIBUTING),
]


def build_docs(args):
    if args.output:
        output_directory = pathlib.Path(args.output)
    else:
        output_directory = DOCS_PATH

    if args.clean:
        subprocess.check_call(["jupyter-book", "clean", str(output_directory)])

        return

    for original_path, target_path in FILE_COPY_MAPPING:
        shutil.copy(original_path, target_path)
    write_deid_matrix_page()

    # The link check does not execute notebooks, so it needs no data.
    if not args.linkcheck:
        for file_name in FILES_TO_PRE_DOWNLOAD:
            # Implemented to remove the downloading prompts from appearing
            # within the online doc notebooks
            pymedphys.data_path(file_name)

    # Use the same generated Sphinx configuration for local builds and ReadTheDocs.
    subprocess.check_call(["jupyter-book", "config", "sphinx", str(DOCS_PATH)])

    if args.prep:
        return

    # Build in-process: the docs extra is only needed once a build is
    # requested, so import here rather than at module import time.
    import sphinx.cmd.build

    build_directory = output_directory.joinpath("_build")
    if args.linkcheck:
        # Links are read from the sources, so notebooks are not executed. The
        # separate environment keeps doctrees read without notebook outputs
        # away from HTML builds. Link-check settings live in _config.yml.
        argv = [
            "-b",
            "linkcheck",
            "-T",
            "-D",
            "nb_execution_mode=off",
            "-d",
            str(build_directory.joinpath(".doctrees-linkcheck")),
            str(DOCS_PATH),
            str(build_directory.joinpath("linkcheck")),
        ]
    else:
        argv = [
            "-b",
            "html",
            "-W",
            "-T",
            "--keep-going",
            "-d",
            str(build_directory.joinpath(".doctrees")),
            str(DOCS_PATH),
            str(build_directory.joinpath("html")),
        ]

    status = sphinx.cmd.build.build_main(argv)
    if status:
        raise SystemExit(status)


def write_deid_matrix_page():
    """Write the de-identification requirements-to-tests matrix page.

    The page lists the shipped register's requirements, exclusions, and
    remaining work. Test results come only from a release's own reports.
    """
    # Imported here so that other commands do not load the de-identification
    # package.
    from pymedphys._dicom.deidentify import requirements, traceability

    matrix = traceability.build_matrix(requirements.load_requirements())
    DEID_MATRIX_PAGE.write_text(
        traceability.render_markdown(matrix), encoding="utf-8", newline="\n"
    )
