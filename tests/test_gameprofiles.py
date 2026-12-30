"""The stat card of the games without a page of their own, op.gg's summary, and what a friend gets when a source works or does
not. (test_records.py has the LoL, VALORANT and Overwatch pages.) No network."""
import io
import itertools
import json

import pytest
from PIL import Image

from bot.er.news import NewsError
from bot.games import accounts, cardkit, cards, gameprofiles as gp, lol, overwatch, valorant
from bot.games.common import Cache
from bot.games.wfprofile import ProfileError


REAL_FETCH_ICONS = cards.fetch_icons   # the fixture below replaces it for the other tests


def png_ok(data: bytes) -> Image.Image:
    img = Image.open(io.BytesIO(data))
    assert img.format == "PNG" and img.width >= 600 and img.height >= 100
    return img


def tiny_icon(color=(200, 30, 30, 255)) -> bytes:
    out = io.BytesIO()
    Image.new("RGBA", (40, 40), color).save(out, "PNG")
    return out.getvalue()


@pytest.fixture(autouse=True)
def fresh_caches(monkeypatch):
    monkeypatch.setattr(gp, "_cache", Cache())
    monkeypatch.setattr(accounts, "_cache", Cache())
    monkeypatch.setattr(cards, "_icons", Cache())
    # no real downloads of pictures in tests: every icon URL gives a small square
    monkeypatch.setattr(cards, "http_bytes", lambda url: tiny_icon())
    monkeypatch.setattr(cards, "fetch_icons", lambda urls, get=None: REAL_FETCH_ICONS(urls, lambda u: tiny_icon()))


# ------------------------------------------------------------------------------------------------------------------ cards
def test_card_draws_with_and_without_pictures_and_long_text():
    rows = [cards.Row("아주 긴 이름" * 8, "하나 둘 셋 " * 20, 0.5, "승률 50%", tiny_icon()), cards.Row("그림 없음", "", None), cards.Row("바 없음", "sub", 0.0, "0%")]
    full = png_ok(cards.render_card("lol", "닉" * 60, "부제", "그랜드마스터 · 1,506 LP", tiny_icon(), [("a", "1"), ("b", "x" * 80)] + [("c", "3")] * 6, rows, "푸터 " * 40, "제목"))
    bare = png_ok(cards.render_card("unknown-game", "x", stats=[], rows=[]))
    assert full.height > bare.height
    for game in cards.ACCENTS:
        png_ok(cards.render_card(game, "t", "s", "h", None, [("l", "v")], [], ""))


def test_no_card_outgrows_the_box_discord_shows_or_has_text_too_small_to_read(monkeypatch):
    small = []
    write = cardkit.Canvas._write
    monkeypatch.setattr(cardkit.Canvas, "_write", lambda self, xy, s, size, *a: (small.append((s, size)) if size < cardkit.MIN_TEXT else None, write(self, xy, s, size, *a))[1])
    monkeypatch.setattr(cardkit, "S", 1)                                            # rougher edges, the same layout, much quicker
    long, pic, games = "아주 긴 이름 " * 8, tiny_icon(), itertools.cycle([*cards.ACCENTS, "unknown-game"])
    amounts = (([("이름", long)] * 8, None), ([("이름", "1")] * 3, (87, 74)), ([], None))
    for n, (art, icon), (stats, record) in itertools.product((0, 1, 5, 6, 8, 14), ((pic, None), (None, pic), (None, None)), amounts):
        game = next(games)
        rows = [cards.Row(long, long, 0.5, "1,234시간", icon, art, record=(3, 4) if i % 2 else None) for i in range(n)]
        img = png_ok(cards.render_card(game, long, long, long, icon, stats, rows, long, long, max_rows=14, art=art, record=record))
        assert img.width <= cardkit.WIDTH and img.height <= cardkit.HEIGHT, (game, n, len(stats), record)
    assert not small


def test_wins_and_losses_are_said_in_the_facts_too():
    cards.take_facts()
    cards.render_card("lol", "t", stats=[("LP", "47")], rows=[cards.Row("Yone", "43게임 · 24승 19패", 0.56, "56%", record=(24, 19))], record=(87, 74))
    facts = " ".join(cards.take_facts())
    assert "승률: 54% (87승 74패)" in facts and "Yone 56% 43게임 · 24승 19패" in facts


def test_card_emblem_with_wide_margin_is_trimmed_and_bad_bytes_are_ignored():
    big = Image.new("RGBA", (200, 200), (0, 0, 0, 0))
    big.paste(Image.new("RGBA", (40, 40), (255, 0, 0, 255)), (80, 80))
    out = io.BytesIO()
    big.save(out, "PNG")
    assert cardkit.trim(cardkit.open_image(out.getvalue())).size == (40, 40)
    assert cardkit.open_image(b"not an image") is None and cardkit.open_image(None) is None
    png_ok(cards.render_card("lol", "t", header_icon=b"garbage", rows=[cards.Row("a", icon=b"garbage")]))   # a broken picture is a plain circle


def test_fetch_icons_order_cache_and_failures():
    calls = []

    def get(url):
        calls.append(url)
        if "bad" in url:
            raise NewsError("boom")
        return b"x" + url.encode()

    real = REAL_FETCH_ICONS
    urls = ["https://a/1", None, "https://bad/2", "https://a/1"]
    assert real(urls, get) == [b"xhttps://a/1", None, None, b"xhttps://a/1"]
    assert real(["https://a/1"], get) == [b"xhttps://a/1"] and calls.count("https://a/1") <= 2   # kept for a day
    assert real([], get) == []


# ------------------------------------------------------------------------------------------------------------------- LoL
DESC = ("Hide on bush#KR1 / Grandmaster 1,506 LP / 448Win 371Lose Win rate 55% / Yone - 31Win 32Lose Win rate 49%, "
        "Aurora - 33Win 23Lose Win rate 59%, Kai&#x27;Sa - 10Win 5Lose Win rate 67%")


def test_parse_lol_ranked_unranked_and_junk():
    p = gp.parse_lol(DESC)
    assert (p.name, p.tier, p.lp, p.wins, p.losses) == ("Hide on bush#KR1", "Grandmaster", 1506, 448, 371)
    assert p.champs == [("Yone", 31, 32), ("Aurora", 33, 23), ("Kai'Sa", 10, 5)]
    u = gp.parse_lol("Foo#KR1 / Unranked / Ahri - 3Win 2Lose Win rate 60%")
    assert u.tier == "Unranked" and u.champs == [("Ahri", 3, 2)] and u.wins is None
    d = gp.parse_lol("Foo#KR1 / Diamond 2 75 LP / 10Win 5Lose Win rate 67%")
    assert (d.tier, d.lp, d.wins) == ("Diamond 2", 75, 10)
    for bad in ("", " / ", "Foo#KR1"):
        with pytest.raises(ProfileError):
            gp.parse_lol(bad)


def lol_page(desc=DESC):
    return f'<html><head><meta name="description" content="{desc}"/></head></html>'


def test_fetch_lol_and_card():
    seen = []

    def get(url, headers=None):
        seen.append(url)
        if "versions.json" in url:
            return json.dumps(["16.1.1"])
        if "champion.json" in url:
            return json.dumps({"data": {"Yone": {"name": "Yone", "id": "Yone"}, "Kaisa": {"name": "Kai'Sa", "id": "Kaisa"}}})
        if "NoSuch" in url:
            raise NewsError(f"{url}: HTTP Error 404: Not Found")
        if "Down" in url:
            raise NewsError(f"{url}: timed out")
        return lol_page()

    p = gp.fetch_lol("Hide on bush#KR1", get)
    assert seen[0].endswith("/Hide%20on%20bush-KR1") and p.champs[0][0] == "Yone"
    assert gp.fetch_lol("Foo", get).name == "Hide on bush#KR1" and seen[-1].endswith("/Foo-KR1")          # no tag: KR1
    png_ok(gp.card_lol(p, get))
    assert gp.champion_art_urls(["Yone", "Kai'Sa", "Nobody"], get) == [
        "https://ddragon.leagueoflegends.com/cdn/img/champion/tiles/Yone_0.jpg", "https://ddragon.leagueoflegends.com/cdn/img/champion/tiles/Kaisa_0.jpg", None]
    for acct, kind in (("NoSuch#KR1", "not_found"), ("Down#KR1", "unavailable")):
        with pytest.raises(ProfileError) as e:
            gp.fetch_lol(acct, get)
        assert e.value.kind == kind
    with pytest.raises(ProfileError):
        gp.fetch_lol("Nometa#KR1", lambda url, headers=None: "<html></html>")
    # the picture source being down only costs the pictures
    png_ok(gp.card_lol(p, lambda url, headers=None: (_ for _ in ()).throw(NewsError("down"))))
    assert gp.tier_emblem_url("Grandmaster").endswith("emblem-grandmaster.png") and gp.tier_emblem_url("Unranked") is None and gp.tier_emblem_url("") is None


# --------------------------------------------------------------------------------------------------------------- show()
MAPLE_ROW = ('<table><tr><td>2,938</td><td>-44</td><td><img src="https://avatar.maplestory.nexon.com/CharacterEx/180/AAA.png"></td>'
             '<td>데스녀</td><td>아델</td><td>Lv.298</td></tr></table>')


def fails(kind):
    def fetch(*a, **k):
        raise ProfileError(kind)
    return fetch


def test_show_gives_a_picture_when_there_is_data_and_text_with_a_link_when_not(monkeypatch):
    monkeypatch.setattr(gp, "fetch_lol", lambda acct, get=None: gp.parse_lol(DESC))
    monkeypatch.setattr(gp, "card_lol", lambda p, get=None: b"opgg")
    lines, files = gp.show("민호", "lol", "Hide on bush#KR1")
    assert lines == [] and files == [("lol.png", b"opgg")]               # no Riot key: op.gg's few numbers
    monkeypatch.setattr(valorant, "fetch", lambda name, tag, key, get=None: (name, tag, key) if key else fails("no_key")())
    monkeypatch.setattr(valorant, "card", lambda p, get=None: b"val:" + "/".join(p).encode())
    # a Riot ID is both LoL and VALORANT: without a key only LoL is drawn, with one both
    assert [n for n, _ in gp.show("민호", "riot", "A#KR1")[1]] == ["lol.png"]
    assert gp.show("민호", "riot", "A#KR1", "KEY")[1] == [("lol.png", b"opgg"), ("valorant.png", b"val:A/KR1/KEY")]
    assert gp.show("민호", "valorant", "A", "KEY")[1] == [("valorant.png", b"val:A/KR1/KEY")]
    # nothing to draw: the old text with the link and one line why
    monkeypatch.setattr(gp, "fetch_lol", fails("not_found"))
    lines, files = gp.show("민호", "lol", "Nobody#KR1", get=lambda url, headers=None: "")
    assert files == [] and "전적이 안 나옴" in lines[0] and "민호 롤: Nobody#KR1" in lines[1] and "op.gg" in lines[1]
    lines, files = gp.show("민호", "valorant", "A#KR1")
    assert files == [] and lines[0] == "발로 전적 이미지는 아직 준비 중임" and "tracker.gg" in lines[1]
    # an unexpected crash is still an answer
    monkeypatch.setattr(gp, "fetch_lol", lambda acct, get=None: 1 / 0)
    lines, files = gp.show("민호", "lol", "A#KR1", get=lambda url, headers=None: "")
    assert files == [] and "안 열림" in lines[0]


def test_lol_comes_from_riot_and_from_op_gg_only_while_riot_does_not_answer(monkeypatch):
    monkeypatch.setattr(gp, "fetch_lol", lambda acct, get=None: None)
    monkeypatch.setattr(gp, "card_lol", lambda p, get=None: b"opgg")
    monkeypatch.setattr(lol, "card", lambda p, get=None: b"riot:" + p.encode())
    monkeypatch.setattr(lol, "fetch", lambda name, tag, key, get=None: f"{name}/{tag}/{key}")
    assert gp.show("민호", "lol", "Foo#KR1", riot_key="R")[1] == [("lol.png", b"riot:Foo/KR1/R")]
    for kind in ("denied", "rate", "unavailable"):
        monkeypatch.setattr(lol, "fetch", fails(kind))
        assert gp.show("민호", "lol", "Foo#KR1", riot_key="R")[1] == [("lol.png", b"opgg")], kind
    monkeypatch.setattr(lol, "fetch", fails("not_found"))                                          # Riot knows who exists: no second guess
    lines, files = gp.show("민호", "lol", "Foo#KR1", riot_key="R")
    assert files == [] and "전적이 안 나옴" in lines[0]


def test_overwatch_failures_say_what_to_do(monkeypatch):
    monkeypatch.setattr(overwatch, "card", lambda p, get=None: b"ow")
    monkeypatch.setattr(overwatch, "fetch", lambda account, get=None: account)
    assert gp.show("민호", "overwatch", "Foo#1234")[1] == [("overwatch.png", b"ow")]
    for kind, said in (("hidden", "프로필을 공개로"), ("rate", "몰림"), ("unavailable", "안 열림"), ("bad_account", "이름#숫자")):
        monkeypatch.setattr(overwatch, "fetch", fails(kind))
        lines, files = gp.show("민호", "overwatch", "Foo#1234")
        assert files == [] and said in lines[0], kind


def test_maple_without_a_key_is_what_the_official_ranking_says():
    cards.take_facts()
    lines, files = gp.show("민호", "maple", "데스녀", get=lambda url, headers=None: MAPLE_ROW)
    assert lines == [] and files[0][0] == "maple.png" and png_ok(files[0][1])
    facts = " ".join(cards.take_facts())
    assert "Lv.298" in facts and "월드 랭킹 2,938위" in facts
    lines, files = gp.show("민호", "maple", "없는닉", get=lambda url, headers=None: MAPLE_ROW)
    assert files == [] and "전적이 안 나옴" in lines[0]


def test_games_without_data_are_just_told():
    lines, files = gp.show("민호", "warframe", "Tenno7")                                           # a nickname only: no pictures to draw
    assert files == [] and lines == ["민호 워프레임: Tenno7"]


def test_a_timeout_on_op_gg_is_retried_once_and_other_errors_are_not():
    calls = []

    def flaky(url, headers=None):
        calls.append(url)
        if len(calls) == 1:
            raise NewsError(f"{url}: <urlopen error timed out>")
        return lol_page()

    assert gp.fetch_lol("Foo#KR1", flaky).name == "Hide on bush#KR1" and len(calls) == 2
    for error, times in (("timed out", 2), ("HTTP Error 404: Not Found", 1)):
        calls.clear()

        def down(url, headers=None):
            calls.append(url)
            raise NewsError(f"{url}: {error}")
        with pytest.raises(ProfileError):
            gp.fetch_lol(f"Other{times}#KR1", down)
        assert len(calls) == times


# ------------------------------------------------------------------------------------------------ an account without a rank
def season_page(*champs, desc="달토끼#KR2 / Lv. 310"):
    """op.gg's page of somebody without a rank: the summary only has the level, the season's games are in the data of the page."""
    stats = [{"is_all_champions": i == 0, "name": n, "key": "$undefined", "play": w + l, "win": w, "lose": l} for i, (n, w, l) in enumerate(champs)]
    data = '6e:["$","$L8c",null,{"initialQueue":"RANKED","initialChampionStats":' + json.dumps(stats) + ',"x":1}]\n'
    cut = len(data) // 2                                                                   # it comes in pieces, cut anywhere
    return lol_page(desc) + "".join(f"<script>self.__next_f.push([1,{json.dumps(part)}])</script>" for part in (data[:cut], data[cut:]))


def test_an_account_without_a_rank_is_shown_with_its_level_and_games():
    page = season_page(("1", 1, 2), ("Thresh", 1, 1), ("Vel'Koz", 0, 1))
    p = gp.fetch_lol("달토끼#KR2", lambda url, headers=None: page)
    assert (p.name, p.tier, p.level, p.wins, p.losses) == ("달토끼#KR2", "Unranked", 310, 1, 2)
    assert p.champs == [("Thresh", 1, 1), ("Vel'Koz", 0, 1)]
    png_ok(gp.card_lol(p, lambda url, headers=None: (_ for _ in ()).throw(NewsError("down"))))


@pytest.mark.parametrize("page", [lol_page("별토끼#KR3 / Lv. 41"), season_page(desc="별토끼#KR3 / Lv. 41"),
                                  lol_page("별토끼#KR3 / Lv. 41") + '<script>self.__next_f.push([1,"\\"initialChampionStats\\":[{\\"name\\":"])</script>'])
def test_a_level_alone_is_an_account_too(page):
    gp._cache._data.clear()
    p = gp.fetch_lol("별토끼#KR3", lambda url, headers=None: page)
    assert (p.tier, p.level, p.wins, p.champs) == ("Unranked", 41, None, [])
    png_ok(gp.card_lol(p, lambda url, headers=None: (_ for _ in ()).throw(NewsError("down"))))


def test_a_nickname_without_its_tag_is_told_what_is_missing(monkeypatch):
    monkeypatch.setattr(gp, "fetch_lol", fails("not_found"))
    monkeypatch.setattr(valorant, "fetch", fails("not_found"))
    for game in ("lol", "valorant"):
        assert gp.show("민호", game, "달토끼", "KEY")[0][0] == gp.ERRORS["no_tag"], game
        assert gp.show("민호", game, "달토끼#KR9", "KEY")[0][0] == gp.ERRORS["not_found"], game
