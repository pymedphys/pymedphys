# Copyright (C) 2026 Jeff
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Check bounded reads and XML-encoding handling in the private iView loader."""

import builtins
import io

from pymedphys._imports import pytest

# The private iView frame loader requires Streamlit's caching decorator and
# xmltodict's parser; skip in reduced installations without either dependency.
pytest.importorskip("streamlit")
pytest.importorskip("xmltodict")

from pymedphys._experimental.streamlit.utilities.iview import _frames  # noqa: E402

# These tests intentionally call a private loader to exercise its input bound.
# pylint: disable=protected-access


@pytest.mark.parametrize("slack_bytes", [0, 4])
def test_frame_xml_accepts_declared_utf16_at_or_below_limit(
    tmp_path, monkeypatch, slack_bytes
):
    xml = (
        '<?xml version="1.0" encoding="UTF-16"?>'
        "<ProjectionSet><Frames>\u03b1</Frames></ProjectionSet>"
    )
    data = xml.encode("utf-16")
    monkeypatch.setattr(_frames, "MAX_IVIEW_FRAME_XML_BYTES", len(data) + slack_bytes)
    path = tmp_path / f"frames-{slack_bytes}.xml"
    path.write_bytes(data)

    assert _frames._load_xml(path) == {"ProjectionSet": {"Frames": "\u03b1"}}


def test_oversized_frame_xml_is_rejected_without_patient_filename(
    tmp_path, monkeypatch
):
    size_limit = 128
    monkeypatch.setattr(_frames, "MAX_IVIEW_FRAME_XML_BYTES", size_limit)
    marker = "SYNTHETIC-PATIENT-123"
    path = tmp_path / f"{marker}.xml"
    data = b"<a>" + b"x" * 1024 + b"</a>"

    requested_sizes = []

    class CheckedReader(io.BytesIO):
        def read(self, size=-1):
            requested_sizes.append(size)
            assert size == size_limit + 1, "XML read must be bounded"
            return super().read(size)

    reader = CheckedReader(data)
    original_open = builtins.open

    def checked_open(file, *args, **kwargs):
        mode = args[0] if args else kwargs.get("mode", "r")
        if str(file) == str(path):
            assert mode == "rb"
            return reader
        return original_open(file, *args, **kwargs)

    def reject_parse(*_args, **_kwargs):
        pytest.fail("Oversized frame XML must not reach the parser")

    monkeypatch.setattr(builtins, "open", checked_open)
    monkeypatch.setattr(_frames.xmltodict, "parse", reject_parse)

    with pytest.raises(ValueError, match="permitted size") as exc:
        _frames._load_xml(path)

    assert marker not in str(exc.value)
    assert requested_sizes == [size_limit + 1]
    assert reader.closed
