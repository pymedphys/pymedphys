# Copyright (C) 2026 Matthew Jennings
# Copyright (C) 2026 Jeffrey D. Cooney
# Copyright (C) 2019 Cancer Care Associates and Simon Biggs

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

from pymedphys._utilities import patient as pmp_util_patient

from . import utility


def read_patient_name(patient_directory):
    """Read the third line of the demographic file in a stable Monaco export.

    The second field of the folder name supplies the demographic suffix.
    Reject redirected patient folders and linked or unreadable files.
    """
    patient_directory = pathlib.Path(patient_directory)
    parts = patient_directory.name.split("~", maxsplit=2)
    if len(parts) < 2 or not parts[1]:
        raise ValueError("Invalid Monaco patient directory name")

    demographic_file = patient_directory / f"demographic.{parts[1]}"
    try:
        if patient_directory.is_symlink() or patient_directory.is_junction():
            raise ValueError("Redirected Monaco folder")
        if (
            demographic_file.is_symlink()
            or not demographic_file.is_file()
            or demographic_file.stat().st_nlink > 1
            or demographic_file.resolve(strict=True).parent
            != patient_directory.resolve(strict=True)
        ):
            raise ValueError("Unsafe Monaco record")

        # Retain the shared Windows reader. Its native errors and Python
        # filesystem and decoding errors can all carry source details.
        contents = utility.create_read_monaco_file()(demographic_file)
        patient_name = contents.split("\n")[2]
    except Exception:  # pylint: disable=broad-exception-caught
        raise ValueError("Monaco demographic file is missing or unsafe") from None

    try:
        patient_name = pmp_util_patient.convert_patient_name(patient_name)
    except:  # pylint: disable = bare-except  # noqa: E722
        pass

    return patient_name
