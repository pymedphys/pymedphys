# Copyright (C) 2026-2027 Matthew Jennings
# Copyright (C) 2026 Jeffrey D. Cooney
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


import datetime
import logging
import os
import sys
import warnings

from .image import convert_image
from .pinn_yaml import pinn_to_dict
from .pinnacle_image import PinnacleImage
from .pinnacle_plan import PinnaclePlan
from .rtdose import convert_dose
from .rtplan import convert_plan
from .rtstruct import convert_struct


def _is_date(text: str) -> bool:
    """Whether a text is a date that DICOM can hold, such as 20200701."""
    if len(text) != 8 or not (text.isascii() and text.isdigit()):
        return False
    try:
        datetime.date(int(text[:4]), int(text[4:6]), int(text[6:]))
    except ValueError:
        return False
    return True


def _shown(item, key):
    """Return a name for display, as distinct from a missing or empty one."""
    missing, empty = "(no name)", '(empty name, "")'
    name = item.get(key)
    if name is None:
        return missing
    # Quote a name that reads like one of these two.
    quoted = str(name).strip('"') in (missing, empty)
    return empty if name == "" else f'"{name}"' if quoted else name


class PinnacleExport:
    """Handle Pinnacle data to allow export of DICOM objects

    This class is used to export the various DICOM objects from Pinnacle
    data found within the given path.

    Parameters
    ----------
        path : str
            Path to raw Pinnacle data (directory containing 'Patient' file).
        logger : Logger
            Logger the tool will log to.
    """

    def __init__(self, path, logger=None):
        # Show a warning to ensure that this module is used with caution
        warnings.warn(
            "The Pinnacle Export Module is intended for research purposes only. Parts "
            "of the DICOM conversion are hard-coded and completely ignore your data. "
            "This has proven useful for research applications but is not appropriate "
            "for clinical use.",
            category=UserWarning,
            stacklevel=2,
        )

        self._logger = logger  # Logger to use for all logging

        self._path = path  # Path to the root directory of the dataset
        # (containing the Patient file)

        self._patient_info = None  # The patient data read from
        self._plans = None  # Pinnacle plans for this path
        self._images = None  # Images found in image.info

        if not self._logger:
            self._logger = logging.getLogger(__name__)
            self._logger.setLevel(logging.DEBUG)

            if len(self._logger.handlers) == 0:
                ch = logging.StreamHandler(sys.stdout)
                formatter = logging.Formatter(
                    "%(asctime)s - %(levelname)s - %(message)s"
                )
                ch.setFormatter(formatter)
                ch.setLevel(logging.DEBUG)

                self._logger.addHandler(ch)

    @property
    def logger(self):
        """Gets the configured logger.

        Returns
        -------
        logger : Logger
            Logger configured.
        """
        return self._logger

    @property
    def patient_info(self):
        """Gets the patient info.

        Returns
        -------
        patient_info : dict
            Dictionary object containing the data found in the 'Patient'
            file within the raw Pinnacle data.
        """

        if not self._patient_info:
            path_patient = os.path.join(self._path, "Patient")
            self.logger.debug("Reading patient data from: %s", path_patient)
            self._patient_info = pinn_to_dict(path_patient)

            # Set the full patient name
            last_name = self._patient_info["LastName"]
            first_name = self._patient_info["FirstName"]
            middle_name = self._patient_info["MiddleName"]
            self._patient_info["FullName"] = f"{last_name}^{first_name}^{middle_name}^"

            # gets birthday string with numbers and dashes
            dobstr = str(self._patient_info["DateOfBirth"])
            if "-" in dobstr:
                dob_list = dobstr.split("-")
            elif "/" in dobstr:
                dob_list = dobstr.split("/")
            else:
                dob_list = dobstr.split(" ")

            dob = ""
            for num in dob_list:
                if len(num) == 1:
                    num = f"0{num}"
                dob = f"{dob}{num}"

            # Pinnacle writes the year first. DICOM needs such a date, and the
            # day and month of another one can't be told apart.
            if dob and not _is_date(dob):
                dob = ""
                self.logger.warning(
                    "The patient's birth date isn't written as year, month, and "
                    "day, so it was left out."
                )
            self._patient_info["DOB"] = dob

        return self._patient_info

    @property
    def plans(self):
        """Get the plans available.

        Returns
        -------
        plans : list
            Plans in the order recorded in the patient file. Plan paths
            retain the supplied spelling of the patient directory.

        Raises
        ------
        ValueError
            If any plan identifier or directory is unsafe, or if two
            identifiers are equal when case is ignored. All entries are
            checked before creating the first plan, including when selecting
            a single plan. Keep the source tree stable during use.
        """

        # Read patient info to populate patients plans
        if not self._plans:
            # PlanID originates in an exported patient file. Validate every
            # directory name before instantiating a plan or reading plan data.
            # A separator could make Plan_<id> traverse outside this patient.
            root = os.path.realpath(self._path)
            safe_plans = []
            seen = set()
            for plan in self.patient_info["PlanList"]:
                raw_id = plan.get("PlanID")
                plan_id = "" if raw_id is None else str(raw_id)
                invalid_characters = {"/", "\\", ":", "*", "?", '"', "<", ">", "|"}
                if (
                    # Pinnacle writes whole numbers counted from 0. The reader
                    # keeps any other unquoted spelling as text.
                    isinstance(raw_id, bool)
                    or not isinstance(raw_id, (int, str))
                    or not plan_id
                    or plan_id.endswith((" ", "."))
                    or any(
                        character in invalid_characters or ord(character) < 32
                        for character in plan_id
                    )
                ):
                    raise ValueError("Unsafe Pinnacle plan identifier")
                # Two entries would share one folder. Some filesystems also
                # ignore case.
                if plan_id.casefold() in seen:
                    raise ValueError("Duplicate Pinnacle plan identifier")
                seen.add(plan_id.casefold())
                name = f"Plan_{plan_id}"
                path_plan = os.path.join(self._path, name)
                # Reject pre-existing symlink/junction aliases as well as
                # traversal, even when the alias resolves to a sibling plan.
                if (
                    os.path.islink(path_plan)
                    or os.path.isjunction(path_plan)
                    or os.path.normcase(os.path.realpath(path_plan))
                    != os.path.normcase(os.path.join(root, name))
                ):
                    raise ValueError("Unsafe Pinnacle plan directory")
                safe_plans.append((plan, path_plan))

            self._plans = [
                PinnaclePlan(self, path_plan, plan) for plan, path_plan in safe_plans
            ]

        return self._plans

    @property
    def images(self):
        """Get the images available.

        Returns
        -------
        images : list
            List of PinnacleImage's available within the Pinnacle raw data in the path
            configured.

        Raises
        ------
        ValueError
            If an image identifier or its metadata path is unsafe.
        """

        if not self._images:
            images = []
            for image in self.patient_info["ImageSetList"]:
                pi = PinnacleImage(self, self._path, image)

                # Check that image info exists to ensure the image is really available
                if pi.image_info:
                    images.append(pi)
            self._images = images

        return self._images

    @staticmethod
    def export_struct(plan, export_path=".", skip_pattern="^$"):
        """Exports the RTSTRUCT DICOM modality.

        Parameters
        ----------
            plan : PinnaclePlan
                The plan for which structures should be exported.
            export_path : str, optional
                The file system path where the DICOM object should be
                exported to.
            skip_pattern : str, optional
                Regular expression applied with ``re.match`` to the exported
                ROI name. PyMedPhys reads ``plan.roi`` as ISO 8859-1
                (Latin-1) and replaces each byte from 0x80 to 0x9F with
                ``?`` before matching. Use ``[?]`` to match a literal question
                mark, for example ``Cord[?]s``. The filter excludes matching
                ROIs and leaves points of interest unchanged.

        Notes
        -----
        Export structures first when filtering ROIs. Generate the RT Plan
        and dose from the same plan object afterwards. A different filter
        changes all three linked RT identifiers.
        """

        if isinstance(plan, PinnaclePlan):
            plan.prepare_export(skip_pattern)
        convert_struct(plan, export_path, skip_pattern)

    @staticmethod
    def export_dose(plan, export_path="."):
        """Exports the RTDOSE DICOM modality.

        Parameters
        ----------
            plan : PinnaclePlan
                The plan for which dose should be exported.
            export_path : str, optional
                The file system path where the DICOM object should be
                exported to.

        Notes
        -----
        A standalone export refers to the generated plan instance for
        this trial. If it is missing, do not use the result as a complete
        DICOM set. Export the same trial with the same UID prefix. Verify
        the plan SOP Instance UID, study, frame, and patient association.
        Never substitute an unrelated plan.

        PLAN requires every beam contribution. A missing beam file logs
        an error and stops export. An empty or zero-filled file raises
        MissingBeamDoseError. Neither writes a new dose. Recover the
        complete source and retry in a clean directory.
        """

        if isinstance(plan, PinnaclePlan):
            plan.prepare_export()
        convert_dose(plan, export_path)

    @staticmethod
    def export_plan(plan, export_path="."):
        """Exports the RTPLAN DICOM modality.

        Parameters
        ----------
            plan : PinnaclePlan
                The plan for which dose should be exported.
            export_path : str, optional
                The file system path where the DICOM object should be
                exported to.

        Raises
        ------
        ValueError
            If the machine calibration, dose grids, or static photon beam
            geometry cannot be established. Only symmetric jaws with an
            open field or the verified 80-pair, 5 mm MLC are supported.

        Notes
        -----
        Experimental. Do not use for treatment. The exported metersets
        use the same prescription-point normalisation as the RT Dose,
        rounded to the machine's monitor unit precision.
        """

        if isinstance(plan, PinnaclePlan):
            plan.prepare_export()
        convert_plan(plan, export_path)

    def export_image(self, image=None, series_uid="", export_path="."):
        """Exports an image from the Pinnacle data.

        Parameters
        ----------
            image : PinnacleImage, optional
                The image to export.
            series_uid : str, optional
                The SeriesInstanceUID of the image to export.
            export_path : str, optional
                The file system path where the DICOM objects should be
                exported to.

        Raises
        ------
            ValueError
                If original DICOM images are unavailable, conflict with the
                series references, or lack CT rescale information. Pinnacle
                raw pixels alone cannot establish Hounsfield units. Unsafe
                image identifiers, input paths, and output entries such
                as symbolic links and devices also stop export.
            OSError
                If an original image could not be copied.

        Notes
        -----
        Use an empty directory under your control. Copies are staged
        before replacing existing regular files by name. An error during
        replacement can leave an incomplete series.

        Only the available original DICOM images are exported. A partial
        series produces a warning. Recover missing images before relying
        on any RT Structure Set references. The exporter copies the original
        DICOM files unchanged and uses a digest of the instance UID in each
        filename. If the patient details differ from those in Pinnacle,
        it warns. Reconcile the difference before using or combining the
        images and RT objects.
        """

        if not image and not series_uid:
            self.logger.error("No image to export")

        for im in self.images:
            im_info = im.image_info[0]
            im_suid = im_info["SeriesUID"]
            if len(series_uid) > 0 and im_suid == series_uid:
                convert_image(im, export_path)
                break

        if image:
            convert_image(image, export_path)

    def log_images(self):
        """Outputs all images found in the Pinnacle data to the log."""

        for i in self.images:
            image_header = i.image_header

            if not image_header:
                # If no ImageHeader is available then we can ignore this
                continue

            modality = "?"
            if "modality" in image_header.keys():
                modality = image_header["modality"]

            series_uid = "?"
            if "series_UID" in image_header.keys():
                series_uid = image_header["series_UID"]

            series_date_time = "?"
            if "SeriesDateTime" in image_header.keys():
                series_date_time = image_header["SeriesDateTime"]

            self.logger.info("%s: %s %s", modality, series_uid, series_date_time)

    def log_plan_names(self):
        """Outputs all plans found in the Pinnacle data to the log."""

        for p in self.plans:
            self.logger.info(_shown(p.plan_info, "PlanName"))

    def log_trial_names(self):
        """Outputs all trials found in the Pinnacle data to the log."""

        for p in self.plans:
            self.logger.info("### %s ###", _shown(p.plan_info, "PlanName"))
            for t in p.trials:
                self.logger.info("- %s", _shown(t, "Name"))

    def log_trial_names_in_plan(self, plan):
        """Outputs all trials found within a plan to the log.

        Parameters
        ----------
            plan : PinnaclePlan
                The plan for which to log the trials.
        """

        self.logger.info("### %s ###", _shown(plan.plan_info, "PlanName"))
        self.logger.info(plan.path)
        for trial in plan.trials:
            self.logger.info("- %s", _shown(trial, "Name"))
