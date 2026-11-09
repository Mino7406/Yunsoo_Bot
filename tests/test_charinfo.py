import json
from pathlib import Path

from bot.er.charinfo import CharInfo, detect_character_request, find_character_names, patch_lines
from bot.er.client import DakClient
from bot.er.news import OfficialNews
from bot.er.patchnote import PatchNotes

NAMES = ["리오", "레니", "나타폰", "리 다이린", "다이린", "마이", "아야"]


def ask(text, context=False):
    return detect_character_request(text, NAMES, context_game=context)


def test_asking_about_a_character():
    assert ask("리오 요즘 어때") == ["리오"]                      # a clear name needs no game word
    assert ask("이리 나타폰 평가좀") == ["나타폰"]
    assert ask("리오가 좀 쎄냐") == ["리오"]                       # with a particle
    assert ask("레니랑 리오 뭐가 더 셈") == ["레니", "리오"]       # two: a comparison
    assert ask("리 다이린 어때") == ["리 다이린"]                  # a longer name wins over the shorter one inside it


def test_not_a_character_question():
    assert ask("리오 전적 보여줘") is None                        # a player's stats, not the character
    assert ask("이리 내 티어 어때") is None
    assert ask("리오 하러 갈래") is None                          # no question word
    assert ask("어때") is None                                    # no name
    assert ask("리오네 집 어때") is None                          # "리오네" is not "리오" + a particle


def test_ambiguous_names_need_the_game_in_the_picture():
    assert ask("마이 어때") is None
    assert ask("이리 마이 어때") == ["마이"]
    assert ask("아야 어때", context=True) == ["아야"]


def test_patch_lines_take_the_block_under_the_name():
    text = "**실험체**\n나타폰\n설명 한 줄\n스냅샷(Q)\n피해량 80% → 85%\n리오\n체력 930 → 900\n**버그 수정**\n다른 글"
    names = {"나타폰", "리오"}
    assert patch_lines(text, "나타폰", names) == ["설명 한 줄", "스냅샷(Q)", "피해량 80% → 85%"]
    assert patch_lines(text, "리오", names) == ["체력 930 → 900"]             # stops at the heading
    assert patch_lines("아이템 설명에 리오 언급", "리오", names) == ["아이템 설명에 리오 언급"]   # no name line: lines that mention it


def character_data():
    chars = {"characters": [{"id": "1", "name": "리오", "imageUrl": "//x/1.png"}, {"id": "2", "name": "레니", "imageUrl": "//x/2.png"},
                            {"id": "3", "name": "나타폰", "imageUrl": "//x/3.png"}]}
    def w(count, win, top3, place, tier, score):
        return {"key": 1, "count": count, "win": win, "top3": top3, "place": place, "tier": tier, "tierScore": score}
    stats = {"characterStatSnapshot": {"patch": 12070, "characterStats": [
        {"key": 1, "count": 1000, "weaponStats": [w(1000, 140, 400, 4300, "B", 70)]},
        {"key": 2, "count": 500, "weaponStats": [w(300, 45, 120, 1300, "A", 80), w(200, 20, 70, 900, "A", 82)]},
        {"key": 3, "count": 500, "weaponStats": [w(500, 30, 100, 2500, "D", 20)]}]}}
    return {"/data/characters": chars, "/character-stats": stats}


def make_info(tmp_path, with_notes=True):
    data = character_data()
    client = DakClient(fetch=lambda p: data[p], cache_dir=Path(tmp_path))
    notes = None
    if with_notes:
        lst = json.dumps({"articles": [{"id": 9, "created_at": "2026-10-28T08:00:00Z", "url": "https://site/9",
                                        "i18ns": {"ko_KR": {"title": "2026.10.29 - 12.7 패치노트", "summary": "", "is_hidden": False}}}]})
        page = '<div class="er-article-detail__content"><h5>실험체</h5><p>리오</p><p>기본 체력을 낮춰 하향 조정합니다.</p><p>기본 체력 930 → 900</p><p>레니</p><p>다른 변경</p></div>'
        notes = PatchNotes(OfficialNews(lambda p: lst if p.startswith("/api") else page))
    return CharInfo(client, notes)


def test_facts_have_the_numbers_and_the_patch_note_lines(tmp_path):
    info = make_info(tmp_path)
    assert info.names() == ["리오", "레니", "나타폰"]
    text = info.facts("리오").text
    assert "12.7 패치" in text and "표본 1,000판" in text
    assert "티어 중위(B)" in text and "승률 14.0%" in text and "TOP3 40.0%" in text and "평균 순위 4.3위" in text
    assert "3명 중 성능 2위" in text                                      # 레니 80, 리오 70, 나타폰 20
    assert "기본 체력 930 → 900" in text and "하향 조정" in text
    assert "다른 변경" not in text                                        # 레니's line is not 리오's


def test_a_character_without_stats_says_so(tmp_path):
    data = character_data()
    data["/character-stats"]["characterStatSnapshot"]["characterStats"] = data["/character-stats"]["characterStatSnapshot"]["characterStats"][:1]
    info = CharInfo(DakClient(fetch=lambda p: data[p], cache_dir=Path(tmp_path)), None)
    assert "통계에 이 실험체가 없다" in info.facts("레니").text
