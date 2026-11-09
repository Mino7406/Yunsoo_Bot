from datetime import datetime, timedelta, timezone

from bot.er.stats import (character_rows, duo_rows, kda, match_summary, mode_name, parse_match, playtime,
                          season_summary)

KST = timezone(timedelta(hours=9))


def raw_match(rank=1, k=6, a=22, d=5, tk=34, dmg=51216, mode=6, char=35, start="2026-11-07T02:50:30.030+0900",
              play=415, victory=None, items=(111402, 202514), grades=(4, 5)):
    return {"gameId": 1, "matchingMode": mode, "matchingTeamMode": 4, "characterNum": char, "gameRank": rank,
            "playerKill": k, "playerAssistant": a, "playerDeaths": d, "teamKill": tk, "damageToPlayer": dmg,
            "mmrGainInGame": 0, "startDtm": start, "playTime": play, "duration": play,
            "victory": (1 if rank == 1 else 0) if victory is None else victory,
            "equipment": list(items), "equipmentGrade": list(grades)}


def test_kda_matches_dakgg_example():
    assert kda(6, 22, 5) == 5.6          # the 34/6/22 card in the dak.gg screenshot
    assert kda(3, 1, 0) == 4.0           # no deaths: no division by zero


def test_parse_match_and_mode_names():
    m = parse_match(raw_match())
    assert (m.tk, m.k, m.a, m.deaths, m.damage, m.win, m.mode_name) == (34, 6, 22, 5, 51216, True, "코발트")
    assert m.kda == 5.6 and m.items == [(111402, 4), (202514, 5)]
    assert m.started == datetime(2026, 11, 7, 2, 50, 30, 30000, tzinfo=KST)
    assert mode_name(3) == "랭크" and mode_name(99) == "모드99"
    assert parse_match({"gameId": 2, "gameRank": 3}).started is None   # recentMatches rows carry no time


def test_match_summary():
    s = match_summary([parse_match(raw_match(rank=1, k=6, a=22, d=5)), parse_match(raw_match(rank=5, k=2, a=2, d=8, dmg=10000))])
    assert s.n == 2 and s.wins == 1 and s.win_rate == 0.5 and s.avg_rank == 3.0
    assert round(s.avg_kda, 2) == round((5.6 + 0.5) / 2, 2) and s.avg_damage == (51216 + 10000) / 2
    assert match_summary([]).n == 0


def profile():
    ov = {"seasonId": 41, "matchingModeId": 0, "teamModeId": 0, "play": 100, "win": 40, "top2": 60, "top3": 75,
          "place": 250, "playerKill": 300, "playerAssistant": 500, "playerDeaths": 200, "teamKill": 900,
          "damageToPlayer": 3_000_000, "playTime": 360000,
          "characterStats": [
              {"key": 35, "play": 60, "win": 30, "place": 120, "playerKill": 200, "playerAssistant": 300, "playerDeaths": 100,
               "damageToPlayer": 2_000_000, "playTime": 200000},
              {"key": 62, "play": 40, "win": 10, "place": 130, "playerKill": 100, "playerAssistant": 200, "playerDeaths": 100,
               "damageToPlayer": 1_000_000, "playTime": 160000}],
          "duoStats": [{"nickname": "아야빵야빵야아야", "play": 13, "win": 7, "place": 19},
                       {"nickname": "좝살떡", "play": 30, "win": 12, "place": 60}]}
    ranked = dict(ov, matchingModeId=3, teamModeId=0, play=55, win=20, place=100, playTime=57370, characterStats=[], duoStats=[])
    old = dict(ov, seasonId=40, play=1)
    return {"player": {"name": "좝살떡", "accountLevel": 311},
            "playerSeasons": [{"seasonId": 41, "mmr": 6461, "tierId": 63, "tierGradeId": 4, "tierMmr": 61},
                              {"seasonId": 40, "mmr": 3000, "tierId": 40, "tierGradeId": 1, "tierMmr": 10}],
            "playerSeasonOverviews": [ov, ranked, old]}


def test_season_summary_all_modes_and_ranked():
    s = season_summary(profile(), 41)
    assert s.play == 100 and s.win_rate == 0.4 and s.avg_rank == 2.5 and s.top3_rate == 0.75
    assert s.kda == 4.0 and s.avg_damage == 30000 and s.play_seconds == 360000
    assert (s.mmr, s.tier_id, s.grade, s.rp) == (6461, 63, 4, 61)
    assert s.ranked.play == 55 and s.ranked.win_rate == 20 / 55
    assert season_summary(profile(), 99) is None


def test_character_rows_sorted_by_play_with_names():
    rows = character_rows(profile(), 41, {35: "카티야", 62: "리오"})
    assert [r.name for r in rows] == ["카티야", "리오"]
    assert rows[0].win_rate == 0.5 and rows[0].avg_rank == 2.0 and rows[1].win_rate == 0.25
    assert character_rows(profile(), 41, {})[0].name == "실험체 35"


def test_duo_rows_most_played_first():
    rows = duo_rows(profile(), 41)
    assert [r.nickname for r in rows] == ["좝살떡", "아야빵야빵야아야"]
    assert rows[1].win_rate == 7 / 13 and round(rows[1].avg_rank, 2) == round(19 / 13, 2)


def test_playtime_buckets_by_day_and_hour_and_finds_longest_session():
    now = datetime(2026, 11, 9, 10, 0, tzinfo=KST)
    ms = [parse_match(raw_match(start="2026-11-08T23:30:00.000+0900", play=3000)),   # 23:30-00:20 crosses midnight
          parse_match(raw_match(start="2026-11-08T22:00:00.000+0900", play=1200)),   # 22:00-22:20
          parse_match(raw_match(start="2026-11-03T09:00:00.000+0900", play=3600)),
          parse_match(raw_match(start="2026-11-03T10:05:00.000+0900", play=3600)),   # 5 min break: same session
          parse_match(raw_match(start="2026-10-20T09:00:00.000+0900", play=3600))]   # long ago
    r = playtime(ms, now, days=7)
    assert [d.date.day for d in r.days] == [3, 4, 5, 6, 7, 8, 9]
    d8 = r.days[5]
    assert d8.hours[22] == 20 and d8.hours[23] == 30 and d8.total == 50
    assert r.days[6].hours[0] == 20              # the part after midnight lands on the next day
    assert r.total == 7200 / 60 + 50 + 20 and r.games == 4
    assert r.longest_session == 125 and r.longest_session_day.day == 3
    assert round(r.avg_per_day) == round(r.total / 7)


def test_playtime_empty():
    r = playtime([], datetime(2026, 11, 9, tzinfo=KST))
    assert r.total == 0 and r.games == 0 and r.longest_session == 0 and len(r.days) == 7


def test_ranked_is_not_repeated_in_the_mode_list():
    p = profile()
    p["playerSeasonOverviews"].append({"seasonId": 41, "matchingModeId": 3, "teamModeId": 3, "play": 55, "win": 20})
    p["playerSeasonOverviews"].append({"seasonId": 41, "matchingModeId": 6, "teamModeId": 4, "play": 904, "win": 500, "playTime": 5})
    s = season_summary(p, 41)
    assert s.ranked is not None and [m.name for m in s.modes] == ["코발트"]
