import random
from datetime import datetime

from bot.llm import LLMReply, LLMUnavailable
from bot.persona import ChatLine, ExampleIndex
from bot.responder import Responder
from bot.session import ChannelSession
from bot.unprompted import EOM_LINES, KST, UnpromptedSchedule, choose_kind
from tests.test_persona import data
from tests.test_responder import Fake


def at(hour, minute=0, day=9):
    return datetime(2026, 11, day, hour, minute, tzinfo=KST).timestamp()


def hour_of(ts):
    return datetime.fromtimestamp(ts, KST).hour


def test_interval_is_one_to_two_posts_per_three_or_four_hours():
    s = UnpromptedSchedule(random.Random(0), now=at(12))
    gaps = []
    for _ in range(200):
        now = s.next_at
        s.done(now)
        gaps.append(s.next_at - now)
    inside = [g for g in gaps if g < 6 * 3600]    # skip gaps that cross the night
    assert 90 * 60 <= min(inside) and max(inside) <= 200 * 60 + 1


def test_never_scheduled_inside_quiet_hours():
    rng = random.Random(1)
    for start in range(24):
        s = UnpromptedSchedule(rng, now=at(start))
        for _ in range(30):
            assert not 1 <= hour_of(s.next_at) < 9
            s.done(s.next_at)


def test_not_due_before_time_and_not_due_in_quiet_hours():
    s = UnpromptedSchedule(random.Random(0), now=at(12))
    assert not s.due(at(12))
    s.next_at = at(3)
    assert not s.due(at(3, 5))     # even if overdue, nobody gets pinged at 3am
    s.next_at = at(14)
    assert s.due(at(14, 1))


def test_choose_kind_respects_settings():
    rng = random.Random(0)
    kinds = {choose_kind(rng, {"emoji_enabled": True, "gif_enabled": True}, True) for _ in range(300)}
    assert kinds == {"duck", "eom", "gif", "line"}
    kinds = {choose_kind(rng, {"emoji_enabled": False, "gif_enabled": False}, True) for _ in range(300)}
    assert kinds == {"eom", "line"}
    assert "gif" not in {choose_kind(rng, {"emoji_enabled": True, "gif_enabled": True}, False) for _ in range(300)}


def responder(provider=None):
    d = data()
    return Responder(d, ExampleIndex(d.examples), provider or Fake(), rng=random.Random(0))


HIST = [ChatLine("철수", "점심 뭐 먹냐", "human", msg_id=1)]


def test_duck_eom_and_gif_outcomes():
    r = responder()
    assert r.unprompted("duck", HIST).messages == ["🦆"]
    assert r.unprompted("eom", HIST).messages[0] in EOM_LINES
    g = r.unprompted("gif", HIST)
    assert g.messages == [] and g.gif in r._data.gifs


def test_duck_falls_back_when_emoji_off_and_gif_when_disabled():
    r = responder()
    r._data.settings["emoji_enabled"] = False
    assert r.unprompted("duck", HIST).messages[0] in EOM_LINES
    r._data.settings["gif_enabled"] = False
    assert r.unprompted("gif", HIST).gif is None


def test_line_uses_model_and_sees_unprompted_instruction():
    p = Fake(LLMReply(True, ["배고픔"], None))
    out = responder(p).unprompted("line", HIST)
    assert out.messages == ["배고픔"] and out.gif is None and not out.end_session
    assert "아무도 너를 부르지 않았다" in p.prompts[0]


def test_line_falls_back_to_duck_on_failure_or_silence():
    assert responder(Fake(LLMUnavailable("x"))).unprompted("line", HIST).messages == ["🦆"]
    assert responder(Fake(LLMReply(False, [], None))).unprompted("line", HIST).messages == ["🦆"]


def test_unprompted_session_ends_quietly_unless_someone_talks():
    class Clock:
        t = 0.0
        def __call__(self):
            return self.t
    c = Clock()
    s = ChannelSession(clock=c, rng=random.Random(0))
    s.open_unprompted()
    assert s.active and s.ends_quietly()
    c.t = 301
    assert s.is_expired()
    s2 = ChannelSession(clock=c, rng=random.Random(0))
    s2.open_unprompted()
    s2.on_human_message(5, invoked=False)     # somebody picked it up: a normal conversation now
    assert s2.active and not s2.ends_quietly()
    s2.end()
    assert not s2.ends_quietly()
