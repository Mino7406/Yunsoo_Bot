"""Nexon Open API characters: parsing, the card, the fallbacks (fake responses, no network)."""
import io
import json

import pytest
from PIL import Image

from bot.games import cardkit, cards, gameprofiles, maplecard, maplechar
from bot.games.wfprofile import ProfileError
from tests.stage import server_says

BASIC = {"character_name": "정기검진", "world_name": "오로라", "character_class": "라라", "character_level": 284, "character_exp_rate": "64.424",
         "character_guild_name": None, "character_image": None}
STAT = {"final_stat": [{"stat_name": "전투력", "stat_value": "65122157"}, {"stat_name": "보스 몬스터 데미지", "stat_value": "412.00"},
                       {"stat_name": "스타포스", "stat_value": "291"}, {"stat_name": "INT", "stat_value": "46884"}]}
ITEMS = {"item_equipment": [{"item_equipment_slot": "무기", "item_name": "제네시스 완드", "item_icon": None, "starforce": "22",
                             "potential_option_grade": "레전드리", "additional_potential_option_grade": "유니크"},
                            {"item_equipment_slot": "훈장", "item_name": "훈장", "item_icon": None, "starforce": "0", "potential_option_grade": None}]}
REPLIES = {"character/basic": BASIC, "character/stat": STAT, "character/popularity": {"popularity": 67}, "character/dojang": {"dojang_best_floor": 0},
           "character/ability": {"ability_info": [{"ability_grade": "레전드리", "ability_value": "패시브 스킬 레벨이 1 증가"}]},
           "character/item-equipment": ITEMS, "character/set-effect": {"set_effect": [{"set_name": "여명의 보스 세트", "total_set_count": 4}]},
           "character/hexamatrix": {"character_hexa_core_equipment": [{"hexa_core_name": "정기 뿌리기 VI", "hexa_core_type": "마스터리 코어", "hexa_core_level": 9}]},
           "user/union": {"union_level": 9019}}


def fake_get(url, headers=None):
    if "/maplestory/v1/" not in url:
        return "<html></html>"                                      # the official ranking page: nobody on it
    assert headers and headers["x-nxopen-api-key"] == "K"
    path = url.split("/maplestory/v1/")[1].split("?")[0]
    if path == "id":
        if "nobody" in url or "%EC%97%86%EC%9D%8C" in url:
            raise RuntimeError("HTTP Error 400: Bad Request")
        return json.dumps({"ocid": "abc"})
    return json.dumps(REPLIES[path])


def setup_function(_):
    maplechar._cache._data.clear()
    maplechar._looks._data.clear()


def test_combat_power_reads_like_a_korean_player_says_it():
    assert maplechar.kr_num(65122157) == "6,512만" and maplechar.kr_num(123456789) == "1억 2,345만" and maplechar.kr_num(9000) == "9,000"


def test_a_character_becomes_one_card(monkeypatch):
    monkeypatch.setattr(cards, "fetch_icons", lambda urls, get=None: [None] * len(urls))
    cards.take_facts()
    img = Image.open(io.BytesIO(maplechar.card_for("정기검진", "K", "1위", fake_get)))
    assert img.format == "PNG" and img.size == (1120, 712)                                # all of what Discord shows without a click
    facts = " ".join(cards.take_facts())
    assert "전투력 6,512만" in facts and "월드 랭킹 1위" in facts and "제네시스 완드" in facts


def test_the_card_shows_the_numbers_of_the_game():
    v = maplechar.view(maplechar.fetch("정기검진", "K", fake_get), "2,938위")
    assert (v["name"], v["world"], v["job"], v["power"]) == ("정기검진", "오로라", "라라", "6,512만")
    assert v["stats"][0] == ("INT", "46,884") and ("보스 데미지", "412%") in v["stats"]             # the main stat is the biggest one
    assert v["gear"]["무기"]["stars"] == 22 and v["gear"]["무기"]["grade"] == "레전드리" and v["cores"][0]["level"] == 9
    assert dict(v["records"]) == {"월드 랭킹": "2,938위", "유니온": "Lv.9,019", "무릉도장": "기록 없음", "인기도": "67"}


def test_no_text_on_the_maple_cards_is_too_small_to_read(monkeypatch):
    small, write = [], cardkit.Canvas._write
    monkeypatch.setattr(cardkit.Canvas, "_write", lambda self, xy, s, size, *a: (small.append((s, size)) if size < cardkit.MIN_TEXT else None, write(self, xy, s, size, *a))[1])
    v = maplechar.view(maplechar.fetch("정기검진", "K", fake_get))
    long = "아주 긴 이름 " * 6
    for ch in (v, {**v, "name": long, "world": long, "guild": long, "sets": long * 3, "ability": [(long, "레전드리")] * 3,
                   "cores": [{"name": long, "type": "스킬 코어", "level": 30, "icon": None}] * 12, "gear": {}}):
        maplecard.draw(ch, None, {}, {})
    maplecard.draw_ranking({"name": long, "rank": "1", "job": long, "level": "300"}, None)
    assert not small


RANKING = """<table><tr><td>2938 -44</td><td><img src="https://avatar.maplestory.nexon.com/Character/A.png"> 도토리</td><td>아델</td><td>Lv.298</td></tr></table>"""


def test_the_ranking_is_read_whether_the_place_went_up_down_or_stayed():
    from bot.games import accounts
    row = '<tr><td><p>{}</p><p class="flu"><img src="https://x/l_round.png" alt="" />{}</p></td><td><img src="https://avatar.maplestory.nexon.com/A.png">도토리</td><td>비숍</td><td>Lv.301</td></tr>'
    for place, change, rank in (("2,938", "-44", "2,938"), ("8", '<img src="https://x/up.png" alt="" />1', "8"), ("4", "-", "4"),
                                ('<img src="https://x/ranking_num01.png" alt="1등" />', "-", "1")):
        accounts._cache._data.clear()
        assert accounts.maple_data("도토리", lambda url: row.format(place, change)) == {
            "name": "도토리", "rank": rank, "job": "비숍", "level": "301", "avatar": "https://avatar.maplestory.nexon.com/A.png"}
    accounts._cache._data.clear()


def look(name, level=284, job="라라", world="오로라", sprite=None):
    return {"name": name, "level": level, "job": job, "world": world, "sprite": sprite}


def test_a_lineup_knows_level_job_and_picture_of_every_character(monkeypatch):
    monkeypatch.setattr(cards, "fetch_icons", lambda urls, get=None: [u and b"png" for u in urls])
    monkeypatch.setitem(REPLIES, "character/basic", {**BASIC, "character_image": "https://x/me.png"})
    assert maplechar.lineup(["정기검진", "없음"], "K", fake_get) == [look("정기검진", sprite=b"png"), look("없음", "", "", "")]      # one unknown name spoils nothing


def test_without_a_key_or_an_api_the_lineup_comes_from_the_ranking(monkeypatch):
    monkeypatch.setattr(cards, "fetch_icons", lambda urls, get=None: [u and b"png" for u in urls])

    def get(url, headers=None):
        if "/maplestory/v1/" in url:
            raise RuntimeError("HTTP Error 429")
        return RANKING if url.endswith("%EB%8F%84%ED%86%A0%EB%A6%AC") else "<html></html>"
    for key in ("", "K"):
        maplechar._looks._data.clear()
        assert maplechar.lineup(["도토리", "불꽃머리"], key, get) == [look("도토리", "298", "아델", "", b"png"), look("불꽃머리", "", "", "")]


def test_the_list_of_characters_fits_what_discord_shows_whatever_is_known_of_them(monkeypatch):
    small, said, write = [], [], cardkit.Canvas._write
    monkeypatch.setattr(cardkit.Canvas, "_write", lambda self, xy, s, size, *a: (said.append(s), small.append(s) if size < cardkit.MIN_TEXT else None, write(self, xy, s, size, *a))[2])
    sprite = io.BytesIO()
    Image.new("RGBA", (300, 300), "#ff00ff").save(sprite, "PNG")                                 # as large as a picture gets
    people = [look("아주긴이름의캐릭터" * 3, job="아크메이지(불,독)" * 3, world=w, sprite=s) for w, s in (("오로라", sprite.getvalue()), ("스카니아", b"broken"))]
    for n in (1, 2, 3, 5, 6, 10):
        img = Image.open(io.BytesIO(maplecard.draw_list([*people, look("없음", "", "", "")][:n] + people[:1] * (n - 3), "아주 긴 이름 " * 9, 11)))
        assert img.width <= 1120 and img.height <= 712, n
        assert any("직접" in s for s in said) and any("서체" in s for s in said) and "11" in said, n
        said.clear()
    assert not small


def test_an_unknown_name_is_not_found_and_a_missing_part_is_just_empty(monkeypatch):
    with pytest.raises(ProfileError) as e:
        maplechar.fetch("없음", "K", fake_get)
    assert e.value.kind == "not_found"
    monkeypatch.setitem(REPLIES, "character/dojang", {})
    assert maplechar.fetch("정기검진", "K", fake_get)["basic"]["character_name"] == "정기검진"


def test_show_uses_the_api_and_falls_back_to_the_ranking_card_when_it_is_down(monkeypatch):
    monkeypatch.setattr(cards, "fetch_icons", lambda urls, get=None: [None] * len(urls))
    lines, files = gameprofiles.show("종률", "maple", "정기검진", get=fake_get, nexon_key="K")
    assert lines == [] and [n for n, _ in files] == ["maple.png"]
    lines, files = gameprofiles.show("종률", "maple", "없음", get=fake_get, nexon_key="K")
    assert files == [] and "전적이 안 나옴" in lines[0]                                    # no such character: said so, no fallback
    monkeypatch.setattr(maplechar, "card_for", lambda *a, **k: (_ for _ in ()).throw(ProfileError("unavailable")))
    lines, files = gameprofiles.show("종률", "maple", "정기검진", get=lambda u, h=None: "<html></html>", nexon_key="K")
    assert files == [] and lines                                                         # API down and not on the ranking: the old text, no crash


def nexon_error(code, status=400):
    return status, json.dumps({"error": {"name": code, "message": "no"}})


@pytest.mark.parametrize("said, kind", [
    (nexon_error("OPENAPI00004"), "not_found"), (nexon_error("OPENAPI00003"), "not_found"), ((400, "?"), "not_found"),
    (nexon_error("OPENAPI00005"), "denied"), (nexon_error("OPENAPI00002", 403), "denied"),
    (nexon_error("OPENAPI00009"), "unavailable"), (nexon_error("OPENAPI00010"), "unavailable"), (nexon_error("OPENAPI00011", 503), "unavailable"),
    (TimeoutError("timed out"), "unavailable")])
def test_only_nexons_no_to_the_name_means_that_there_is_no_such_character(monkeypatch, said, kind):
    """Nexon answers 400 to a wrong key and while the game is down, too. (The name has a 400 in it: the address says nothing about the answer.)"""
    server_says(monkeypatch, lambda url: said)
    with pytest.raises(ProfileError) as e:
        maplechar.fetch("검사400", "K")
    assert e.value.kind == kind
    if kind == "not_found":
        assert maplechar.exists("검사400", "K") is False
    else:
        with pytest.raises(ProfileError):
            maplechar.exists("검사400", "K")


def test_a_refused_key_still_gives_what_is_known_without_one(monkeypatch):
    monkeypatch.setattr(cards, "fetch_icons", lambda urls, get=None: [None] * len(urls))
    refused = True

    def answer(url):
        if "/maplestory/v1/" not in url:
            return RANKING
        if refused:
            return nexon_error("OPENAPI00005")
        return json.dumps({"ocid": "abc"} if "/id?" in url else {"union_champion": [{"champion_name": "불꽃머리"}]})
    server_says(monkeypatch, answer)
    lines, files = gameprofiles.show("종률", "maple", "도토리", nexon_key="K")
    assert lines == [] and [n for n, _ in files] == ["maple.png"]
    assert [p["job"] for p in maplechar.lineup(["도토리"], "K")] == ["아델"] and maplechar.others("도토리", "K") == []
    refused = False
    assert maplechar.others("도토리", "K") == ["불꽃머리"]                                    # a new key is in: the refusal has not been kept


# --- Steam and link reading -------------------------------------------------------------------------------------------------------
def steam_get(url, headers=None):
    q = dict(p.split("=", 1) for p in url.split("?")[1].split("&"))
    if "ResolveVanityURL" in url:
        return json.dumps({"response": {"success": 1, "steamid": "76561197960287930"} if q["vanityurl"] == "gaben" else {"success": 42}})
    if "GetPlayerSummaries" in url:
        return json.dumps({"response": {"players": [{"personaname": "Gaben", "avatarfull": None}]}})
    if "GetOwnedGames" in url:
        if q["steamid"] == "76561197960287931":
            return json.dumps({"response": {}})                                     # a private profile answers with nothing
        if q["steamid"] == "76561197960287932":
            return json.dumps({"response": {"game_count": 2, "games": [{"appid": n, "name": f"Game {n}", "playtime_forever": 0} for n in (1, 2)]}})
        return json.dumps({"response": {"game_count": 3, "games": [{"appid": 1, "name": "Dota 2", "playtime_forever": 120000, "playtime_2weeks": 600},
                                                                     {"appid": 2, "name": "CS2", "playtime_forever": 6000}, {"appid": 3, "name": "Never", "playtime_forever": 0}]}})
    if q["steamid"] == "76561197960287932":
        return json.dumps({"response": {"total_count": 0}})
    return json.dumps({"response": {"games": [{"name": "Dota 2", "playtime_2weeks": 600}]}})


def test_steam_playtime_card_and_its_failures(monkeypatch):
    from bot.games import steam
    monkeypatch.setattr(cards, "fetch_icons", lambda urls, get=None: [None] * len(urls))
    steam._cache._data.clear()
    cards.take_facts()
    png = steam.card_for("https://steamcommunity.com/id/gaben/", "K", steam_get)
    assert png[:4] == b"\x89PNG" and "Dota 2" in " ".join(cards.take_facts())
    with pytest.raises(ProfileError) as e:
        steam.card_for("nobody", "K", steam_get)
    assert e.value.kind == "not_found"
    with pytest.raises(ProfileError) as e:
        steam.card_for("76561197960287931", "K", steam_get)
    assert e.value.kind == "private"
    lines, files = gameprofiles.show("종률", "steam", "gaben", get=steam_get, steam_key="")
    assert files == [] and "준비 중" in lines[0]


@pytest.mark.parametrize("said, kind", [((403, "Forbidden"), "denied"), ((401, "Unauthorized"), "denied"), ((500, "?"), "unavailable"),
                                        (TimeoutError("timed out"), "unavailable"), ("no json", "unavailable")])
def test_the_steam_key_is_in_no_error(monkeypatch, said, kind):
    """The key stands in the address (this one has a 403 in it, which says nothing about the answer), and errors end up in the log."""
    import traceback

    from bot.games import steam
    steam._cache._data.clear()
    server_says(monkeypatch, lambda url: said)
    key = "SECRET403"                                        # (a traceback quotes the line of the call)
    for ask in (steam.fetch, steam.circle):
        with pytest.raises(ProfileError) as e:
            ask("76561197960287930", key)
        assert e.value.kind == kind and "steam" in str(e.value)
        assert key not in "".join(traceback.format_exception(e.value))


def test_hidden_hours_are_not_zero_hours():
    """The library is public but not how long each game was played: Steam gives 0 for all of them."""
    from bot.games import steam
    steam._cache._data.clear()
    with pytest.raises(ProfileError) as e:
        steam.card_for("76561197960287932", "K", steam_get)
    assert e.value.kind == "no_hours" and "숨겨" in gameprofiles.ERRORS["no_hours"]
    assert not gameprofiles.refused([gameprofiles.ERRORS["no_hours"]])                          # the account itself is right: it stays on file


def test_a_steam_profile_in_the_request_and_a_taught_steam_id():
    from bot.games.accounts import detect_query, detect_teachings
    roster, names, me = {"희건": 1}, {1: "이희건"}, (2, "김민호")
    for t in ("https://steamcommunity.com/id/gaben 플레이타임 보여줘", "스팀 gaben 게임 알려줘"):
        q = detect_query(t, me, roster, names)
        assert q is not None and (q.game, q.nick) == ("steam", "gaben"), t
    assert detect_query("내 스팀 플레이타임 보여줘", me, roster, names).game == "steam"
    assert [(t.game, t.account) for t in detect_teachings("내 스팀 아이디는 gaben", me, roster, names)] == [("steam", "gaben")]
    assert [(t.game, t.account) for t in detect_teachings("내 스팀 주소는 https://steamcommunity.com/id/gaben/", me, roster, names)] == [("steam", "gaben")]


def test_a_link_with_a_question_is_read_and_private_addresses_are_not():
    from bot import webread
    assert webread.link_request("이거 읽고 정리해줘 https://example.com/a") == "https://example.com/a"
    assert webread.link_request("https://example.com/a") is None                               # a bare link is not a question
    assert webread.link_request("이거 뭐임 https://cdn.discordapp.com/attachments/1/2/x.png") is None
    assert webread.public("http://127.0.0.1/admin") is False and webread.public("http://169.254.169.254/latest") is False
    assert webread.public("file:///etc/passwd") is False
    lines = webread.read("https://example.com/a", lambda u: "<html><body><p>첫 번째 문단입니다 ㅇㅇ</p><script>x()</script><p>두 번째 문단입니다</p></body></html>", lambda u: True)
    assert lines[0].startswith("주소:") and "첫 번째 문단입니다 ㅇㅇ" in lines and not any("x()" in l for l in lines)
