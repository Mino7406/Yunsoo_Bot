from datetime import datetime, timedelta, timezone

from bot.er import insight
from bot.er.stats import parse_match

KST = timezone(timedelta(hours=9))


def game(rank=3, win=None, k=3, a=3, d=3, dmg=15000, mode=3, mmr=0, hour=15, killers=(), give_up=0, char=35, i=[0]):
    i[0] += 1
    start = datetime(2026, 11, 20, hour, 0, tzinfo=KST) + timedelta(minutes=i[0])
    raw = {"gameId": i[0], "matchingMode": mode, "characterNum": char, "gameRank": rank, "playerKill": k, "playerAssistant": a,
           "playerDeaths": d, "damageToPlayer": dmg, "mmrGain": mmr, "giveUp": give_up, "playTime": 600,
           "victory": (1 if rank == 1 else 0) if win is None else int(win), "startDtm": start.strftime("%Y-%m-%dT%H:%M:%S.000+0900")}
    for key, name in zip(("killerCharacter", "killerCharacter2", "killerCharacter3"), killers):
        raw[key] = name
    return parse_match(raw)


def tones(pts):
    return {p.tone for p in pts}


def test_a_loss_streak_is_counted_from_the_newest_game_and_is_a_roast():
    ms = [game(rank=7), game(rank=6), game(rank=8), game(rank=1)]            # newest first: three losses, then a win
    top = insight.points(ms)[0]
    assert top.tone == "놀림" and "3연패" in top.text and "7등, 6등, 8등" in top.text


def test_a_win_streak_is_praise_and_two_in_a_row_is_nothing():
    assert insight.points([game(rank=1), game(rank=1), game(rank=1), game(rank=5)])[0].text.startswith("지금 3연승")
    assert not [p for p in insight.points([game(rank=1), game(rank=1), game(rank=5), game(rank=4)]) if "연승" in p.text]


def test_mmr_swing_is_summed_over_ranked_games_only_and_signed():
    losing = [game(rank=6, mmr=-30), game(rank=5, mmr=-25), game(rank=7, mmr=-40), game(rank=2, mmr=10), game(mode=6, mmr=999)]
    pts = [p for p in insight.points(losing) if "RP 합계" in p.text]
    assert pts and pts[0].tone == "놀림" and "-85 " in pts[0].text and "MMR" not in pts[0].text and "-40" in pts[0].text      # the cobalt game is ignored
    winning = [game(rank=1, mmr=40), game(rank=2, mmr=30), game(rank=1, mmr=35)]
    assert [p for p in insight.points(winning) if "RP 합계" in p.text][0].tone == "칭찬"
    assert not [p for p in insight.points([game(mmr=5), game(mmr=-5), game(mmr=3)]) if "MMR" in p.text]   # small swings are not news


def test_the_worst_game_names_its_numbers():
    ms = [game(rank=2), game(rank=8, k=1, d=6, dmg=5005), game(rank=3), game(rank=4)]
    worst = [p for p in insight.points(ms) if "제일 망한 판" in p.text][0]
    assert "8등" in worst.text and "1킬 6데스" in worst.text and "5,005" in worst.text


def test_a_repeat_killer_needs_both_a_count_and_a_share_of_the_deaths():
    ko = {"haze": "헤이즈"}
    rival = [game(killers=("Haze",)) for _ in range(4)] + [game(killers=("Yuki",))]
    pts = [p for p in insight.points(rival, killer_names=ko) if "한테만" in p.text]
    assert pts and "헤이즈한테만 4번" in pts[0].text and "5번 중" in pts[0].text
    scattered = [game(killers=("Haze",)) for _ in range(4)] + [game(killers=(f"C{i}",)) for i in range(20)]
    assert not [p for p in insight.points(scattered, killer_names=ko) if "한테만" in p.text]       # 4 of 24 is just bad luck


def test_good_play_is_praised_with_the_real_numbers():
    ms = [game(rank=1, k=8, a=8, d=1) for _ in range(5)]
    texts = " | ".join(p.text for p in insight.points(ms))
    assert "연승" in texts and "KDA" in texts and "한 번도 안 죽" not in texts
    assert all(p.tone == "칭찬" for p in insight.points(ms))


def test_quitting_and_night_owls_are_called_out():
    assert any("포기/탈주" in p.text and "1번" in p.text for p in insight.points([game(give_up=1), game(), game()]))
    owl = [game(hour=2) for _ in range(5)] + [game(hour=15)]
    assert any("새벽" in p.text and "5판" in p.text for p in insight.points(owl))


def test_too_few_games_say_nothing_and_the_block_is_capped_and_ordered():
    assert insight.points([game(rank=8)]) == [] and insight.facts_block([]) == ""
    ms = [game(rank=8, d=7, k=0, a=0, dmg=3000, mmr=-40, hour=3, give_up=1) for _ in range(8)]
    pts = insight.points(ms)
    assert len(pts) == insight.TOP_POINTS and pts == sorted(pts, key=lambda p: -p.weight)
    block = insight.facts_block(pts)
    assert block.startswith("말할 거리") and "곁다리" in block                      # one thing to talk about, the rest are side facts
    assert block.index(pts[0].text) < block.index("곁다리") and pts[-1].text not in block.split("곁다리")[0]


def test_time_of_day_and_worst_game_are_judged_on_the_games_the_card_shows_not_older_ones():
    evening = [game(hour=21, rank=2) for _ in range(4)]                                # what the card shows: the newest four
    older = [game(hour=2, rank=8, d=6) for _ in range(6)]                              # six dawn games the card does not show
    games = evening + older
    texts = " | ".join(p.text for p in insight.points(games, shown=4))
    assert "새벽" not in texts and "제일 망한 판" not in texts                           # nothing the viewer could see is contradicted
    assert insight._night(games) is not None                                          # over everything fetched it is true, so a season view may say it
    dawn_shown = [game(hour=3) for _ in range(3)] + [game(hour=15)]
    assert any("새벽" in p.text and "3판" in p.text for p in insight.points(dawn_shown, shown=4))     # 3 of the 4 visible games at dawn


def test_cobalt_places_are_wins_and_losses_not_top3():
    cobalt = [game(rank=r, mode=6) for r in (2, 1, 2, 2, 1, 2, 2, 1, 2, 2)]       # two teams: every game is "TOP3"
    assert not [p for p in insight.points(cobalt) if "3등 안" in p.text or "1등이 한 번도" in p.text]
    mixed = cobalt + [game(rank=r) for r in (6, 7, 5, 8, 4)]                        # only the five ranked games are placed
    assert [p.text for p in insight.points(mixed) if "3등 안" in p.text] == ["5판 중 3등 안에 든 건 0판뿐"]


def test_cobalt_and_the_island_are_never_added_up():
    island = [game(rank=r, k=1, a=1, d=5) for r in (4, 5, 6, 4, 5, 6, 4, 5, 6)]
    cobalt = [game(rank=1, win=True, k=20, a=10, d=1, mode=6) for _ in range(4)]
    texts = [p.text for p in insight.points(cobalt + island)]
    assert not any("연승" in t for t in texts) and any("9연패" in t for t in texts)             # by itself: nine lost on the island
    kda = next(t for t in texts if "KDA" in t or "죽음" in t)
    assert "코발트 4판은 빼고" in kda
    texts = [p.text for p in insight.points(cobalt * 3 + island)]
    assert any("12연승" in t and "루미아 섬 9판은 빼고" in t for t in texts) and not any("1등, 1등" in t for t in texts)
    assert not any("빼고" in p.text for p in insight.points(island))


def test_what_somebody_does_whatever_the_mode_is_still_counted_together():
    mixed = [game(mode=6, hour=0, give_up=1), game(hour=0), game(hour=0), game(mode=6, hour=0)]
    texts = [p.text for p in insight.points(mixed)]
    assert any("4판 중 4판이 새벽" in t for t in texts) and any("탈주한 판이 1번" in t for t in texts)
