import os
import warnings
from types import SimpleNamespace

import pytest

# Anthropic's SDK is in the optional ``ai`` extra, not in ``tests``.
anthropic = pytest.importorskip("anthropic")


# Custom pytest plugin to improve error output
def pytest_configure(config):
    """Add a custom hook to improve error messages without requiring -v"""
    config.addinivalue_line(
        "markers", "anthropic_key: mark tests that require an Anthropic API key"
    )


# Add to your conftest.py if you have multiple test files


@pytest.mark.anthropic_key
def test_anthropic_api_key():
    """Test that the Anthropic API key is valid and working properly.

    The check asks the authenticated model-list endpoint for one model. It
    verifies the credentials without a generation request, so it does not
    depend on any particular model staying available (issue #1902).
    """
    # Get API key from environment variable
    api_key = os.environ.get("ANTHROPIC_API_KEY")

    # Skip the test if no API key is provided
    if not api_key:
        warnings.warn(
            "ANTHROPIC_API_KEY environment variable not set. "
            "This test will likely fail. Set this variable to run API tests.",
            UserWarning,
        )
        pytest.skip("ANTHROPIC_API_KEY environment variable not set")

    # Initialize the client
    client = anthropic.Anthropic(api_key=api_key)

    try:
        models = client.models.list(limit=1)
        assert models.data, "The API lists no models for this key"
        print(f"\nAPI lists model: '{models.data[0].id}'")
    except Exception as e:  # pylint: disable = broad-except
        pytest.fail(str(e))


def _use_stub_client(monkeypatch, data):
    """Replace the API client with a stub whose model list holds ``data``.

    A placeholder key keeps ``test_anthropic_api_key`` from skipping. The
    stub has no ``messages`` attribute, so a generation request would fail.
    """

    class StubModels:
        def list(self, **_kwargs):
            return SimpleNamespace(data=data)

    class StubClient:
        def __init__(self, api_key):  # pylint: disable = unused-argument
            self.models = StubModels()

    monkeypatch.setattr(anthropic, "Anthropic", StubClient)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "stub-key")


def test_anthropic_api_key_passes_with_listed_model(monkeypatch):
    """A key that can list a model passes without any generation request."""
    _use_stub_client(monkeypatch, [SimpleNamespace(id="stub-model")])

    test_anthropic_api_key()


def test_anthropic_api_key_fails_without_listed_model(monkeypatch):
    """The key test fails when the API lists no models."""
    _use_stub_client(monkeypatch, [])

    with pytest.raises(pytest.fail.Exception, match="lists no models"):
        test_anthropic_api_key()
