import logging
from types import SimpleNamespace

import anthropic
import httpx2
import pytest

from bot.llm import RESEARCH, SMALL, ClaudeProvider, LLMBlocked, LLMRateLimited, LLMReply, LLMUnavailable, make_provider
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


def test_claude_client_has_short_timeout():
    p = ClaudeProvider("k", "claude-haiku-5-5")
    assert p._client.timeout == 30 and p._client.max_retries == 1


def test_claude_research_uses_the_web_search_tool():
    p, fm = provider(SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text="x", citations=None)]))
    p.research("sys", "q", domains=("wiki.warframe.com", "warframe.com"))
    call = fm.calls[0]
    assert call["tools"][0]["name"] == "web_search" and call["tools"][0]["allowed_domains"] == ["wiki.warframe.com", "warframe.com"]
    assert call["tools"][0]["max_uses"] <= 5 and "format" not in call["output_config"]     # citations do not go with a JSON schema
    assert call["timeout"] > 30                                                            # several searches take longer than a chat reply


def test_claude_sends_images_as_url_blocks():
    p, fm = provider(msg('{"reply": true, "reply_to": 1, "messages": ["ㅇㅇ"], "gif": "", "reaction": ""}'))
    p.generate("sys", "prompt", images=["https://cdn.discordapp.com/a.png"])
    content = fm.calls[0]["messages"][0]["content"]
    assert content[0] == {"type": "image", "source": {"type": "url", "url": "https://cdn.discordapp.com/a.png"}}
    assert content[-1] == {"type": "text", "text": "prompt"}


def test_claude_describe_image_returns_short_caption():
    p, fm = provider(SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text=" 핑크 머리 애니 캐릭터가 춤추는 짤 \n")]))
    assert p.describe_image("https://cdn.discordapp.com/x.png") == "핑크 머리 애니 캐릭터가 춤추는 짤"
    content = fm.calls[0]["messages"][0]["content"]
    assert content[0] == {"type": "image", "source": {"type": "url", "url": "https://cdn.discordapp.com/x.png"}}


def test_claude_describe_image_failure_returns_empty():
    p, _ = provider(api_error(anthropic.BadRequestError, 400, "Could not fetch image"))
    assert p.describe_image("https://cdn.discordapp.com/x.png") == ""


OPUS, SONNET, HAIKU = "claude-opus-5-6", "claude-sonnet-5-6", "claude-haiku-5-5"
CHAT_JSON = '{"reply": true, "messages": ["ㅇㅇ"], "gif": ""}'


def split_provider(result):
    """As the bot makes it from an .env that names no model."""
    p = make_provider(load_config({"ANTHROPIC_API_KEY": "k"}))
    fm = FakeMessages(result)
    p._client = SimpleNamespace(messages=fm)
    return p, fm


@pytest.mark.parametrize("ask, model", [
    (lambda p: p.generate("s", "p"), OPUS),
    (lambda p: p.generate("s", "p", tier=SMALL), HAIKU),
    (lambda p: p.research("s", "p"), SONNET),
    (lambda p: p.complete("s", "p"), HAIKU),
    (lambda p: p.complete("s", "p", tier=RESEARCH), SONNET),
    (lambda p: p.describe_image("https://cdn.discordapp.com/x.png"), HAIKU),
])
def test_each_job_goes_to_its_model(ask, model):
    p, fm = split_provider(msg(CHAT_JSON))
    ask(p)
    assert [c["model"] for c in fm.calls] == [model]


def test_complete_leaves_thinking_on_and_room_for_it():
    """Opus and Sonnet 5.6 refuse a call that turns thinking off; what is thought counts toward max_tokens, so a one-word answer needs more."""
    p, fm = split_provider(msg("사람"))
    assert p.complete("s", "p", 20) == "사람"
    call = fm.calls[0]
    assert "thinking" not in call and call["output_config"] == {"effort": "low"}
    assert call["max_tokens"] >= 1000


@pytest.mark.parametrize("stop", ["max_tokens", "schema_enforcement_failed"])
def test_a_reply_that_was_cut_off_is_never_posted(stop):
    p, _ = split_provider(msg('{"situation": "철수가 점심 얘기", "reply": true, "messages": ["라', stop=stop))
    with pytest.raises(LLMBlocked):
        p.generate("s", "p")


def test_the_log_says_which_model_used_the_tokens(caplog):
    answer = msg(CHAT_JSON)
    answer.usage = SimpleNamespace(input_tokens=10, cache_read_input_tokens=5, cache_creation_input_tokens=0, output_tokens=3)
    p, _ = split_provider(answer)
    with caplog.at_level(logging.INFO, "yunsoo.llm"):
        p.generate("s", "p")
        p.research("s", "p")
        p.complete("s", "p")
        p.describe_image("https://cdn.discordapp.com/x.png")
    said = [r.getMessage() for r in caplog.records if "tokens in=10" in r.getMessage()]
    assert [m.rsplit("model=", 1)[1] for m in said] == [OPUS, SONNET, HAIKU, HAIKU]
