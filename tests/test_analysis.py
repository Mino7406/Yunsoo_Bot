"""What a record adds up to, game by game: the judgement is worked out in code, and says so when it may be luck."""
import asyncio
import json
import random
import re
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from bot.games import analysis, cards, lol, maplechar, overwatch, steam, valorant, versus
from bot.llm import CACHE_BREAK, LLMBlocked, LLMRateLimited, LLMReply, LLMUnavailable
from bot.responder import QUOTA_MESSAGE, Outcome
from tests.stage import Stage
from tests.test_responder import HIST, responder
from tests.test_records import Riot, http, match, nothing, offline, round_game  # noqa: F401 (offline: no network, for every test here)

NOW = datetime(2026, 12, 30, 12, tzinfo=timezone.utc).timestamp()
DAY = 86400


def about(block: str, word: str) -> str:
    """The one line of the analysis that is about this."""
    found = [line for line in block.splitlines()[1:] if word in line]
    assert len(found) == 1, (word, block)
    return found[0]


# --------------------------------------------------------------------------------------------------------------- what luck can do
def test_a_win_rate_counts_only_when_luck_cannot_explain_it():
    assert not analysis.sure(12, 20) and not analysis.sure(5, 5) and analysis.sure(15, 20) and analysis.sure(560, 1000) and not analysis.sure(510, 1000)
    assert analysis.apart(2, 20, 120, 200) and not analysis.apart(9, 20, 120, 200) and not analysis.apart(3, 3, 0, 3)


def test_the_best_of_many_has_to_be_better_than_the_best_of_two():
    assert analysis.apart(17, 20, 40, 80, 2) and not analysis.apart(17, 20, 40, 80, 12)


@pytest.mark.parametrize("game", ["lol", "valorant", "overwatch"])
def test_whoever_tosses_coins_is_seldom_told_what_suits_them(game):
    """Every game an even chance, whatever the champion, map or hero: a claim about the wins is then wrong. (It was one record in two.)"""
    rng, wrong = random.Random(1), 0
    claim = re.compile(r"\((?:강점|약점)\).*(?:운으로 나올|상승세|하락세|잘 맞음|안 맞음|이어짐|못 이음|이겨주는|접전)")
    toss = lambda: rng.random() < 0.5
    for _ in range(400):
        if game == "lol":
            block = lol_block([lol_game(toss(), rng.choice(["Ahri", "Ahri", "Zed", "Lux", "Yone"]), lane=rng.choice(["MIDDLE", "MIDDLE", "TOP"])) for _ in range(20)])
        elif game == "valorant":
            block = val_block([val_game(toss(), agent=rng.choice(["jett", "sage", "omen", "sova"]), place=rng.choice("ABCDEFG")) for _ in range(100)])
        else:
            heroes = [(f"영웅{i}", ow(n, sum(toss() for _ in range(n)), n / 6)) for i, n in enumerate(rng.choices([20, 40, 80, 160], k=10))]
            block = ow_block(overwatch.Player("Foo", "1", "nexon", heroes=heroes, comp=ow(*(sum(t[k] for _, t in heroes) for k in ("games", "wins")))))
        wrong += bool(claim.search(block))
    assert wrong / 400 <= 0.15


def test_the_loudest_come_first_and_only_so_many():
    notes = [None, *(analysis.Note("참고", f"말 {i}", i) for i in range(20))]
    lines = analysis.block("lol", "Foo", "최근 20판", notes).splitlines()
    assert lines[0] == "[분석] Foo / 리그 오브 레전드 (최근 20판)" and lines[1] == "- (참고) 말 19" and len(lines) == 1 + analysis.MOST
    assert analysis.block("lol", "Foo", "", [None]) == "" and analysis.games_in(["카드", "\n".join(lines)]) == ["lol"]


# --------------------------------------------------------------------------------------------------------------------------- LoL
def lol_game(win=True, champ="Ahri", lane="MIDDLE", queue=420, **over):
    return {"ts": NOW, "seconds": 1800, "queue": queue, "win": win, "champ": champ, "k": 6, "d": 4, "a": 8, "cs": 200, "items": [0] * 7, "spells": [0, 0], "rune": 0,
            "style": 0, "lane": lane, "multi": 0, "team_kills": 28, "dmg": 20000, "gold": 12000, "vision": 20, "team_dmg": 100000, "team_gold": 60000,
            "team_deaths": 20, "foe_cs": 200, "foe_gold": 12000, "foe_vision": 20, **over}


def lol_block(games, solo=None, flex=None):
    return analysis.lol(lol.Player("Foo", "KR1", 100, 0, solo, flex, games), {"Ahri": "아리", "Zed": "제드"}, {k: v[0] for k, v in lol.LANES.items()})


def test_lol_losing_with_a_lead_is_not_the_lanes_fault():
    block = lol_block([lol_game(i % 3 == 0, foe_gold=11000, foe_cs=180) for i in range(20)])
    assert "(강점)" in about(block, "맞라인보다 골드가 평균 1,000 많음") and "CS는 평균 20.0개 많음" in block
    assert "성장 탓은 아님" in about(block, "진 13판에서도")


def test_lol_being_carried_is_told():
    block = lol_block([lol_game(i % 4 != 0, foe_gold=13500) for i in range(20)])
    assert "(약점)" in about(block, "맞라인보다 골드가 평균 1,500 적음") and "팀이 이겨준" in about(block, "이긴 15판에서도")


def test_lol_the_share_of_the_teams_deaths_and_what_the_gold_was_worth():
    block = lol_block([lol_game(i % 2 == 0, d=3 if i % 2 == 0 else 9, dmg=30000) for i in range(20)])
    deaths = about(block, "팀 데스")
    assert "(약점)" in deaths and "30%" in deaths and "진 판은 평균 9.0데스" in deaths and "이긴 판은 3.0데스" in deaths
    assert "(강점)" in about(block, "딜은 30%") and "팀 골드의 20%" in block
    arena = lol_block([lol_game(i % 2 == 0, d=9, dmg=30000, queue=1700, lane="") for i in range(20)])      # two teams of five it is not
    assert "팀 데스" not in arena and "팀 골드" not in arena


def test_lol_the_season_beside_the_last_games():
    solo = lol.Rank("GOLD", "II", 50, 127, 113)
    slump = about(lol_block([lol_game(i < 5) for i in range(20)], solo), "하락세")
    assert "(약점)" in slump and "솔로랭크 최근 20판 승률 25% (5승 15패)" in slump and "그 전까지는 55% (122승 98패)" in slump
    maybe = lol_block([lol_game(i < 8) for i in range(20)], lol.Rank("GOLD", "II", 50, 128, 112))
    assert "우연일 수" in about(maybe, "그 전까지는") and "하락세" not in maybe
    assert "버거" in about(lol_block([], lol.Rank("GOLD", "II", 50, 200, 260)), "솔로랭크 시즌") and "제자리" in lol_block([], lol.Rank("GOLD", "II", 50, 120, 118))
    assert "그 전까지는" not in lol_block([lol_game() for _ in range(20)], lol.Rank("GOLD", "II", 50, 3, 1))      # a new season: the games are older than it


def test_lol_kills_without_wins_is_no_verdict_yet_after_a_few_games():
    few, many = (lol_block([lol_game(i % 10 < wins, k=12, d=3) for i in range(n)]) for n, wins in ((20, 4), (20, 2)))
    assert "(참고)" in about(few, "평점은 6.67") and "운이 나빴을 수도" in few
    assert "(약점)" in about(many, "평점은 6.67") and "승리로 못 이음" in many


def test_lol_a_champion_that_carries_and_one_that_does_not():
    games = [lol_game(True) for _ in range(9)] + [lol_game(False, "Zed") for _ in range(8)] + [lol_game(i == 0, "Lux") for i in range(3)]
    block = lol_block(games)
    assert "(강점)" in about(block, "아리 9판 승률 100%") and "(약점)" in about(block, "제드 8판 승률 0%") and "Lux" not in block


def test_a_handful_of_games_proves_nothing():
    assert "판단 못 함" in about(lol_block([lol_game() for _ in range(3)]), "3판(3승 0패)뿐")
    assert "우연" in about(lol_block([lol_game(i < 12) for i in range(20)]), "최근 20판 승률 60%") and lol_block([]) == ""


def test_lol_the_rift_is_judged_without_the_aram_games():
    rift = [lol_game(i % 2 == 0, d=3) for i in range(12)]
    aram = [lol_game(False, "Zed", lane="", queue=450, k=20, d=15, a=30, foe_gold=None) for _ in range(8)]
    block = lol_block([g for pair in zip(rift, aram) for g in pair] + rift[8:])
    head = block.splitlines()[0]
    assert "소환사의 협곡 12판" in head and "칼바람 8판(0승 8패)은 뺌" in head
    assert "소환사의 협곡 12판 승률 50% (6승 6패)" in block and "20판" not in block and "제드" not in block and "15%" in about(block, "팀 데스")


def test_lol_mostly_aram_is_judged_as_aram():
    block = lol_block([lol_game(i % 2 == 0, lane="", queue=450) for i in range(14)] + [lol_game(True) for _ in range(6)], lol.Rank("GOLD", "II", 50, 120, 118))
    head = block.splitlines()[0]
    assert "칼바람 14판" in head and "소환사의 협곡 6판(6승 0패)은 뺌" in head and "칼바람 14판 승률 50%" in block and "맞라인" not in block
    assert "제자리" in about(block, "솔로랭크 시즌")                                            # the season is a record of its own
    only = lol_block([lol_game(i % 2 == 0, lane="", queue=450) for i in range(20)])
    assert "칼바람 20판" in only.splitlines()[0] and "뺌" not in only


def test_lol_a_queue_nobody_knows_is_the_rift_when_it_has_lanes():
    assert "최근 20판" in lol_block([lol_game(queue=420 if i % 2 else 4999) for i in range(20)]).splitlines()[0]
    assert "칼바람 아수라장 12판" in lol_block([lol_game(queue=2400, lane="") for _ in range(12)] + [lol_game() for _ in range(8)]).splitlines()[0]


def test_lol_keeps_what_the_analysis_needs_of_a_match():
    raw = match(1)
    me, mate, foe = raw["info"]["participants"]
    me.update(totalDamageDealtToChampions=20000, goldEarned=12000, visionScore=30)
    mate.update(totalDamageDealtToChampions=30000, goldEarned=10000, deaths=7)
    foe.update(teamPosition="MIDDLE", totalMinionsKilled=150, neutralMinionsKilled=4, goldEarned=9000, visionScore=11)
    g = lol.compact(raw, "P")
    assert (g["dmg"], g["team_dmg"], g["gold"], g["team_gold"], g["team_deaths"], g["vision"]) == (20000, 50000, 12000, 22000, 10, 30)
    assert (g["foe_cs"], g["foe_gold"], g["foe_vision"]) == (154, 9000, 11)
    me["teamPosition"] = foe["teamPosition"] = ""                                            # ARAM: nobody stands against anybody
    assert lol.compact(raw, "P")["foe_gold"] is None


def test_lol_games_kept_from_before_are_asked_for_once_more_and_used_as_they_are_when_that_fails():
    riot = Riot({"KR_1": match(1), "KR_2": match(2, win=False)})
    lol.fetch("Foo", "KR1", "KEY", riot)
    file = next(lol.STORE.iterdir())
    new = ("dmg", "gold", "vision", "team_dmg", "team_gold", "team_deaths", "foe_cs", "foe_gold", "foe_vision")
    file.write_text(json.dumps({i: {k: v for k, v in g.items() if k not in new} for i, g in json.loads(file.read_text()).items()}))
    lol._cache._data.clear()
    riot.down = {"KR_1", "KR_2"}
    p = lol.fetch("Foo", "KR1", "KEY", riot)
    assert [g["win"] for g in p.games] == [True, False] and lol_block(p.games)               # an old record is no reason to fail
    lol._cache._data.clear()
    riot.down = set()
    assert all("dmg" in g for g in lol.fetch("Foo", "KR1", "KEY", riot).games)


# ---------------------------------------------------------------------------------------------------------------------- VALORANT
def val_game(win=True, mode="경쟁전", agent="jett", place="Ascent", rounds=(13, 8), **over):
    mine, theirs = rounds if win else rounds[::-1]
    n = mine + theirs
    return {"ts": NOW, "mode": mode, "rounds": (mine, theirs), "score_line": "", "result": "win" if win else "loss", "map": place, "map_name": place, "agent": agent,
            "agent_name": agent, "tier": 15, "k": 16, "d": 16, "a": 4, "score": 200 * n, "head": 20, "shots": 100, "damage": 130 * n, "taken": 130 * n, **over}


def val_block(games, tier="Gold 2", peak="Gold 2", tab="all"):
    return analysis.valorant(valorant.Player("Foo#KR1", tier, 10, peak, "", games), tab == "all", valorant.TABS[tab], games,
                             lambda a, name: {"jett": "제트", "sage": "세이지"}.get(a, name), lambda a: {"jett": "타격대", "sage": "감시자"}.get(a, ""),
                             lambda m, name: name, valorant.tier_number, valorant.tier_of)


def test_valorant_good_numbers_that_win_nothing():
    block = val_block([val_game(i % 3 == 0, k=22, damage=160 * 21) for i in range(48)])
    assert "(강점)" in about(block, "K/D 1.38") and "(강점)" in about(block, "라운드마다 받은 것보다 30 더")
    assert "(약점)" in about(block, "승률은 33%") and "라운드 승리로 안 이어짐" in block
    assert "경쟁전 최근 48판" in block.splitlines()[0]
    few = about(val_block([val_game(i % 3 == 0, k=22) for i in range(30)]), "승률은 33%")          # 10 of 30 is still what bad luck can do
    assert "(참고)" in few and "운이 나빴을 수도" in few and "안 이어짐" not in few


def test_valorant_a_duelist_who_dies_first():
    block = val_block([val_game(i % 2 == 0, k=11) for i in range(30)])
    assert "(약점)" in about(block, "타격대") and "30판 중 30판" in about(block, "타격대")


def test_valorant_form_maps_and_the_way_from_the_peak():
    games = [val_game(i % 2 == 0, score=260 * 21, tier=16) for i in range(15)] + [val_game(i % 2 == 0, score=190 * 21, tier=12) for i in range(15)]
    block = val_block(games, "Platinum 2", "Diamond 1")
    assert "(강점)" in about(block, "최근 15판 ACS 260") and "그 전 15판 190" in block and "올라오는 중" in block
    assert "2단계 아래" in about(block, "최고 티어") and "골드 1에서 플래티넘 2" in block and "4단계 올라감" in block
    lost = val_block([val_game(True) for _ in range(20)] + [val_game(False, place="Split") for _ in range(8)])
    assert "(약점)" in about(lost, "Split 8판 승률 0%")


def test_valorant_ranked_games_say_more_than_a_mix_and_a_deathmatch_has_no_rounds():
    mix = val_block([val_game(False) for _ in range(12)] + [val_game(True, "신속 플레이") for _ in range(12)])
    assert "경쟁전 12판 승률 0%" in mix and "신속" not in mix
    dm = val_block([val_game(mode="데스매치", rounds=(0, 0), result="none", k=30, d=20) for _ in range(20)], tab="dm")
    assert "K/D 1.50" in dm and "ACS" not in dm and "승률" not in dm


def test_valorant_a_deathmatch_says_nothing_about_the_rounds():
    dm = [val_game(mode="팀 데스매치", rounds=(0, 0), k=40, d=20) for _ in range(12)]
    block = val_block([val_game(i % 2 == 0, "일반전" if i % 3 else "경쟁전", k=12) for i in range(14)] + dm)
    head = block.splitlines()[0]
    assert "K/D 0.75" in block and "14판" in head and "팀 데스매치 12판" in head and "뺌" in head and "경쟁전" in head and "일반전" in head
    assert "26판" not in block


def test_valorant_a_mode_with_rules_of_its_own_is_judged_by_itself():
    block = val_block([val_game(mode="스파이크 돌격", rounds=(4, 2), k=5, d=10) for _ in range(9)] + [val_game(i < 6, "일반전", k=20, d=10) for i in range(12)])
    assert "일반전 12판 승률 50%" in block and "K/D 2.00" in block and "스파이크 돌격 9판" in block.splitlines()[0]


def test_valorant_reads_the_damage_taken_and_counts_the_steps_between_ranks():
    raw = round_game(0)
    raw["stats"]["damage"]["received"] = 2800
    assert valorant.parse_games({"data": [raw, round_game(1)]})[0]["taken"] == 2800
    assert valorant.tier_number("Iron 1") == 3 and valorant.tier_number("Radiant") == 27 and valorant.tier_number("") is None
    assert valorant.tier_of(12) == "골드 1" and valorant.tier_of(27) == "레디언트" and valorant.tier_of(0) == ""


# --------------------------------------------------------------------------------------------------------------------- Overwatch
def ow(games=100, wins=50, hours=20.0, deaths=6.0, damage=8000, healing=0, draws=0):
    tens = hours * 6
    return {"games": games, "wins": wins, "draws": draws, "seconds": int(hours * 3600), "elims": int(tens * 20), "deaths": int(tens * deaths), "assists": 100,
            "damage": int(tens * damage), "healing": int(tens * healing)}


ROLE = {"소전": "damage", "트레이서": "damage", "아나": "support", "라인하르트": "tank"}


def ow_block(p, tab="all"):
    return analysis.overwatch(p, tab, lambda h: h, ROLE.get, overwatch.tier_text, overwatch.season_name)


def test_overwatch_the_best_rank_is_not_the_role_played():
    p = overwatch.Player("Foo", "1", "nexon", ranks={"support": ("diamond", 3), "damage": ("gold", 2)}, comp=ow(100, 50),
                         heroes=[("소전", ow(80, 40, 16)), ("아나", ow(20, 10, 4))])
    block = ow_block(p)
    line = about(block, "제일 높은 티어는 지원")
    assert "(약점)" in line and "다이아몬드 3" in line and "80%는 공격" in line and "골드 2" in line


def test_overwatch_a_hero_beside_the_others_of_the_same_player():
    p = overwatch.Player("Foo", "1", "nexon", comp=ow(300, 150), heroes=[("소전", ow(200, 124, 40, deaths=5)), ("트레이서", ow(80, 26, 18, deaths=8)), ("아나", ow(5, 5, 1))])
    block = ow_block(p)
    assert "(강점)" in about(block, "소전 200판 승률 62%") and "(약점)" in about(block, "트레이서 80판 승률 33%")
    assert "10분당 5.0번 죽음" in about(block, "다른 공격 영웅") and "8.0번" in block


def test_overwatch_the_seasons_one_after_the_other():
    seasons = [(26, ow(90, 36), []), (25, ow(120, 72), []), (24, ow(6, 6), [])]
    block = ow_block(overwatch.Player("Foo", "1", "nexon", comp=ow(216, 114), seasons=seasons), "comp")
    line = about(block, "하락세")
    assert "(약점)" in line and "2026 시즌 6 승률 40% (36승 54패)" in line and "직전 2026 시즌 5 60% (72승 48패)" in line
    assert "2026 시즌 6" in block.splitlines()[0]


def test_overwatch_draws_are_no_losses_and_quick_play_is_kept_apart():
    p = overwatch.Player("Foo", "1", "nexon", quick=ow(1000, 480, draws=40), comp=ow(20, 10))
    block = ow_block(p)
    assert "빠른 대전 승률 50% (480승 480패)" in block and "거의 안 함" in about(block, "경쟁전은 20판")


def nexon_group(ruleset, wins, games, hero="소전", hours=10, mode="RankedStatGameMode"):
    stats = [{"stat": "치른 게임", "amount": str(games)}, {"stat": "승리한 게임", "amount": str(wins)}, {"stat": "플레이 시간", "amount": f"{hours}:00:00"},
             {"stat": "처치", "amount": "1000"}, {"stat": "죽음", "amount": "300"}, {"stat": "영웅에게 준 피해", "amount": "500000"}]
    return {"inputPool": "MouseKeyboard", "gameMode": mode, "rulesetGroup": ruleset, "statsByType": [{"statType": t, "stats": stats} for t in ("모든 영웅", hero)]}


def nexon_player(*groups):
    return overwatch.parse_nexon({"battleTag": "Foo#1234", "visibility": "PublicVisibility", "lastUpdatedDate": "2026-12-29 10:00:00", "heroStatsByGameMode": list(groups)})


def test_overwatch_role_queue_and_open_queue_are_two_games():
    p = nexon_player(nexon_group("Stats - OW2 Ranked - Season 26 RoleQueue", 20, 50), nexon_group("Stats - OW2 Ranked - Season 26 OpenQueue", 28, 30, "아나", 6),
                     nexon_group("Stats - OW2 Ranked - Season 25 RoleQueue", 35, 60), nexon_group("Stats - OW2 Ranked - Season 25 OpenQueue", 1, 30, "아나", 6))
    assert p.seasons[0][1]["games"] == 80                                                       # the card still shows the whole season
    block = ow_block(p, "comp")
    head = block.splitlines()[0]
    assert "역할 고정" in head and "자유 역할 30판(28승 2패)은 뺌" in head
    assert "승률 40% (20승 30패)" in block and "아나" not in block and "60%" not in block
    assert "58% (35승 25패)" in about(block, "직전")                                            # role queue beside role queue


def test_overwatch_heroes_are_not_weighed_across_quick_play_and_ranked():
    p = nexon_player(nexon_group("Stats - OW2 Ranked - Season 26 RoleQueue", 20, 50, "소전", 10), nexon_group("Stats - Quick", 90, 100, "트레이서", 30, "UnrankedStatGameMode"))
    block = ow_block(p)
    assert "트레이서" in block and "나머지는" not in block and "빠른 대전 승률 90%" in block and "경쟁전" in block
    assert "영웅은 빠른 대전 기준" in block.splitlines()[0] and "소전" not in block


# ------------------------------------------------------------------------------------------------------------------- MapleStory
def gear(slot, name="장비", stars=22, grade="레전드리", lines=("INT +12%", "INT +9%", "올스탯 +6%"), more="유니크", level=200, **over):
    return {"item_equipment_slot": slot, "item_name": name, "starforce": str(stars), "potential_option_grade": grade, "additional_potential_option_grade": more,
            **{f"potential_option_{i}": l for i, l in enumerate(lines, 1)}, "item_base_option": {"base_equipment_level": level}, **over}


def maple_block(items, stat=None, cores=(), level=285, job="라라"):
    return analysis.maple({"basic": {"character_name": "정기검진", "character_class": job, "character_level": level}, "item-equipment": {"item_equipment": items},
                           "stat": {"INT": "50000", "LUK": "9000", "공격력": "2000", "마력": "6000", **(stat or {})},
                           "hexamatrix": {"character_hexa_core_equipment": [{"hexa_core_name": n, "hexa_core_type": t, "hexa_core_level": l} for n, t, l in cores]}})


def test_maple_the_weakest_piece_is_measured_by_what_it_could_have():
    block = maple_block([gear("모자", "에테르넬 햇", 22), gear("상의", "에테르넬 로브", 22), gear("하의", "에테르넬 팬츠", 17), gear("벨트", "골든 클로버 벨트", 15, level=120),
                         gear("반지1", "리스트레인트 링", 0, None, (), None, level=110, special_ring_level=4), gear("훈장", "훈장", 0, None, (), None, level=0)])
    line = about(block, "22성")
    assert "4부위 중 3부위" in line and "하의 에테르넬 팬츠 17성" in line and "벨트" not in line and "반지" not in block      # 15 is all a level 120 belt can take


def test_maple_a_legendary_grade_with_nothing_in_it():
    block = maple_block([gear("모자"), gear("상의", "로브", lines=("DEX +12%", "최대 MP +9%", "INT +9%")), gear("하의", grade="에픽"),
                         gear("무기", lines=("마력 +12%", "보스 몬스터 데미지 +40%", "INT +9%"))])
    assert "상의" in about(block, "등급만 레전드리") and "모자" not in about(block, "등급만 레전드리") and "무기" not in about(block, "등급만 레전드리")
    assert "4부위 중 3부위" in about(block, "윗잠재 레전드리") and "하의" in about(block, "윗잠재 레전드리")
    assert "등급만" not in maple_block([gear("상의", lines=("DEX +12%", "최대 HP +9%"))], job="데몬어벤져")                    # HP is what counts there


def test_maple_a_long_list_says_how_much_of_it_is_missing():
    block = maple_block([gear(s, grade="에픽") for s in ("무기", "모자", "상의", "하의", "신발", "장갑", "망토")])
    assert "아닌 곳은 무기, 모자, 상의, 하의, 신발 외 2곳" in block


def test_maple_what_armour_leaves_of_the_damage():
    low, high = maple_block([], {"방어율 무시": "85.00"}), maple_block([], {"방어율 무시": "96.50"})
    assert "(약점)" in about(low, "방어율 380%") and "43%" in about(low, "방어율 380%") and "55%" in low
    assert "(강점)" in about(high, "방어율 380%") and "87%" in high
    assert "안 들어감" in about(maple_block([], {"방어율 무시": "70.00"}), "방어율 380%")


def test_maple_the_sixth_job_cores():
    block = maple_block([], cores=[("오리진", "스킬 코어", 30), ("마스터리 하나", "마스터리 코어", 20), ("강화 하나", "강화 코어", 1), ("강화 둘", "강화 코어", 3)])
    line = about(block, "HEXA 코어")
    assert "스킬 코어 평균 30.0" in line and "강화 코어 평균 2.0" in line and "(약점)" in line and "강화 하나 1레벨" in line
    assert "하나도" in about(maple_block([], level=270), "HEXA 코어") and "HEXA" not in maple_block([], level=230)


# ------------------------------------------------------------------------------------------------------------------------ Steam
def game(name, total, two=0, last=None):
    return {"name": name, "appid": 1, "playtime_forever": total * 60, "playtime_2weeks": two * 60, **({"rtime_last_played": NOW - last * DAY} if last is not None else {})}


def steam_block(*games, since=None):
    recent = [g for g in games if g["playtime_2weeks"]]
    return analysis.steam({"name": "Foo", "games": list(games), "count": len(games), "recent": recent, "since": since}, NOW)


def test_steam_what_was_everything_once_and_what_is_played_now():
    block = steam_block(game("Warframe", 3000, last=500), game("DJMAX", 60, 42, 1), game("Rust", 200, last=30), *(game(f"안 한 게임 {i}", 0) for i in range(3)))
    old = about(block, "Warframe에 몰려 있음")
    assert "92%" in old and "3,000시간" in old
    assert "1년 4개월" in about(block, "안 켬") and "Warframe" in about(block, "안 켬")
    assert "DJMAX" in about(block, "새로 빠진") and "42시간" in about(block, "새로 빠진")
    assert "하루 평균 3시간" in about(block, "최근 2주에") and "6개 중 3개" in about(block, "안 해본")


def test_steam_nothing_lately():
    block = steam_block(game("Rust", 200, last=90), since=NOW - 365 * 2 * DAY)
    assert "2주 동안 스팀 게임을 안 함" in block and "하루 평균 0.3시간" in about(block, "계정을 만든")
    assert steam_block(game("Rust", 0)) == "" or "Rust" not in steam_block(game("Rust", 0))


# ------------------------------------------------------------------------------------------------------ on the way to the verdict
def test_every_card_hands_its_analysis_on():
    def said(draw):
        cards.take_facts()
        draw()
        return analysis.games_in(cards.take_facts())
    assert said(lambda: lol.card(lol.Player("Foo", "KR1", games=[lol_game() for _ in range(9)]), nothing, NOW)) == ["lol"]
    assert said(lambda: valorant.card(valorant.Player("Foo#KR1", games=[val_game() for _ in range(9)]), nothing, NOW)) == ["valorant"]
    assert said(lambda: overwatch.card(overwatch.Player("Foo", "1", "nexon", comp=ow()), nothing, NOW)) == ["overwatch"]


def test_the_valorant_analysis_goes_by_more_games_than_the_card_shows():
    cards.take_facts()
    valorant.card(valorant.Player("Foo#KR1", games=[val_game() for _ in range(64)]), nothing, NOW)
    assert any("최근 64판" in f for f in cards.take_facts() if f.startswith(analysis.HEAD))


def test_maple_and_steam_cards_hand_theirs_on(monkeypatch):
    from tests.test_maplechar import fake_get, steam_get
    maplechar._cache._data.clear()
    steam._cache._data.clear()
    cards.take_facts()
    maplechar.card_for("정기검진", "K", "", fake_get)
    steam.card_for("gaben", "K", steam_get)
    assert analysis.games_in(cards.take_facts()) == ["maple", "steam"]


@pytest.mark.parametrize("call", [lambda: analysis.lol(None, {}, {}), lambda: analysis.maple({}), lambda: analysis.steam({}, NOW), lambda: analysis.overwatch(None, "all", None, None, None, None)])
def test_an_analysis_that_fails_never_costs_the_card(call):
    assert call() == ""


def test_every_game_with_an_analysis_has_a_guide_to_read_it():
    assert set(analysis.GUIDES) == set(analysis.LABELS) == {"lol", "valorant", "overwatch", "maple", "steam"}


# ------------------------------------------------------------------------------------------------------------------ the verdict itself
STUDIED = ["Foo#KR1 / 리그 오브 레전드 / 레벨 100", "[분석] Foo / 리그 오브 레전드 (최근 20판)\n- (약점) 팀 데스의 30%를 혼자 함. 진 판은 평균 9.0데스\n- (강점) 골드가 평균 1,000 많음"]


class Model:
    def __init__(self, *lines):
        self.lines, self.systems, self.prompts = list(lines), [], []

    def generate(self, system, prompt):
        self.systems.append(system)
        self.prompts.append(prompt)
        said = self.lines.pop(0)
        if isinstance(said, Exception):
            raise said
        return LLMReply(True, said, None)


def judged(*lines, facts=STUDIED):
    model = Model(*lines)
    return responder(model).judge_record(HIST, facts, "김가람의 롤 전적"), model


def test_the_verdict_is_written_from_the_analysis_with_the_guide_of_its_game():
    out, model = judged(["골드는 평균 1,000 앞서는데 진 판마다 9데스씩 해서 다 토해냄"])
    assert out.messages == ["골드는 평균 1,000 앞서는데 진 판마다 9데스씩 해서 다 토해냄"]
    system = model.systems[0]
    assert analysis.GUIDES["lol"] in system and analysis.GUIDES["steam"] not in system and "김가람의 롤 전적" in system
    assert "팀 데스의 30%를 혼자 함" in model.prompts[0]
    static, _, rest = system.partition(CACHE_BREAK)                         # the voice first and always the same: it is cached
    assert "[말투 설명서]" in static and "김가람" not in static and "맞라인" in rest


def test_a_number_that_is_not_in_the_record_is_redone_once_and_then_left_out():
    out, model = judged(["승률 43%면 심각함", "데스 좀 줄이셈"], ["진 판은 9데스네", "승률 43%임"])
    assert out.messages == ["진 판은 9데스네"] and len(model.prompts) == 2 and "'43'" in model.prompts[1]
    out, model = judged(["솔져:76이나 하지", "3줄 말고", "네 번째 줄"], ["ㄹㅇ", "데스 줄이셈", "골드는 앞섬", "네 번째"])
    assert out.messages == ["ㄹㅇ", "데스 줄이셈", "골드는 앞섬"]                                      # three lines at most


def test_a_name_with_a_number_in_it_is_no_figure():
    out, model = judged(["솔져:76 하던 나보다는 덜 죽네"])
    assert out.messages and len(model.prompts) == 1


def test_a_verdict_that_does_not_come_costs_only_itself():
    assert judged(LLMUnavailable("down"))[0].messages == [] and judged(LLMBlocked("max_tokens"))[0].messages == []
    out = judged(LLMRateLimited("q"))[0]
    assert out.messages == [QUOTA_MESSAGE] and out.end_session


def test_a_card_with_an_analysis_is_judged_and_one_without_is_remarked_on(tmp_path, monkeypatch):
    stage = Stage(tmp_path, monkeypatch)
    asked = []
    stage.bot.responder = SimpleNamespace(
        judge_record=lambda history, facts, subject, more: (asked.append(("judge", facts, more)), Outcome(["골드는 앞섬", "나보다 잘하네", "데스 줄이셈"], None, False))[1],
        answer_character=lambda history, facts, subject, live, n, extra: (asked.append(("remark", facts, extra)), Outcome(["오 높네"], None, False))[1])

    def verdict(facts, pics=(("x.png", b""),)):
        stage.bot._card_facts = list(facts)
        return asyncio.run(stage.bot._verdict([], "김가람의 롤 전적", pics))
    assert verdict(STUDIED) == ["골드는 앞섬", "데스 줄이셈"]                                       # nothing of his own record is known: no "나보다"
    assert verdict(STUDIED[:1]) == ["오 높네"] and [a[0] for a in asked] == ["judge", "remark"]
    assert versus.RULE in asked[0][2] and versus.RULE in asked[1][2] and verdict(STUDIED, ()) == []
