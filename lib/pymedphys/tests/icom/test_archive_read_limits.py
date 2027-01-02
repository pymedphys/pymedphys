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


"""Protect iCOM viewers from oversized decompressed treatment records."""

import io
import lzma
import sys
from unittest.mock import Mock

from pymedphys._imports import pytest

import pymedphys
from pymedphys._icom import archive
from pymedphys._icom.archive import read_icom_archive

from .test_patients import _delivery_point


@pytest.mark.parametrize("data", [b"", b"1234567", b"A" * 32])
def test_reads_archive_up_to_and_including_limit(tmp_path, data):
    path = tmp_path / "test.xz"
    path.write_bytes(lzma.compress(data))

    assert read_icom_archive(path, limit=max(1, len(data))) == data


def test_rejects_expansion_above_limit_without_exposing_path(tmp_path, monkeypatch):
    patient_id = "SYNTHETIC-PATIENT-12345"
    path = tmp_path / f"{patient_id}.xz"
    path.write_bytes(lzma.compress(b"X" * 4096))

    decoder = lzma.LZMADecompressor()
    traced = Mock(wraps=decoder)

    # Mock attributes do not proxy dynamic properties such as eof.
    class TracedDecoder:
        decompress = traced.decompress

        @property
        def eof(self):
            return decoder.eof

        @property
        def needs_input(self):
            return decoder.needs_input

    monkeypatch.setattr(archive.lzma, "LZMADecompressor", lambda **_: TracedDecoder())
    with pytest.raises(ValueError, match="decompressed size limit") as exc:
        read_icom_archive(path, limit=128)

    assert patient_id not in str(exc.value)
    assert traced.decompress.call_count == 1
    assert traced.decompress.call_args.kwargs["max_length"] == 129


@pytest.mark.parametrize("limit", [-1, 1.5, "1024"])
def test_invalid_limits_rejected(tmp_path, limit):
    with pytest.raises(ValueError, match="limit"):
        read_icom_archive(tmp_path / "unused.xz", limit=limit)


def test_concatenated_xz_records_remain_supported(tmp_path):
    path = tmp_path / "concatenated.xz"
    path.write_bytes(
        lzma.compress(b"delivery-one") + b"\x00" * 4 + lzma.compress(b"delivery-two")
    )
    assert read_icom_archive(path) == b"delivery-onedelivery-two"


def test_decoder_memory_budget_is_enforced(tmp_path, monkeypatch):
    path = tmp_path / "archive.xz"
    path.write_bytes(lzma.compress(b"synthetic delivery"))
    monkeypatch.setattr(archive, "MAX_LZMA_DECODER_MEMORY", 1)

    with pytest.raises(ValueError, match="Unsafe or invalid"):
        read_icom_archive(path)


def test_compressed_input_budget_is_enforced(tmp_path, monkeypatch):
    path = tmp_path / "archive.xz"
    path.write_bytes(lzma.compress(b"synthetic delivery"))
    monkeypatch.setattr(archive, "MAX_COMPRESSED_ICOM_BYTES", 16)

    with pytest.raises(ValueError, match="compressed size limit"):
        read_icom_archive(path)


def test_selected_archive_budget_limits_combined_output(tmp_path, monkeypatch):
    # Only the MetersetMap app combines files under one selection budget.
    pytest.importorskip("streamlit")
    from pymedphys._streamlit.apps.metersetmap import _icom

    first = tmp_path / "first.xz"
    second = tmp_path / "second.xz"
    first.write_bytes(lzma.compress(b"a" * 8))
    second.write_bytes(lzma.compress(b"b" * 8))
    monkeypatch.setattr(_icom, "MAX_SELECTED_ICOM_BYTES", 10)
    load = Mock(wraps=_icom.load_icom_stream)
    monkeypatch.setattr(_icom, "load_icom_stream", load)
    with pytest.raises(ValueError, match="decompressed size limit"):
        _icom.load_icom_streams([first, second])
    assert [call.kwargs["limit"] for call in load.call_args_list] == [10, 2]
    monkeypatch.setattr(_icom, "MAX_SELECTED_ICOM_BYTES", 16)
    assert _icom.load_icom_streams([first, second]) == [b"a" * 8, b"b" * 8]


@pytest.mark.parametrize("length", [128, 132])
def test_padding_counts_towards_every_input_read(monkeypatch, length):
    source = io.BytesIO(lzma.compress(b"a").ljust(length, b"\0"))
    read = Mock(wraps=source.read)
    monkeypatch.setattr(source, "read", read)
    monkeypatch.setattr(archive, "open", lambda *_: source, raising=False)
    monkeypatch.setattr(archive, "MAX_COMPRESSED_ICOM_BYTES", 128)
    monkeypatch.setattr(archive, "ICOM_INPUT_CHUNK_BYTES", 64)
    if length == 128:
        assert read_icom_archive("synthetic.xz") == b"a"
    else:
        with pytest.raises(ValueError, match="compressed size limit"):
            read_icom_archive("synthetic.xz")
    assert [call.args[0] for call in read.call_args_list] == [64, 64, 1]
    assert source.closed


@pytest.mark.parametrize("trailer", [b"\0", b"\0" * 6 + lzma.compress(b"B"), b"abc"])
def test_malformed_trailer_does_not_return_a_partial_record(tmp_path, trailer):
    path = tmp_path / "broken.xz"
    path.write_bytes(lzma.compress(b"A") + trailer)
    with pytest.raises(ValueError):
        read_icom_archive(path)


@pytest.mark.parametrize(
    "failure, message",
    (
        (PermissionError, "No permission to read iCOM archive"),
        (FileNotFoundError, "Cannot read iCOM archive"),
    ),
)
def test_read_failure_hides_path(tmp_path, monkeypatch, failure, message):
    path = tmp_path / "SYNTHETIC-PRIVATE.xz"
    opener = Mock(side_effect=failure(1, "denied", str(path)))
    monkeypatch.setattr(archive, "open", opener, raising=False)
    with pytest.raises(ValueError) as error:
        read_icom_archive(path)
    assert str(error.value) == message
    assert path.name not in str(error.value)
    assert error.value.__cause__ is None and error.value.__suppress_context__


def test_split_recording_keeps_every_sample_across_valid_xz_padding(
    tmp_path, monkeypatch
):
    samples = [
        _delivery_point(i, b"SYNTHETIC", mu)
        for i, mu in enumerate((b"0.0", b"10.0", b"15.0"))
    ]
    path = tmp_path / "delivery.xz"
    # The XZ format permits groups of four zero bytes between streams.
    path.write_bytes(
        lzma.compress(b"".join(samples[:2])) + bytes(68) + lzma.compress(samples[2])
    )
    monkeypatch.setattr(archive, "ICOM_INPUT_CHUNK_BYTES", 63)
    result = read_icom_archive(path)
    assert result == b"".join(samples)
    assert tuple(pymedphys.Delivery.from_icom(result).mu) == (0, 10, 15)


def test_metersetmap_stops_at_rejected_selection(tmp_path, monkeypatch):
    # These cases use the private Streamlit selection UI outside the iCOM extra.
    testing = pytest.importorskip("streamlit.testing.v1")
    from pymedphys._streamlit.apps.metersetmap import _icom

    monkeypatch.setattr(_icom, "MAX_SELECTED_ICOM_BYTES", 10)
    folder = tmp_path / "SYNTHETIC_TEST"
    folder.mkdir()
    for index in (1, 2):
        path = folder / f"20261219_11000{index}.xz"
        path.write_bytes(lzma.compress(b"a" * 8))

    # Streamlit replaces __main__ with its app script. Restore the test
    # runner afterwards so a later multiprocessing forkserver starts it.
    monkeypatch.setitem(sys.modules, "__main__", sys.modules["__main__"])
    app = testing.AppTest.from_string(
        """
import streamlit as st
from pymedphys._streamlit.apps.metersetmap import _icom
config = {"icom": {"patient_directories": [st.session_state["root"]]}}
_icom.icom_input_method(config, patient_id="SYNTHETIC")
st.success("Comparison continued")
""",
        default_timeout=60,
    )
    app.session_state["root"] = str(tmp_path)
    app.run()
    assert [item.message for item in app.exception] == [
        "Please select at least one iCOM delivery"
    ]
    selector = app.multiselect[0]
    assert len(selector.options) == 2
    selector.set_value(selector.options).run()
    assert not app.exception
    assert not app.success
    (message,) = app.error.values
    assert "recording 2" in message
    assert "after decompression" in message
    assert "complete delivery" in message
    assert "SYNTHETIC" not in message and str(tmp_path) not in message


def test_both_viewers_read_a_replaced_archive(tmp_path):
    # The two private app readers depend on Streamlit.
    pytest.importorskip("streamlit")
    from pymedphys._experimental.streamlit.utilities import icom
    from pymedphys._streamlit.apps.metersetmap import _icom

    path = tmp_path / "selection.xz"
    for sample in (b"first", b"second"):
        path.write_bytes(lzma.compress(sample))
        assert _icom.load_icom_stream(path) == sample
        assert icom.read_icom_log(path) == sample
