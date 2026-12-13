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

"""Map native Pinnacle positions to DICOM patient coordinates."""

from pymedphys._dicom.compat import format_decimal_string
from pymedphys._dicom.orientation import IMAGE_ORIENTATION_MAP


def _patient_position(plan) -> str:
    """Never place a plan or dose in a different frame from its landmarks."""
    position = plan.patient_position
    header = getattr(plan.primary_image, "image_header", None) or {}
    if header.get("patient_position") and header["patient_position"] != position:
        raise ValueError(
            "Inconsistent patient position in image header and plan setup."
        )
    return position


def _point_mm(patient_position: str, x: float, y: float, z: float) -> list[float]:
    """Convert native centimetres to patient millimetres without rounding."""
    if patient_position not in ("HFS", "HFP", "FFS", "FFP"):
        raise ValueError("Pinnacle export supports HFS, HFP, FFS, and FFP only.")
    orientation = IMAGE_ORIENTATION_MAP[patient_position]
    # Native x follows the first direction cosine vector, native y opposes
    # the second, and native z opposes their cross product.
    x_sign, y_sign = orientation[0], orientation[4]
    return [10 * x_sign * x, -10 * y_sign * y, -10 * x_sign * y_sign * z]


def _first_pixel_mm(patient_position, x, y, z, rows, row_spacing):
    """Map a Pinnacle dose plane in cm to its DICOM orientation and first centre.

    Pinnacle gives the lowest x and y centres. Stored columns increase in
    native x, and rows decrease in native y. Thus the first row starts at
    the highest y centre.
    """
    top_y = y + (rows - 1) * row_spacing
    position = _point_mm(patient_position, x, top_y, z)
    return IMAGE_ORIENTATION_MAP[patient_position], [
        format_decimal_string(component) for component in position
    ]
