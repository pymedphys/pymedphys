"""Reject object-name collisions before downloading an IDC DICOM series."""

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

    def never_download(_url):
        pytest.fail("invalid series listing must not trigger file downloads")

    monkeypatch.setattr(IDCMODULE, "_get", never_download)
    with pytest.raises(SystemExit, match=message):
        IDCMODULE.fetch(UUID, tmp_path)
    assert not list((tmp_path / UUID).iterdir())


def test_distinct_object_names_are_downloaded(tmp_path, monkeypatch):
    objects = [f"{UUID}/first.dcm", f"{UUID}/COM10.dcm"]
    monkeypatch.setattr(IDCMODULE, "keys", lambda _uuid: objects)
    monkeypatch.setattr(IDCMODULE, "_get", lambda url: url.encode("ascii"))

    assert IDCMODULE.fetch(UUID, tmp_path) == 2
    assert (tmp_path / UUID / "first.dcm").is_file()
    assert (tmp_path / UUID / "COM10.dcm").is_file()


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


def _s3_page(*, keys, truncated, token=None):
    namespace = "http://s3.amazonaws.com/doc/2006-03-01/"
    listed = "".join(f"<Contents><Key>{key}</Key></Contents>" for key in keys)
    continuation = (
        f"<NextContinuationToken>{token}</NextContinuationToken>"
        if token is not None
        else ""
    )
    return (
        f'<ListBucketResult xmlns="{namespace}">'
        f"{listed}<IsTruncated>{str(truncated).lower()}</IsTruncated>"
        f"{continuation}</ListBucketResult>"
    ).encode()


def test_repeated_s3_continuation_token_is_rejected(monkeypatch):
    page = _s3_page(keys=[f"{UUID}/one.dcm"], truncated=True, token="stuck")
    monkeypatch.setattr(IDCMODULE, "_get", lambda *_args, **_kwargs: page)
    with pytest.raises(ValueError, match="repeated a continuation token"):
        IDCMODULE.keys(UUID)


def test_truncated_s3_listing_without_token_is_rejected(monkeypatch):
    page = _s3_page(keys=[f"{UUID}/one.dcm"], truncated=True)
    monkeypatch.setattr(IDCMODULE, "_get", lambda *_args, **_kwargs: page)
    with pytest.raises(ValueError, match="no continuation token"):
        IDCMODULE.keys(UUID)


def test_s3_pagination_still_returns_all_objects(monkeypatch):
    pages = iter(
        [
            _s3_page(keys=[f"{UUID}/one.dcm"], truncated=True, token="next"),
            _s3_page(keys=[f"{UUID}/two.dcm"], truncated=False),
        ]
    )
    monkeypatch.setattr(IDCMODULE, "_get", lambda *_args, **_kwargs: next(pages))
    assert IDCMODULE.keys(UUID) == [f"{UUID}/one.dcm", f"{UUID}/two.dcm"]
