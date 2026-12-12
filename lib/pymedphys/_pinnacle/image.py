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


import math
import os

from pymedphys._imports import numpy as np
from pymedphys._imports import pydicom

from ._geometry import _ds, _first_pixel_mm
from .constants import GImplementationClassUID, GTransferSyntaxUID


def check_square_image(x_dim: int, y_dim: int) -> None:
    """Refuse an image set whose X and Y dimensions differ.

    No test data yet shows how Pinnacle orders the pixel values of such an
    image set, so the Rows and Columns of the CT files created from it
    cannot be checked.

    Parameters
    ----------
    x_dim, y_dim : int
        Numbers of columns and rows in the raw image set.
    """
    if x_dim != y_dim:
        raise ValueError(
            "Images where the X and Y dimensions are not equal are not "
            "currently supported. Use the original DICOM CT series or an "
            "independently verified replacement."
        )


def _raw_geometry(header, image_info):
    """Validate the entire series before writing any raw CT slice."""
    try:
        columns, rows, slices = (int(header[f"{axis}_dim"]) for axis in "xyz")
        spacing = [float(header[f"{axis}_pixdim"]) for axis in "xyz"]
        # These native centres can be far from a centred field of view.
        # x_start and y_start can include unrelated shifts in the same file.
        x, y = (float(header[f"{axis}_start_dicom"]) for axis in "xy")
        if (
            min(columns, rows, slices) < 1
            or len(image_info) != slices
            or not np.isfinite(spacing).all()
            or min(spacing) <= 0
        ):
            raise ValueError
        if (
            header.get("modality", "CT") != "CT"
            or int(header["byte_order"]) != 0
            or int(header.get("bytes_pix", 2)) != 2
        ):
            raise ValueError
        planes = [
            _first_pixel_mm(
                header["patient_position"],
                x,
                y,
                float(info["TablePosition"]),
                rows,
                spacing[1],
            )
            for info in image_info
        ]
    except (ValueError, TypeError, KeyError, OverflowError) as error:
        raise ValueError(
            "Cannot locate or decode the raw CT. Check x_start_dicom, "
            "y_start_dicom, TablePosition, dimensions, spacing, little-endian "
            "16-bit pixels, and HFS, HFP, FFS, or FFP orientation. "
            "Use the original DICOM CT series if available."
        ) from error
    return (slices, rows, columns), spacing, planes


def _validated_raw_ct(image):
    """Check the geometry and raw file length before any slice is written."""
    image_header = image.image_header
    if not image_header:
        raise ValueError("Missing image header. Use the original DICOM CT series.")
    shape, spacing, planes = _raw_geometry(image_header, image.image_info)
    check_square_image(shape[2], shape[1])
    img_file = os.path.join(image.path, f"ImageSet_{image.image['ImageSetID']}.img")
    if not os.path.isfile(img_file) or os.path.getsize(img_file) != 2 * math.prod(
        shape
    ):
        raise ValueError(
            "Raw CT file missing or size differs from the declared dimensions. "
            "Use the original DICOM CT series."
        )
    return img_file, shape, spacing, planes


def _dicom_directory(image):
    return os.path.join(image.path, f"ImageSet_{image.image['ImageSetID']}.DICOM")


def _preflight_image(image):
    """Native DICOM files already contain their own geometry."""
    if not os.path.isdir(_dicom_directory(image)):
        _validated_raw_ct(image)


def create_image_files(image, export_path):
    """Reconstruct native Pinnacle CT slices when DICOM files are missing."""
    patient_info = image.pinnacle.patient_info
    image_header = image.image_header
    image_info = image.image_info
    image_set = image.image_set
    img_file, shape, spacing, planes = _validated_raw_ct(image)
    pixels = np.memmap(img_file, mode="r", dtype="<i2", shape=shape)
    modality = "CT"
    for info, frame, (orientation, position) in zip(
        image_info, pixels, planes, strict=True
    ):
        instuid = info["InstanceUID"]
        classuid = info["ClassUID"]
        slicenum = info["SliceNumber"]

        dateofscan = image_set["scan_date"]
        timeofscan = image_set["scan_time"]

        file_meta = pydicom.dataset.FileMetaDataset()
        file_meta.MediaStorageSOPClassUID = classuid
        file_meta.MediaStorageSOPInstanceUID = instuid
        file_meta.TransferSyntaxUID = GTransferSyntaxUID
        # this value remains static since implementation for creating
        # file is the same
        file_meta.ImplementationClassUID = GImplementationClassUID

        image_file_name = f"{modality}.{instuid}.dcm"
        ds = pydicom.dataset.FileDataset(
            image_file_name, {}, file_meta=file_meta, preamble=b"\x00" * 128
        )

        ds.SpecificCharacterSet = "ISO_IR 100"
        ds.ImageType = ["ORIGINAL", "PRIMARY", "AXIAL"]
        ds.AccessionNumber = ""
        ds.SOPClassUID = classuid
        ds.SOPInstanceUID = instuid
        ds.StudyDate = dateofscan
        ds.SeriesDate = dateofscan
        ds.AcquisitionDate = dateofscan
        ds.ContentDate = dateofscan
        ds.AcquisitionTime = timeofscan
        ds.Modality = modality
        # This should come from Manufacturer in header, but for some
        # patients it isn't set??
        ds.Manufacturer = ""
        ds.StationName = modality
        ds.PatientName = patient_info["FullName"]
        ds.PatientID = patient_info["MedicalRecordNumber"]
        ds.PatientBirthDate = patient_info["DOB"]
        ds.BitsAllocated = 16
        ds.BitsStored = 16
        ds.HighBit = 15
        ds.PixelRepresentation = 1
        ds.RescaleIntercept = -1024
        ds.RescaleSlope = 1.0
        # ds.kvp = ?? This should be peak kilovoltage output of x ray
        # generator used
        ds.PatientPosition = image_header["patient_position"]
        ds.SliceThickness = _ds(spacing[2] * 10)
        ds.NumberOfSlices = shape[0]
        ds.FrameOfReferenceUID = info["FrameUID"]
        ds.StudyInstanceUID = info["StudyInstanceUID"]
        ds.SeriesInstanceUID = info["SeriesUID"]
        ds.InstanceNumber = slicenum
        ds.ImagePositionPatient = position
        ds.ImageOrientationPatient = orientation
        ds.PositionReferenceIndicator = ""
        ds.SliceLocation = position[2]
        ds.SamplesPerPixel = 1
        ds.PhotometricInterpretation = "MONOCHROME2"
        # Image Orientation (Patient) puts each row along x, so Columns is
        # the number of X pixels in a row and Rows the number of Y pixels, as
        # in the RT Dose export. Pixel Spacing is the spacing between
        # adjacent rows (Y) and then between adjacent columns (X) (DICOM
        # PS3.3 C.7.6.2.1.1 and 10.7.1.3).
        ds.Rows, ds.Columns = shape[1:]
        ds.PixelSpacing = [_ds(spacing[1] * 10), _ds(spacing[0] * 10)]
        ds.PixelData = frame.tobytes()

        output_file = os.path.join(export_path, image_file_name)
        image.logger.info("Creating CT slice.")
        ds.save_as(output_file)


def convert_image(image, export_path):
    image.logger.debug(
        "Converting image patient name, birthdate and id to match pinnacle"
    )

    dicom_directory = _dicom_directory(image)
    if not os.path.isdir(dicom_directory):
        image.logger.info("Dicom Image files do not exist. Creating image files")
        create_image_files(image, export_path)
        return

    for file in os.listdir(dicom_directory):
        imageds = pydicom.dcmread(os.path.join(dicom_directory, file), force=True)

        imageds.PatientName = image.pinnacle.patient_info["FullName"]
        imageds.PatientID = image.pinnacle.patient_info["MedicalRecordNumber"]
        imageds.PatientBirthDate = image.pinnacle.patient_info["DOB"]

        if "SOPInstanceUID" not in imageds:
            image.logger.warning("Unable to process image without a SOP Instance UID.")
            continue

        output_file = os.path.join(
            export_path, f"{image.image['Modality']}.{imageds.SOPInstanceUID}.dcm"
        )

        imageds.save_as(output_file, enforce_file_format=True)
        image.logger.info("Exported original DICOM image.")
