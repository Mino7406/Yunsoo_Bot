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


def search_msg(text, url):
    cite = SimpleNamespace(url=url, title="t")
    return SimpleNamespace(stop_reason="end_turn", content=[
        SimpleNamespace(type="server_tool_use"),
        SimpleNamespace(type="web_search_tool_result", content=[SimpleNamespace(type="web_search_result", url=url)]),
        SimpleNamespace(type="text", text=text, citations=[cite])])


def test_claude_search_answer_uses_web_search_with_domains():
    p, fm = provider(search_msg("이번 건 Icebind임\n패치노트 봐라", "https://wiki.warframe.com/w/Update_41"))
    ans = p.search_answer("sys", "q", domains=("wiki.warframe.com", "warframe.com"))
    assert ans.messages == ["이번 건 Icebind임", "패치노트 봐라"]
    assert ans.source == "https://wiki.warframe.com/w/Update_41"
    tool = fm.calls[0]["tools"][0]
    assert tool["name"] == "web_search" and tool["allowed_domains"] == ["wiki.warframe.com", "warframe.com"]
    assert tool["max_uses"] <= 3 and "output_config" not in fm.calls[0] or "format" not in fm.calls[0].get("output_config", {})


def test_claude_search_without_domains_has_no_domain_filter():
    p, fm = provider(search_msg("모름", "https://example.com"))
    p.search_answer("sys", "q", domains=())
    assert "allowed_domains" not in fm.calls[0]["tools"][0]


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


def test_claude_search_answer_drops_talk_before_the_search():
    cite = SimpleNamespace(url="https://namu.wiki/w/x", title="t")
    resp = SimpleNamespace(stop_reason="end_turn", content=[
        SimpleNamespace(type="text", text="검색해볼게", citations=None),
        SimpleNamespace(type="server_tool_use"),
        SimpleNamespace(type="web_search_tool_result", content=[SimpleNamespace(type="web_search_result", url="https://namu.wiki/w/x")]),
        SimpleNamespace(type="text", text="이번엔 이거임", citations=[cite])])
    p, _ = provider(resp)
    assert p.search_answer("sys", "q", domains=()).messages == ["이번엔 이거임"]
