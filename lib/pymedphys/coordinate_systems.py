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

# pyright: strict

"""Conversions between the "DICOM patient", "IEC patient", and "IEC fixed" systems.

:func:`convert_points` converts positions, and :func:`transform` gives the
4 by 4 matrix of a conversion. Between the two patient systems the relation
is fixed. Between "IEC fixed", which is fixed in the treatment room, and
either patient system, a :class:`PatientSetup` says where the patient is:
the Patient Position, the isocentre, and the table angles.

The module's "IEC patient" has the origin of "DICOM patient", following the
relation in the note to DICOM PS3.3 C.8.8, a rotation with no offset. For an
IEC patient frame centred elsewhere, :func:`convert_points` shows how to
apply the offset: add the frame's origin, converted to "IEC patient", to
the frame's coordinates before converting them, and subtract it to express
converted points in that frame. A conversion between "IEC fixed" and either
patient system takes the isocentre to the origin of "IEC fixed", so the
points and the isocentre must be in the same patient frame.

The reference page states each system's definition and its source, the
points that DICOM's text does not settle and that are not yet verified
against IEC 61217, and what is not covered.
"""

from ._coordinate_systems.setup import PatientPosition, PatientSetup
from ._coordinate_systems.transforms import (
    DICOM_PATIENT,
    IEC_FIXED,
    IEC_PATIENT,
    convert_points,
    transform,
)

__all__ = [
    "DICOM_PATIENT",
    "IEC_PATIENT",
    "IEC_FIXED",
    "PatientPosition",
    "PatientSetup",
    "transform",
    "convert_points",
]
