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
    patient_directory = pathlib.Path(patient_directory)
    parts = patient_directory.name.split("~", maxsplit=1)
    if len(parts) != 2 or not parts[1]:
        raise ValueError("Invalid Monaco patient directory name")

    patient_id = parts[1]
    demographic_file = patient_directory.joinpath(f"demographic.{patient_id}")

    # A clinical archive may contain symlinked files. Do not let an alias
    # substitute another patient's demographic record or escape the selected
    # directory. Keep full patient paths and IDs out of diagnostic messages.
    if demographic_file.is_symlink() or not demographic_file.is_file():
        raise ValueError("Monaco demographic file is missing or unsafe")
    if demographic_file.resolve().parent != patient_directory.resolve():
        raise ValueError("Monaco demographic file is outside the patient directory")

    read_monaco_file = utility.create_read_monaco_file()

    contents = read_monaco_file(demographic_file)
    patient_name = contents.split("\n")[2]

    try:
        patient_name = pmp_util_patient.convert_patient_name(patient_name)
    except:  # pylint: disable = bare-except  # noqa: E722
        pass

    return patient_name
