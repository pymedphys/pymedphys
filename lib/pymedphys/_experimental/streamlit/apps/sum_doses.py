# Copyright (C) 2026 Jeff (jdotc1)
# Copyright (C) 2021, 2026 Matthew Jennings

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.


import hashlib
import io
import warnings
from typing import BinaryIO, List, Sequence

from pymedphys._imports import pydicom
from pymedphys._imports import streamlit as st

from pymedphys._dicom.dose import sum_doses_in_datasets
from pymedphys._dicom.utilities import pretty_patient_name
from pymedphys._streamlit import categories

CATEGORY = categories.DRAFT
TITLE = "Sum Coincident DICOM Doses"


def main():
    left_column, right_column = st.columns(2)

    with left_column:
        st.write("## Upload DICOM RT Dose files")
        files: Sequence[BinaryIO] = st.file_uploader(
            "Upload at least two DICOM RT Dose files whose doses you'd "
            "like to add together. The first file uploaded will be "
            "used as a template for the summed DICOM RT Dose file.",
            ["dcm"],
            accept_multiple_files=True,
        )

    if not files:
        st.stop()

    try:
        datasets = _load_and_check_files_valid(files)
    except ValueError as e:
        st.write(e)
        st.stop()

    if st.button("Click to Sum Doses"):
        if len(datasets) < 2:
            st.error("Please upload at least two DICOM RT Dose files.")
            return

        with right_column:
            st.write(
                f"""

                ## Details

                * Patient ID: `{datasets[0].PatientID}`
                * Patient Name: `{pretty_patient_name(datasets[0]) if datasets[0].get("PatientName") else "Unavailable"}`
                """
            )

        st.write("---")
        st.write("Summing doses...")

        try:
            ds_summed = _sum_doses_showing_warnings(datasets)
            payload = _summed_dicom_bytes(ds_summed)
        except ValueError:
            st.error(
                "Check the dose types, scaling, frames of reference, plan references, and grid alignment."
            )
            return
        # Streamlit samples large files when calculating their download IDs.
        digest = hashlib.sha256(payload).hexdigest()
        st.write("Done!")
        st.download_button(
            "Download summed DICOM RT Dose",
            data=payload,
            file_name=f"RD.Summed-{digest}.dcm",
            mime="application/dicom",
            on_click="ignore",
        )


def _sum_doses_showing_warnings(datasets):
    # Streamlit only logs Python warnings. Show them, including a grid
    # mismatch that is accepted without resampling, to the person summing.
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", UserWarning)
        ds_summed = sum_doses_in_datasets(datasets)

    for warning in caught:
        st.warning(str(warning.message))

    return ds_summed


def _load_and_check_files_valid(
    files: Sequence[BinaryIO],
) -> List["pydicom.dataset.Dataset"]:
    ds0 = _load_dicom_file(files[0])
    datasets = [ds0]

    for fh in files[1:]:
        ds = _load_dicom_file(fh)

        if ds.get("PatientID") != ds0.get("PatientID"):
            # Never produce a combined treatment dose for different patients.
            # This diagnostic must not echo identifiers or input filenames.
            raise ValueError("The RT Dose files have different patient identifiers.")

        datasets.append(ds)

    # A file offered for export needs identifiers even when an in-memory
    # calculation on synthetic data can proceed without them.
    for dataset in datasets:
        if not dataset.get("PatientID") or not dataset.get("FrameOfReferenceUID"):
            raise ValueError("Each dose needs a patient ID and frame of reference.")
        if dataset.get("SOPClassUID") != pydicom.uid.RTDoseStorage:
            raise ValueError("Each file must use the RT Dose Storage SOP Class.")
        instance = dataset.get("SOPInstanceUID")
        if not instance or not pydicom.uid.UID(instance).is_valid:
            raise ValueError("Each dose needs a valid SOP Instance UID.")
        if not dataset.get("ReferencedRTPlanSequence"):
            raise ValueError("Each dose needs a reference to its RT Plan.")
        if dataset.get("DoseType") != ds0.get("DoseType"):
            raise ValueError("Use the same Dose Type for every uploaded file.")

    return datasets


def _load_dicom_file(fh: BinaryIO):
    try:
        ds = pydicom.dcmread(fh)
    except pydicom.errors.InvalidDicomError as e:
        raise ValueError("An uploaded file is not a valid DICOM file") from e

    try:
        _validate_dicom_dataset(ds)
    except ValueError:
        st.error("Unable to validate an uploaded DICOM file:")

        raise

    return ds


def _validate_dicom_dataset(ds):
    if ds.get("Modality") != "RTDOSE":
        raise ValueError("DICOM dataset is not RT Dose")

    if ds.get("DoseSummationType") != "PLAN":
        raise ValueError("DICOM dataset is not a 'plan' dose")

    if ds.get("DoseUnits") != "GY":
        raise ValueError("DICOM dataset must contain absolute dose")


def _summed_dicom_bytes(ds: "pydicom.dataset.Dataset") -> bytes:
    """Serialise RT Dose without writing to shared static files."""
    destination = io.BytesIO()
    ds.save_as(destination, enforce_file_format=True)
    return destination.getvalue()
