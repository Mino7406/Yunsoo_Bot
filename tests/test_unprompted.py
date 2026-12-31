import random
from datetime import datetime

from bot.llm import SMALL, LLMReply, LLMUnavailable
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


def test_interval_is_three_to_four_hours_on_average():
    s = UnpromptedSchedule(random.Random(0), now=at(12))
    gaps = []
    for _ in range(400):
        now = s.next_at
        s.done(now)
        gaps.append(s.next_at - now)
    inside = [g for g in gaps if g < 6 * 3600 + 1]    # skip gaps that cross the night
    assert 150 * 60 <= min(inside) and max(inside) <= 270 * 60 + 1       # 2.5~4.5 hours apart
    assert 3 * 3600 <= sum(inside) / len(inside) <= 4 * 3600             # 3.5 hours on average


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


def test_choose_kind_follows_the_shares_set_in_settings():
    on = {"emoji_enabled": True, "gif_enabled": True, "sticker_enabled": True}
    only_emoji_and_line = {**on, "unprompted_emoji_share": 0.7, "unprompted_line_share": 0.3, "unprompted_gif_share": 0.0,
                           "unprompted_sticker_share": 0.0, "unprompted_eom_share": 0.0}
    picks = [choose_kind(random.Random(i), only_emoji_and_line, True, has_stickers=True) for i in range(400)]
    assert set(picks) == {"duck", "line"} and 0.6 < picks.count("duck") / len(picks) < 0.8
    # a kind left alone at a share still is not picked twice running, unless it is the only one left with a share
    assert choose_kind(random.Random(0), only_emoji_and_line, True, avoid_kind="duck") == "line"
    only_line = {**only_emoji_and_line, "unprompted_emoji_share": 0.0}
    assert all(choose_kind(random.Random(i), only_line, True, avoid_kind="line") == "line" for i in range(20))
    nothing = {**only_line, "unprompted_line_share": 0.0}
    assert choose_kind(random.Random(0), nothing, True, has_stickers=True) is None           # all 0%: says nothing
    assert choose_kind(random.Random(0), {**only_line, "gif_enabled": False}, True) == "line"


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


IREM = "<:Irem:1502738258197610587>"


def with_irem(seed=0, provider=None):
    r = responder(provider)
    r._rng = random.Random(seed)
    r._data.server_emojis = [{"emoji": IREM, "caption": "머리 위 물음표 띄운 멍한 얼굴"}]
    return r


def test_unprompted_emoji_is_mostly_the_question_irem_but_still_a_duck_sometimes():
    picks = [with_irem(i).unprompted("duck", HIST).messages[0] for i in range(300)]
    assert set(picks) == {IREM, "🦆"}
    assert 0.5 < picks.count(IREM) / len(picks) < 0.8


def test_unprompted_emoji_is_not_the_one_it_dropped_last_time():
    for i in range(30):
        assert with_irem(i).unprompted("duck", HIST, [IREM]).messages == ["🦆"]
        assert with_irem(i).unprompted("duck", HIST, ["🦆"]).messages == [IREM]
        assert with_irem(i, Fake(LLMUnavailable("x"))).unprompted("line", HIST, [IREM]).messages == ["🦆"]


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


def test_a_jab_at_one_message_is_a_reply_to_it_and_a_musing_is_not():
    hist = [ChatLine("mino", "오버워치 매칭 진짜 좆같음", "human", msg_id=55), ChatLine("윤수봇", "ㅋㅋ", "bot", msg_id=56)]
    assert responder(Fake(LLMReply(True, ["본인 픽부터 봐라"], None, 1))).unprompted("line", hist).reply_to_id == 55
    assert responder(Fake(LLMReply(True, ["배고픔"], None, 0))).unprompted("line", hist).reply_to_id is None
    assert responder(Fake(LLMReply(True, ["배고픔"], None))).unprompted("line", hist).reply_to_id is None   # never guesses the latest
    assert responder(Fake(LLMReply(True, ["ㅋ"], None, 2))).unprompted("line", hist).reply_to_id is None    # not its own message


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


def test_the_same_kind_is_not_chosen_twice_in_a_row():
    rng = random.Random(3)
    settings = {"emoji_enabled": True, "gif_enabled": True}
    last, picks = None, []
    for _ in range(300):
        last = choose_kind(rng, settings, True, avoid_kind=last)
        picks.append(last)
    assert all(a != b for a, b in zip(picks, picks[1:]))
    assert choose_kind(random.Random(0), {"emoji_enabled": False, "gif_enabled": False}, False, avoid_kind="eom") in ("eom", "line")  # still picks when little is left


def test_recent_posts_are_remembered_across_restarts(tmp_path):
    from bot.unprompted import RECENT_KEPT, RecentUnprompted
    path = tmp_path / "recent.json"
    r = RecentUnprompted(path)
    assert r.last_kind() is None and r.texts() == []
    r.add("line", ["배고픔", "치킨 먹고싶다"], None)
    r.add("gif", [], "https://tenor.com/a")
    again = RecentUnprompted(path)
    assert again.last_kind() == "gif" and again.texts() == ["배고픔 치킨 먹고싶다"] and again.gifs() == {"https://tenor.com/a"}
    for i in range(30):
        again.add("eom", [f"엄{i}"], None)
    assert len(RecentUnprompted(path).texts()) == RECENT_KEPT              # only the latest few are kept


def test_an_unprompted_line_never_repeats_a_recent_one():
    d = data()
    rep = Responder(d, ExampleIndex(d.examples), Fake(LLMReply(True, ["배고픔"], None), LLMReply(True, ["오늘 하늘 이쁘네"], None)), random.Random(0))
    out = rep.unprompted("line", [ChatLine("철수", "하이", "human")], avoid_texts=["배고픔", "치킨 먹고싶다"])
    assert out.messages == ["오늘 하늘 이쁘네"]                              # the first try said "배고픔" again: asked once more

    stuck = Responder(d, ExampleIndex(d.examples), Fake(LLMReply(True, ["배고픔"], None), LLMReply(True, ["배고픔 ㅋㅋ"], None)), random.Random(0))
    out2 = stuck.unprompted("line", [ChatLine("철수", "하이", "human")], avoid_texts=["배고픔"])
    assert out2.messages == ["🦆"] or out2.messages[0] in EOM_LINES            # both repeat: a duck / 엄 instead, never the repeat

    prompts = []

    class Spy(Fake):
        def generate(self, system, prompt):
            prompts.append(prompt)
            return super().generate(system, prompt)

    Responder(d, ExampleIndex(d.examples), Spy(LLMReply(True, ["다른 말"], None)), random.Random(0)).unprompted(
        "line", [ChatLine("철수", "하이", "human")], avoid_texts=["배고픔", "치킨 먹고싶다"])
    assert "- 배고픔" in prompts[0] and "- 치킨 먹고싶다" in prompts[0]        # the model is told what it already said


def test_a_gif_is_not_sent_again_while_others_are_left():
    d = data()
    d.gifs["https://tenor.com/view/other-2"] = {"url": "https://tenor.com/view/other-2", "slug": "other", "contexts": []}
    d.settings["gif_enabled"] = True
    rep = Responder(d, ExampleIndex(d.examples), Fake(), random.Random(0))
    for _ in range(40):
        assert rep.unprompted("gif", [], avoid_gifs={"https://tenor.com/view/duck-1"}).gif == "https://tenor.com/view/other-2"


def test_ambient_reaction_only_returns_an_emoji_the_bot_may_use():
    from bot.responder import AMBIENT_REACTION_ASK
    hist = [ChatLine("mino", "오버워치 매칭 진짜 좆같음", "human", msg_id=55, new=True)]

    def rep(provider):
        r = responder(provider)
        r._data.emojis = [{"emoji": "💀", "count": 5}, {"emoji": "🦆", "count": 9}]
        return r
    p = Fake(LLMReply(False, [], None, 1, "💀"))
    assert rep(p).ambient_reaction(hist) == "💀" and AMBIENT_REACTION_ASK in p.prompts[0]
    assert p.tiers == [SMALL]                                                               # one emoji: no job for the chat model
    assert rep(Fake(LLMReply(False, [], None, 1, "🍆"))).ambient_reaction(hist) is None     # not one of his
    assert rep(Fake(LLMReply(False, [], None, 1, None))).ambient_reaction(hist) is None     # nothing worth it
    assert rep(Fake(LLMUnavailable("x"))).ambient_reaction(hist) is None
