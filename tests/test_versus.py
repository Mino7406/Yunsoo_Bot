"""What the bot says of the real 윤수's own record beside a friend's: true, or not said."""
from types import SimpleNamespace

import pytest

import bot.main as main
from bot.games import cards, gameprofiles, steam, versus
from bot.responder import Outcome
from tests.stage import JIWOO, REAL, Stage

FACTS = versus.rows({"총 플레이타임": 4180.3, "Warframe": 3000, "DJMAX": 500, "Rust": 100}, {"총 플레이타임": 9240, "Warframe": 7000, "DJMAX": 20, "Rust": 101, "Else": 1})


def test_the_comparison_is_worked_out_for_the_model():
    assert FACTS == ["[너와 비교] 총 플레이타임: 이 사람 4180시간, 너(윤수) 9240시간 → 네(윤수)가 더 많음",
                     "[너와 비교] Warframe: 이 사람 3000시간, 너(윤수) 7000시간 → 네(윤수)가 더 많음",
                     "[너와 비교] DJMAX: 이 사람 500시간, 너(윤수) 20시간 → 이 사람이 더 많음",
                     "[너와 비교] Rust: 이 사람 100시간, 너(윤수) 101시간 → 둘이 비슷함"]


@pytest.mark.parametrize("line", ["총 4,180시간은 나보다 많네", "나보다 많이 했네 ㅋㅋ", "4180시간이면 내가 졌다", "난 5000시간인데", "내가 더 적게 했네", "총합은 나랑 비슷하네",
                                  "Warframe은 나보다 많이 했네", "내 시간은 3000시간임", "DJMAX는 내가 더 많이 함", "스팀 총 시간 나만큼 했네"])
def test_what_is_wrong_is_left_out(line):
    assert not versus.honest(line, FACTS)


@pytest.mark.parametrize("line", ["총 4,180시간이면 나보다 적네", "4180시간? 내가 더 많이 했음 ㅋㅋ", "내가 9,240시간인데 넌 아직 멀었다", "난 9240시간임 ㅋㅋ", "DJMAX는 나보다 많이 했네",
                                  "Rust는 나랑 비슷하네", "많이도 했나 보다", "누나보다 많이 하네", "진짜 많이 했네 ㅋㅋ", "장난 3판이냐", "내가 봐도 많이 했네", "총 시간은 내가 이겼네"])
def test_what_is_true_or_no_comparison_stays(line):
    assert versus.honest(line, FACTS)


def test_nothing_is_claimed_where_his_record_is_not_known():
    assert not versus.honest("전투력 나보다 높네", ["전투력 1억"]) and versus.honest("전투력 1억이면 쎈 편이네", ["전투력 1억"])
    assert versus.honest("내가 더 잘했어야 되는데", [versus.HIS_OWN])                            # it is his own card


def profile(sid, **hours):
    games = [{"name": n, "appid": i, "playtime_forever": h * 60} for i, (n, h) in enumerate(hours.items())]
    return {"id": sid, "name": f"nick{sid}", "avatar": None, "games": games, "count": len(games), "recent": [{**games[0], "playtime_2weeks": 600}]}


@pytest.fixture
def bot(tmp_path, monkeypatch):
    stage = Stage(tmp_path, monkeypatch)
    people = {"1": profile("1", Warframe=4000, Rust=180), "2": profile("2", Warframe=9000, Rust=240)}
    for pid, name, sid in ((JIWOO, "김지우", "1"), (REAL, "우윤수", "2")):
        stage.bot.accounts.learn(main.Teaching(pid, name, "steam", sid))

    def fetch(ref, key, get=None):
        if ref not in people:
            raise gameprofiles.ProfileError("unavailable")
        return people[ref]

    def show(name, game, account, *a, **kw):
        cards.add_facts([f"{account}의 카드"])
        return [], [("steam.png", b"png")]
    monkeypatch.setattr(steam, "fetch", fetch)
    monkeypatch.setattr(gameprofiles, "show", show)
    stage.bot.cfg = SimpleNamespace(steam_api_key="k", henrik_api_key="", riot_api_key="", target_user_id=REAL)
    stage.people = people
    stage.bot.stage = stage
    return stage.bot


def test_a_friends_steam_card_comes_with_his_hours_beside_it(bot):
    _, facts = bot.draw_account("김지우", "steam", "1")
    assert "[너와 비교] 총 플레이타임: 이 사람 4180시간, 너(윤수) 9240시간 → 네(윤수)가 더 많음" in facts and versus.HIS_OWN not in facts
    assert bot.data.steam["hours_total"] == 9240 and bot.data.steam["recent"][0]["hours"] == 9000             # ordinary talk knows it too
    assert "스팀 총 플레이타임 9,240시간" in main_steam_text(bot.data.steam)


def main_steam_text(record):
    from bot.steam import steam_text
    return steam_text(record)


def test_his_own_card_is_his_own_and_a_failure_costs_only_the_comparison(bot):
    assert bot.draw_account("우윤수", "steam", "2")[1][0] == versus.HIS_OWN and versus.HIS_OWN in bot.draw_account("nick2", "steam", "2")[1]
    del bot.stage.people["2"]                                                                  # down, or his hours are hidden
    out, facts = bot.draw_account("김지우", "steam", "1")
    assert out[1] and facts == ["1의 카드"]


def test_a_wrong_line_never_reaches_the_chat(bot):
    told = []
    bot.responder = SimpleNamespace(answer_character=lambda history, facts, subject, live, n, extra: (
        told.append((facts, extra)), Outcome(["총 4,180시간은 나보다 많네", "게임만 했네 ㅋㅋ"], None, False))[1])
    import asyncio

    async def run():
        bot._card_facts = []
        _, pics = await bot._show_account("김지우", "steam", "1")
        return await bot._verdict([], "김지우의 스팀 기록", pics)
    assert asyncio.run(run()) == ["게임만 했네 ㅋㅋ"]
    assert versus.RULE in told[0][1] and any("[너와 비교]" in f for f in told[0][0])
