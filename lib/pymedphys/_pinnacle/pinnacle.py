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
            dobstr = self._patient_info["DateOfBirth"]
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

            self._patient_info["DOB"] = dob

        return self._patient_info

    @property
    def plans(self):
        """Get the plans available.

        Returns
        -------
        plans : list
            List of PinnaclePlan's available within the Pinnacle raw data in the path
            configured.
        """

        # Read patient info to populate patients plans
        if not self._plans:
            self._plans = []
            for plan in self.patient_info["PlanList"]:
                path_plan = os.path.join(self._path, f"Plan_{plan['PlanID']}")
                self._plans.append(PinnaclePlan(self, path_plan, plan))

        return self._plans

    @property
    def images(self):
        """Get the images available.

        Returns
        -------
        images : list
            List of PinnacleImage's available within the Pinnacle raw data in the path
            configured.
        """

        # Read patient info to populate patients images
        if not self._images:
            self._images = []
            for image in self.patient_info["ImageSetList"]:
                pi = PinnacleImage(self, self._path, image)

                # Check that image info exists to ensure the image is really available
                if pi.image_info:
                    self._images.append(pi)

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
                A regular expression specifying which ROIs to skip
                For example: RadCalc|normal_tissue
        """

        # Export Structures for plan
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
        """

        # Export dose for plan
        convert_dose(plan, export_path)

    @staticmethod
    def export_plan(plan, export_path="."):
        """Exports the RTPLAN DICOM modality.

        The Leaf Position Boundaries of each beam's MLC are the edges of
        the MLC leaf pairs of the beam's machine in 'plan.Pinnacle.Machines',
        the single machine record whose name and version the beam gives. The
        machine's leaf pairs must be listed from the most negative Y, be
        adjacent and be symmetric about Y = 0, as a Varian Millennium 120's
        are; no other layout is verified. Without them no boundaries are
        written, whatever the number of leaf pairs: 60 leaf pairs do not
        identify a Varian Millennium 120 or a Varian HD120. Every control
        point of a beam gives two leaf positions for each leaf pair of the
        machine. A beam whose 'UseMLC' is 0 does not use its MLC, as in
        Pinnacle's own RT Plan: it is written with its jaws only, and its
        leaf positions and the machine's leaf pairs are not read.

        Each beam is exported with its own control points, weights and
        isocentre. Step-and-shoot, static and Dynamic Arc beams are
        supported.

        The jaws and MLC are written in the IEC beam limiting device
        coordinates (PS3.3 Table C.8-50), as in a Pinnacle RT Plan. The
        machine in 'plan.Pinnacle.Machines' must name its Right, Left,
        Top and Bottom jaws (RightJawName, LeftJawName, TopJawName and
        BottomJawName) X1, X2, Y1 and Y2, which gives ASYMX from the
        negated Right position and the Left position, and ASYMY from the
        negated Top position and the Bottom position. Pinnacle gives each
        leaf pair as the X2 bank's position and then the X1 bank's. MLCX
        lists the X1 bank first, as the negated second value of each leaf
        pair, and then the X2 bank, as the first value, the leaf pairs in
        the order of the machine's leaf pair list, which is that of the
        Leaf Position Boundaries. For the Pinnacle 16.0 test data these
        equal Pinnacle's own RT Plan, the jaws to its whole millimetres. No
        other jaw naming or leaf pair order has been compared with
        Pinnacle's own RT Plan, so none is exported. RT Plan export is not
        validated; compare the result with an RT Plan exported by the same
        Pinnacle version.

        Parameters
        ----------
            plan : PinnaclePlan
                The plan for which the RT Plan should be exported.
            export_path : str, optional
                The file system path where the DICOM object should be
                exported to.

        Raises
        ------
            ValueError
                If the machine of a beam gives no MLC leaf pairs, or a
                different number from the beam's control points, or leaf
                pairs that are not listed from the most negative Y, not
                adjacent or not symmetric about Y = 0; if the machine does not
                name its Right, Left, Top and Bottom jaws, or names them other
                than X1, X2, Y1 and Y2; or if the control points of a beam
                give an odd number of leaf positions or different numbers of
                leaf pairs; or if a beam's 'UseMLC' is missing or is neither
                0 nor 1.
                If a beam has several control points and is neither step and
                shoot nor a Dynamic Arc; if the weights of a Dynamic Arc are
                not non-negative fractions that end with 0 and sum to 1 within
                1e-5; if the gantry turns both ways, by 180 degrees or more
                between control points, or against the plan's GantryIsCCW and
                GantryIsCW flags; or if the collimator or couch angle changes
                during a beam. No RT Plan is written.
        """

        # Export rtplan for plan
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
            self.logger.info(p.plan_info["PlanName"])

    def log_trial_names(self):
        """Outputs all trials found in the Pinnacle data to the log."""

        for p in self.plans:
            self.logger.info("### %s ###", p.plan_info["PlanName"])
            for t in p.trials:
                self.logger.info("- %s", t["Name"])

    def log_trial_names_in_plan(self, plan):
        """Outputs all trials found within a plan to the log.

        Parameters
        ----------
            plan : PinnaclePlan
                The plan for which to log the trials.
        """

        self.logger.info("### %s ###", plan.plan_info["PlanName"])
        self.logger.info(plan.path)
        for trial in plan.trials:
            self.logger.info("- %s", trial["Name"])
