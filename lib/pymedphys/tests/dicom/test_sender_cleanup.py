# Copyright (C) 2026 Matthew Jennings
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

"""Release sender associations even when local validation or DIMSE calls fail."""

import logging
from types import SimpleNamespace
from unittest.mock import Mock

from pymedphys._imports import pytest

from pymedphys._dicom.connect import send


class Dataset:
    SOPInstanceUID = "1.2.3"


@pytest.fixture(name="association")
def fixture_association(monkeypatch):
    class Association:
        is_established = True

        def __init__(self):
            self.releases = 0
            self.failure = None

        def send_c_echo(self):
            if self.failure:
                raise self.failure
            return SimpleNamespace(Status=0)

        def send_c_store(self, _dataset):
            if self.failure:
                raise self.failure
            return SimpleNamespace(Status=0)

        def release(self):
            self.releases += 1

    assoc = Association()
    monkeypatch.setattr(send, "_storage_connection_handler", lambda: (None, None))
    ae = SimpleNamespace(associate=lambda *args, **kwargs: assoc)
    monkeypatch.setattr(
        send,
        "pynetdicom",
        SimpleNamespace(
            AE=lambda **kwargs: ae,
            VerificationPresentationContexts=[],
            StoragePresentationContexts=[],
        ),
    )
    monkeypatch.setattr(
        send,
        "pydicom",
        SimpleNamespace(
            Dataset=Dataset,
            uid=SimpleNamespace(ImplicitVRLittleEndian="1.2.840.10008.1.2"),
            dcmread=lambda _path: Dataset(),
        ),
    )
    return assoc


@pytest.mark.parametrize("operation", ["verify", "send"])
def test_dimse_failure_releases_established_association(association, operation):
    association.failure = RuntimeError("synthetic transport failure")
    sender = send.DicomSender()
    with pytest.raises(RuntimeError, match="synthetic transport failure"):
        if operation == "verify":
            sender.verify()
        else:
            sender.send([Dataset()])
    assert association.releases == 1


def test_invalid_local_input_releases_established_association(association):
    with pytest.raises(TypeError):
        send.DicomSender().send([object()])
    assert association.releases == 1


def test_unreadable_local_file_releases_established_association(
    association, monkeypatch
):
    def cannot_read(_path):
        raise OSError("synthetic read failure")

    monkeypatch.setattr(send.pydicom, "dcmread", cannot_read)
    with pytest.raises(OSError, match="synthetic read failure"):
        send.DicomSender().send(["synthetic.dcm"])
    assert association.releases == 1


@pytest.mark.parametrize("operation", ["verify", "send"])
def test_success_releases_association_once(association, operation):
    sender = send.DicomSender()
    if operation == "verify":
        assert sender.verify()
    else:
        assert sender.send([Dataset()])[0].Status == 0
    assert association.releases == 1


def test_partial_send_releases_once_without_retry_or_uid(association, caplog):
    caplog.set_level(logging.DEBUG)
    store = Mock(side_effect=[SimpleNamespace(Status=0), OSError("interrupted")])
    association.send_c_store = store
    with pytest.raises(OSError, match="interrupted"):
        send.DicomSender().send([Dataset(), Dataset(), Dataset()])
    assert store.call_count == 2
    assert association.releases == 1
    assert "Sending DICOM object 2" in caplog.text
    assert Dataset.SOPInstanceUID not in caplog.text


def test_refused_association_is_not_released(association):
    association.is_established = False
    sender = send.DicomSender()
    assert not sender.verify()
    assert not sender.send([Dataset()])
    assert association.releases == 0


@pytest.mark.parametrize("operation", ["verify", "send"])
@pytest.mark.parametrize("failed", [False, True])
def test_release_failure_preserves_operation_error(
    association, operation, failed, caplog
):
    release = Mock(side_effect=OSError("synthetic cleanup detail"))
    association.release = release
    original = RuntimeError("synthetic transfer failure")
    if failed:
        association.failure = original
    sender = send.DicomSender()
    with pytest.raises(RuntimeError if failed else OSError) as caught:
        if operation == "verify":
            sender.verify()
        else:
            sender.send([Dataset()])
    release.assert_called_once_with()
    if failed:
        assert caught.value is original
        assert "Could not release DICOM association" in caplog.text
        assert "synthetic cleanup detail" not in caplog.text
    else:
        assert caught.value is release.side_effect
