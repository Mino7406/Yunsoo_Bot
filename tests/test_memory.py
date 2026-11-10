import random
from datetime import datetime
from types import SimpleNamespace

from bot.main import answers_bot
from bot.memory import ConversationMemory, session_lines, summarize
from bot.persona import RULES, ChatLine, ExampleIndex, PersonaData, build_prompt


def _line(kind, author, text, start=False):
    l = ChatLine(author, text, "human" if kind == "friend" else kind)
    l.session_start = start
    return l


CONVO = [
    _line("friend", "철수", "어제 뭐함"),
    _line("friend", "민호", "하이 윤수", start=True),
    _line("bot", "윤수봇", "왜"),
    _line("friend", "민호", "내일 이리 ㄱ?"),
    _line("bot", "윤수봇", "ㅇㅋ 8시"),
    _line("friend", "민호", "ㅇㅋ 리오 해라"),
]


class FakeProvider:
    def __init__(self, text="민호랑 내일 8시에 이리 하기로 함", fail=False):
        self.text, self.fail, self.calls = text, fail, []

    def complete(self, system, prompt, max_tokens=1500):
        self.calls.append(prompt)
        if self.fail:
            raise RuntimeError("down")
        return self.text


def test_session_lines_start_at_the_opening_call():
    assert [l.text for l in session_lines(CONVO)][0] == "하이 윤수"


def test_summarize_keeps_what_was_agreed():
    p = FakeProvider()
    assert summarize(p, CONVO) == "민호랑 내일 8시에 이리 하기로 함"
    assert "어제 뭐함" not in p.calls[0]   # only the conversation that ended
    assert "내일 이리 ㄱ?" in p.calls[0]


def test_summarize_skips_tiny_or_empty_conversations():
    p = FakeProvider()
    assert summarize(p, CONVO[1:3]) is None and not p.calls          # just "하이 윤수" / "왜"
    assert summarize(FakeProvider("없음"), CONVO) is None
    assert summarize(FakeProvider(fail=True), CONVO) is None          # an error never escapes


def test_memory_persists_per_channel_and_trims(tmp_path):
    path = tmp_path / "mem.json"
    m = ConversationMemory(path, per_channel=2)
    when = datetime(2026, 11, 10, 21)
    for t in ("첫 얘기", "둘째 얘기", "셋째 얘기"):
        m.remember(1, t, now=when)
    m.remember(2, "다른 채널", now=when)
    again = ConversationMemory(path, per_channel=2)
    assert again.recall(1) == ["(11/10 21시) 둘째 얘기", "(11/10 21시) 셋째 얘기"]
    assert again.recall(2) == ["(11/10 21시) 다른 채널"]
    assert again.recall(3) == []


def test_memory_shows_up_in_the_prompt():
    data = PersonaData(style_guide="", examples=[], short_replies=["ㅇㅇ"], farewells=["ㅂㅂ"], gifs={}, settings={})
    system, _ = build_prompt(data, ExampleIndex([]), CONVO, rng=random.Random(0), memory=["(11/9 22시) 민호 리오 장인 됨"])
    assert "[지난번에 이 채널에서" in system and "민호 리오 장인 됨" in system
    system, _ = build_prompt(data, ExampleIndex([]), CONVO, rng=random.Random(0))
    assert "[지난번에 이 채널에서" not in system


def test_rules_ask_to_keep_the_thread_and_size_the_answer():
    assert "처음 보는 사람처럼 굴지 마라" in RULES        # the whole chat above is one continuing conversation
    assert "길이는 내용에 맞춘다" in RULES
    assert "열 번에 한 번도 안 된다" not in RULES          # a real follow-up question is allowed now and then


def test_reply_or_mention_to_the_bot_opens_a_conversation():
    bot = SimpleNamespace(id=1)
    reply = SimpleNamespace(reference=SimpleNamespace(resolved=SimpleNamespace(author=bot)), mentions=[])
    mention = SimpleNamespace(reference=None, mentions=[bot])
    other = SimpleNamespace(reference=SimpleNamespace(resolved=SimpleNamespace(author=SimpleNamespace(id=2))), mentions=[])
    assert answers_bot(reply, bot) and answers_bot(mention, bot)
    assert not answers_bot(other, bot)
