# Copyright (C) 2026-2027 Matthew Jennings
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
import os
import re
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import pymedphys
from pymedphys._streamlit.apps.metersetmap import _config, _deliveries, _trf
from pymedphys._streamlit.apps.metersetmap._trf import (
    _read_limited_trf_bytes,
    _read_trf,
)

from pymedphys._trf.decode.header import determine_header_length
from pymedphys._trf.decode.trf2csv import trf2csv, trf2csv_cli
from pymedphys._trf.decode.trf2pandas import trf2pandas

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
    monkeypatch.setattr(_trf, "_size_and_time", lambda _: (size, 0))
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


INPUT_APP = """
import streamlit as st
from pymedphys._streamlit.apps.metersetmap import _config, _trf

_config.get_indexed_trf_directory = lambda _: st.session_state["root"]
results = _trf.trf_input_method({}, patient_id="SYNTHETIC", key_namespace="reference")
st.success(f"{len(results.get('deliveries', ()))} loaded")
"""


@pytest.mark.parametrize("disk", [True, False])
@pytest.mark.parametrize("fault", ["too large", "damaged"])
def test_incomplete_selection_stops_before_comparison(
    tmp_path, monkeypatch, disk, fault
):
    testing = pytest.importorskip("streamlit.testing.v1")
    # Streamlit replaces __main__ with its app script. Restore the test
    # runner afterwards so a later multiprocessing forkserver starts it.
    monkeypatch.setitem(sys.modules, "__main__", sys.modules["__main__"])
    monkeypatch.setattr(
        _config, "get_indexed_trf_directory", _config.get_indexed_trf_directory
    )
    monkeypatch.setattr(
        _trf, "_attempt_patient_name_from_mosaiq", lambda *_: "SYNTHETIC"
    )
    monkeypatch.setattr(_deliveries, "delivery_from_trf", len)
    first = _two_samples(15)
    second = first + b"X" if fault == "too large" else b"X" * len(first)
    monkeypatch.setattr(_trf, "MAX_TRF_INPUT_BYTES", len(first))

    app = testing.AppTest.from_string(INPUT_APP, default_timeout=60)
    app.session_state["root"] = tmp_path
    app.run()
    if disk:
        folder = tmp_path / "machine" / "SYNTHETIC_TEST" / "a" / "b"
        # The app lists the newest recording first.
        for name, raw in (("110002", first), ("110001", second)):
            path = folder / f"2026-12-01_{name}" / "PRIVATE.trf"
            path.parent.mkdir(parents=True)
            path.write_bytes(raw)
        app.radio[0].set_value("Search indexed TRF directory").run()
        selector = app.multiselect[0]
        selector.set_value(selector.options[:1]).run()
        assert app.success.values == ["1 loaded"]
        selector = app.multiselect[0]
        selector.set_value(selector.options).run()
    else:
        uploads = [("PRIVATE.trf", raw, "") for raw in (first, second)]
        app.file_uploader[0].set_value(uploads[:1]).run()
        assert app.success.values == ["1 loaded"]
        app.file_uploader[0].set_value(uploads).run()

    assert not app.success and not app.exception
    (message,) = app.error.values
    assert "file 2" in message and "512 MiB" in message and "complete" in message
    assert ("allowed input size" in message) == (fault == "too large")
    assert "PRIVATE" not in message and "SYNTHETIC" not in message
    assert str(tmp_path) not in message


def test_a_file_that_changes_while_it_is_read_is_refused(tmp_path, monkeypatch):
    path = tmp_path / "PRIVATE.trf"
    path.write_bytes(b"1" * 8)
    read_stream = _trf._read_stream  # pylint: disable = protected-access

    def read(stream):
        contents = read_stream(stream)
        path.write_bytes(b"2" * 8)
        os.utime(path, (1, 1))
        return contents

    monkeypatch.setattr(_trf, "_read_stream", read)
    with pytest.raises(ValueError, match="^The file changed while it was read$"):
        _read_limited_trf_bytes(path)


def test_failed_source_read_hides_the_path(tmp_path):
    path = tmp_path / "PRIVATE.trf"
    with pytest.raises(ValueError) as exc:
        _read_limited_trf_bytes(path)
    assert path.name not in str(exc.value)
    assert exc.value.__cause__ is None and exc.value.__suppress_context__


@pytest.mark.parametrize("kept", [0, 5, 8])
def test_a_recording_cut_partway_through_a_row_is_refused(tmp_path, kept):
    # Each version 4 row has an 8 byte timestamp and seven 4 byte values.
    whole = _two_samples(15)
    assert len(_read_trf(io.BytesIO(whole))[1]) == 2
    cut = whole[: len(whole) - 36 + kept]
    path = tmp_path / "sample.trf"
    path.write_bytes(cut)
    for source in (path, io.BytesIO(cut)):
        if kept == 0:
            # A cut between rows leaves a valid file, as the guide says.
            assert len(_read_trf(source)[1]) == 1
        else:
            with pytest.raises(ValueError, match="^The file is incomplete$"):
                _read_trf(source)


@pytest.mark.parametrize(
    "read", [trf2pandas, trf2csv, pymedphys.Delivery.from_trf], ids=lambda f: f.__name__
)
def test_every_reader_refuses_a_recording_cut_partway_through_a_row(tmp_path, read):
    path = tmp_path / "sample.trf"
    path.write_bytes(_two_samples(15)[:-28])
    with pytest.raises(ValueError, match="ends partway through a row"):
        read(path)
    assert list(tmp_path.iterdir()) == [path]


@pytest.mark.parametrize(
    "read", [trf2pandas, trf2csv, pymedphys.Delivery.from_trf], ids=lambda f: f.__name__
)
def test_every_reader_refuses_a_recording_cut_within_its_header(tmp_path, read):
    contents = _two_samples(15)
    header = determine_header_length(contents)
    path = tmp_path / "sample.trf"
    # The last 16 bytes before the columns hold the MU and three numbers.
    for length in (header - 1, header - 2 * 15 - 1):
        path.write_bytes(contents[:length])
        with pytest.raises(ValueError, match="incomplete: it ends within its header"):
            read(path)
        assert list(tmp_path.iterdir()) == [path]


def test_to_csv_names_each_refused_file_and_converts_the_rest(
    tmp_path, monkeypatch, caplog
):
    complete = _two_samples(15)
    for name, contents in (("a", complete), ("b", complete[:-28]), ("c", complete)):
        (tmp_path / f"{name}.trf").write_bytes(contents)
    # The table of this one can't be written.
    (tmp_path / "d.trf").write_bytes(complete)
    (tmp_path / "d_table.csv").mkdir()
    args = SimpleNamespace(filepaths=[str(tmp_path / "*.trf")])

    monkeypatch.delenv("PYMEDPHYS_REDACT_TRF_PATHS", raising=False)
    with pytest.raises(SystemExit) as caught:
        trf2csv_cli(args)
    assert caught.value.code == 1
    written = [path.stem[0] for path in tmp_path.glob("*.csv") if path.is_file()]
    assert sorted(written) == ["a", "a", "c", "c"]
    assert f"Could not convert {tmp_path / 'b.trf'}: The TRF logfile is" in caplog.text
    assert "2 of 4 TRF files were not converted." in caplog.text

    caplog.clear()
    monkeypatch.setenv("PYMEDPHYS_REDACT_TRF_PATHS", "1")
    with pytest.raises(SystemExit):
        trf2csv_cli(args)
    assert "Could not convert TRF file 2: The TRF logfile is" in caplog.text
    assert re.search(r"Could not convert TRF file 4: \w+Error\n", caplog.text)
    assert str(tmp_path) not in caplog.text

    with pytest.raises(SystemExit) as caught:
        trf2csv_cli(
            SimpleNamespace(
                filepaths=[str(tmp_path / name) for name in ("a.trf", "*.missing")]
            )
        )
    assert caught.value.code == 1
    assert "No TRF files were found for 1 of 2 names or patterns." in caplog.text


def test_a_recording_without_rows_is_refused():
    header_only = _two_samples(15)[:-72]
    with pytest.raises(ValueError, match="^The file is incomplete$"):
        _read_trf(io.BytesIO(header_only))


def test_running_out_of_memory_is_reported(monkeypatch):
    monkeypatch.setattr(
        "pymedphys._trf.decode.table.decode_trf_table", Mock(side_effect=MemoryError)
    )
    with pytest.raises(ValueError, match="enough memory"):
        _read_trf(io.BytesIO(_two_samples(15)))


def test_a_version_1_header_without_columns_is_refused():
    raw = _synthetic_trf([], [(42,)], version=1)
    with pytest.raises(ValueError, match="damaged or isn't a TRF"):
        _read_trf(io.BytesIO(raw))


@pytest.mark.parametrize(
    "failure, message",
    [(KeyError("SYNTHETIC"), "damaged"), (MemoryError(), "enough memory")],
)
def test_a_failed_conversion_is_reported(monkeypatch, failure, message):
    monkeypatch.setattr(_deliveries, "delivery_from_trf", Mock(side_effect=failure))
    with pytest.raises(ValueError, match=message):
        getattr(_trf, "_delivery_from_table")(None)
