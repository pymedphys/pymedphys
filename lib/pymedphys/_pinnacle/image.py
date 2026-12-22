# Copyright (C) 2026 Jeffrey D. Cooney
# Copyright (C) 2026 Marchant Van der Walt
# Copyright (C) 2026 Matthew Jennings
# Copyright (C) 2019 South Western Sydney Local Health District,
# University of New South Wales

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

# This work is derived from:
# https://github.com/AndrewWAlexander/Pinnacle-tar-DICOM
# which is released under the following license:

# Copyright (c) [2017] [Colleen Henschel, Andrew Alexander]

# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:

# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.

# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.


import hashlib
import math
import re
import shutil
import stat
import tempfile
from pathlib import Path

from pymedphys._imports import pydicom


from ._metadata import _check_image_uids
from .pinnacle_image import image_set_path, is_image_file


def _safe_dicom_export_path(export_path: str | Path, filename: str) -> Path:
    """Allow only the fixed image prefixes and a hexadecimal UID digest."""
    if not re.fullmatch(r"(?:CT|IM)\.[0-9a-f]{64}\.dcm", filename):
        raise ValueError("Unsafe Pinnacle DICOM export filename")

    target = Path(export_path) / filename
    try:
        entry = target.lstat()
    except FileNotFoundError:
        return target
    except OSError:
        raise ValueError("Cannot check Pinnacle DICOM output path") from None
    if not stat.S_ISREG(entry.st_mode) or (
        getattr(entry, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    ):
        raise ValueError("Unsafe Pinnacle DICOM output path")
    return target


def _copy_originals(files: dict[Path, str], export_path: str | Path, logger) -> None:
    """Stage private copies before replacing any names in a stable directory."""
    targets = {
        source: _safe_dicom_export_path(export_path, name)
        for source, name in files.items()
    }
    try:
        with tempfile.TemporaryDirectory(dir=export_path) as staging:
            copies = {}
            for source, target in targets.items():
                with (
                    source.open("rb") as original,
                    tempfile.NamedTemporaryFile(dir=staging, delete=False) as output,
                ):
                    shutil.copyfileobj(original, output)
                    copies[Path(output.name)] = target
            # Never open an existing file for writing. Even an ordinary
            # file can have a second name outside the selected directory.
            for copy, target in copies.items():
                copy.replace(target)
                logger.info("Exported original DICOM image.")
    except OSError:
        raise OSError("Could not copy the original Pinnacle DICOM images.") from None


def _image_references(image_info):
    """Index one source series by its unique SOP Instance UIDs."""
    _check_image_uids(image_info)
    series = image_info[0].get("SeriesUID")
    if not series:
        raise ValueError("Missing Pinnacle series reference.")
    references = {}
    for info in image_info:
        uid = info.get("InstanceUID")
        if not uid or uid in references or info.get("SeriesUID") != series:
            raise ValueError("Inconsistent or duplicate Pinnacle image references.")
        references[uid] = info
    return references


def _check_original_ct(ds):
    """Refuse missing calibration or invalid geometry without rewriting the CT."""
    if (
        ds.get("Modality") != "CT"
        or not ds.get("RescaleSlope")
        or ds.get("RescaleIntercept") is None
        or not math.isfinite(ds.RescaleSlope)
        or not math.isfinite(ds.RescaleIntercept)
    ):
        raise ValueError("Missing or invalid calibration in the original DICOM CT.")
    for name, size in (
        ("ImagePositionPatient", 3),
        ("ImageOrientationPatient", 6),
        ("PixelSpacing", 2),
    ):
        values = ds.get(name)
        if (
            values is None
            or ds.data_element(name).VM != size
            or any(not math.isfinite(value) or len(str(value)) > 16 for value in values)
        ):
            raise ValueError("Invalid coordinates in the original DICOM CT.")


def _preflight_image(image) -> tuple[dict[Path, str], bool]:
    """Require matching DICOM originals before exporting any selected series.

    An ImageSet header and raw words do not establish the rescale slope
    and intercept, or even whether the original stored values were changed.
    A guessed intercept can shift the whole volume by 24 HU. Never write
    different pixels under the original SOP Instance UID.
    """
    directory = image_set_path(image.path, image.image.get("ImageSetID"), ".DICOM")
    files = {}
    mismatch = False
    if directory.is_dir():
        refs = _image_references(image.image_info)
        seen = set()
        patient = image.pinnacle.patient_info
        originals = [path for path in directory.iterdir() if is_image_file(path)]
        for path in originals:
            # Inspect the metadata and pixel data tag without loading a volume.
            ds = pydicom.dcmread(path, force=True, defer_size=1024)
            uid = ds.get("SOPInstanceUID")
            if not uid and path.suffix.lower() != ".dcm":
                # Native backups may include non-image files.
                continue
            ref = refs.get(uid)
            if (
                not ref
                or uid in seen
                or ds.get("SOPClassUID")
                != ref.get("ClassUID", pydicom.uid.CTImageStorage)
                or ds.file_meta.get("MediaStorageSOPInstanceUID") != uid
                or ds.file_meta.get("MediaStorageSOPClassUID") != ds.SOPClassUID
            ):
                raise ValueError("Invalid or duplicate original DICOM identity.")
            if (
                ds.get("StudyInstanceUID") != ref["StudyInstanceUID"]
                or ds.get("SeriesInstanceUID") != ref["SeriesUID"]
                or ds.get("FrameOfReferenceUID") != ref["FrameUID"]
            ):
                raise ValueError(
                    "Original DICOM identity differs from the Pinnacle image references."
                )
            if "PixelData" not in ds:
                raise ValueError("Missing pixel data in the original DICOM image.")
            if ds.SOPClassUID == pydicom.uid.CTImageStorage:
                _check_original_ct(ds)

            # Some backups have different demographics in the original CT
            # and Pinnacle despite matching instance, series, and frame UIDs.
            if (
                str(ds.get("PatientName", "")).rstrip("^")
                != patient["FullName"].rstrip("^")
                or ds.get("PatientID", "") != patient["MedicalRecordNumber"]
                or ds.get("PatientBirthDate", "") != patient["DOB"]
            ):
                mismatch = True
            seen.add(uid)
            digest = hashlib.sha256(uid.encode("ascii")).hexdigest()
            prefix = "CT" if ds.get("Modality") == "CT" else "IM"
            files[path] = f"{prefix}.{digest}.dcm"

    if not files:
        raise ValueError(
            "Cannot establish CT calibration from Pinnacle raw pixels. "
            "Supply the original DICOM series or export only RT objects."
        )
    return files, mismatch


def convert_image(image, export_path):
    """Preserve the original DICOM bytes, including any digital signatures."""
    files, mismatch = _preflight_image(image)
    if mismatch:
        image.logger.warning(
            "Patient details differ between original DICOM images and "
            "Pinnacle. Do not use or combine these images and RT objects "
            "until you have checked and reconciled the discrepancy."
        )
    if len(files) != len(image.image_info):
        image.logger.warning(
            "Incomplete original DICOM series. Missing images will not be "
            "reconstructed. Recover them before using the image references."
        )
    _copy_originals(files, export_path, image.logger)
