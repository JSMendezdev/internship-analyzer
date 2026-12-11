"""The single place that calls the Anthropic API.

Both extraction and matching go through parse_structured(). Tests replace it with a fake.
"""

import os
import re
from typing import Type, TypeVar

import anthropic
from dotenv import load_dotenv
from pydantic import BaseModel

MODEL = "claude-sonnet-5-5"
T = TypeVar("T", bound=BaseModel)


class LLMError(RuntimeError):
    pass


class LLMFatalError(LLMError):
    """An error that will repeat for every request (no key, wrong key), so a run should stop."""


_KEY_SHAPE = re.compile(r"sk-ant-[A-Za-z0-9_\-]+")


def redact_secrets(text: str) -> str:
    """Remove API keys from text that will be printed or saved: the configured key itself
    (whatever its shape) and anything that looks like an Anthropic key."""
    key = os.environ.get("ANTHROPIC_API_KEY", "")
    if len(key) >= 8:  # a very short value would blank out ordinary words
        text = text.replace(key, "[REDACTED]")
    return _KEY_SHAPE.sub("[REDACTED]", text)


def _client() -> anthropic.Anthropic:
    load_dotenv()
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise LLMFatalError("ANTHROPIC_API_KEY is not set. Copy .env.example to .env and add your key.")
    return anthropic.Anthropic()


def _one_line(text: str, limit: int = 200) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 3] + "..."


def _api_error_message(exc: anthropic.APIError) -> str:
    # Most specific first: timeouts are connection errors; 401/429 are status errors.
    if isinstance(exc, anthropic.APITimeoutError):
        return "The API request timed out."
    if isinstance(exc, anthropic.APIConnectionError):
        return "Could not reach the API (network problem)."
    if isinstance(exc, anthropic.RateLimitError):
        return "Rate limit reached; wait a bit and run again."
    if isinstance(exc, anthropic.AuthenticationError):
        return "Authentication failed; check ANTHROPIC_API_KEY in .env."
    if isinstance(exc, anthropic.APIStatusError):
        return f"API error {exc.status_code}: {_one_line(exc.message)}"
    return f"API error: {_one_line(str(exc))}"


def parse_structured(system: str, user: str, schema: Type[T]) -> T:
    """Send one request and return the response validated against `schema`."""
    client = _client()
    try:
        response = client.messages.parse(
            model=MODEL,
            max_tokens=16000,
            system=system,
            messages=[{"role": "user", "content": user}],
            output_format=schema,
        )
    except anthropic.APIError as exc:
        # The SDK has already retried transient failures twice; what reaches here is final.
        error = LLMFatalError if isinstance(exc, anthropic.AuthenticationError) else LLMError
        raise error(_api_error_message(exc)) from exc
    if response.stop_reason == "refusal":
        raise LLMError("The model declined this request.")
    if response.stop_reason == "max_tokens":
        raise LLMError("The response was cut off (max_tokens).")
    if response.parsed_output is None:
        raise LLMError("The response did not match the expected schema.")
    return response.parsed_output
