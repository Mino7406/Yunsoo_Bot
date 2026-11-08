import pytest

from bot.gameinfo import GAMES, detect_info_question


@pytest.mark.parametrize("text,game", [
    ("워프 이번 업뎃 뭐임", "warframe"),
    ("와프레임 프라임 언제 나옴?", "warframe"),
    ("warframe 신규 프레임 누구냐", "warframe"),
    ("이리 지금 1티어 누구", "eternal_return"),
    ("이터널리턴 이번 패치 뭐 바뀜", "eternal_return"),
    ("옵치 이번 시즌 메타 알려줘", "overwatch"),
    ("오버워치 신규 영웅 이름 뭐임", "overwatch"),
    ("야 됫고 워프레임 바불 토리드 국룰모딩 아케인포 다시 얘기해봐", "warframe"),
    ("워프 토리드 세팅 말해줘", "warframe"),
    ("이리 레니 설명 좀", "eternal_return"),
    ("바불 토리드 국룰모딩 아케인포 얘기해줘", "warframe"),
    ("리븐 시세 알려줘", "warframe"),
    ("코발트 실험체 1티어 누구", "eternal_return"),
    ("메르시 경쟁전 메타 알려줘", "overwatch"),
])
def test_detects_game_info_questions(text, game):
    q = detect_info_question(text)
    assert q is not None and q.game == game and q.domains == GAMES[game].domains


@pytest.mark.parametrize("text", ["이리 와봐", "워프 ㄱ?", "옵치 하자", "점심 뭐먹냐", "하이 윤수", ""])
def test_ignores_non_info_chat(text):
    assert detect_info_question(text) is None


def test_other_games_only_when_asked_to_search():
    q = detect_info_question("엘든링 dlc 출시일 검색해봐")
    assert q is not None and q.game == "other" and q.domains == ()
    assert detect_info_question("엘든링 재밌냐") is None


def test_korean_community_sources_first():
    for g in GAMES.values():
        assert g.domains[:2] == ("namu.wiki", "gall.dcinside.com")
