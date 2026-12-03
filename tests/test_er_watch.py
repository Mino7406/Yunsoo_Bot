import json
import random
from dataclasses import dataclass

from bot.er.client import ErError
from bot.er.watch import COOLDOWN_S, ErWatcher


@dataclass
class P:
    discord_id: int
    name: str
    nicknames: list


class FakeClient:
    """Newest-first games per nickname; a nickname can be made to fail."""
    def __init__(self):
        self.games: dict[str, list[dict]] = {}
        self.ladder = {"mmr": 6000, "rank": 20000}
        self.down: set[str] = set()
        self.fresh_calls = 0

    def matches(self, nick, page=1, fresh=False):
        self.fresh_calls += int(fresh)
        if nick in self.down:
            raise ErError("unavailable", "boom")
        return {"matches": list(self.games.get(nick, []))}

    def rank(self, nick):
        return dict(self.ladder)


def raw(gid, rank, mode=3, mmr=0):
    return {"gameId": gid, "matchingMode": mode, "gameRank": rank, "mmrGain": mmr, "characterNum": 35, "playerKill": 3, "playerAssistant": 3,
            "playerDeaths": 4, "damageToPlayer": 12000, "victory": 1 if rank == 1 else 0, "startDtm": "2026-11-20T10:00:00.000+0900"}


def setup(tmp_path, now=lambda: 1_000_000.0):
    client = FakeClient()
    players = [P(1, "이희건", ["희건이"]), P(2, "김철수", ["철수맨"])]
    w = ErWatcher(client, lambda: players, tmp_path / "watch.json", clock=now, names=lambda: {35: "카티야"})
    return client, w


def test_the_first_look_only_records_and_says_nothing_about_old_games(tmp_path):
    client, w = setup(tmp_path)
    client.games["희건이"] = [raw(i, 7) for i in range(10, 3, -1)]                     # already on a 7-game losing run
    assert w.check() == []
    assert client.fresh_calls >= 1                                                    # it asked for fresh data, not the 5-minute cache
    assert w.check() == []                                                            # and nothing new happened since


def test_a_loss_streak_milestone_is_announced_once_with_facts(tmp_path):
    client, w = setup(tmp_path)
    client.games["희건이"] = [raw(5, 1), raw(4, 1)]
    w.check()                                                                         # baseline: on a win
    client.games["희건이"] = [raw(8, 7), raw(7, 6), raw(6, 8), raw(5, 1), raw(4, 1)]  # three losses since
    events = w.check()
    assert [e.kind for e in events] == ["loss_streak"] and events[0].name == "이희건" and events[0].streak == ("loss", 3)
    assert "3연패" in events[0].facts and "카티야" in events[0].facts and "이 한 판" in events[0].facts
    assert events[0].game_id == 8 and "7등" in events[0].facts                       # the card and the remark are about the newest game
    assert [e.kind for e in w.check()] == ["loss_streak"]                             # not confirmed (say the post failed): try again
    w.confirm(events[0])
    assert w.check() == []                                                            # confirmed: never the same milestone twice


def test_a_longer_run_gets_the_next_milestone_but_only_after_the_cooldown(tmp_path):
    t = [1_000_000.0]
    client, w = setup(tmp_path, now=lambda: t[0])
    client.games["희건이"] = [raw(1, 1)]
    w.check()
    client.games["희건이"] = [raw(4, 7), raw(3, 6), raw(2, 8), raw(1, 1)]
    w.confirm(w.check()[0])                                                           # the 3-loss remark goes out
    client.games["희건이"] = [raw(6, 7), raw(5, 6)] + client.games["희건이"]
    assert w.check() == []                                                            # 5 losses, but it is only seconds later: swallowed
    t[0] += COOLDOWN_S + 1
    client.games["희건이"] = [raw(8, 8), raw(7, 5)] + client.games["희건이"]           # 7 losses now, cooldown over
    events = w.check()
    assert [e.kind for e in events] == ["loss_streak"] and events[0].streak == ("loss", 7)


def test_a_big_mmr_swing_is_news_even_without_a_streak(tmp_path):
    client, w = setup(tmp_path)
    client.games["철수맨"] = [raw(1, 1, mmr=10)]
    w.check()
    client.games["철수맨"] = [raw(4, 2, mmr=-70), raw(3, 5, mmr=-50), raw(2, 1, mmr=30), raw(1, 1, mmr=10)]   # -90 net, no 3-run
    events = [e for e in w.check() if e.nickname == "철수맨"]
    assert [e.kind for e in events] == ["mmr_down"] and "-90" in events[0].facts


def test_getting_into_the_top_places_is_announced_and_falling_out_too(tmp_path):
    client, w = setup(tmp_path)
    client.games["희건이"] = [raw(1, 3)]
    w.check()
    client.games["희건이"] = [raw(2, 1, mmr=20)] + client.games["희건이"]
    client.ladder = {"mmr": 7600, "rank": 250}                                        # now inside the top 300
    up = w.check()
    assert [e.kind for e in up] == ["tier_up"] and up[0].tier == "이터니티"
    w.confirm(up[0])
    client.games["희건이"] = [raw(3, 6, mmr=-20)] + client.games["희건이"]
    client.ladder = {"mmr": 5000, "rank": 9000}
    down = w.check()                                                                  # cooldown still on: swallowed, but remembered
    assert down == []
    assert json.loads((tmp_path / "watch.json").read_text(encoding="utf-8"))["희건이"]["tier"] == ""


def test_a_friend_who_cannot_be_read_does_not_stop_the_others_and_state_survives_a_restart(tmp_path):
    client, w = setup(tmp_path)
    client.games["철수맨"] = [raw(1, 1)]
    client.down.add("희건이")
    assert w.check() == []                                                            # 희건이 fails quietly, 철수맨 is recorded
    client2, w2 = setup(tmp_path)
    client2.games["철수맨"] = [raw(4, 7), raw(3, 6), raw(2, 8), raw(1, 1)]
    assert [e.nickname for e in w2.check()] == ["철수맨"]                              # a new process remembered where it stopped


def test_no_more_than_two_remarks_in_one_look(tmp_path):
    client = FakeClient()
    players = [P(i, f"친구{i}", [f"닉{i}"]) for i in range(5)]
    w = ErWatcher(client, lambda: players, tmp_path / "watch.json", clock=lambda: 1e6)
    for p in players:
        client.games[p.nicknames[0]] = [raw(1, 1)]
    w.check()
    for p in players:
        client.games[p.nicknames[0]] = [raw(4, 7), raw(3, 6), raw(2, 8), raw(1, 1)]
    assert len(w.check()) == 2


def test_the_remark_prompt_has_the_kind_the_name_and_only_the_given_facts():
    from bot.llm import LLMReply
    from bot.persona import ExampleIndex
    from bot.responder import Responder
    from tests.test_persona import data

    class Capture:
        calls = []

        def generate(self, system, prompt, images=None):
            Capture.calls.append((system, prompt))
            return LLMReply(True, ["희건 5연패 ㅋㅋㅋ 접어라"], None)
    d = data()
    r = Responder(d, ExampleIndex(d.examples), Capture(), rng=random.Random(0))
    lines = r.watch_comment("이희건", "희건이", "loss_streak", "방금 5연패 달성\n핵심 포인트 ...")
    assert lines[0].startswith("희건이 5연패 ㅋㅋㅋ 접어라")                            # opens with the name, the bold tag only some of the time
    system, prompt = Capture.calls[0]
    assert "연패 중이다: 놀려라" in system and "'이희건'" in system and "'희건'" in system
    assert "희건이" in prompt and "방금 5연패 달성" in prompt
    quiet = Responder(d, ExampleIndex(d.examples), type("Q", (), {"generate": lambda self, s, p, images=None: LLMReply(False, [], None)})(),
                      rng=random.Random(0))
    assert quiet.watch_comment("이희건", "희건이", "mmr_up", "x") == []                # the model declined: say nothing


def test_its_own_account_is_talked_about_in_the_first_person():
    from bot.llm import LLMReply
    from bot.persona import ExampleIndex
    from bot.responder import Responder
    from tests.test_persona import data

    class Capture:
        calls = []

        def generate(self, system, prompt, images=None):
            Capture.calls.append((system, prompt))
            return LLMReply(True, ["나 방금 1등함 ㅋㅋ 손 좀 풀렸나 **이터리 장인 대 윤 수**"], None)
    d = data()
    for seed in range(10):
        Capture.calls.clear()
        out = Responder(d, ExampleIndex(d.examples), Capture(), rng=random.Random(seed)).watch_comment("우윤수", "땝쭁쭁", "standout", "1등")
        system, prompt = Capture.calls[0]
        assert out[0].startswith("나 방금 1등함")                                       # no name forced in front
        assert "1인칭" in system and "으스대" in system and "본체' ..." not in system and "놀려라" not in system
        assert "네 계정(땝쭁쭁)" in prompt and "우윤수(" not in prompt
        assert out[0] == "나 방금 1등함 ㅋㅋ 손 좀 풀렸나"                               # its own game: the tag the model added anyway is cut
        assert "볼드(**)" not in system                                                  # and it is never asked for one
    Capture.generate = lambda self, s, p, images=None: LLMReply(True, ["나 방금 1등함 ㅋㅋ 이터리 원툴 대 윤수"], None)
    out = Responder(d, ExampleIndex(d.examples), Capture(), rng=random.Random(0)).watch_comment("우윤수", "땝쭁쭁", "standout", "1등")
    assert out == ["나 방금 1등함 ㅋㅋ"]                                                 # a plain tag goes too


def test_after_one_remark_nobody_gets_another_for_an_hour(tmp_path):
    clock = [1e6]
    client = FakeClient()
    players = [P(i, f"친구{i}", [f"닉{i}"]) for i in range(2)]
    w = ErWatcher(client, lambda: players, tmp_path / "watch.json", clock=lambda: clock[0])
    for p in players:
        client.games[p.nicknames[0]] = [raw(1, 1)]
    w.check()
    client.games["닉0"] = [raw(4, 7), raw(3, 6), raw(2, 8), raw(1, 1)]
    first = w.check()
    assert [e.nickname for e in first] == ["닉0"]
    w.confirm(first[0])
    clock[0] += 600
    client.games["닉1"] = [raw(4, 7), raw(3, 6), raw(2, 8), raw(1, 1)]
    assert w.check() == []                                                            # someone else, ten minutes later: stay quiet


def test_a_game_far_from_their_usual_form_is_news_without_any_streak(tmp_path):
    client, w = setup(tmp_path)
    usual = [raw(5, 5), raw(4, 4), raw(3, 6), raw(2, 5), raw(1, 4)]
    client.games["희건이"] = list(usual)
    w.check()                                                                          # baseline
    client.games["희건이"] = [raw(6, 1)] + usual                                        # first place after a poor run, no streak
    events = w.check()
    assert [e.kind for e in events] == ["standout"] and events[0].game_id == 6 and "1등" in events[0].facts


def test_an_ordinary_game_is_not_news(tmp_path):
    client, w = setup(tmp_path)
    usual = [raw(5, 5), raw(4, 4), raw(3, 6), raw(2, 5), raw(1, 4)]
    client.games["희건이"] = list(usual)
    w.check()
    client.games["희건이"] = [raw(6, 5)] + usual
    assert w.check() == []


def test_the_bold_tag_says_iteori_and_is_never_a_slave():
    from bot.llm import LLMReply
    from bot.persona import ExampleIndex
    from bot.responder import Responder
    from tests.test_persona import data

    class Capture:
        calls = []
        reply = ""

        def generate(self, system, prompt, images=None):
            Capture.calls.append(system)
            return LLMReply(True, [Capture.reply], None)
    d = data()

    def run(reply):                                                                        # [(hint, remark)] for the runs that asked for a tag
        Capture.reply, outs = reply, []
        for seed in range(40):
            Capture.calls.clear()
            out = Responder(d, ExampleIndex(d.examples), Capture(), rng=random.Random(seed)).watch_comment("이희건", "희건이", "loss_streak", "5연패")
            system = Capture.calls[0]
            if "볼드(**)" in system:
                outs.append((system.split("이번 수식 느낌: '")[1].split("'")[0], out[0]))
        return outs
    outs = run("희건이 5연패 ㅋㅋ **이터 중독자 대 희 건**")
    assert outs and all("**이터리 중독자 대 희 건**" in o for _, o in outs)              # a bare "이터" in the tag becomes 이터리
    hints = {h for h, _ in outs}
    assert len(hints) >= 5 and not any(h.startswith("이터 ") or "노예" in h for h in hints)  # varied, never the bare 이터, never 노예
    outs = run("희건이 5연패 ㅋㅋ **이터 노예 대 희 건**")                               # the model falls back to 노예 anyway
    assert outs and not any("노예" in o for _, o in outs)
    assert all((f"**{h} 대 희 건**" if h != "수식 없이" else "**대 희 건**") in o for h, o in outs)


def test_an_event_nobody_is_awake_for_is_settled_without_a_cooldown(tmp_path):
    client, w = setup(tmp_path)
    client.games["희건이"] = [raw(5, 1), raw(4, 1)]
    w.check()
    client.games["희건이"] = [raw(8, 7), raw(7, 6), raw(6, 8), raw(5, 1), raw(4, 1)]
    [event] = w.check()
    w.skip(event)                                                                     # the chat was asleep: nothing posted
    assert w.check() == []                                                            # it does not come back every scan
    client.games["철수맨"] = [raw(5, 1), raw(4, 1)]
    w.check()
    client.games["철수맨"] = [raw(8, 7), raw(7, 6), raw(6, 8), raw(5, 1), raw(4, 1)]
    assert [e.nickname for e in w.check()] == ["철수맨"]                               # and no cooldown started for anyone
