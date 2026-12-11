from types import SimpleNamespace

import anthropic
import httpx
import pytest
from pydantic import BaseModel

from analyzer import llm


def test_missing_key_gives_clear_error(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(llm, "load_dotenv", lambda: None)
    with pytest.raises(llm.LLMError, match="ANTHROPIC_API_KEY"):
        llm._client()


def test_model_is_sonnet_5_5():
    assert llm.MODEL == "claude-sonnet-5-5"


# ---- fake client: replaces llm._client so no network or key is needed ----

class Shape(BaseModel):
    items: list


class FakeClient:
    def __init__(self, result=None, error=None):
        self.messages = self
        self.result, self.error, self.kwargs = result, error, None

    def parse(self, **kwargs):
        self.kwargs = kwargs
        if self.error is not None:
            raise self.error
        return self.result


def use_fake(monkeypatch, **kw):
    fake = FakeClient(**kw)
    monkeypatch.setattr(llm, "_client", lambda: fake)
    return fake


REQUEST = httpx.Request("POST", "https://api.anthropic.com/v1/messages")


def status_error(cls, code, message="boom"):
    return cls(message, response=httpx.Response(code, request=REQUEST), body=None)


@pytest.mark.parametrize(
    "error,expected",
    [
        (status_error(anthropic.RateLimitError, 429), "Rate limit reached"),
        (status_error(anthropic.AuthenticationError, 401), "Authentication failed"),
        (anthropic.APIConnectionError(request=REQUEST), "Could not reach the API"),
        (anthropic.APITimeoutError(request=REQUEST), "timed out"),
        (status_error(anthropic.InternalServerError, 500, "boom\n  second line"), "API error 500: boom second line"),
    ],
)
def test_sdk_errors_become_one_line_llm_errors(monkeypatch, error, expected):
    use_fake(monkeypatch, error=error)
    with pytest.raises(llm.LLMError) as caught:
        llm.parse_structured("sys", "user", Shape)
    assert expected in str(caught.value)
    assert "\n" not in str(caught.value)
    assert caught.value.__cause__ is error  # original error kept for debugging


def test_long_api_messages_are_shortened(monkeypatch):
    use_fake(monkeypatch, error=status_error(anthropic.InternalServerError, 500, "x" * 500))
    with pytest.raises(llm.LLMError) as caught:
        llm.parse_structured("sys", "user", Shape)
    assert len(str(caught.value)) < 260


def test_non_api_errors_are_not_disguised(monkeypatch):
    use_fake(monkeypatch, error=ValueError("our own bug"))
    with pytest.raises(ValueError):
        llm.parse_structured("sys", "user", Shape)


# ---- the three stop-reason branches in parse_structured ----

def reply(stop_reason="end_turn", parsed_output=None):
    return SimpleNamespace(stop_reason=stop_reason, parsed_output=parsed_output)


def test_refusal_raises_llm_error(monkeypatch):
    use_fake(monkeypatch, result=reply(stop_reason="refusal"))
    with pytest.raises(llm.LLMError, match="declined"):
        llm.parse_structured("sys", "user", Shape)


def test_max_tokens_raises_instead_of_returning_a_cut_off_result(monkeypatch):
    # parsed_output may even be present; a truncated reply must still be rejected
    use_fake(monkeypatch, result=reply(stop_reason="max_tokens", parsed_output=Shape(items=[1])))
    with pytest.raises(llm.LLMError, match="cut off"):
        llm.parse_structured("sys", "user", Shape)


def test_unparseable_output_raises_llm_error(monkeypatch):
    use_fake(monkeypatch, result=reply(stop_reason="end_turn", parsed_output=None))
    with pytest.raises(llm.LLMError, match="did not match"):
        llm.parse_structured("sys", "user", Shape)


def test_refusal_is_reported_before_missing_output(monkeypatch):
    use_fake(monkeypatch, result=reply(stop_reason="refusal", parsed_output=None))
    with pytest.raises(llm.LLMError, match="declined"):
        llm.parse_structured("sys", "user", Shape)


def test_success_returns_parsed_output_and_sends_the_expected_request(monkeypatch):
    expected = Shape(items=[1, 2])
    fake = use_fake(monkeypatch, result=reply(parsed_output=expected))
    assert llm.parse_structured("the system", "the user", Shape) is expected
    assert fake.kwargs["model"] == "claude-sonnet-5-5"
    assert fake.kwargs["system"] == "the system"
    assert fake.kwargs["messages"] == [{"role": "user", "content": "the user"}]
    assert fake.kwargs["output_format"] is Shape


def test_only_a_bad_key_is_fatal(monkeypatch):
    use_fake(monkeypatch, error=status_error(anthropic.AuthenticationError, 401))
    with pytest.raises(llm.LLMFatalError):
        llm.parse_structured("sys", "user", Shape)
    use_fake(monkeypatch, error=status_error(anthropic.RateLimitError, 429))
    with pytest.raises(llm.LLMError) as caught:
        llm.parse_structured("sys", "user", Shape)
    assert not isinstance(caught.value, llm.LLMFatalError)  # a rate limit may clear; keep going


def test_missing_key_is_fatal(monkeypatch):
    monkeypatch.setattr(llm, "load_dotenv", lambda: None)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(llm.LLMFatalError, match="not set"):
        llm._client()
