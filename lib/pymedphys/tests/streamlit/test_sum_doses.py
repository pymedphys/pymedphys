# Copyright (C) 2026 Jeff (jdotc1)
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

"""The sum doses app shows grid-mismatch warnings that Streamlit only logs."""

import hashlib
import io
from unittest import mock

from pymedphys._imports import numpy as np
from pymedphys._imports import pydicom
from pymedphys._imports import pytest

from pymedphys._dicom.dose import dose_from_dataset
from pymedphys.tests.dicom._synthetic_rtdose import rtdose

pytest.importorskip("streamlit")

# pylint: disable = wrong-import-position, protected-access
from pymedphys._experimental.streamlit.apps import sum_doses  # noqa: E402


def _datasets(shift_mm):
    reference = rtdose("HFS")
    shifted = rtdose("HFS", position=(100.0 + shift_mm, -200.0, 300.0))
    for ds in (reference, shifted):
        ds.PatientID = "SYNTHETIC"
    return reference, shifted


@pytest.mark.pydicom
def test_accepted_grid_mismatch_is_shown_to_the_user():
    reference, shifted = _datasets(0.05)

    with mock.patch.object(sum_doses, "st") as st:
        summed = sum_doses._sum_doses_showing_warnings([reference, shifted])

    st.warning.assert_called_once()
    message = st.warning.call_args.args[0]
    assert "differ by up to 0.05 mm" in message
    np.testing.assert_allclose(
        dose_from_dataset(summed), 2 * dose_from_dataset(reference), rtol=1e-6
    )


@pytest.mark.pydicom
def test_coincident_grids_show_no_warning():
    reference, shifted = _datasets(0.0)

    with mock.patch.object(sum_doses, "st") as st:
        sum_doses._sum_doses_showing_warnings([reference, shifted])

    st.warning.assert_not_called()


@pytest.mark.pydicom
def test_rejected_grid_mismatch_states_the_limit():
    reference, shifted = _datasets(0.2)

    with (
        mock.patch.object(sum_doses, "st"),
        pytest.raises(ValueError, match="within 0.1 mm"),
    ):
        sum_doses._sum_doses_showing_warnings([reference, shifted])


@pytest.mark.pydicom
def test_different_patient_ids_are_rejected_before_dose_summation():
    first, second = _datasets(0.0)
    second.PatientID = "DIFFERENT_SYNTHETIC_PATIENT"

    with (
        mock.patch.object(sum_doses, "_load_dicom_file", side_effect=[first, second]),
        mock.patch.object(sum_doses, "st") as st,
        pytest.raises(ValueError, match="different patient identifiers") as error,
    ):
        sum_doses._load_and_check_files_valid([object(), object()])

    st.error.assert_not_called()
    assert first.PatientID not in str(error.value)
    assert second.PatientID not in str(error.value)


def _file_format(ds):
    """Make a synthetic RT Dose suitable for normal DICOM file read-back."""
    ds.preamble = b"\0" * 128
    ds.SOPClassUID = pydicom.uid.RTDoseStorage
    ds.SOPInstanceUID = pydicom.uid.generate_uid()
    ds.file_meta.MediaStorageSOPClassUID = ds.SOPClassUID
    ds.file_meta.MediaStorageSOPInstanceUID = ds.SOPInstanceUID
    return ds


def _download_kwargs(ds):
    """Exercise the application's download_button call without a browser."""
    with (
        mock.patch.object(sum_doses, "st") as st,
        mock.patch.object(
            sum_doses, "_load_and_check_files_valid", return_value=[ds, ds]
        ),
        mock.patch.object(sum_doses, "_sum_doses_showing_warnings", return_value=ds),
        mock.patch.object(sum_doses, "pretty_patient_name", return_value="Synthetic"),
    ):
        st.columns.return_value = (mock.MagicMock(), mock.MagicMock())
        st.file_uploader.return_value = [object(), object()]
        st.button.return_value = True

        sum_doses.main()

        st.download_button.assert_called_once()
        return st.download_button.call_args.kwargs


@pytest.mark.pydicom
def test_summed_dicom_download_is_an_in_memory_payload():
    reference, _ = _datasets(0.0)
    _file_format(reference)

    with mock.patch.object(reference, "save_as", wraps=reference.save_as) as save_as:
        payload = sum_doses._summed_dicom_bytes(reference)

    assert isinstance(payload, bytes)
    save_as.assert_called_once()
    assert isinstance(save_as.call_args.args[0], io.BytesIO)
    assert pydicom.dcmread(io.BytesIO(payload)).PatientID == "SYNTHETIC"


@pytest.mark.pydicom
def test_distinct_large_doses_get_distinct_exact_download_payloads():
    # Streamlit 1.66.1 samples three 64 KiB regions for files above 1 MiB.
    # Two equally sized RT Dose files can differ outside those regions.
    shape = (2, 256, 1024)
    voxels = np.zeros(shape, dtype=np.uint32)
    voxels[0, 128, 100] = 10_000
    ds = _file_format(rtdose("HFS", shape=shape, pixel_values=voxels))
    ds.PatientID = "SYNTHETIC"

    first = _download_kwargs(ds)
    voxels[0, 128, 100] = 20_000
    ds.PixelData = voxels.tobytes()
    second = _download_kwargs(ds)

    first_bytes, second_bytes = first["data"], second["data"]
    assert len(first_bytes) > 1024 * 1024
    assert len(first_bytes) == len(second_bytes)
    assert first_bytes != second_bytes

    sample_size = 64 * 1024
    for offset in (
        0,
        (len(first_bytes) - sample_size) // 2,
        len(first_bytes) - sample_size,
    ):
        assert (
            first_bytes[offset : offset + sample_size]
            == second_bytes[offset : offset + sample_size]
        )

    for download, dose_pixels in ((first, 10_000), (second, 20_000)):
        payload = download["data"]
        assert download["mime"] == "application/dicom"
        assert download["on_click"] == "ignore"
        assert download["file_name"] == (
            f"RD.Summed-{hashlib.sha256(payload).hexdigest()}.dcm"
        )
        decoded = pydicom.dcmread(io.BytesIO(payload))
        assert int(decoded.pixel_array[0, 128, 100]) == dose_pixels

    assert first["file_name"] != second["file_name"]

    # Test Streamlit's actual in-memory download store, not just the widget.
    from streamlit.runtime.media_file_storage import MediaFileKind
    from streamlit.runtime.memory_media_file_storage import MemoryMediaFileStorage

    storage = MemoryMediaFileStorage("/media")
    file_ids = []
    for download in (first, second):
        file_id = storage.load_and_get_id(
            download["data"],
            download["mime"],
            MediaFileKind.DOWNLOADABLE,
            download["file_name"],
        )
        file_ids.append(file_id)
        stored_filename = storage.get_url(file_id).rsplit("/", 1)[-1]
        assert storage.get_file(stored_filename).content == download["data"]

    assert file_ids[0] != file_ids[1]


@pytest.mark.pydicom
def test_invalid_dicom_upload_does_not_echo_patient_filename():
    uploaded = io.BytesIO(b"not-a-dicom")
    uploaded.name = "PatientName_MRN_12345.dcm"

    with pytest.raises(ValueError, match="not a valid DICOM") as error:
        sum_doses._load_dicom_file(uploaded)

    assert uploaded.name not in str(error.value)


@pytest.mark.pydicom
def test_dicom_validation_warning_omits_uploaded_filename():
    reference, _ = _datasets(0.0)
    uploaded = io.BytesIO()
    uploaded.name = "PatientName_MRN_12345.dcm"
    _file_format(reference).save_as(uploaded, enforce_file_format=True)
    uploaded.seek(0)

    with (
        mock.patch.object(sum_doses, "st") as st,
        mock.patch.object(
            sum_doses,
            "_validate_dicom_dataset",
            side_effect=ValueError("Invalid modality"),
        ),
        pytest.raises(ValueError, match="Invalid modality"),
    ):
        sum_doses._load_dicom_file(uploaded)

    st.error.assert_called_once_with("Unable to validate an uploaded DICOM file:")
    assert uploaded.name not in str(st.error.call_args)


@pytest.mark.pydicom
@pytest.mark.parametrize(
    "attribute, value, message",
    [
        ("PatientID", "", "patient ID"),
        ("FrameOfReferenceUID", "", "frame of reference"),
        ("SOPClassUID", "1.2.3", "RT Dose Storage"),
        ("SOPInstanceUID", "", "SOP Instance UID"),
        ("ReferencedRTPlanSequence", [], "RT Plan"),
        ("DoseType", "EFFECTIVE", "Dose Type"),
    ],
)
def test_export_requires_identified_compatible_doses(attribute, value, message):
    first, second = _datasets(0.0)
    for dataset in (first, second):
        _file_format(dataset)
        dataset.FrameOfReferenceUID = "2.25.123"
        dataset.ReferencedRTPlanSequence = [pydicom.Dataset()]
    setattr(second, attribute, value)
    if attribute == "PatientID":
        first.PatientID = value
    with (
        mock.patch.object(sum_doses, "_load_dicom_file", side_effect=[first, second]),
        pytest.raises(ValueError, match=message),
    ):
        sum_doses._load_and_check_files_valid([object(), object()])


@pytest.mark.pydicom
@pytest.mark.parametrize("implicit", [False, True])
@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("qualification", ["RESEARCH", "SERVICE", None])
def test_download_qualifies_all_contributing_doses(implicit, reverse, qualification):
    syntax = (
        pydicom.uid.ImplicitVRLittleEndian
        if implicit
        else pydicom.uid.ExplicitVRLittleEndian
    )
    uploads = []
    for index, ds in enumerate(_datasets(0.0), start=1):
        _file_format(ds)
        ds.file_meta.TransferSyntaxUID = syntax
        ds.FrameOfReferenceUID = "2.25.900"
        plan = pydicom.Dataset()
        plan.ReferencedSOPClassUID = pydicom.uid.RTPlanStorage
        plan.ReferencedSOPInstanceUID = f"2.25.{index}"
        ds.ReferencedRTPlanSequence = [plan]
        if index == 1:
            ds.SyntheticData = "NO"
            ds.ContentQualification = "PRODUCT"
        elif qualification:
            ds.SyntheticData = "YES"
            ds.ContentQualification = qualification
        stream = io.BytesIO()
        ds.save_as(stream, enforce_file_format=True)
        stream.seek(0)
        uploads.append(stream)

    with mock.patch.object(sum_doses, "st") as st:
        st.columns.return_value = (mock.MagicMock(), mock.MagicMock())
        st.file_uploader.return_value = uploads[::-1] if reverse else uploads
        st.button.return_value = True
        sum_doses.main()
        st.download_button.assert_called_once()
        payload = st.download_button.call_args.kwargs["data"]

    saved = pydicom.dcmread(io.BytesIO(payload))
    assert saved.file_meta.TransferSyntaxUID == syntax
    if qualification:
        assert saved.ContentQualification == qualification
        assert saved.SyntheticData == "YES"
    else:
        assert "ContentQualification" not in saved
        assert "SyntheticData" not in saved


@pytest.mark.pydicom
def test_concurrent_results_report_only_their_own_alignment():
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event, current_thread

    from pymedphys._dicom import dose_sum

    displaced, aligned = _datasets(0.056), _datasets(0)
    entered, second, computed, finished = (Event() for _ in range(4))
    seen = []
    original = dose_sum._validate_doses

    def await_event(event):
        if not event.wait(timeout=30):
            raise TimeoutError("No progress in synthetic alignment test")

    def overlap(inputs):
        if inputs is displaced:
            entered.set()
            await_event(second)
            result = original(inputs)
            computed.set()
            await_event(finished)
            return result
        second.set()
        await_event(computed)
        return original(inputs)

    def other():
        try:
            return sum_doses._sum_doses_showing_warnings(aligned)
        finally:
            finished.set()

    def record(message):
        seen.append((current_thread().name, message))

    with (
        mock.patch.object(dose_sum, "_validate_doses", side_effect=overlap),
        mock.patch.object(sum_doses, "st") as screen,
        ThreadPoolExecutor(1, thread_name_prefix="displaced") as first,
        ThreadPoolExecutor(1, thread_name_prefix="aligned") as second_pool,
    ):
        screen.warning.side_effect = record
        a = first.submit(sum_doses._sum_doses_showing_warnings, displaced)
        await_event(entered)
        b = second_pool.submit(other)
        assert a.result().PixelData == b.result().PixelData
    assert len(seen) == 1
    assert seen[0][0].startswith("displaced")
    assert "0.056 mm" in seen[0][1]


@pytest.mark.pydicom
def test_deferred_parser_diagnostic_is_not_an_alignment_message():
    from pymedphys.tests.dicom.test_dose_sum import _plan_dose

    source = _plan_dose(1)
    source.StudyInstanceUID = "1.2.34567"
    payload = sum_doses._summed_dicom_bytes(source)
    assert b"1.2.34567" in payload
    raw = io.BytesIO(payload.replace(b"1.2.34567", b"1.2.BAD67"))
    reopened = pydicom.dcmread(raw)
    with mock.patch.object(sum_doses, "st") as screen:
        sum_doses._sum_doses_showing_warnings([reopened, _plan_dose(2)])
    screen.warning.assert_not_called()


@pytest.mark.pydicom
@pytest.mark.parametrize("declared", [1, 3, 4])
@pytest.mark.parametrize("extra_plane", [True, False])
def test_extra_plane_cannot_be_downloaded(declared, extra_plane):
    from pymedphys.tests.dicom.test_dose_sum import _plan_dose

    uploads = []
    for number in (1, 2):
        ds = _plan_dose(number)
        ds.NumberOfFrames = declared
        if declared > 1:
            ds.GridFrameOffsetVector = list(range(declared))
        else:
            del ds.GridFrameOffsetVector
        ds.PixelData = np.full(
            (declared + extra_plane, 4, 5), number, dtype="<u4"
        ).tobytes()
        uploads.append(io.BytesIO(sum_doses._summed_dicom_bytes(ds)))
    with mock.patch.object(sum_doses, "st") as screen:
        screen.columns.return_value = (mock.MagicMock(), mock.MagicMock())
        screen.file_uploader.return_value = uploads
        screen.button.return_value = True
        sum_doses.main()
        if extra_plane:
            screen.error.assert_called_once()
            screen.download_button.assert_not_called()
        else:
            screen.download_button.assert_called_once()
            saved = pydicom.dcmread(
                io.BytesIO(screen.download_button.call_args.kwargs["data"])
            )
            assert len(saved.PixelData) == declared * 4 * 5 * 4
            np.testing.assert_allclose(
                dose_from_dataset(saved),
                0.0003,
                rtol=0,
                atol=float(saved.DoseGridScaling) / 2,
            )


@pytest.mark.pydicom
@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("conflict", [True, False])
def test_download_does_not_reassign_content_codes(reverse, conflict):
    from pymedphys.tests.dicom.test_dose_coding_schemes import (
        SENSITIVE,
        SYNTAXES,
        _code,
        _source,
    )

    a = _source(1, SYNTAXES[0], "2.25.3")
    b = _source(2, SYNTAXES[1], "2.25.4" if conflict else "2.25.3")
    a.add_new(SENSITIVE, "SQ", [_code("X"), _code("131390", "DCM")])
    b.add_new(SENSITIVE, "SQ", [_code("Y"), _code("131393", "DCM")])
    uploads = [io.BytesIO(sum_doses._summed_dicom_bytes(ds)) for ds in (a, b)]
    with mock.patch.object(sum_doses, "st") as screen:
        screen.columns.return_value = (mock.MagicMock(), mock.MagicMock())
        screen.file_uploader.return_value = uploads[::-1] if reverse else uploads
        screen.button.return_value = True
        sum_doses.main()
        if conflict:
            screen.error.assert_called_once()
            screen.download_button.assert_not_called()
            return
        screen.download_button.assert_called_once()
        payload = screen.download_button.call_args.kwargs["data"]

    saved = pydicom.dcmread(io.BytesIO(payload))
    (definition,) = saved.CodingSchemeIdentificationSequence
    assert definition.CodingSchemeUID == "2.25.3"
    # Older dictionaries expose this implicit sequence as UN.
    element = saved[SENSITIVE]
    items = element.value
    if element.VR == "UN":
        items = pydicom.values.convert_SQ(items, True, True)
    assert {item.CodeValue for item in items} == {"131393", "X", "Y"}
    assert len(saved.ReferencedInstanceSequence) == 2


@pytest.mark.pydicom
@pytest.mark.parametrize("implicit", [False, True])
@pytest.mark.parametrize("identity", [None, "2.25.101"])
@pytest.mark.parametrize("nested", [False, True])
def test_download_requires_compatible_diagnosis_dictionary(implicit, identity, nested):
    from pymedphys.tests.dicom.test_dose_coding_schemes import (
        SYNTAXES,
        SENSITIVE,
        _diagnosis_sources,
    )
    from pymedphys.tests.dicom.test_dose_sum import _only_item

    tag = 0x00081302
    datasets = _diagnosis_sources(
        tag,
        SYNTAXES[implicit],
        SYNTAXES[not implicit],
        nested=nested,
        identity=identity,
    )
    with mock.patch.object(sum_doses, "st") as screen:
        screen.columns.return_value = (mock.MagicMock(), mock.MagicMock())
        screen.file_uploader.return_value = [
            io.BytesIO(sum_doses._summed_dicom_bytes(ds)) for ds in datasets
        ]
        screen.button.return_value = True
        sum_doses.main()
        if not identity:
            screen.error.assert_called_once()
            screen.download_button.assert_not_called()
            return
        screen.download_button.assert_called_once()
        saved = pydicom.dcmread(
            io.BytesIO(screen.download_button.call_args.kwargs["data"])
        )
    assert _only_item(saved, tag).CodeValue == "A"
    item = _only_item(saved, SENSITIVE)
    if nested:
        item = item.EquivalentCodeSequence[0]
    assert item.CodeValue == "X"
    assert saved.CodingSchemeIdentificationSequence[0].CodingSchemeUID == identity
