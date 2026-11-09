"""The persona part of the prompt is cached by Claude: it must be first, cut at CACHE_BREAK, and byte-identical on every call."""
import random
from types import SimpleNamespace

import anthropic
import httpx2

from bot.llm import CACHE_BREAK, ClaudeProvider
from bot.persona import ChatLine, ExampleIndex, build_prompt
from tests.test_persona import data


def msg(text='{"reply": true, "messages": ["ㅇㅇ"], "gif": ""}'):
    return SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text=text)],
                           usage=SimpleNamespace(input_tokens=300, cache_read_input_tokens=9000, cache_creation_input_tokens=0, output_tokens=40))


class FakeMessages:
    def __init__(self, *results):
        self.results, self.calls = list(results), []

    def create(self, **kw):
        self.calls.append(kw)
        r = self.results.pop(0) if len(self.results) > 1 else self.results[0]
        if isinstance(r, Exception):
            raise r
        return r


def claude(*results):
    fm = FakeMessages(*results)
    return ClaudeProvider("k", "claude-haiku-5-5", client=SimpleNamespace(messages=fm)), fm


def test_the_part_before_the_break_is_identical_whatever_is_said():
    d = data()
    idx = ExampleIndex(d.examples)
    runs = [build_prompt(d, idx, [ChatLine("철수", t, "human", new=True)], rng=random.Random(i))[0]
            for i, t in enumerate(["점심 뭐먹냐", "게임 ㄱ?", "ㅋㅋㅋ 개웃기네"])]
    statics = {r.split(CACHE_BREAK)[0] for r in runs}
    assert len(statics) == 1                                   # one cache entry serves every call
    assert "STYLE_GUIDE_TEXT" in statics.pop()                 # the persona is in the cached part
    assert all(CACHE_BREAK in r for r in runs)


def test_what_changes_per_call_stays_after_the_break():
    d = data()
    system = build_prompt(d, ExampleIndex(d.examples), [ChatLine("철수", "점심 뭐먹냐", "human", new=True)], rng=random.Random(1))[0]
    static, dynamic = system.split(CACHE_BREAK)
    assert "https://tenor.com/view/duck-1" in dynamic and "https://tenor.com/view/duck-1" not in static   # GIF candidates
    assert "[실제 윤수 대화 예시]" in dynamic and "[실제 윤수 대화 예시]" not in static                     # query-matched examples


def test_claude_marks_the_persona_for_one_hour_caching():
    p, fm = claude(msg())
    p.generate("PERSONA" + CACHE_BREAK + "PER-CALL", "prompt")
    system = fm.calls[0]["system"]
    assert system == [{"type": "text", "text": "PERSONA", "cache_control": {"type": "ephemeral", "ttl": "1h"}},
                      {"type": "text", "text": "PER-CALL"}]


def test_a_plain_system_prompt_is_sent_as_is():
    p, fm = claude(msg())
    p.generate("just text", "prompt")
    assert fm.calls[0]["system"] == "just text"


def test_falls_back_to_five_minutes_if_the_hour_option_is_refused():
    resp = httpx2.Response(400, request=httpx2.Request("POST", "https://api.anthropic.com/v1/messages"))
    refused = anthropic.BadRequestError("cache_control.ttl: not supported", response=resp, body={"error": {"message": "ttl"}})
    p, fm = claude(refused, msg())
    assert p.generate("A" + CACHE_BREAK + "B", "prompt").messages == ["ㅇㅇ"]
    assert fm.calls[0]["system"][0]["cache_control"] == {"type": "ephemeral", "ttl": "1h"}
    assert fm.calls[1]["system"][0]["cache_control"] == {"type": "ephemeral"}            # retried without ttl
    p.generate("A" + CACHE_BREAK + "B", "prompt")
    assert fm.calls[2]["system"][0]["cache_control"] == {"type": "ephemeral"}            # and it remembers


def test_token_usage_is_logged(caplog):
    p, _ = claude(msg())
    with caplog.at_level("INFO", logger="yunsoo.llm"):
        p.generate("A" + CACHE_BREAK + "B", "prompt")
    assert "in=300 cache_read=9000 cache_write=0 out=40" in caplog.text


def test_gemini_never_sees_the_break_marker():
    from bot.llm import GeminiProvider
    captured = {}

    class Types:
        class GenerateContentConfig:
            def __init__(self, **kw):
                captured.update(kw)
        HarmCategory = HarmBlockThreshold = SafetySetting = None

    g = GeminiProvider.__new__(GeminiProvider)
    g._types, g._safety, g._schema, g._model = Types, None, None, "m"
    g._client = SimpleNamespace(models=SimpleNamespace(generate_content=lambda **kw: SimpleNamespace(
        text='{"reply": false, "messages": []}', candidates=[SimpleNamespace(finish_reason="STOP")], prompt_feedback=None)))
    try:
        g.generate("A" + CACHE_BREAK + "B", "p")
    except Exception:
        pass
    assert CACHE_BREAK not in captured["system_instruction"] and captured["system_instruction"] == "A\n\nB"
