from types import SimpleNamespace

import anthropic
import httpx2
import pytest

from bot.llm import ClaudeProvider, LLMBlocked, LLMRateLimited, LLMReply, LLMUnavailable, make_provider
from config import load_config


def api_error(cls, status, message="x"):
    resp = httpx2.Response(status, request=httpx2.Request("POST", "https://api.anthropic.com/v1/messages"))
    return cls(message, response=resp, body={"error": {"message": message}})


class FakeMessages:
    def __init__(self, result):
        self.result = result
        self.calls = []

    def create(self, **kw):
        self.calls.append(kw)
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def msg(text, stop="end_turn"):
    return SimpleNamespace(stop_reason=stop, content=[SimpleNamespace(type="thinking", thinking=""),
                                                      SimpleNamespace(type="text", text=text)])


def provider(result):
    fm = FakeMessages(result)
    return ClaudeProvider("k", "claude-haiku-5-5", client=SimpleNamespace(messages=fm)), fm


def test_claude_returns_reply_and_sends_schema():
    p, fm = provider(msg('{"reply": true, "messages": ["엄준"], "gif": ""}'))
    assert p.generate("sys", "prompt") == LLMReply(True, ["엄준"], None)
    call = fm.calls[0]
    assert call["model"] == "claude-haiku-5-5"
    assert call["system"] == "sys"
    assert call["messages"] == [{"role": "user", "content": "prompt"}]
    assert call["output_config"]["format"]["type"] == "json_schema"
    assert call["output_config"]["effort"] == "low"
    assert "temperature" not in call


def test_claude_refusal_raises_blocked():
    p, _ = provider(msg("", stop="refusal"))
    with pytest.raises(LLMBlocked):
        p.generate("s", "p")


def test_claude_rate_limit():
    p, _ = provider(api_error(anthropic.RateLimitError, 429))
    with pytest.raises(LLMRateLimited):
        p.generate("s", "p")


def test_claude_no_credit_counts_as_quota():
    p, _ = provider(api_error(anthropic.BadRequestError, 400, "Your credit balance is too low to access the Anthropic API."))
    with pytest.raises(LLMRateLimited):
        p.generate("s", "p")


def test_claude_server_error_unavailable():
    p, _ = provider(api_error(anthropic.InternalServerError, 529, "overloaded"))
    with pytest.raises(LLMUnavailable):
        p.generate("s", "p")


def test_make_provider_claude():
    cfg = load_config({"LLM_PROVIDER": "claude", "ANTHROPIC_API_KEY": "k"})
    assert isinstance(make_provider(cfg), ClaudeProvider)
    assert cfg.llm_model == "claude-haiku-5-5"


def test_claude_client_has_short_timeout():
    p = ClaudeProvider("k", "claude-haiku-5-5")
    assert p._client.timeout == 30 and p._client.max_retries == 1
