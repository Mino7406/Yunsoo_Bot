import io
from datetime import datetime, timedelta, timezone

import pytest
from PIL import Image

from bot.er import render
from bot.games import cardkit
from bot.er.stats import (CharRow, DayRow, DuoRow, ModeLine, PlaytimeReport, SeasonSummary, match_summary, parse_match)

KST = timezone(timedelta(hours=9))
NOW = datetime(2026, 11, 9, 10, 0, tzinfo=KST)


def png(w=16, h=16, color=(200, 50, 50, 255)):
    b = io.BytesIO()
    Image.new("RGBA", (w, h), color).save(b, "PNG")
    return b.getvalue()


class Assets:
    """Stands in for the static-list-backed assets: names plus icon bytes (None = icon unavailable)."""
    def __init__(self, icons=True):
        self.icons = icons

    def char_name(self, cid): return {35: "카티야", 62: "리오"}.get(cid, f"실험체 {cid}")
    def portrait(self, cid, skin=0): return png() if self.icons else None
    def item(self, iid): return png() if self.icons else None


class WithArt(Assets):
    """Also has the half-length pictures."""
    def art(self, cid, skin=0): return png(336, 266, (180, 60, 60, 255))


def size(data):
    return Image.open(io.BytesIO(data)).size


def raw(rank, k, a, d, tk, dmg, hours_ago, char=35, mode=6, secs=757):
    start = NOW - timedelta(hours=hours_ago)
    return {"gameId": hours_ago, "matchingMode": mode, "characterNum": char, "gameRank": rank, "playerKill": k,
            "playerAssistant": a, "playerDeaths": d, "teamKill": tk, "damageToPlayer": dmg, "playTime": secs,
            "startDtm": start.strftime("%Y-%m-%dT%H:%M:%S.000+0900"), "equipment": [111402, 202514, 201422, 203404, 204412],
            "equipmentGrade": [4, 5, 4, 5, 4], "victory": 1 if rank == 1 else 0, "mmrGainInGame": 0}


def is_png(data):
    return data[:8] == b"\x89PNG\r\n\x1a\n"


def test_formatters():
    assert render.fmt_minutes(308) == "5시간 8분" and render.fmt_minutes(48) == "48분" and render.fmt_minutes(0) == "-"
    assert render.fmt_minutes(120) == "2시간" and render.fmt_minutes(0.4) == "-"
    assert render.fmt_duration(757) == "12:37"
    assert render.ago(NOW - timedelta(hours=11), NOW) == "11시간 전"
    assert render.ago(NOW - timedelta(minutes=5), NOW) == "5분 전"
    assert render.ago(NOW - timedelta(days=3, hours=2), NOW) == "3일 전"
    assert render.ago(NOW - timedelta(seconds=20), NOW) == "방금"
    assert render.ago(None, NOW) == ""


@pytest.mark.parametrize("icons", [True, False])
def test_recent_card_renders_with_or_without_icons(icons):
    ms = [parse_match(raw(1, 6, 22, 5, 34, 51216, 11)), parse_match(raw(5, 7, 9, 7, 20, 41149, 12, char=62))]
    data = render.render_recent("좝살떡", ms, match_summary(ms), Assets(icons), NOW)
    assert is_png(data)
    img = Image.open(io.BytesIO(data))
    assert img.width == cardkit.WIDTH and 250 < img.height <= cardkit.HEIGHT


def test_season_card_renders():
    s = SeasonSummary("좝살떡", 311, mmr=6461, ladder_rank=18152, tier_label="", play=985, win=583, win_rate=0.59, top3_rate=0.96,
                      avg_rank=1.56, kda=5.2, avg_damage=30835, avg_tk=25.9, play_seconds=626428,
                      ranked=ModeLine(3, "랭크", 55, 20, 0.36, 57370), mmr_series=[6300, 6350, 6320, 6461],
                      modes=[ModeLine(6, "코발트", 904, 500, 0.55, 544946)])
    chars = [CharRow(35, "카티야", 278, 0.6, 1.5, 6.0, 27000, 173798), CharRow(62, "리오", 100, 0.5, 2.0, 4.0, 20000, 60000)]
    assert is_png(render.render_season(s, chars, Assets(), "Season22"))
    unranked = SeasonSummary("좝살떡", 311, play=3, win=1, win_rate=0.3, top3_rate=0.6, avg_rank=3.0, kda=2.0, avg_damage=9000)
    assert is_png(render.render_season(unranked, [], Assets()))                          # no ladder rank, no modes, no characters


def test_characters_and_duo_cards_render():
    chars = [CharRow(35, "카티야", 278, 0.6, 1.5, 6.0, 27000, 173798), CharRow(62, "리오", 100, 0.5, 2.0, 4.0, 20000, 60000)]
    assert is_png(render.render_characters("좝살떡", chars, Assets()))
    duo = [DuoRow("아야빵야빵야아야", 13, 7 / 13, 1.46), DuoRow("땝쭁쭁", 30, 0.4, 2.0)]
    assert is_png(render.render_duo("좝살떡", duo))


def test_playtime_heatmap_renders():
    days = [DayRow(NOW.date() - timedelta(days=6 - i), [0.0] * 24) for i in range(7)]
    days[0].hours[22], days[0].hours[23], days[0].total = 40.0, 20.0, 60.0
    days[3].hours[9], days[3].total = 13.0, 13.0
    rep = PlaytimeReport(days, total=73.0, prev_total=500.0, games=6, avg_per_day=10.4, avg_per_game=12.2,
                         longest_session=60.0, longest_session_day=days[0].date)
    data = render.render_playtime("좝살떡", rep)
    assert is_png(data) and Image.open(io.BytesIO(data)).width >= 700


def test_empty_inputs_still_render():
    assert is_png(render.render_recent("좝살떡", [], match_summary([]), Assets(), NOW))
    assert is_png(render.render_characters("좝살떡", [], Assets()))
    assert is_png(render.render_duo("좝살떡", []))


# --- the card says where the wins are ------------------------------------------------------------------------------
def _games(ranks):
    return [parse_match(raw(rank, 3, 3, 3, 10, 10000, i + 1)) for i, rank in enumerate(ranks)]


def test_the_header_names_wins_and_losses_not_just_a_percentage():
    ms = _games([2, 7, 2, 2, 8] + [1, 5, 1, 4, 3, 1, 6, 7, 5, 4, 1, 2, 6, 3, 8])     # 20 games, 4 wins
    h = render.recent_header("최근", match_summary(ms))
    assert "20판" in h and "4승 16패" in h and "20.0%" in h
    assert render.recent_header("최근", match_summary([])) == "최근 전적이 없음"


def test_the_card_has_a_fixed_height_for_up_to_four_games_and_no_footer():
    few = _games([2, 7, 2])
    many = _games([2, 7, 2, 2, 8] + [1, 5, 1, 4])
    h_few = Image.open(io.BytesIO(render.render_recent("x", few, match_summary(few), Assets(), NOW))).height
    h_many = Image.open(io.BytesIO(render.render_recent("x", many, match_summary(many), Assets(), NOW))).height
    assert h_few == h_many                                                             # 3 or 9 games: 4 cards at most, no extra line


def test_cards_draw_the_tier_emblem_beside_the_rp():
    asked = []

    class WithTiers(Assets):
        def tier_image(self, tier):
            asked.append(tier)
            return png(100, 127)

    ms = [parse_match(raw(1, 6, 22, 5, 34, 51216, 11))]
    assert is_png(render.render_recent("좝살떡", ms, match_summary(ms), WithTiers(), NOW, mmr=4734, ladder_rank=30000,
                                       tier_text="플래티넘 1 · 84 RP"))
    s = SeasonSummary("좝살떡", 311, mmr=6461, ladder_rank=18152, tier_text="메테오라이트 · 61 RP", play=3, win=1, win_rate=0.3,
                      top3_rate=0.6, avg_rank=3.0, kda=2.0, avg_damage=9000)
    assert is_png(render.render_season(s, [], WithTiers()))
    assert asked == ["플래티넘 1 · 84 RP", "메테오라이트 · 61 RP"]


# --- the page fits where Discord shows it --------------------------------------------------------------------------
def full_cards(assets, name="아주긴닉네임을가진사람" * 3):
    """Every card with as much on it as it can get."""
    ms = [parse_match(raw(i % 8 + 1, 23, 31, 14, 57, 151216, i + 1, char=35 + i % 9, mode=(3, 2, 6)[i % 3])) for i in range(20)]
    head = {"level": 999, "mmr": 12345, "ladder_rank": 123456, "tier_label": "", "tier_text": "메테오라이트 1 · 1,234 RP"}
    s = SeasonSummary(name, 311, mmr=12345, ladder_rank=123456, tier_text="메테오라이트 1 · 1,234 RP", play=1985, win=583, win_rate=0.59, top3_rate=0.96,
                      avg_rank=11.56, kda=15.2, avg_damage=130835, avg_tk=25.9, play_seconds=6264280, ranked=ModeLine(3, "랭크", 1055, 20, 0.36, 57370),
                      mmr_series=list(range(6300, 6500, 10)), modes=[ModeLine(6, "코발트 프로토콜", 904, 500, 0.55, 544946)] * 6)
    chars = [CharRow(35 + i, "이름이 아주 긴 실험체 이름", 278, 0.6, 11.5, 16.0, 127000, 173798, 1035001) for i in range(12)]
    days = [DayRow(NOW.date() - timedelta(days=6 - i), [60.0] * 24, 1440.0) for i in range(7)]
    rep = PlaytimeReport(days, total=10080.0, prev_total=500.0, games=600, avg_per_day=1440, avg_per_game=17, longest_session=6000.0,
                         longest_session_day=days[0].date)
    return {"recent": render.render_recent(name, ms, match_summary(ms), assets, NOW, **head), "season": render.render_season(s, chars, assets, "Season22"),
            "characters": render.render_characters(name, chars, assets, 1985, **head),
            "duo": render.render_duo(name, [DuoRow("같이한사람의아주긴닉네임" * 2, 130, 7 / 13, 11.46)] * 12, 1985, assets, (35, 0), **head),
            "playtime": render.render_playtime(name, rep, assets, (35, 0), **head)}


@pytest.mark.parametrize("assets", [WithArt(), Assets(), Assets(False)])
def test_no_card_is_bigger_than_the_box_discord_shows_or_has_text_too_small_to_read(assets, monkeypatch):
    small = []
    write = cardkit.Canvas._write
    monkeypatch.setattr(cardkit.Canvas, "_write", lambda self, xy, s, size, *a: (small.append((s, size)) if size < cardkit.MIN_TEXT else None, write(self, xy, s, size, *a))[1])
    for name, data in full_cards(assets).items():
        w, h = size(data)
        assert w <= cardkit.WIDTH and h <= cardkit.HEIGHT, name
    assert not small


def test_the_big_picture_of_the_skin_that_was_played_is_used_where_there_is_one():
    asked = []

    class Skins(WithArt):
        def art(self, cid, skin=0):
            asked.append((cid, skin))
            return super().art(cid, skin)

        def portrait(self, cid, skin=0):
            raise AssertionError("the small portrait is only for characters without a big picture")

    ms = [parse_match(raw(1, 6, 22, 5, 34, 51216, 11) | {"skinCode": 1035002})]
    assert ms[0].skin_code == 1035002
    render.render_recent("좝살떡", ms, match_summary(ms), Skins(), NOW)
    assert set(asked) == {(35, 1035002)}


def test_a_remark_about_one_game_gets_just_that_game():
    ms = _games([2, 7, 2])
    one = size(render.render_recent("x", ms, match_summary(ms), Assets(), NOW, limit=1, compact=True))
    page = size(render.render_recent("x", ms, match_summary(ms), Assets(), NOW))
    assert one[0] < page[0] and one[1] < page[1] / 3
