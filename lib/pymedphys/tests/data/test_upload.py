# Copyright (C) 2026 Jeffrey D. Cooney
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

"""Offline checks of the Zenodo upload helper's authentication."""

import dataclasses
import hashlib
import json
import traceback

from pymedphys._imports import pytest

from pymedphys._data import upload

URL = "https://zenodo.org/api/deposit/depositions"


@dataclasses.dataclass
class _Response:
    status_code: int
    payload: dict = dataclasses.field(default_factory=dict)

    def json(self):
        return self.payload


class _FakeRequests:
    """Records each call and answers with the queued responses in turn."""

    def __init__(self, *responses: _Response):
        self.responses = list(responses)
        self.calls: list[dict] = []

    def _call(self, method, url, **kwargs):
        files = kwargs.get("files") or {}
        sent = {}
        for key, value in files.items():
            content = value[1] if isinstance(value, tuple) else value
            sent[key] = content.read() if hasattr(content, "read") else content
        self.calls.append({"method": method, "url": url, "sent": sent, **kwargs})
        return self.responses.pop(0)

    def get(self, url, **kwargs):
        return self._call("get", url, **kwargs)

    def post(self, url, **kwargs):
        return self._call("post", url, **kwargs)

    def put(self, url, **kwargs):
        return self._call("put", url, **kwargs)

    def delete(self, url, **kwargs):
        return self._call("delete", url, **kwargs)


class _FakeKeyring:
    def __init__(self):
        self.deleted: list[tuple[str, str]] = []

    def delete_password(self, service, hostname):
        self.deleted.append((service, hostname))


@pytest.fixture(name="zenodo")
def fixture_zenodo(monkeypatch):
    tokens = iter(["first-token", "second-token", "third-token", "fourth-token"])
    monkeypatch.setattr(upload, "get_zenodo_access_token", lambda _: next(tokens))
    fake_keyring = _FakeKeyring()
    monkeypatch.setattr(upload, "keyring", fake_keyring)

    def install(*responses):
        fake_requests = _FakeRequests(*responses)
        monkeypatch.setattr(upload, "requests", fake_requests)
        return fake_requests

    return install, fake_keyring


@pytest.mark.parametrize(
    "url",
    [
        "http://zenodo.org/api/deposit/depositions",
        "https://zenodo.org.evil.invalid/api/deposit/depositions",
        "https://evil.invalid/api/deposit/depositions",
        "https://zenodo.org@evil.invalid/api/deposit/depositions",
        "https://attacker@zenodo.org/api/deposit/depositions",
        "https://zenodo.org:444/api/deposit/depositions",
    ],
)
def test_untrusted_zenodo_urls_rejected_before_reading_token(monkeypatch, url):
    monkeypatch.setattr(
        upload,
        "get_zenodo_access_token",
        lambda *_args: pytest.fail("Must not read a credential for an unsafe URL"),
    )
    with pytest.raises(ValueError, match="HTTPS Zenodo endpoint"):
        upload.zenodo_api_with_helpful_fallback(url, "get")


def test_sandbox_zenodo_https_endpoint_is_accepted(zenodo, monkeypatch):
    install, _ = zenodo
    fake = install(_Response(200))
    lookup_hosts = []

    def get_token(hostname):
        lookup_hosts.append(hostname)
        return {
            "zenodo.org": "production-token",
            "sandbox.zenodo.org": "sandbox-token",
        }[hostname]

    monkeypatch.setattr(upload, "get_zenodo_access_token", get_token)
    sandbox = "https://sandbox.zenodo.org/api/deposit/depositions"
    upload.zenodo_api_with_helpful_fallback(sandbox, "get")
    assert lookup_hosts == ["sandbox.zenodo.org"]
    assert fake.calls[0]["url"] == sandbox
    assert fake.calls[0]["headers"]["Authorization"] == "Bearer sandbox-token"


@pytest.mark.parametrize("verify", [False, ""])
def test_disabled_zenodo_tls_verification_is_rejected(zenodo, monkeypatch, verify):
    install, _ = zenodo
    fake_requests = install()
    monkeypatch.setattr(
        upload,
        "get_zenodo_access_token",
        lambda *_args: pytest.fail("Must not read a credential without verified TLS"),
    )

    with pytest.raises(ValueError, match="require TLS certificate verification"):
        upload.zenodo_api_with_helpful_fallback(URL, "get", verify=verify)

    assert fake_requests.calls == []


@pytest.mark.parametrize("verify", [None, True, "certificates.pem"])
def test_zenodo_tls_verification_options_are_forwarded(zenodo, verify):
    install, _ = zenodo
    fake_requests = install(_Response(200))

    upload.zenodo_api_with_helpful_fallback(URL, "get", verify=verify)

    (call,) = fake_requests.calls
    assert call["verify"] == verify


@pytest.mark.parametrize("method", ["get", "post", "put", "delete"])
@pytest.mark.parametrize("status_code", [301, 302, 303, 307, 308])
def test_authenticated_zenodo_redirects_are_rejected(zenodo, method, status_code):
    install, fake_keyring = zenodo
    fake_requests = install(_Response(status_code))

    # Even if a caller tries to enable redirects, credential-bearing requests
    # must never follow a 3xx response to an unvalidated destination.
    with pytest.raises(ValueError, match="must not redirect"):
        upload.zenodo_api_with_helpful_fallback(URL, method, allow_redirects=True)

    (call,) = fake_requests.calls
    assert call["allow_redirects"] is False
    assert call["headers"]["Authorization"] == "Bearer first-token"
    assert fake_keyring.deleted == []


def test_token_is_sent_in_a_header_not_the_url(zenodo):
    install, _ = zenodo
    fake_requests = install(_Response(201))
    original_headers = dict(upload.HEADERS)

    upload.zenodo_api_with_helpful_fallback(
        URL, "post", json={}, headers=upload.HEADERS
    )

    (call,) = fake_requests.calls
    assert call["headers"] == {
        "Content-Type": "application/json",
        "Authorization": "Bearer first-token",
    }
    assert "params" not in call
    assert "token" not in call["url"]
    assert upload.HEADERS == original_headers


@pytest.mark.parametrize("status_code", [401, 403])
def test_rejected_token_is_replaced_and_the_request_retried(zenodo, status_code):
    install, fake_keyring = zenodo
    fake_requests = install(_Response(status_code), _Response(202))

    response = upload.zenodo_api_with_helpful_fallback(URL, "put", data="{}")

    assert response.status_code == 202
    assert [(call["method"], call["url"]) for call in fake_requests.calls] == [
        ("put", URL),
        ("put", URL),
    ]
    assert fake_requests.calls[1]["headers"]["Authorization"] == "Bearer second-token"
    assert fake_requests.calls[1]["data"] == "{}"
    assert fake_keyring.deleted == [("Zenodo", "zenodo.org")]


def test_repeated_rejection_stops_asking_for_tokens(zenodo):
    install, fake_keyring = zenodo
    fake_requests = install(*[_Response(401)] * upload.MAX_TOKEN_ATTEMPTS)

    with pytest.raises(PermissionError, match="Zenodo rejected"):
        upload.zenodo_api_with_helpful_fallback(URL, "get")

    assert len(fake_requests.calls) == upload.MAX_TOKEN_ATTEMPTS
    assert len(fake_keyring.deleted) == upload.MAX_TOKEN_ATTEMPTS


def test_file_is_sent_in_full_when_the_upload_is_retried(zenodo, tmp_path):
    install, _ = zenodo
    filepath = tmp_path / "data.zip"
    content = b"archive contents"
    filepath.write_bytes(content)
    checksum = hashlib.md5(content, usedforsecurity=False).hexdigest()
    fake_requests = install(_Response(401), _Response(201, {"checksum": checksum}))

    upload.upload_filepaths([filepath], deposition_id=1)

    assert [call["sent"]["file"] for call in fake_requests.calls] == [content] * 2
    assert fake_requests.calls[1]["data"] == {"name": "data.zip"}


def test_missing_upload_checksum_does_not_echo_remote_response(zenodo, tmp_path):
    install, _ = zenodo
    file = tmp_path / "synthetic.bin"
    file.write_bytes(b"test bytes")
    sentinel = "private-upstream-diagnostics-123"
    install(_Response(201, {"message": sentinel}))

    with pytest.raises(ValueError, match="did not include a checksum") as error:
        upload.upload_filepaths([file], deposition_id=1)
    assert sentinel not in "".join(traceback.format_exception(error.value))


def test_upload_checksum_error_does_not_echo_upstream_fields(zenodo, tmp_path):
    install, _ = zenodo
    file = tmp_path / "synthetic.bin"
    file.write_bytes(b"test bytes")
    sentinel = "remote-secret-checksum-value-123"
    install(_Response(201, {"checksum": sentinel}))

    with pytest.raises(ValueError, match="does not match") as error:
        upload.upload_filepaths([file], deposition_id=1)
    diagnostics = "".join(traceback.format_exception(error.value))
    assert sentinel not in diagnostics
    assert (
        hashlib.md5(file.read_bytes(), usedforsecurity=False).hexdigest()
        not in diagnostics
    )


def test_missing_deposition_id_does_not_echo_remote_response(zenodo):
    install, _ = zenodo
    sentinel = "upstream-sensitive-metadata-123"
    install(_Response(201, {"detail": sentinel}))

    with pytest.raises(ValueError, match="did not include an id") as error:
        upload.upload_files_to_zenodo([], "Synthetic test deposition")
    assert sentinel not in "".join(traceback.format_exception(error.value))


def test_non_json_deposition_response_does_not_echo_body(zenodo):
    install, _ = zenodo
    sentinel = "Bearer private-upstream-auth-token"

    class NonJSONResponse:
        status_code = 201
        text = sentinel

        def json(self):
            raise json.JSONDecodeError(sentinel, "not json", 0)

    install(NonJSONResponse())

    with pytest.raises(ValueError, match="did not return JSON") as error:
        upload.upload_files_to_zenodo([], "Synthetic test deposition")
    assert sentinel not in "".join(traceback.format_exception(error.value))
