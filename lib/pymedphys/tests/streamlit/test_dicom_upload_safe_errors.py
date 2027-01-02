# Copyright (C) 2027 Matthew Jennings
# Copyright (C) 2026 Jeffrey D. Cooney

# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at

#     http://www.apache.org/licenses/LICENSE-2.0

# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Invalid DICOM uploads must not disclose filenames or decoder details."""

import io
import logging
import struct

from pymedphys._imports import pytest

# These tests exercise the private experimental DICOM uploader; narrow feature
# installations may not include its optional Streamlit and pydicom dependencies.
pytest.importorskip("streamlit")
pytest.importorskip("pydicom")


CONTINUATION_MARKER = "DICOM upload unexpectedly continued"


def _dicom_upload_app(accept_multiple_files):
    import streamlit as st

    from pymedphys._experimental.streamlit.utilities.dicom import loader

    loader.dicom_file_loader(
        accept_multiple_files=accept_multiple_files, stop_before_pixels=True
    )
    st.write("DICOM upload unexpectedly continued")


@pytest.mark.parametrize("multiple", [False, True])
@pytest.mark.parametrize("exception_type", [ValueError, RuntimeError])
def test_failed_dicom_upload_omits_patient_details_and_logs_safe_diagnostic(
    monkeypatch, caplog, multiple, exception_type
):
    from streamlit.testing.v1 import AppTest

    from pymedphys._experimental.streamlit.utilities.dicom import loader

    sensitive_filename = "SYNTHETIC-PATIENT-12345-RTPLAN.dcm"
    sensitive_decoder_value = "DICOM field contained SYNTHETIC-PATIENT-12345"

    def fail_decode(*_args, **_kwargs):
        logging.getLogger("pydicom").warning(
            "Unable to decode %s", sensitive_decoder_value
        )
        raise exception_type(sensitive_decoder_value)

    monkeypatch.setattr(loader.pydicom, "dcmread", fail_decode)

    with caplog.at_level(logging.WARNING, logger=loader.__name__):
        app = AppTest.from_function(
            _dicom_upload_app,
            kwargs={"accept_multiple_files": multiple},
            default_timeout=30,
        ).run()
        assert not app.exception
        assert len(app.file_uploader) == 1
        uploader = app.file_uploader[0]
        assert uploader.accept_multiple_files is multiple

        uploader.upload(
            sensitive_filename,
            b"invalid synthetic DICOM",
            mime_type="application/dicom",
        )
        app.run()

    assert not app.exception
    assert len(app.error) == 1
    assert not app.warning
    assert app.error[0].value == (
        "Unable to read the uploaded DICOM file. Decoder details are "
        "withheld because they may contain patient information."
    )

    rendered_messages = "\n".join(
        [element.value for element in app.error]
        + [element.value for element in app.warning]
        + [element.value for element in app.markdown]
    )
    assert sensitive_filename not in rendered_messages
    assert sensitive_decoder_value not in rendered_messages
    assert CONTINUATION_MARKER not in rendered_messages

    diagnostics = [
        record for record in caplog.records if record.name == loader.__name__
    ]
    assert len(diagnostics) == 1
    assert diagnostics[0].getMessage() == (
        f"DICOM upload decoding failed ({exception_type.__name__})"
    )
    assert diagnostics[0].exc_info is None
    assert sensitive_filename not in caplog.text
    assert sensitive_decoder_value not in caplog.text


def _run_upload(multiple, elements):
    """Upload a dataset holding these elements, or an empty file for None."""
    from streamlit.testing.v1 import AppTest

    from pymedphys._imports import pydicom

    buffer = io.BytesIO()
    if elements is not None:
        dataset = pydicom.Dataset()
        for keyword, value in elements.items():
            setattr(dataset, keyword, value)
        pydicom.dcmwrite(buffer, dataset, implicit_vr=True, little_endian=True)

    app = AppTest.from_function(
        _dicom_upload_app,
        kwargs={"accept_multiple_files": multiple},
        default_timeout=30,
    ).run()
    app.file_uploader[0].upload(
        "SYNTHETIC-PATIENT-12345.dcm",
        buffer.getvalue(),
        mime_type="application/dicom",
    )
    return app.run()


@pytest.mark.parametrize("multiple", [False, True])
@pytest.mark.parametrize(
    "elements, exception_name",
    [
        pytest.param(None, "AttributeError", id="empty file"),
        pytest.param(
            {"PatientName": "SYNTHETIC^MARKER"}, "AttributeError", id="no patient ID"
        ),
        pytest.param(
            {"PatientID": "SYNTHETIC-12345"}, "AttributeError", id="no patient name"
        ),
        pytest.param(
            {
                "PatientID": ["SYNTHETIC-12345", "SYNTHETIC-67890"],
                "PatientName": "SYNTHETIC^MARKER",
            },
            "TypeError",
            id="two patient IDs",
        ),
    ],
)
def test_upload_without_usable_patient_details_stops_with_the_generic_error(
    caplog, multiple, elements, exception_name
):
    from pymedphys._experimental.streamlit.utilities.dicom import loader

    # Forced reading accepts all of these as datasets, so the error comes
    # later, when the loader looks up and records the patient details.
    with caplog.at_level(logging.WARNING, logger=loader.__name__):
        app = _run_upload(multiple, elements)

    assert not app.exception
    assert [element.value for element in app.error] == [
        "Unable to read the uploaded DICOM file. Decoder details are "
        "withheld because they may contain patient information."
    ]
    assert CONTINUATION_MARKER not in [element.value for element in app.markdown]
    assert [
        record.getMessage()
        for record in caplog.records
        if record.name == loader.__name__
    ] == [f"DICOM upload decoding failed ({exception_name})"]
    assert "SYNTHETIC" not in caplog.text


@pytest.mark.parametrize("multiple", [False, True])
def test_upload_with_empty_patient_details_is_accepted(multiple):
    app = _run_upload(multiple, {"PatientID": "", "PatientName": ""})

    assert not app.exception
    assert not app.error
    assert CONTINUATION_MARKER in [element.value for element in app.markdown]


@pytest.mark.parametrize(
    "tag, vr, value",
    [
        # pydicom decodes these when they're used, after the file is read.
        ((0x0018, 0x9087), b"FD", b"SECRET"),  # Needs a multiple of 8 bytes.
        ((0x0008, 0x1161), b"UL", b"SECRET"),  # Needs a multiple of 4 bytes.
        ((0x0002, 0x0102), b"FD", b"SECRET"),  # In the file meta information.
    ],
)
def test_a_value_that_cannot_be_decoded_is_withheld(caplog, tag, vr, value):
    from streamlit.testing.v1 import AppTest

    def explorer():
        from pymedphys._experimental.streamlit.apps import dicom_explorer

        dicom_explorer.main()

    elements = {
        (0x0002, 0x0010): (b"UI", b"1.2.840.10008.1.2.1\0"),
        (0x0010, 0x0010): (b"PN", b"SYNTHETIC "),
        (0x0010, 0x0020): (b"LO", b"P1"),
        tag: (vr, value),
    }
    raw = (
        bytes(128)
        + b"DICM"
        + b"".join(
            struct.pack("<HH2sH", *each, each_vr, len(contents)) + contents
            for each, (each_vr, contents) in sorted(elements.items())
        )
    )
    with caplog.at_level(logging.DEBUG):
        app = AppTest.from_function(explorer, default_timeout=30).run()
        app.file_uploader[0].upload("x.dcm", raw, mime_type="application/dicom")
        app.run()

    assert not app.exception
    assert "SECRET" not in caplog.text
    (error,) = app.error
    assert "Unable to read the uploaded DICOM file" in error.value
