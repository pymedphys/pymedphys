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

import datetime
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
# The most characters in one value of the texts that come from Pinnacle.
_LONGEST_TEXTS = {"SH": 16, "LO": 64, "ST": 1024}


def _fault(vr: str, value, *, several=False) -> str | None:
    """Return why DICOM can't hold this value, alone or as one of several, or None.

    See PS3.5, 6.2.
    """
    value = str(value)
    if re.search(_CONTROL if vr in _SHORT_TEXTS else _NOT_IN_LONG_TEXT, value):
        return "contains a control character, such as a tab or a line break"
    # A backslash separates the values of most texts (PS3.5, 6.4).
    if vr in _SHORT_TEXTS and "\\" in value:
        return "contains a backslash"
    if vr == "PN":
        return _name_fault(value, several)
    if vr == "CS" and not re.fullmatch("[A-Z0-9 _]{0,16}", value):
        return "isn't a code of up to 16 capital letters, digits, and underscores"
    longest = _LONGEST_TEXTS.get(vr)
    if longest and len(value) > longest:
        return f"has more than {longest} characters"
    return None


def _name_fault(name: str, several: bool) -> str | None:
    """Return why DICOM can't hold a person's name (PS3.5, 6.2.1), or None."""
    groups = name.split("=")
    if len(groups) > 3 or any(group.count("^") > 4 for group in groups):
        return "has more than three groups, or five parts in a group"
    # The limit of each group includes the "=" that ends it, or the space that
    # gives a single name an even length. That space doesn't count for the last
    # of several names (PS3.5, 6.4).
    padding = 0 if several else len(name) % 2
    if len(groups[-1]) + padding > 64 or any(len(group) > 63 for group in groups[:-1]):
        return "has more than 64 characters in a group"
    return None


def _plan_name(plan, vr: str) -> str | None:
    """Return the plan's whole name, or None if this kind of text can't hold it."""
    name = plan.plan_info.get("PlanName")
    if name is None or not str(name).strip() or _fault(vr, name):
        return None
    return str(name)


def _plan_label(plan) -> str:
    """Return the plan's name, or its folder's number if the name can't be a label.

    The RT Structure Set and the RT Plan have the same label, and the RT Plan
    adds ".0". Another text of each keeps a longer name.
    """
    label = _plan_name(plan, "SH")
    if label and len(label) <= _LONGEST_LABEL and "\x1b" not in label:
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


def _set_description(ds, keyword: str, plan):
    """Add the patient's comment as a description, if DICOM can hold it.

    Its line breaks and tabs become spaces.
    """
    comment = plan.pinnacle.patient_info["Comment"]
    if isinstance(comment, str):
        comment = re.sub(r"[ \t]*[\n\x85]\s*|\t", " ", comment)
    fault = _fault(pydicom.datadict.dictionary_VR(keyword), comment)
    if fault is None:
        setattr(ds, keyword, comment)
    else:
        plan.logger.warning(
            "DICOM can't hold the patient's comment as the %s, because it %s, so it "
            "was left out.",
            keyword,
            fault,
        )


def _date_and_time(plan) -> tuple[str, str]:
    """Return when the trial was saved, as DICOM writes it, or two empty texts."""
    # The trial has a more accurate time than the plan.
    source = plan.trial_info or plan.plan_info
    written = re.fullmatch(
        r"(\d{4})-(\d\d?)-(\d\d?)\s+(\d\d?):(\d\d?)(?::(\d\d?)(\.\d{1,6})?)?",
        str((source.get("ObjectVersion") or {}).get("WriteTimeStamp")).strip(),
        flags=re.ASCII,
    )
    try:
        saved = datetime.datetime(*(int(part or 0) for part in written.groups()[:6]))  # type: ignore[union-attr]
    except (AttributeError, ValueError):
        plan.logger.warning(
            "The time when this trial was saved can't be read, so its date and time "
            "were left out."
        )
        return "", ""
    date, time = re.sub("[-:]", "", saved.isoformat()).split("T")
    # Don't add seconds that weren't written.
    return date, time + (written[7] or "") if written[6] else time[:4]


def _check_single_values(ds):
    """Refuse a text that DICOM would read as several values, or can't hold."""
    for element in ds.iterall():
        if element.VR not in _SHORT_TEXTS + _LONG_TEXTS:
            continue
        values = element.value if element.VM > 1 else [element.value]
        several = element.VM > 1
        faults = (_fault(element.VR, value, several=several) for value in values)
        fault = next(filter(None, faults), None)
        # pydicom has already split a text with a backslash.
        if element.VM > 1 and pydicom.datadict.dictionary_VM(element.tag) == "1":
            fault = fault or "contains a backslash"
        if fault:
            raise ValueError(
                f"DICOM can't hold this plan's {element.keyword}, because it {fault}."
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
