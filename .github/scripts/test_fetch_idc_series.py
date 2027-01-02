"""Check IDC series listings and downloads with offline responses."""

import errno
import http.client
import importlib.util
import io
from pathlib import Path
from unittest import mock

import pytest


_SPEC = importlib.util.spec_from_file_location(
    "fetch_idc_series_under_test", Path(__file__).with_name("fetch_idc_series.py")
)
assert _SPEC is not None and _SPEC.loader is not None
IDCMODULE = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(IDCMODULE)

UUID = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"


@pytest.mark.parametrize(
    ("object_names", "message"),
    [
        ([f"{UUID}/one/CT.dcm", f"{UUID}/two/CT.dcm"], "Colliding"),
        ([f"{UUID}/CT.dcm", f"{UUID}/ct.DCM"], "Colliding"),
        ([f"{UUID}/CT.dcm", "other-prefix/OTHER.dcm"], "Unexpected"),
        ([f"{UUID}/.hidden"], "Unexpected"),
        ([f"{UUID}/first.dcm", f"{UUID}/{'a' * 256}"], "Unexpected"),
        ([f"{UUID}/first.dcm", f"{UUID}/{'é' * 128}"], "Unexpected"),
        *[
            ([f"{UUID}/first.dcm", f"{UUID}/{name}"], "Unexpected")
            for name in (
                "CON.dcm",
                "prn",
                "LPT1.DCM",
                "com¹.dcm",
                "Lpt²",
                "COM³ .extra.dcm",
                "conin$",
                "CONOUT$.dcm",
                "aux .more.dcm",
                "alternate:stream.dcm",
                "image.dcm ",
                "image.dcm.",
                "image\nname.dcm",
                "image\x7fname.dcm",
                *(f"image{mark}name.dcm" for mark in '<>"\\|?*'),
            )
        ],
    ],
)
def test_rejects_unsafe_listing_before_any_download(
    tmp_path, monkeypatch, object_names, message
):
    monkeypatch.setattr(IDCMODULE, "keys", lambda _uuid: object_names)

    def never_download(_url, _destination):
        pytest.fail("invalid series listing must not trigger file downloads")

    monkeypatch.setattr(IDCMODULE, "_download_to_file", never_download)
    with pytest.raises(SystemExit, match=message):
        IDCMODULE.fetch(UUID, tmp_path)
    assert not (tmp_path / UUID).exists()


def test_rejecting_a_listing_allows_a_retry_in_the_same_directory(
    tmp_path, monkeypatch
):
    series = tmp_path / UUID
    listings = mock.Mock(side_effect=[[], [f"{UUID}/image.dcm"]])
    monkeypatch.setattr(IDCMODULE, "keys", listings)
    monkeypatch.setattr(
        IDCMODULE,
        "_download_to_file",
        lambda _url, destination: destination.write_bytes(b"synthetic"),
    )

    with pytest.raises(SystemExit, match="nothing"):
        IDCMODULE.fetch(UUID, tmp_path)
    assert not series.exists()
    assert IDCMODULE.fetch(UUID, tmp_path) == 1
    assert (series / "image.dcm").read_bytes() == b"synthetic"

    with pytest.raises(FileExistsError):
        IDCMODULE.fetch(UUID, tmp_path)
    assert listings.call_count == 2


def test_distinct_object_names_are_downloaded(tmp_path, monkeypatch):
    objects = [f"{UUID}/first.dcm", f"{UUID}/COM10.dcm"]
    monkeypatch.setattr(IDCMODULE, "keys", lambda _uuid: objects)
    monkeypatch.setattr(
        IDCMODULE,
        "_download_to_file",
        lambda url, destination: destination.write_bytes(url.encode("ascii")),
    )

    assert IDCMODULE.fetch(UUID, tmp_path) == 2
    assert (tmp_path / UUID / "first.dcm").is_file()
    assert (tmp_path / UUID / "COM10.dcm").is_file()


def test_filename_accepts_255_utf8_bytes():
    assert IDCMODULE._safe_filename("é" * 127 + "a")


def test_listing_responses_are_limited_before_xml_parsing(monkeypatch):
    limit = IDCMODULE._MAX_LISTING_BYTES
    stream = io.BytesIO(b"x" * (limit + 1))
    read = mock.Mock(wraps=stream.read)
    monkeypatch.setattr(stream, "read", read)
    opened = mock.Mock(return_value=stream)
    monkeypatch.setattr(IDCMODULE.urllib.request, "urlopen", opened)
    with pytest.raises(ValueError, match="listing exceeds the size limit"):
        IDCMODULE.keys(UUID)
    opened.assert_called_once()
    read.assert_called_once_with(limit + 1)


def test_get_accepts_bounded_responses_at_the_size_limit(monkeypatch):
    monkeypatch.setattr(
        IDCMODULE.urllib.request,
        "urlopen",
        lambda url, timeout: io.BytesIO(b"abcd"),
    )
    assert IDCMODULE._get(IDCMODULE.BUCKET, max_bytes=4) == b"abcd"
    with pytest.raises(ValueError, match="listing exceeds the size limit"):
        IDCMODULE._get(IDCMODULE.BUCKET, max_bytes=3)


def _response(header, body):
    sock = mock.Mock()
    sock.makefile.return_value = io.BytesIO(
        b"HTTP/1.1 200 OK\r\n" + header + b"\r\n\r\n" + body
    )
    response = http.client.HTTPResponse(sock)
    response.begin()
    return response


def test_retries_an_incomplete_listing_even_when_it_parses(monkeypatch):
    body = b"<ListBucketResult/>"
    replies = [
        _response(b"Content-Length: 20", body),
        _response(b"Content-Length: 19", body),
    ]
    opened = mock.Mock(side_effect=replies)
    monkeypatch.setattr(IDCMODULE.urllib.request, "urlopen", opened)
    slept = mock.Mock()
    monkeypatch.setattr(IDCMODULE.time, "sleep", slept)

    assert IDCMODULE.keys(UUID) == []
    assert opened.call_count == 2
    slept.assert_called_once_with(2)
    assert all(reply.closed for reply in replies)


def test_chunked_listing_at_the_limit(monkeypatch):
    reply = _response(b"Transfer-Encoding: chunked", b"4\r\n<x/>\r\n0\r\n\r\n")
    monkeypatch.setattr(
        IDCMODULE.urllib.request, "urlopen", mock.Mock(return_value=reply)
    )
    assert IDCMODULE._get(IDCMODULE.BUCKET, max_bytes=4) == b"<x/>"


def _page(name, truncated, token=None):
    next_page = (
        ""
        if token is None
        else f"<NextContinuationToken>{token}</NextContinuationToken>"
    )
    return (
        '<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
        f"<Contents><Key>{UUID}/{name}</Key></Contents>"
        f"<IsTruncated>{str(truncated).lower()}</IsTruncated>{next_page}</ListBucketResult>"
    ).encode()


@pytest.mark.parametrize("tokens", [(None,), ("",), ("a", "a"), ("a", "b", "a")])
def test_truncated_listing_requires_progress(monkeypatch, tmp_path, tokens):
    # A finite sequence also stops the test if cycle detection regresses.
    pages = mock.Mock(
        side_effect=[_page(str(i), True, token) for i, token in enumerate(tokens)]
    )
    monkeypatch.setattr(IDCMODULE, "_get", pages)
    monkeypatch.setattr(
        IDCMODULE.urllib.request, "urlopen", mock.Mock(side_effect=AssertionError)
    )
    with pytest.raises(ValueError, match="continuation token"):
        IDCMODULE.fetch(UUID, tmp_path)
    assert pages.call_count == len(tokens)
    assert not (tmp_path / UUID).exists()


def test_s3_continuation_token_is_opaque(monkeypatch):
    pages = mock.Mock(side_effect=[_page("one", True, "a+/="), _page("two", False)])
    monkeypatch.setattr(IDCMODULE, "_get", pages)
    assert IDCMODULE.keys(UUID) == [f"{UUID}/one", f"{UUID}/two"]
    assert "continuation-token=a%2B%2F%3D" in pages.call_args.args[0]


def test_large_objects_are_written_in_bounded_chunks(tmp_path, monkeypatch):
    payload = b"x" * (2 * (1 << 20) + 7)
    chunk_sizes = []

    class Response(io.BytesIO):
        def read(self, size: int | None = -1, /) -> bytes:
            chunk_sizes.append(size)
            return super().read(size)

    monkeypatch.setattr(
        IDCMODULE.urllib.request,
        "urlopen",
        lambda url, timeout: Response(payload),
    )
    path = tmp_path / "object.dcm"
    IDCMODULE._download_to_file(IDCMODULE.BUCKET + "file", path)
    assert path.read_bytes() == payload
    assert len(chunk_sizes) >= 4
    assert all(size == 1 << 20 for size in chunk_sizes)


def test_failed_stream_is_discarded_before_retry(tmp_path, monkeypatch):
    attempts = []

    class BrokenResponse(io.BytesIO):
        def read(self, size: int | None = -1, /) -> bytes:
            if self.tell() >= 3:
                raise OSError("broken response")
            return super().read(3)

    def fake_open(url, timeout):
        attempts.append(url)
        return (
            BrokenResponse(b"bad partial")
            if len(attempts) == 1
            else io.BytesIO(b"valid")
        )

    monkeypatch.setattr(IDCMODULE.urllib.request, "urlopen", fake_open)
    monkeypatch.setattr(IDCMODULE.time, "sleep", lambda seconds: None)
    path = tmp_path / "object.dcm"
    IDCMODULE._download_to_file(IDCMODULE.BUCKET + "file", path)
    assert attempts == [IDCMODULE.BUCKET + "file"] * 2
    assert path.read_bytes() == b"valid"


@pytest.mark.parametrize("recover", [True, False])
@pytest.mark.parametrize("chunked", [True, False])
def test_incomplete_http_object_is_discarded(tmp_path, monkeypatch, recover, chunked):
    if chunked:
        # A full block has reached disk when the next chunk ends early.
        header = b"Transfer-Encoding: chunked"
        body = b"100000\r\n" + b"x" * (1 << 20) + b"\r\n5\r\nab"
    else:
        header, body = b"Content-Length: 5", b"ab"

    path = tmp_path / "object.dcm"
    delays = []
    replies = []

    def open_object(url, timeout):
        assert url == IDCMODULE.BUCKET + "file"
        assert timeout > 0
        assert not path.exists()
        if recover and replies:
            response = _response(b"Content-Length: 5", b"valid")
        else:
            response = _response(header, body)
        replies.append(response)
        return response

    monkeypatch.setattr(IDCMODULE.urllib.request, "urlopen", open_object)
    monkeypatch.setattr(IDCMODULE.time, "sleep", delays.append)
    if recover:
        IDCMODULE._download_to_file(IDCMODULE.BUCKET + "file", path)
        assert path.read_bytes() == b"valid"
        assert delays == [2]
        assert len(replies) == 2
    else:
        with pytest.raises(OSError, match="^IDC object download failed$") as error:
            IDCMODULE._download_to_file(IDCMODULE.BUCKET + "file", path)
        assert error.value.__suppress_context__ and error.value.__cause__ is None
        assert delays == [2, 4, 8, 16]
        assert len(replies) == 5
        assert not path.exists()
    assert all(reply.closed for reply in replies)


@pytest.mark.parametrize("connected", [True, False])
def test_failed_download_preserves_existing_target(tmp_path, monkeypatch, connected):
    path = tmp_path / "existing.dcm"
    path.write_bytes(b"original")
    delays = []
    monkeypatch.setattr(IDCMODULE.time, "sleep", delays.append)
    response = (
        mock.Mock(return_value=io.BytesIO(b"valid"))
        if connected
        else mock.Mock(side_effect=OSError("SYNTHETIC"))
    )
    monkeypatch.setattr(IDCMODULE.urllib.request, "urlopen", response)
    message = "Cannot write IDC object" if connected else "^IDC object download failed$"
    with pytest.raises(OSError, match=message):
        IDCMODULE._download_to_file(IDCMODULE.BUCKET, path)
    assert path.read_bytes() == b"original"
    assert delays == ([] if connected else [2, 4, 8, 16])


@pytest.mark.parametrize(
    ("fails_on_close", "interrupted"), [(False, False), (True, False), (True, True)]
)
def test_full_disk_is_reported_without_a_retry(
    tmp_path, monkeypatch, fails_on_close, interrupted
):
    path = tmp_path / "SYNTHETIC-PRIVATE.dcm"

    class FullDisk(io.BytesIO):
        def write(self, _data, /):
            path.touch()
            if not fails_on_close:
                raise OSError(errno.ENOSPC, "No space left on device", str(path))
            return 0

        def close(self):
            super().close()
            if fails_on_close:
                raise OSError(errno.ENOSPC, "No space left on device", str(path))

    # The transfer can fail as well. The disk's error is the useful one.
    response = (
        _response(b"Transfer-Encoding: chunked", b"5\r\nab")
        if interrupted
        else io.BytesIO(b"valid")
    )
    opened = mock.Mock(return_value=response)
    sleep = mock.Mock()
    monkeypatch.setattr(IDCMODULE.urllib.request, "urlopen", opened)
    monkeypatch.setattr(IDCMODULE.time, "sleep", sleep)
    monkeypatch.setattr(Path, "open", lambda *_args: FullDisk())
    with pytest.raises(OSError, match="Cannot write IDC object") as error:
        IDCMODULE._download_to_file(IDCMODULE.BUCKET, path)
    assert error.value.errno == errno.ENOSPC
    assert path.name not in str(error.value) and error.value.filename is None
    assert error.value.__suppress_context__ and error.value.__cause__ is None
    opened.assert_called_once()
    sleep.assert_not_called()
    assert not path.exists()
