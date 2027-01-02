# Copyright (C) 2026-2027 Matthew Jennings
# Copyright (C) 2019 South Western Sydney Local Health District,
# University of New South Wales

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

# This work is derived from:
# https://github.com/AndrewWAlexander/Pinnacle-tar-DICOM
# which is released under the following license:

# Copyright (c) [2017] [Colleen Henschel, Andrew Alexander]

# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:

# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.

# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.


import contextlib
import logging
import os
import sys
import tarfile
import tempfile
from pathlib import Path

from .image import _preflight_image, _safe_dicom_export_path
from .pinnacle import PinnacleExport, _shown


def extract_tar(archive_path, destination):
    """Extract a Pinnacle TAR archive into ``destination``.

    Members whose names contain ``:`` are skipped, because Windows cannot
    create them. The whole archive is checked before anything is extracted,
    and a refused member stops the extraction with ``ValueError``:

    - Links and special files are refused. Pinnacle archives contain only
      files and directories, and the known ways around tarfile's ``data``
      filter all go through links, so this holds whatever the Python patch
      level.
    - Every other member must pass tarfile's ``data`` filter, which refuses a
      path that leaves ``destination``, such as ``../name``. It strips a
      leading ``/``, so an absolute name is extracted inside ``destination``.

    The members are then extracted with the ``data`` filter. It relies on a
    Python with CPython's June 2025 tarfile fixes (3.12.11, 3.13.4, or later,
    or a distribution build that includes them).
    """
    # Leave member names out of the errors: Pinnacle paths contain patient
    # numbers.
    with tarfile.open(archive_path) as archive:
        members = [m for m in archive.getmembers() if ":" not in m.name]
        for member in members:
            if not (member.isfile() or member.isdir()):
                raise ValueError(
                    "The TAR archive contains a link or special file. Pinnacle "
                    "archives contain only files and directories, so nothing "
                    "was extracted."
                )
            try:
                tarfile.data_filter(member, str(destination))
            except tarfile.FilterError:
                raise ValueError(
                    "The TAR archive contains a member that would be extracted "
                    "outside the extraction directory, so nothing was extracted."
                ) from None
        for member in members:
            archive.extract(member, path=destination, filter="data")


def export_cli(args):
    """Export Pinnacle data and clean up the temporary TAR extraction on exit."""
    with contextlib.ExitStack() as scratch:
        return _export_cli(args, scratch)


def _export_cli(args, scratch):
    """Keep extracted files available until the command finishes."""

    output_directory = args.output_directory
    verbose = args.verbose
    modality = args.modality
    plan_name = args.plan
    trial = args.trial
    list_available = args.list
    image_series = args.image
    uid_prefix = args.uid_prefix
    roiskip = args.roiskip

    input_path = args.input_path
    MRN_flag = args.mrn

    # Create a logger to std out for cli
    log_level = logging.INFO
    logger = logging.getLogger(__name__)
    if verbose:
        log_level = logging.DEBUG
    logger.setLevel(log_level)

    ch = logging.StreamHandler(sys.stdout)
    formatter = logging.Formatter("%(asctime)s - %(levelname)s - %(message)s")
    ch.setFormatter(formatter)
    ch.setLevel(log_level)
    logger.addHandler(ch)

    # If no modality given, export all modalities
    if len(modality) == 0:
        modality = ["CT", "RTSTRUCT", "RTDOSE", "RTPLAN"]

    # If a TAR archive was supplied, extract it and determine the path
    # to the patient directory
    if os.path.isfile(input_path) and tarfile.is_tarfile(input_path):
        tmp_dir = scratch.enter_context(
            tempfile.TemporaryDirectory(prefix="pymedphys-pinnacle-")
        )

        logger.info("Extracting the Pinnacle TAR archive.")

        extract_tar(input_path, tmp_dir)

        input_path = tmp_dir

        # Walk directory with extracted archive, looking for directory
        # with Patient file
        pat_dirs = []
        for root, _, files in os.walk(input_path):
            if "Patient" in files:
                pat_dirs.append(root)

        if len(pat_dirs) == 0:
            logger.error(
                "No Pinnacle Patient directories were found in the supplied TAR archive"
            )
            sys.exit()

        if len(pat_dirs) > 1:
            logger.error(
                "Multiple Pinnacle Patient directories were found in "
                "the supplied TAR archive"
            )
            logger.error(
                "The command line utility currently only support "
                "parsing TAR archives containing one patient"
            )
            sys.exit()

        input_path = pat_dirs[0]

        logger.info("Using the extracted Pinnacle patient directory.")

    # Create Pinnacle object given input path
    p = PinnacleExport(input_path, logger)

    if list_available:
        logger.info("Plans and Trials:")
        p.log_trial_names()
        logger.info("Images:")
        p.log_images()
        sys.exit()

    logger.info("Will export modalities: %s", modality)

    plans = p.plans

    if plan_name is not None:
        # An empty name is a request too. A plan without a name never matches it.
        matches = [pl for pl in plans if pl.plan_info.get("PlanName") == plan_name]
        if not matches:
            logger.error("Plan not found (%s). Nothing was exported.", plan_name)
            sys.exit(1)
        if len(matches) > 1:
            logger.error(
                "%d plans have this name (%s). Nothing was exported. Export a copy "
                "of the patient in which each plan has its own name.",
                len(matches),
                plan_name,
            )
            sys.exit(1)
        plan = matches[0]
    else:
        plan = plans[0]
        logger.warning(
            "No plan name supplied, selecting first plan: %s",
            _shown(plan.plan_info, "PlanName"),
        )

    # Set the Trial if it was given
    if trial is not None:
        count = sum(item.get("Name") == trial for item in plan.trials)
        if not count:
            logger.error(
                "No Trial: %s found in Plan: %s. Nothing was exported.",
                trial,
                _shown(plan.plan_info, "PlanName"),
            )
            sys.exit(1)
        if count > 1:
            logger.error(
                "%d trials in Plan: %s have this name (%s). Nothing was exported. "
                "Export a copy of the patient in which each trial has its own name.",
                count,
                _shown(plan.plan_info, "PlanName"),
                trial,
            )
            sys.exit(1)
        plan.active_trial = trial

    # If we got up to here, we are exporting something, so make sure the
    #  output_directory was specified
    if not output_directory:
        logger.error("Specifiy an output directory with -o")
        sys.exit()

    if MRN_flag:
        output_directory += "-" + p.patient_info["MedicalRecordNumber"]
    if not os.path.exists(output_directory):
        logger.info("Creating output directory: %s", output_directory)
        os.makedirs(output_directory)

    if uid_prefix:
        if not plan.is_prefix_valid(uid_prefix):
            logger.error("UID Prefix supplied is invalid")
            sys.exit()
        plan.uid_prefix = uid_prefix

    # Check each selected series for DICOM originals before the first CT. A
    # rejected later series must not leave earlier CT files without RT data.
    selected_images = []
    if image_series == "all":
        selected_images = list(p.images)
    elif image_series:
        selected_images = [
            image
            for image in p.images
            if image.image_info[0]["SeriesUID"] == image_series
        ]
        if not selected_images:
            raise ValueError("Requested Pinnacle image series was not found.")
    if "CT" in modality:
        primary = plan.primary_image
        if not primary:
            logger.error("No primary image to export for plan.")
        elif primary not in selected_images:
            selected_images.append(primary)
    for image in selected_images:
        originals, _ = _preflight_image(image)
        for name in originals.values():
            _safe_dicom_export_path(output_directory, name)
    # Later failures (for example an unsupported RT Plan) must not leave
    # a new set of CT or structure files with missing dependent objects.
    with tempfile.TemporaryDirectory(dir=output_directory) as staging:
        for image in selected_images:
            p.export_image(image=image, export_path=staging)

        if "RTSTRUCT" in modality:
            if roiskip:
                p.export_struct(plan=plan, export_path=staging, skip_pattern=roiskip)
            else:
                p.export_struct(plan=plan, export_path=staging)

        if "RTPLAN" in modality:
            p.export_plan(plan=plan, export_path=staging)

        if "RTDOSE" in modality:
            p.export_dose(plan=plan, export_path=staging)
            if not any(Path(staging).glob("RD.*.dcm")):
                raise ValueError("No output for the requested RT Dose. Export aborted.")

        for path in Path(staging).iterdir():
            path.replace(Path(output_directory) / path.name)
