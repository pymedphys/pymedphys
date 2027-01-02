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

"""Identify the input data and derived objects of a Pinnacle RT export."""

import hashlib
import json
import re
from pathlib import Path

from pymedphys._imports import pydicom


def _check_image_uids(image_info):
    """Require one study and frame and check every supplied identifier."""
    if not image_info:
        raise ValueError("Missing Pinnacle image references.")
    required = ("StudyInstanceUID", "FrameUID")
    for frame in image_info:
        for key in (*required, "SeriesUID", "InstanceUID", "ClassUID"):
            if key not in frame and key not in required:
                continue
            value = frame.get(key)
            if (
                not isinstance(value, str)
                or len(value) > 64
                or not re.fullmatch(pydicom.uid.RE_VALID_UID, value)
            ):
                raise ValueError(f"Missing or invalid Pinnacle {key}.")

    for key in required:
        if any(frame[key] != image_info[0][key] for frame in image_info):
            raise ValueError(
                f"Inconsistent or duplicate Pinnacle image references. "
                f"All slices must have the same {key}."
            )


def _set_study_attributes(ds, patient_info):
    """Supply the Type 2 fields without guessing unknown demographics."""
    codes = {"F": "F", "FEMALE": "F", "M": "M", "MALE": "M", "O": "O", "OTHER": "O"}
    label = str(patient_info.get("Gender", "")).strip().upper()
    ds.PatientSex = codes.get(label, "")
    ds.ReferringPhysicianName = patient_info.get("ReferringPhysician", "")
    ds.OperatorsName = ""
    ds.SeriesNumber = ""


# The RT Plan's label has up to 16 characters, and ends with ".0".
_LONGEST_LABEL = 14
# DICOM's short texts allow no control character except ESC (PS3.5, 6.2).
_CONTROL = r"[\x00-\x1a\x1c-\x1f\x7f-\x9f]"
_SHORT_TEXTS = ("AE", "AS", "CS", "DA", "DT", "LO", "PN", "SH", "TM", "UC", "UI")
# Its long texts can also have tabs, line breaks, and form feeds.
_LONG_TEXTS = ("LT", "ST", "UT")
_NOT_IN_LONG_TEXT = r"[\x00-\x08\x0b\x0e-\x1a\x1c-\x1f\x7f-\x9f]"


def _plan_label(plan) -> str:
    """Return the plan's name, or its folder's number if DICOM can't hold the name.

    A label needs a value. A backslash would separate two values, and control
    characters aren't allowed (PS3.5, 6.2). The RT Plan's label adds ".0", and
    can't be longer than 16 characters. Long names are still written in full, as
    before, except those with a closing brace, which 0.41.0 never read.
    """
    name = plan.plan_info.get("PlanName")
    label = "" if name is None else str(name)
    too_long = "}" in label and len(label) > _LONGEST_LABEL
    if label.strip() and not too_long and not re.search(rf"[\\\x1b]|{_CONTROL}", label):
        return label
    label = f"Folder {plan.plan_info['PlanID']}"
    if len(label) > _LONGEST_LABEL:
        raise ValueError(
            "DICOM can't hold this plan's name as a label, and its identifier is "
            "too long to use instead."
        )
    plan.logger.warning(
        "DICOM can't hold this plan's name as a label, so the label is '%s'.", label
    )
    return label


def _comment_on_one_line(patient_info):
    """Return the patient's comment without the line breaks and tabs.

    The Study Description can't have them.
    """
    comment = patient_info["Comment"]
    if isinstance(comment, str):
        comment = re.sub(r"[ \t]*[\n\x85]\s*|\t", " ", comment)
    return comment


def _check_single_values(ds):
    """Refuse a text that DICOM would read as several values, or can't hold.

    Every text in a Pinnacle file can hold a backslash, which separates
    the values of most text elements (PS3.5, 6.4). Only long texts, such as a
    description, can have tabs and line breaks.
    """
    for element in ds.iterall():
        values = element.value if element.VM > 1 else [element.value]
        refused = _CONTROL if element.VR in _SHORT_TEXTS else _NOT_IN_LONG_TEXT
        if element.VR in _SHORT_TEXTS + _LONG_TEXTS and any(
            re.search(refused, str(value)) for value in values
        ):
            raise ValueError(
                f"DICOM can't hold this plan's {element.keyword}, because it "
                "contains a control character, such as a tab or a line break."
            )
        if element.VM > 1 and pydicom.datadict.dictionary_VM(element.tag) == "1":
            raise ValueError(
                f"DICOM can't hold this plan's {element.keyword}, because it "
                "contains a backslash."
            )


def _series_uid(plan, instance_uid: str) -> str:
    """Keep series stable across repeated exports of one SOP instance."""
    prefix = getattr(plan, "uid_prefix", pydicom.uid.PYDICOM_ROOT_UID)
    return pydicom.uid.generate_uid(
        prefix=f"{prefix}4.", entropy_srcs=[str(instance_uid)]
    )


def _export_digest(plan, skip_pattern: str) -> str:
    """Bind linked RT instances to one native trial and export selection.

    The previous concatenation could not distinguish e.g. ("AB", "C")
    from ("A", "BC"). Include a format version to isolate the corrected
    reconstruction from historical exports of the same trial.
    """
    source = {
        "format": "pymedphys.pinnacle.0.42.0",
        "patient": plan.pinnacle.patient_info,
        "plan": plan.plan_info,
        # Include the parsed inputs used in the calculation. Callers can
        # modify them in memory without changing the corresponding files.
        # RTSTRUCT adds a derived refpoint to each marker on first use.
        "points": [
            {k: v for k, v in point.items() if k != "refpoint"} for point in plan.points
        ],
        "position": plan.patient_position,
        "trial": plan.trial_info,
        "image_references": plan.primary_image.image_info if plan.primary_image else [],
        "excluded_rois": skip_pattern,
    }
    if (Path(plan.path) / "plan.Pinnacle.Machines").is_file():
        source["machine"] = plan.machine_info
    paths = {"plan.roi", "plan.PatientSetup", "plan.Points", "plan.Pinnacle.Machines"}
    for beam in plan.trial_info.get("BeamList") or []:
        match = re.search(r"\d+", str(beam.get("DoseVolume", "")))
        if match:
            paths.add(f"plan.Trial.binary.{match.group().zfill(3)}")
    digests = {}
    for name in sorted(paths):
        path = Path(plan.path) / name
        if path.is_file():
            with path.open("rb") as stream:
                digests[name] = hashlib.file_digest(stream, "sha256").hexdigest()
    source["files"] = digests
    return hashlib.sha256(json.dumps(source, default=str).encode()).hexdigest()
