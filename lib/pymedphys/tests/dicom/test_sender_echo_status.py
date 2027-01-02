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


"""C-ECHO verification must require success and clean up its association."""

from types import SimpleNamespace
from unittest.mock import Mock

from pymedphys._imports import pydicom, pynetdicom, pytest
from pymedphys._dicom.connect.send import DicomSender, send_cli


@pytest.mark.pydicom
@pytest.mark.parametrize(
    ("status_code", "established", "expected"),
    [
        (0x0000, True, True),
        (0xA700, True, False),
        (0x0122, True, False),
        (None, True, False),
        (0x0000, False, False),
    ],
)
def test_verify_requires_successful_echo_and_releases(
    monkeypatch, status_code, established, expected
):
    assoc = Mock()
    assoc.is_established = established
    assoc.send_c_echo.return_value = (
        None if status_code is None else SimpleNamespace(Status=status_code)
    )
    ae = Mock()
    ae.associate.return_value = assoc
    monkeypatch.setattr(pynetdicom, "AE", lambda **_kwargs: ae)

    assert DicomSender(host="127.0.0.1").verify() is expected

    if established:
        assoc.release.assert_called_once_with()
    else:
        assoc.send_c_echo.assert_not_called()
        assoc.release.assert_not_called()


@pytest.mark.pydicom
def test_verify_releases_association_after_echo_exception(monkeypatch):
    assoc = Mock()
    assoc.is_established = True
    assoc.send_c_echo.side_effect = OSError("synthetic transport error")
    ae = Mock()
    ae.associate.return_value = assoc
    monkeypatch.setattr(pynetdicom, "AE", lambda **_kwargs: ae)

    with pytest.raises(OSError, match="synthetic transport error"):
        DicomSender(host="127.0.0.1").verify()

    assoc.release.assert_called_once_with()


@pytest.mark.pydicom
@pytest.mark.parametrize("status", [0x0122, None])
def test_failed_echo_stops_cli_before_reading_or_sending(monkeypatch, status, caplog):
    # Pynetdicom returns an empty Dataset for a timeout, abort, or invalid response.
    reply = pydicom.Dataset()
    if status is not None:
        reply.Status = status
    association = Mock(is_established=True)
    association.send_c_echo.return_value = reply
    ae = Mock()
    ae.associate.return_value = association
    monkeypatch.setattr(pynetdicom, "AE", lambda **_kwargs: ae)
    read = Mock()
    store = Mock()
    monkeypatch.setattr(pydicom, "dcmread", read)
    monkeypatch.setattr(DicomSender, "send", store)
    args = SimpleNamespace(
        host="127.0.0.1", port=11112, aetitle="TEST", dcmfiles=["synthetic.dcm"]
    )

    with pytest.raises(SystemExit) as caught:
        send_cli(args)

    assert caught.value.code == 1
    association.send_c_echo.assert_called_once_with()
    association.release.assert_called_once_with()
    read.assert_not_called()
    store.assert_not_called()
    assert "verification failed" in caplog.text
    assert "Check the host, port, and AE title" in caplog.text
