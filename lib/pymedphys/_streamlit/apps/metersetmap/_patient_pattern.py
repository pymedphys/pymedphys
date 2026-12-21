# Copyright (C) 2026 Jeff (jdotc1)

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Treat patient identifiers as literal filesystem path components."""

import glob


def escape_patient_id(patient_id: str) -> str:
    """Escape glob metacharacters after rejecting directory traversal."""
    if (
        not isinstance(patient_id, str)
        or "\x00" in patient_id
        or any(separator in patient_id for separator in ("/", "\\"))
        or patient_id in (".", "..")
    ):
        raise ValueError("patient ID must be one literal path component")
    return glob.escape(patient_id)
