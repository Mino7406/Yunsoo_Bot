"""Nexon Open API characters: parsing, the three cards, the fallbacks (fake responses, no network)."""
import json

import pytest

from bot.games import cards, gameprofiles, maplechar
from bot.games.wfprofile import ProfileError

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


def test_combat_power_reads_like_a_korean_player_says_it():
    assert maplechar.kr_num(65122157) == "6,512만" and maplechar.kr_num(123456789) == "1억 2,345만" and maplechar.kr_num(9000) == "9,000"


def test_a_character_becomes_three_png_cards(monkeypatch):
    monkeypatch.setattr(cards, "fetch_icons", lambda urls, get=None: [None] * len(urls))
    cards.take_facts()
    out = maplechar.cards_for("정기검진", "K", "월드 랭킹 1위", fake_get)
    assert [n for n, _ in out] == ["maple_1.png", "maple_2.png", "maple_3.png"] and all(b[:4] == b"\x89PNG" for _, b in out)
    facts = " ".join(cards.take_facts())
    assert "전투력 6,512만" in facts and "월드 랭킹 1위" in facts and "제네시스 완드" in facts


def test_an_unknown_name_is_not_found_and_a_missing_part_is_just_empty(monkeypatch):
    with pytest.raises(ProfileError) as e:
        maplechar.fetch("없음", "K", fake_get)
    assert e.value.kind == "not_found"
    monkeypatch.setitem(REPLIES, "character/dojang", {})
    assert maplechar.fetch("정기검진", "K", fake_get)["basic"]["character_name"] == "정기검진"


def test_show_uses_the_api_and_falls_back_to_the_ranking_card_when_it_is_down(monkeypatch):
    monkeypatch.setattr(cards, "fetch_icons", lambda urls, get=None: [None] * len(urls))
    lines, files = gameprofiles.show("종률", "maple", "정기검진", get=fake_get, nexon_key="K")
    assert lines == ["종률 메이플: 정기검진"] and len(files) == 3
    lines, files = gameprofiles.show("종률", "maple", "없음", get=fake_get, nexon_key="K")
    assert files == [] and "전적이 안 나옴" in lines[0]                                    # no such character: said so, no fallback
    monkeypatch.setattr(maplechar, "cards_for", lambda *a, **k: (_ for _ in ()).throw(ProfileError("unavailable")))
    lines, files = gameprofiles.show("종률", "maple", "정기검진", get=lambda u, h=None: "<html></html>", nexon_key="K")
    assert files == [] and lines                                                         # API down and not on the ranking: the old text, no crash
