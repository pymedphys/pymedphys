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


"""Regression tests for bounded MetersetMap TRF reads."""

import hashlib
import io
from unittest.mock import Mock

import pytest

from pymedphys._streamlit.apps.metersetmap import _config, _deliveries, _trf
from pymedphys._streamlit.apps.metersetmap._trf import (
    _read_limited_trf_bytes,
    _read_trf,
)
from pymedphys._trf.decode import partition as trf_partition

from ..trf.test_decode import _synthetic_trf


def test_bounded_trf_reader_accepts_file_object_and_path(tmp_path):
    payload = b"TRF test bytes"
    path = tmp_path / "example.trf"
    path.write_bytes(payload)
    assert _read_limited_trf_bytes(path) == payload
    stream = io.BytesIO(payload)
    stream.seek(4)
    assert _read_limited_trf_bytes(stream) == payload


def test_bounded_trf_reader_rejects_overflow(tmp_path, monkeypatch):
    monkeypatch.setattr(_trf, "MAX_TRF_INPUT_BYTES", 4)
    path = tmp_path / "oversized.trf"
    path.write_bytes(b"12345")
    for source in (path, io.BytesIO(b"12345")):
        with pytest.raises(ValueError, match="allowed input size"):
            _read_limited_trf_bytes(source)


@pytest.mark.parametrize("disk", [True, False])
@pytest.mark.parametrize("size", [8, 9, 12])
def test_reads_only_up_to_the_overflow_byte(monkeypatch, size, disk):
    stream = io.BytesIO(b"x" * size)
    read = Mock(wraps=stream.read)
    monkeypatch.setattr(stream, "read", read)
    monkeypatch.setattr(_trf, "MAX_TRF_INPUT_BYTES", 8)
    monkeypatch.setattr(_trf, "_READ_CHUNK_BYTES", 4, raising=False)
    monkeypatch.setattr(_trf, "open", lambda *_, **kwargs: stream, raising=False)
    source = "example.trf" if disk else stream
    if size == 8:
        assert _read_limited_trf_bytes(source) == b"x" * 8
    else:
        with pytest.raises(ValueError, match="allowed input size"):
            _read_limited_trf_bytes(source)
    assert [call.args[0] for call in read.call_args_list] == [4, 4, 1]
    assert stream.closed == disk
    if not disk:
        assert stream.tell() == min(size, 9)


def _two_samples(last_step_dose):
    # Version 4 stores step dose and gantry angle in tenths.
    parts = [
        (2543, 111),
        (2238, 111),
        (2162, 101),
        (2541, 111),
        (2224, 129),
        (2226, 129),
        (2170, 111),
    ]
    rows = [(42, 0, 0, 2, 1805, 7, 1), (42, last_step_dose, 0, 2, 1805, 7, 1)]
    return _synthetic_trf(parts, rows, version=4)


def test_replacing_an_indexed_trf_refreshes_the_table_and_report(tmp_path):
    path = tmp_path / "sample.trf"
    for last_step_dose, expected_mu in [(15, 1.5), (20, 2.0)]:
        raw = _two_samples(last_step_dose)
        path.write_bytes(raw)
        for source in (path, io.BytesIO(raw)):
            header, table, digest = _read_trf(source)
            assert header["version"].tolist() == [4]
            assert table.index.tolist() == [0, 0.04]
            assert table["Step Dose/Actual Value (Mu)"].tolist() == [
                0,
                expected_mu,
            ]
            assert table["Step Gantry/Scaled Actual (deg)"].tolist() == [180.5, 180.5]
            assert table["Table Isocentric/Scaled Actual (deg)"].tolist() == [7, 7]
            assert digest == hashlib.sha256(raw).digest()


class _Stopped(Exception):
    """Emulate Streamlit ending this rerun."""


@pytest.mark.parametrize("disk", [True, False])
def test_incomplete_selection_stops_before_comparison(tmp_path, monkeypatch, disk):
    first = _two_samples(15)
    monkeypatch.setattr(_trf, "MAX_TRF_INPUT_BYTES", len(first))
    ui = Mock()
    monkeypatch.setattr(_trf, "st", ui)
    ui.stop.side_effect = _Stopped
    if disk:
        ui.radio.return_value = "Search indexed TRF directory"
        ui.text_input.return_value = "SYNTHETIC"
        monkeypatch.setattr(_config, "get_indexed_trf_directory", lambda _: tmp_path)
        ui.multiselect.side_effect = lambda _, choices, **kwargs: sorted(choices)
        folder = tmp_path / "machine" / "SYNTHETIC_TEST" / "a" / "b"
        for i, raw in enumerate((first, first + b"X"), 1):
            subfolder = folder / f"2026-12-01_11000{i}"
            subfolder.mkdir(parents=True)
            (subfolder / "PRIVATE.trf").write_bytes(raw)
    else:
        ui.radio.return_value = "File upload"
        ui.file_uploader.return_value = [io.BytesIO(first), io.BytesIO(first + b"X")]

    partition = Mock(wraps=trf_partition.split_into_header_table)
    monkeypatch.setattr(trf_partition, "split_into_header_table", partition)
    compare = Mock()
    monkeypatch.setattr(_deliveries, "cached_deliveries_loading", compare)
    with pytest.raises(_Stopped):
        _trf.trf_input_method({})
    partition.assert_called_once_with(first)
    compare.assert_not_called()
    ui.error.assert_called_once()
    message = ui.error.call_args.args[0]
    assert "file 2" in message and "512 MiB" in message and "complete" in message
    assert "PRIVATE" not in message and "SYNTHETIC" not in message
    assert str(tmp_path) not in message


def test_failed_source_read_hides_the_path(tmp_path):
    path = tmp_path / "PRIVATE.trf"
    with pytest.raises(ValueError) as exc:
        _read_limited_trf_bytes(path)
    assert path.name not in str(exc.value)
    assert exc.value.__cause__ is None and exc.value.__suppress_context__
