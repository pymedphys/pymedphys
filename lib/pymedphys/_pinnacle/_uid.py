# Copyright (C) 2026 Matthew Jennings

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Generate a distinct series for each exported Pinnacle RT object."""

import hashlib
import json
import re
from pathlib import Path

from pymedphys._imports import pydicom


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
        "patient": plan.pinnacle.patient_info["MedicalRecordNumber"],
        "plan": plan.plan_info["PlanName"],
        "trial": plan.trial_info,
        "image_references": plan.primary_image.image_info if plan.primary_image else [],
        "excluded_rois": skip_pattern,
    }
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
