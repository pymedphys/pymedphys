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

"""Geometry shared by the Pinnacle raw image and dose exporters."""

from pymedphys._imports import pydicom

from pymedphys._dicom.orientation import IMAGE_ORIENTATION_MAP


def _ds(value):
    """Return a DICOM decimal string of at most 16 characters."""
    return pydicom.valuerep.format_number_as_ds(float(value))


def _first_pixel_mm(patient_position, x, y, z, rows, row_spacing):
    """Map a Pinnacle plane in cm to its DICOM orientation and first centre.

    Pinnacle gives the lowest x and y centres. Stored columns increase in
    native x, and rows decrease in native y. Thus the first row starts at
    the highest y centre. Native z increases towards the feet. Its patient
    direction is opposite to the DICOM slice normal in all four positions.
    """
    if patient_position not in ("HFS", "HFP", "FFS", "FFP"):
        raise ValueError("Pinnacle export supports HFS, HFP, FFS, and FFP only.")
    orientation = IMAGE_ORIENTATION_MAP[patient_position]
    x_sign, y_sign = orientation[0], orientation[4]
    top_y = y + (rows - 1) * row_spacing
    position = [x_sign * x, -y_sign * top_y, -x_sign * y_sign * z]
    return orientation, [_ds(10 * component) for component in position]
