from types import SimpleNamespace

import pytest
from google.genai import errors, types

from bot.llm import GeminiProvider, LLMBlocked, LLMRateLimited, LLMReply, make_provider, parse_reply
from config import load_config


def test_parse_reply_json():
    r = parse_reply('{"reply": true, "messages": [" ㅇㅇ ", ""], "gif": null}')
    assert r == LLMReply(True, ["ㅇㅇ"], None)


def test_parse_reply_truncates_to_4():
    r = parse_reply('{"reply": true, "messages": ["a","b","c","d","e"], "gif": "https://tenor.com/view/x-1"}')
    assert r.messages == ["a", "b", "c", "d"]
    assert r.gif == "https://tenor.com/view/x-1"


def test_parse_reply_false_has_no_messages():
    assert parse_reply('{"reply": false, "messages": ["x"], "gif": null}') == LLMReply(False, [], None)


def test_parse_reply_plain_text_fallback():
    assert parse_reply("엄준\n\n흠.\nㅋㅋ\n넷째\n다섯째") == LLMReply(True, ["엄준", "흠.", "ㅋㅋ", "넷째"], None)


def test_parse_reply_empty_raises_blocked():
    with pytest.raises(LLMBlocked):
        parse_reply("   ")


class FakeModels:
    def __init__(self, result):
        self.result = result
        self.calls = []

    def generate_content(self, **kw):
        self.calls.append(kw)
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def fake_client(result):
    return SimpleNamespace(models=FakeModels(result))


def response(text, finish="STOP", block=None):
    return SimpleNamespace(text=text, prompt_feedback=SimpleNamespace(block_reason=block),
                           candidates=[SimpleNamespace(finish_reason=finish)])


def test_gemini_returns_reply():
    p = GeminiProvider("k", "gemini-3.5-flash", client=fake_client(response('{"reply": true, "messages": ["뭣"], "gif": null}')))
    assert p.generate("sys", "prompt") == LLMReply(True, ["뭣"], None)


def test_gemini_safety_block_raises():
    p = GeminiProvider("k", "m", client=fake_client(response("", finish="SAFETY")))
    with pytest.raises(LLMBlocked):
        p.generate("sys", "prompt")


def test_gemini_prompt_block_raises():
    p = GeminiProvider("k", "m", client=fake_client(response(None, block="PROHIBITED_CONTENT")))
    with pytest.raises(LLMBlocked):
        p.generate("sys", "prompt")


def test_gemini_429_raises_rate_limited():
    err = errors.ClientError(429, {"error": {"code": 429, "message": "quota", "status": "RESOURCE_EXHAUSTED"}})
    p = GeminiProvider("k", "m", client=fake_client(err))
    with pytest.raises(LLMRateLimited):
        p.generate("sys", "prompt")


def test_gemini_sends_safety_off():
    c = fake_client(response('{"reply": true, "messages": ["a"], "gif": null}'))
    GeminiProvider("k", "gemini-3.5-flash", client=c).generate("sys", "prompt")
    call = c.models.calls[0]
    assert call["model"] == "gemini-3.5-flash"
    cfg = call["config"]
    assert cfg.system_instruction == "sys"
    cats = {s.category: s.threshold for s in cfg.safety_settings}
    assert set(cats) == {types.HarmCategory.HARM_CATEGORY_HARASSMENT, types.HarmCategory.HARM_CATEGORY_HATE_SPEECH,
                         types.HarmCategory.HARM_CATEGORY_SEXUALLY_EXPLICIT, types.HarmCategory.HARM_CATEGORY_DANGEROUS_CONTENT}
    assert set(cats.values()) <= {types.HarmBlockThreshold.OFF, types.HarmBlockThreshold.BLOCK_NONE}


def test_make_provider_unknown():
    cfg = load_config({"LLM_PROVIDER": "nope"})
    with pytest.raises(ValueError, match="nope"):
        make_provider(cfg)


class FlakyModels:
    def __init__(self, failures, final):
        self.failures = failures
        self.final = final
        self.calls = 0

    def generate_content(self, **kw):
        self.calls += 1
        if self.calls <= self.failures:
            raise errors.ServerError(503, {"error": {"code": 503, "message": "high demand", "status": "UNAVAILABLE"}})
        return self.final


def test_gemini_retries_server_error(monkeypatch):
    monkeypatch.setattr("bot.llm.time.sleep", lambda s: None)
    m = FlakyModels(2, response('{"reply": true, "messages": ["ㅇㅇ"], "gif": null}'))
    p = GeminiProvider("k", "m", client=SimpleNamespace(models=m))
    assert p.generate("s", "p").messages == ["ㅇㅇ"] and m.calls == 3


def test_gemini_server_error_exhausted_raises_unavailable(monkeypatch):
    from bot.llm import LLMUnavailable
    monkeypatch.setattr("bot.llm.time.sleep", lambda s: None)
    p = GeminiProvider("k", "m", client=SimpleNamespace(models=FlakyModels(99, None)))
    with pytest.raises(LLMUnavailable):
        p.generate("s", "p")


def test_parse_reply_reads_reply_to_and_reaction():
    r = parse_reply('{"reply": true, "reply_to": 3, "messages": ["ㅇㅇ"], "gif": "", "reaction": "💀"}')
    assert r.reply_to == 3 and r.reaction == "💀" and r.gif is None


def test_parse_reply_false_keeps_reaction_target():
    r = parse_reply('{"reply": false, "reply_to": 2, "messages": [], "gif": "", "reaction": "💀"}')
    assert r.reply is False and r.reaction == "💀" and r.reply_to == 2
