import os
import warnings
from types import SimpleNamespace

import pytest

# Anthropic's SDK is in the optional ``ai`` extra, not in ``tests``.
anthropic = pytest.importorskip("anthropic")
TextBlock = pytest.importorskip("anthropic.types").TextBlock


# Custom pytest plugin to improve error output
def pytest_configure(config):
    """Add a custom hook to improve error messages without requiring -v"""
    config.addinivalue_line(
        "markers", "anthropic_key: mark tests that require an Anthropic API key"
    )


# Add to your conftest.py if you have multiple test files


@pytest.mark.anthropic_key
def test_anthropic_api_key(capsys):
    """Test that the Anthropic API key is valid and working properly.

    Uses capsys fixture to capture and display stdout even without -v flag.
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

    # Test with a simple message
    message = client.messages.create(
        model="claude-3-haiku-20240307",
        max_tokens=10,
        messages=[{"role": "user", "content": "Say hello in exactly 5 words"}],
    )

    # Verify we got a response with better error messages
    response_text = None
    try:
        assert message is not None, "API returned no message"
        assert message.content is not None, "Message contains no content"
        assert len(message.content) > 0, "Message content array is empty"
        assert isinstance(message.content[0].text, str), (
            "Message content is not a string"
        )

        # Get the actual text for display
        response_text = message.content[0].text
        print(f"\nAPI Response: '{response_text}'")
    except Exception as e:
        if response_text:
            pytest.fail(f"{str(e)} - Response was: '{response_text}'")
        else:
            pytest.fail(str(e))


def _use_stub_client(monkeypatch, content):
    """Replace the API client with a stub whose replies hold ``content``.

    A placeholder key keeps ``test_anthropic_api_key`` from skipping.
    """

    class StubMessages:
        def create(self, **_kwargs):
            return SimpleNamespace(content=content)

    class StubClient:
        def __init__(self, api_key):  # pylint: disable = unused-argument
            self.messages = StubMessages()

    monkeypatch.setattr(anthropic, "Anthropic", StubClient)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "stub-key")


@pytest.mark.parametrize(
    "reply",
    ["Hello!", "Hello there, how are you doing today?"],
    ids=["one-word", "seven-words"],
)
def test_anthropic_api_key_ignores_reply_length(reply, monkeypatch, capsys):
    """A working key passes however many words the model replies with.

    The model does not always give the five words the prompt asks for, so
    the key test must not count them (issue #1902).
    """
    _use_stub_client(monkeypatch, [TextBlock(type="text", text=reply)])

    test_anthropic_api_key(capsys)


def test_anthropic_api_key_fails_without_reply(monkeypatch, capsys):
    """The key test still fails when the API returns no text."""
    _use_stub_client(monkeypatch, [])

    with pytest.raises(pytest.fail.Exception, match="Message content array is empty"):
        test_anthropic_api_key(capsys)


# Optional: Add a parametrized test for multiple models
@pytest.mark.anthropic_key
@pytest.mark.parametrize(
    "model_name",
    [
        "claude-3-haiku-20240307",
        "claude-3-7-sonnet-20250219",  # Add or remove models as needed
    ],
)
def test_anthropic_models(model_name: str, capsys):
    """Test that specific Anthropic models are accessible with the API key."""
    # Get API key from environment variable
    api_key = os.environ.get("ANTHROPIC_API_KEY")

    # Skip the test if no API key is provided
    if not api_key:
        pytest.skip("ANTHROPIC_API_KEY environment variable not set")

    # Initialize the client
    client = anthropic.Anthropic(api_key=api_key)

    # Test with a simple message
    try:
        print(f"\nTesting model: {model_name}")
        message = client.messages.create(
            model=model_name, max_tokens=5, messages=[{"role": "user", "content": "Hi"}]
        )
        # If we get here, the model is accessible
        assert message is not None
        first_block = message.content[0] if message.content else None
        response_text = (
            first_block.text
            if isinstance(first_block, TextBlock)
            else "No text in response"
        )
        print(f"Model response: '{response_text}'")
    except anthropic.APIError as e:
        error_msg = str(e)
        # If the error is about model access, we'll fail the test with useful information
        if "model" in error_msg.lower() and "access" in error_msg.lower():
            pytest.fail(f"No access to model {model_name}: {error_msg}")
        else:
            # For other API errors, provide more context
            pytest.fail(f"API error when testing {model_name}: {error_msg}")
