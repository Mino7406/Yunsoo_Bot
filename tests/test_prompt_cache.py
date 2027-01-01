"""The persona part of the prompt is cached by Claude: it must be first, cut at CACHE_BREAK, and byte-identical on every call."""
import random
from types import SimpleNamespace

import anthropic
import httpx2
import pytest

from bot.llm import CACHE_BREAK, WARM_BREAK, ClaudeProvider, Finding, LLMReply
from bot.persona import ChatLine, ExampleIndex, build_prompt
from bot.responder import Responder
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
        g.generate("A" + CACHE_BREAK + "B" + WARM_BREAK + "C", "p")
    except Exception:
        pass
    assert CACHE_BREAK not in captured["system_instruction"] and captured["system_instruction"] == "A\n\nB\n\nC"


# ------------------------------------------------------------------ what changes only now and then: cached for the five minutes of a talk
def lived_in():
    """A persona that has been among friends for a while."""
    d = data()
    d.facts, d.disliked, d.sticker_names = ["철수는 대구 삼"], ["그건 좀"], ["잘자콘"]
    d.examples += [{"context": [{"author": "철수", "text": "너 뭐함"}], "reply": ["니 생각"], "source": "liked"}]
    d.settings["sticker_enabled"] = True
    return d


def test_what_changes_only_now_and_then_is_the_same_whatever_is_said():
    d = lived_in()
    idx = ExampleIndex(d.examples)
    runs = [build_prompt(d, idx, [ChatLine("철수", t, "human", new=True)], rng=random.Random(i))[0] for i, t in enumerate(["점심 뭐먹냐", "게임 ㄱ?"])]
    warm = {r.split(CACHE_BREAK)[1].split(WARM_BREAK)[0] for r in runs}
    assert len(warm) == 1
    text = warm.pop()
    assert all(w in text for w in ("철수는 대구 삼", "그건 좀", "잘자콘", "니 생각"))
    for r in runs:
        each = r.split(WARM_BREAK)[1]
        assert "[실제 윤수 대화 예시]" in each and "[GIF 목록" in each and "[윤수가 실제로 한 말 아무거나]" not in text
        assert all(r.count(head) == 1 for head in ("[친구들이 알려준 사실]", "[서버 스티커", "[친구들이 웃겼다고 한 네 답]", "[친구들이 별로라고 한 네 답"))


def test_a_new_persona_has_nothing_to_keep_warm():
    d = data()
    assert WARM_BREAK not in build_prompt(d, ExampleIndex(d.examples), [ChatLine("철수", "ㅎㅇ", "human", new=True)])[0]


def test_claude_keeps_the_second_part_for_five_minutes():
    p, fm = claude(msg())
    p.generate("PERSONA" + CACHE_BREAK + "FACTS" + WARM_BREAK + "PER-CALL", "prompt")
    assert fm.calls[0]["system"] == [{"type": "text", "text": "PERSONA", "cache_control": {"type": "ephemeral", "ttl": "1h"}},
                                     {"type": "text", "text": "FACTS", "cache_control": {"type": "ephemeral"}},
                                     {"type": "text", "text": "PER-CALL"}]


def test_a_prompt_may_have_only_a_part_for_five_minutes():
    p, fm = claude(msg())
    p.generate("VOICE" + WARM_BREAK + "TASK", "prompt")
    assert fm.calls[0]["system"] == [{"type": "text", "text": "VOICE", "cache_control": {"type": "ephemeral"}}, {"type": "text", "text": "TASK"}]


def test_a_goodbye_keeps_nothing_warm():
    """It is said once, and its second part differs from that of a talk: nobody would ever read the copy."""
    d = lived_in()
    system = build_prompt(d, ExampleIndex(d.examples), [ChatLine("철수", "ㅎㅇ", "human", new=True)], farewell=True)[0]
    assert WARM_BREAK not in system and CACHE_BREAK in system and "철수는 대구 삼" in system


# ------------------------------------------------------------------ answers about games, the weather, a link: the voice is cached as well
HIST = [ChatLine("철수", "윤수봇 점심 뭐먹냐", "human", new=True, to_bot=True)]


class Model:
    def __init__(self):
        self.systems = []

    def generate(self, system, prompt, **kw):
        self.systems.append(system)
        return LLMReply(True, ["ㄱㅊ"], None)


def asks(what):
    """The system prompt the model gets for one kind of answer."""
    model, d = Model(), lived_in()
    r = Responder(d, ExampleIndex(d.examples), model, rng=random.Random(0))
    if what == "record":
        r.judge_record(HIST, ["데스가 많음"], "철수의 롤 전적")
    elif what == "er":
        r.answer_er(HIST, [("철수", SimpleNamespace(nickname="찌우", facts="3등", files=[]))])
    elif what == "facts":
        r.answer_character(HIST, ["서울 3도"], "날씨", True, 3)
    else:
        from bot.gameinfo import InfoQuestion
        r._voice_findings(HIST, InfoQuestion("other", "", ()), "점심 뭐먹냐", [Finding("T1이 우승했다", "https://a.com")], [])
    return model.systems[0]


@pytest.mark.parametrize("what, task", [("er", "전적 이미지는 이미 올렸다"), ("facts", "목록·마크다운·존댓말 금지"), ("search", "[확인된 사실]에 있는 것만 말해라")])
def test_every_answer_he_is_asked_for_shares_the_cached_voice(what, task):
    system = asks(what)
    static, _, rest = system.partition(WARM_BREAK)                             # five minutes: these come in bursts, or once in hours
    assert CACHE_BREAK not in system
    assert static == asks("record").partition(CACHE_BREAK)[0] and "STYLE_GUIDE_TEXT" in static      # the same for all of them
    assert task in rest and "STYLE_GUIDE_TEXT" not in rest
    assert all(w in rest for w in ("철수는 대구 삼", "그건 좀", "[실제 윤수 대화 예시]"))                 # nothing of it is lost
