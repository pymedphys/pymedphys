# Copyright (C) 2026 Matthew Jennings
# Copyright (C) 2026 Marchant Van der Walt
# Copyright (C) 2020 Cancer Care Associates

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.


def convert_patient_name_from_split(last_name: object, first_name: object) -> str:
    patient_name = f"{str(last_name).upper()}, {str(first_name).lower().capitalize()}"

    return patient_name


def convert_patient_name(original_patient_name: object) -> str:
    # "=" separates the alphabetic, ideographic, and phonetic component groups
    # of a DICOM Person Name (DICOM PS3.5 Section 6.2.1.2). Only the
    # alphabetic group is split into names.
    return format_single_name(str(original_patient_name).partition("=")[0])


def format_single_name(original_patient_name: str) -> str:
    """Format one name, preserving literal equals signs in non-DICOM text."""
    if "^" in original_patient_name:
        patient_split = original_patient_name.split("^")
    elif ", " in original_patient_name:
        patient_split = original_patient_name.split(", ")
    else:
        raise ValueError(
            "Expected input to be either LASTNAME^FIRSTNAME or LASTNAME, FIRSTNAME."
        )

    # TODO: In the future it would be "nice" to handle multiple names here
    patient_name = convert_patient_name_from_split(*patient_split[0:2])

    return patient_name


NO_PATIENT_NAME_LABEL = "(no patient name)"


def _has_family_or_given_name(group: str) -> bool:
    # A middle name, prefix, or suffix alone would format as just ", ".
    return any(part.strip() for part in group.split("^", 2)[:2])


def convert_dicom_patient_name_for_display(person_name: object) -> str:
    """Format a DICOM Person Name as a label, whatever component groups it has.

    Prefer the alphabetic group, including a family name on its own.
    DICOM PS3.5 Section 6.2.1.2 permits an absent alphabetic group.
    Ignore groups with neither a family nor a given name. If the alphabetic
    group is unusable, prefer a later group with a caret, then the first
    remaining family name. Use a placeholder if none qualifies.

    Parameters
    ----------
    person_name
        The Person Name value, converted with ``str``.

    Returns
    -------
    str
        The label. It never raises for a Person Name, so that a plan with an
        unusual name still loads.
    """
    alphabetic, *other_groups = str(person_name).split("=")
    if _has_family_or_given_name(alphabetic):
        # Only a caret separates DICOM components. A comma and space can
        # be part of the family name, even when there is no given name.
        if "^" in alphabetic:
            return convert_patient_name(alphabetic)
        return alphabetic.strip().upper()

    groups = [group for group in other_groups if _has_family_or_given_name(group)]
    for group in groups:
        if "^" in group:
            return convert_patient_name(group)

    return groups[0].strip().upper() if groups else NO_PATIENT_NAME_LABEL
