"""Stat cards for every game (ER look, with the game's own pictures): the card drawing, LoL / Overwatch / VALORANT / MapleStory
data parsing, and what a friend gets when a source works or does not. No network."""
import io
import itertools
import json

import pytest
from PIL import Image

from bot.er.news import NewsError
from bot.games import cardkit, cards, gameprofiles as gp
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
    amounts = (([("이름", long)] * 8, None, []), ([("이름", "1")] * 3, (87, 74), [cards.Badge(long, long, pic)] * 4), ([], None, []))
    for n, (art, icon), (stats, record, badges) in itertools.product((0, 1, 5, 6, 8, 14), ((pic, None), (None, pic), (None, None)), amounts):
        game = next(games)
        rows = [cards.Row(long, long, 0.5, "1,234시간", icon, art, record=(3, 4) if i % 2 else None) for i in range(n)]
        img = png_ok(cards.render_card(game, long, long, long, icon, stats, rows, long, long, max_rows=14, art=art, wide=art, record=record, badges=badges))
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


# ------------------------------------------------------------------------------------------------------------ Overwatch
OW_PAGE = (
    '<h1 class="Profile-player--name">Mino</h1><h2 class="Profile-player--title">데이터 브로커</h2>'
    '<div class="mouseKeyboard-view Profile-playerSummary--rankWrapper is-active">'
    '<div class="Profile-playerSummary--roleWrapper "><div class="Profile-playerSummary--role"><img src="https://x/icons/role/support.abc.svg#icon"></div>'
    '<div class="Profile-playerSummary--rankImageWrapper"><img src="https://x/icons/rank/Rank_SilverTier.abc.png"><img src="https://x/icons/rank/TierDivision_4.abc.png"></div></div>'
    '<div class="Profile-playerSummary--roleWrapper "><div class="Profile-playerSummary--role"><img src="https://x/icons/role/tank.abc.svg#icon"></div>'
    '<div class="Profile-playerSummary--rankImageWrapper"><img src="https://x/icons/rank/Rank_GoldTier.abc.png"><img src="https://x/icons/rank/TierDivision_2.abc.png"></div></div></div>'
    '<div class="controller-view Profile-playerSummary--rankWrapper"></div>'
    '<div class="Profile-heroSummary--view quickPlay-view is-active">'
    '<div class="Profile-progressBar"><img class="Profile-progressBar--icon" src="https://x/qp1.png"><div class="Profile-progressBar-title">라인하르트</div><div class="Profile-progressBar-description">371:15:48</div></div>'
    '<div class="Profile-progressBar"><img class="Profile-progressBar--icon" src="https://x/qp2.png"><div class="Profile-progressBar-title">자리야</div><div class="Profile-progressBar-description">226:35:09</div></div></div>'
    '<div class="Profile-heroSummary--view competitive-view">'
    '<div class="Profile-progressBar"><img class="Profile-progressBar--icon" src="https://x/c1.png"><div class="Profile-progressBar-title">아나</div><div class="Profile-progressBar-description">12:00:01</div></div>'
    '<div class="Profile-progressBar"><img class="Profile-progressBar--icon" src="https://x/c2.png"><div class="Profile-progressBar-title">루시우</div><div class="Profile-progressBar-description">1,234</div></div></div>'
    '<blz-section class="stats quickPlay-view is-active"><p class="name">플레이 시간</p><p class="value">900:00:00</p><p class="name">치른 게임</p><p class="value">100</p>'
    '<p class="name">승리한 게임</p><p class="value">60</p><p class="name">패배한 게임</p><p class="value">40</p></blz-section>'
    '<blz-section class="stats competitive-view" data-x="1"><div class="stat-item"><p class="name">플레이 시간</p><p class="value">50:30:00</p></div>'
    '<div class="stat-item"><p class="name">치른 게임</p><p class="value">200</p></div><div class="stat-item"><p class="name">승리한 게임</p><p class="value">110</p></div>'
    '<div class="stat-item"><p class="name">패배한 게임</p><p class="value">90</p></div></blz-section>')


def test_parse_overwatch_competitive_then_quick_play():
    p = gp.parse_overwatch(OW_PAGE)
    assert (p.name, p.title) == ("Mino", "데이터 브로커")
    assert p.ranks == [("support", "Silver", "4"), ("tank", "Gold", "2")] and p.rank_icon.endswith("Rank_SilverTier.abc.png")
    assert (p.mode, p.games, p.wins, p.losses, p.hours) == ("경쟁전", 200, 110, 90, 50)
    assert p.heroes == [("아나", 12)] and p.hero_icons == ["https://x/c1.png"]
    qp = gp.parse_overwatch(OW_PAGE.replace('<p class="value">200</p>', '<p class="value">0</p>'))           # no competitive games: quick play
    assert (qp.mode, qp.games, qp.hours) == ("빠른 대전", 100, 900)
    png_ok(gp.card_overwatch(p))
    png_ok(gp.card_overwatch(gp.OwProfile(name="empty")))
    with pytest.raises(ProfileError):
        gp.parse_overwatch("<html>no profile</html>")


def no_namecard(url):
    """The name card is asked for beside the profile page; a test about the page itself does without it."""
    if "overfast" in url:
        raise NewsError(f"{url}: HTTP Error 404: Not Found")


def test_fetch_overwatch_errors():
    seen = []

    def get(url, headers=None):
        no_namecard(url)
        seen.append(url)
        if "Private" in url:
            raise NewsError(f"{url}: HTTP Error 404: Not Found")
        return OW_PAGE

    assert gp.fetch_overwatch("Mino#31848", get).name == "Mino" and seen[0] == "https://overwatch.blizzard.com/ko-kr/career/Mino-31848/"
    for bad in ("Mino", "Mino#", "#123", "Mino#abc"):
        with pytest.raises(ProfileError) as e:
            gp.fetch_overwatch(bad, get)
        assert e.value.kind == "bad_account"
    with pytest.raises(ProfileError) as e:
        gp.fetch_overwatch("Private#1", get)
    assert e.value.kind == "not_found"


def test_overwatch_uses_the_players_own_pictures_and_does_without_them(monkeypatch):
    page = OW_PAGE.replace('<h1 class', '<img class="Profile-player--portrait" src="https://x/me.png"><h1 class', 1)

    def get(url, headers=None):
        return json.dumps({"username": "Mino", "namecard": "https://x/namecard.png"}) if "overfast" in url else page

    p = gp.fetch_overwatch("Mino#31848", get)
    assert (p.avatar, p.namecard) == ("https://x/me.png", "https://x/namecard.png")
    assert [u.rsplit("/", 1)[1] for u in p.rank_icons] == ["Rank_SilverTier.abc.png", "Rank_GoldTier.abc.png"]   # one badge per role
    asked = []
    monkeypatch.setattr(cards, "fetch_icons", lambda urls, get=None: asked.append(urls) or [tiny_icon() if u else None for u in urls])
    png_ok(gp.card_overwatch(p))
    assert asked == [["https://x/me.png", "https://x/namecard.png", *p.rank_icons, "https://x/c1.png"]]
    for broken in ("<html>", "{}", '{"namecard": null}'):
        gp._cache._data.clear()
        q = gp.fetch_overwatch("Mino#31848", lambda url, headers=None: broken if "overfast" in url else page)
        assert q.name == "Mino" and q.namecard == ""                               # the card is only decoration
        png_ok(gp.card_overwatch(q))


# ------------------------------------------------------------------------------------------------------------- VALORANT
VAL = {"status": 200, "data": {"account": {"name": "Hide on bush", "tag": "KR1"}, "peak": {"tier": {"name": "Ascendant 1"}},
                                "current": {"tier": {"name": "Diamond 1"}, "rr": 38},
                                "seasonal": [{"season": {"short": "e8a1"}, "wins": 30, "games": 50, "end_tier": {"name": "Platinum 3"}},
                                             {"season": {"short": "e8a2"}, "wins": 22, "games": 42, "end_tier": {"name": "Diamond 1"}}, {"games": 0}, "junk"]}}


def test_parse_valorant_and_card():
    p = gp.parse_valorant(VAL)
    assert (p.name, p.tier, p.rr, p.peak) == ("Hide on bush#KR1", "Diamond 1", 38, "Ascendant 1") and len(p.seasons) == 2
    png_ok(gp.card_valorant(p, lambda url, headers=None: json.dumps({"data": [{"tiers": [{"tierName": "DIAMOND 1", "smallIcon": "https://x/d1.png"}]}]})))
    png_ok(gp.card_valorant(p, lambda url, headers=None: (_ for _ in ()).throw(NewsError("down"))))      # no tier icons: still a card
    for bad in (None, {}, {"data": {}}, {"data": []}):
        with pytest.raises(ProfileError):
            gp.parse_valorant(bad)


def test_valorant_shows_the_player_card_they_wear(monkeypatch):
    card = "9fb348bc-41a0-91ad-8a3e-818035c4e561"

    def get(url, headers=None):
        assert headers == {"Authorization": "KEY"}
        return json.dumps({"data": {"card": card}} if "/v2/account/" in url else VAL)

    p = gp.fetch_valorant("Foo#KR1", "KEY", get)
    assert p.card == card
    asked = []
    monkeypatch.setattr(cards, "fetch_icons", lambda urls, get=None: asked.extend(urls) or [tiny_icon() if u else None for u in urls])
    png_ok(gp.card_valorant(p, lambda url, headers=None: (_ for _ in ()).throw(NewsError("down"))))
    assert f"https://media.valorant-api.com/playercards/{card}/wideart.png" in asked
    for body in ("<html>", json.dumps({"data": {}}), json.dumps({"data": {"card": "../../etc"}})):       # gone or strange: no card, no error
        gp._cache._data.clear()
        assert gp.fetch_valorant("Foo#KR1", "KEY", lambda url, headers=None: body if "/v2/account/" in url else json.dumps(VAL)).card == ""


def test_fetch_valorant_key_regions_and_errors():
    calls = []

    def get(url, headers=None):
        calls.append((url, headers))
        if "/kr/" in url and "Wrong" in url:
            raise NewsError(f"{url}: HTTP Error 404: Not Found")
        if "Bad" in url:
            raise NewsError(f"{url}: HTTP Error 401: Unauthorized")
        if "Rate" in url:
            raise NewsError(f"{url}: HTTP Error 429")
        if "NotJson" in url:
            return "<html>"
        return json.dumps(VAL)

    with pytest.raises(ProfileError) as e:
        gp.fetch_valorant("Foo#KR1", "", get)
    assert e.value.kind == "no_key" and not calls                                  # no key: nothing is sent
    assert gp.fetch_valorant("Foo#KR1", "KEY", get).tier == "Diamond 1"
    assert calls[0][1] == {"Authorization": "KEY"} and "/v3/mmr/kr/pc/Foo/KR1" in calls[0][0]
    assert gp.fetch_valorant("Wrong#KR1", "KEY", get).tier == "Diamond 1" and any("/ap/pc/Wrong/KR1" in c[0] for c in calls)   # then the other region
    for acct, kind in (("Bad#1", "denied"), ("Rate#1", "unavailable"), ("NotJson#1", "not_found")):
        with pytest.raises(ProfileError) as e:
            gp.fetch_valorant(acct, "KEY", get)
        assert e.value.kind == kind, acct


# --------------------------------------------------------------------------------------------------------------- show()
def test_show_gives_a_picture_when_there_is_data_and_text_with_a_link_when_not(monkeypatch):
    monkeypatch.setattr(gp, "fetch_lol", lambda acct, get=None: gp.parse_lol(DESC))
    monkeypatch.setattr(gp, "card_lol", lambda p, get=None: b"\x89PNGlol")
    lines, files = gp.show("민호", "lol", "Hide on bush#KR1")
    assert lines == ["민호 롤: Hide on bush#KR1"] and files == [("lol.png", b"\x89PNGlol")]        # a picture, not a bare link
    # a Riot ID is both LoL and VALORANT: without a key only LoL is drawn, with one both
    assert [n for n, _ in gp.show("민호", "riot", "A#KR1")[1]] == ["lol.png"]
    def fake_val(acct, key, get=None):
        if not key:
            raise ProfileError("no_key")
        return gp.parse_valorant(VAL)
    monkeypatch.setattr(gp, "fetch_valorant", fake_val)
    monkeypatch.setattr(gp, "card_valorant", lambda p, get=None: b"\x89PNGval")
    assert [n for n, _ in gp.show("민호", "riot", "A#KR1", "KEY")[1]] == ["lol.png", "valorant.png"]
    assert gp.show("민호", "valorant", "A#KR1", "KEY")[1] == [("valorant.png", b"\x89PNGval")]
    # nothing to draw: the old text with the link and one line why
    monkeypatch.setattr(gp, "fetch_lol", lambda acct, get=None: (_ for _ in ()).throw(ProfileError("not_found")))
    lines, files = gp.show("민호", "lol", "Nobody#KR1", get=lambda url, headers=None: "")
    assert files == [] and "전적이 안 나옴" in lines[0] and "민호 롤: Nobody#KR1" in lines[1] and "op.gg" in lines[1]
    # VALORANT with no key yet
    lines, files = gp.show("민호", "valorant", "A#KR1")
    assert files == [] and lines[0] == "발로 전적 이미지는 아직 준비 중임" and "tracker.gg" in lines[1]
    # an unexpected crash is still an answer
    monkeypatch.setattr(gp, "fetch_lol", lambda acct, get=None: (_ for _ in ()).throw(RuntimeError("boom")))
    lines, files = gp.show("민호", "lol", "A#KR1", get=lambda url, headers=None: "")
    assert files == [] and "안 열림" in lines[0]


def test_show_maple_and_overwatch_and_games_without_data(monkeypatch):
    row = ('<tr><td>2938</td><td>-44</td><td><img src="https://avatar.maplestory.nexon.com/CharacterEx/180/AAA.png"></td>'
           '<td>데스녀</td><td>아델</td><td>Lv.298</td></tr>')
    page = f"<table>{row}</table>"
    lines, files = gp.show("민호", "maple", "데스녀", get=lambda url, headers=None: page)
    assert lines == ["민호 메이플: 데스녀"] and files[0][0] == "maple.png" and png_ok(files[0][1])
    lines, files = gp.show("민호", "maple", "없는닉", get=lambda url, headers=None: page)
    assert files == [] and "전적이 안 나옴" in lines[0]
    lines, files = gp.show("민호", "overwatch", "Mino#31848", get=lambda url, headers=None: OW_PAGE)
    assert lines == ["민호 옵치: Mino#31848"] and files[0][0] == "overwatch.png"
    lines, files = gp.show("민호", "overwatch", "Mino", get=lambda url, headers=None: OW_PAGE)
    assert files == [] and lines[0].startswith("배틀태그는")
    lines, files = gp.show("민호", "warframe", "Tenno7")                                           # a nickname only: no pictures to draw
    assert files == [] and lines == ["민호 워프레임: Tenno7"]


def test_a_timeout_is_retried_once_and_other_errors_are_not():
    calls = []

    def flaky(url, headers=None):
        no_namecard(url)
        calls.append(url)
        if len(calls) == 1:
            raise NewsError(f"{url}: <urlopen error timed out>")
        return OW_PAGE

    assert gp.fetch_overwatch("Mino#31848", flaky).name == "Mino" and len(calls) == 2
    calls.clear()

    def down(url, headers=None):
        no_namecard(url)
        calls.append(url)
        raise NewsError(f"{url}: timed out")

    with pytest.raises(ProfileError) as e:
        gp.fetch_overwatch("Other#1", down)
    assert e.value.kind == "unavailable" and len(calls) == 2                       # one retry, then it says so
    calls.clear()

    def gone(url, headers=None):
        no_namecard(url)
        calls.append(url)
        raise NewsError(f"{url}: HTTP Error 404: Not Found")

    with pytest.raises(ProfileError):
        gp.fetch_overwatch("Gone#1", gone)
    assert len(calls) == 1                                                         # a 404 is final
    lines, files = gp.show("민호", "overwatch", "Down#1", get=down)
    assert files == [] and lines[0] == "전적 사이트가 지금 안 열림. 나중에 다시 물어보셈"
