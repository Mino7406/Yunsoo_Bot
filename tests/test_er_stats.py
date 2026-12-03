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


def season_games():
    """Six games in season 41 (two characters, ranked + cobalt) and one from season 40."""
    def g(rank, char, mode, k, a, d, dmg, secs, mmr=0, season=41, team=1, gid=1):
        r = raw_match(rank=rank, k=k, a=a, d=d, dmg=dmg, mode=mode, char=char, play=secs)
        return parse_match(dict(r, seasonId=season, mmrAfter=mmr, teamNumber=team, gameId=gid, nickname="좝살떡", accountLevel=311))
    return [g(1, 35, 3, 6, 4, 2, 30000, 600, 6461, gid=6), g(2, 35, 3, 4, 2, 3, 20000, 600, 6420, gid=5),
            g(5, 62, 3, 2, 2, 4, 10000, 600, 6400, gid=4), g(1, 35, 6, 8, 6, 1, 40000, 600, gid=3),
            g(4, 62, 6, 2, 0, 2, 20000, 600, gid=2), g(3, 35, 6, 0, 0, 0, 20000, 600, gid=1),
            g(1, 35, 3, 9, 9, 0, 90000, 600, 1, season=40, gid=0)]


def test_season_summary_all_modes_and_ranked():
    s = season_summary(season_games(), 41, "좝살떡", 6461, 18152)
    assert s.play == 6 and s.win == 2 and s.win_rate == 2 / 6 and s.top3_rate == 4 / 6
    assert s.avg_rank == (1 + 2 + 5 + 1 + 4 + 3) / 6 and s.avg_damage == (30000 + 20000 + 10000 + 40000 + 20000 + 20000) / 6
    assert s.kda == (22 + 14) / 12
    assert (s.mmr, s.ladder_rank, s.level, s.tier_label) == (6461, 18152, 311, "")
    assert s.ranked.play == 3 and s.ranked.win_rate == 1 / 3
    assert s.mmr_series == [6400, 6420, 6461]                    # oldest first, ranked only
    assert season_summary(season_games(), 99) is None


def test_the_top_ladder_places_get_a_tier_name_and_nobody_else_does():
    assert season_summary(season_games(), 41, "x", 9193, 1).tier_label == "이터니티"
    assert season_summary(season_games(), 41, "x", 7000, 800).tier_label == "데미갓"
    assert season_summary(season_games(), 41, "x", 6000, 5000).tier_label == ""
    assert season_summary(season_games(), 41, "x", 0, 0).tier_label == ""


def test_character_rows_sorted_by_play_with_names():
    rows = character_rows(season_games(), 41, {35: "카티야", 62: "리오"})
    assert [r.name for r in rows] == ["카티야", "리오"]
    assert rows[0].play == 4 and rows[0].win_rate == 2 / 4 and rows[1].win_rate == 0 and rows[1].avg_rank == 4.5
    assert character_rows(season_games(), 41, {})[0].name == "실험체 35"


def test_duo_rows_most_played_first():
    mine = season_games()[:3]
    teams = {6: ["좝살떡", "아야빵야빵야아야"], 5: ["좝살떡", "아야빵야빵야아야", "땝쭁"], 4: ["좝살떡", "땝쭁"]}
    rows = duo_rows(mine, teams, "좝살떡")
    assert [r.nickname for r in rows] == ["땝쭁", "아야빵야빵야아야"] or [r.nickname for r in rows][0] in ("땝쭁", "아야빵야빵야아야")
    ayaya = next(r for r in rows if r.nickname == "아야빵야빵야아야")
    assert ayaya.play == 2 and ayaya.win_rate == 0.5 and ayaya.avg_rank == 1.5
    assert all(r.nickname != "좝살떡" for r in rows)              # never your own name


def test_the_official_equipment_dict_is_read_in_slot_order():
    m = parse_match({"equipment": {"1": 202, "0": 111, "2": 0}, "equipmentGrade": {"0": 4, "1": 5, "2": 1}})
    assert m.items == [(111, 4), (202, 5)]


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
    s = season_summary(season_games(), 41)
    assert s.ranked is not None and [m.name for m in s.modes] == ["코발트"]


def test_the_tier_is_told_from_the_rp_never_as_mmr():
    from bot.er.stats import tier_text
    assert tier_text(4612, 20000) == "플래티넘 2 · 312 RP"                        # what the game's own profile shows
    assert tier_text(6000, 5000) == "다이아몬드 2 · 300 RP" and tier_text(6500, 4000) == "메테오라이트 · 100 RP"
    assert tier_text(9193, 1) == "이터니티 · 1위" and tier_text(7000, 800) == "데미갓 · 800위"
    assert tier_text(4999, 9) == "플래티넘 1 · 349 RP"                              # a high place without 미스릴 RP is no 이터니티
    assert tier_text(0, 0) == ""
