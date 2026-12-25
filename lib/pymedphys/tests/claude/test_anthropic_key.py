import os
from contextlib import nullcontext
from types import SimpleNamespace

import pytest

# Anthropic's SDK is in the optional ``ai`` extra, not in ``tests``.
anthropic = pytest.importorskip("anthropic")


@pytest.mark.anthropic_key
def test_anthropic_api_key():
    """Test that the Anthropic API key is valid and working properly.

    The check asks the authenticated model-list endpoint for one model. It
    verifies the credentials without a generation request, so it does not
    depend on any particular model staying available (issue #1902).
    """
    if not os.environ.get("ANTHROPIC_API_KEY"):
        pytest.skip("ANTHROPIC_API_KEY environment variable not set")

    try:
        with anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"]) as client:
            has_model = bool(client.models.list(limit=1).data)
    except Exception:  # pylint: disable=broad-exception-caught
        # Report outside the handler so the SDK exception is not chained.
        has_model = None

    if has_model is None:
        pytest.fail("Could not list Anthropic models", pytrace=False)
    if not has_model:
        pytest.fail("The API lists no models for this key")


def _use_stub_client(monkeypatch, data):
    """Substitute a client that can only list models."""

    class StubModels:
        def list(self, *, limit):
            assert limit == 1
            if data is None:
                raise RuntimeError("private-response-detail")
            return SimpleNamespace(data=data)

    def stub_client(*, api_key):
        assert api_key == "stub-key"
        return nullcontext(SimpleNamespace(models=StubModels()))

    monkeypatch.setattr(anthropic, "Anthropic", stub_client)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "stub-key")


def test_anthropic_api_key_passes_with_listed_model(monkeypatch, capsys):
    """A key that can list a model passes without any generation request."""
    _use_stub_client(monkeypatch, [SimpleNamespace(id="stub-model")])

    test_anthropic_api_key()

    assert capsys.readouterr() == ("", "")


def test_anthropic_api_key_fails_without_listed_model(monkeypatch):
    """The key test fails when the API lists no models."""
    _use_stub_client(monkeypatch, [])

    with pytest.raises(pytest.fail.Exception, match="lists no models"):
        test_anthropic_api_key()


def test_anthropic_api_key_withholds_sdk_error(monkeypatch, capsys):
    _use_stub_client(monkeypatch, None)

    with pytest.raises(
        pytest.fail.Exception, match="^Could not list Anthropic models$"
    ) as error:
        test_anthropic_api_key()

    assert error.value.__context__ is None
    assert capsys.readouterr() == ("", "")


def test_anthropic_api_key_skips_without_key(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)

    with pytest.raises(pytest.skip.Exception, match="not set"):
        test_anthropic_api_key()
