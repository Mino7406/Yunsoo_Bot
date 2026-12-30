"""Reading "가람이 롤 솔랭 보여줘": the game, the person and the mode of a message that is nothing but a request for a record."""
import pytest

from bot.games import asking
from bot.games.accounts import Teaching
from tests.stage import JIWOO, Stage

KNOWN = {"박가람": 1, "가람": 1, "김지우": 2, "지우": 2}
NAMES = {1: "박가람", 2: "김지우"}
ME, REAL = (2, "김지우"), (3, "우윤수")


def read(text):
    ask = asking.parse(text, KNOWN)
    return ask and (ask.game, ask.who, ask.tab)


@pytest.mark.parametrize("text, want", [
    ("가람 오버워치 보여줘", ("overwatch", "가람", "")), ("가람이 옵치 보여줘", ("overwatch", "가람이", "")), ("옵치 가람이꺼 띄워줘", ("overwatch", "가람이꺼", "")),
    ("롤 보여줘", ("lol", "", "")), ("내 발로 보여줘", ("valorant", "내", "")), ("롤전적보여줘", ("lol", "", "")), ("가람롤 보여줘", ("lol", "가람", "")),
    ("가람이 롤 솔랭 보여줘", ("lol", "가람이", "solo")), ("롤 칼바람 전적 좀 보여줘", ("lol", "", "aram")), ("발로 팀 데스매치 보여줘", ("valorant", "", "tdm")),
    ("발로 데스매치 보여줘", ("valorant", "", "dm")), ("가람이 옵치 빠대 보여줘", ("overwatch", "가람이", "quick")), ("이리 코발트 전적 보여줘", ("er", "", "cobalt")),
    ("길동이 메이플 보여줘 ㅋㅋ", ("maple", "길동이", "")), ("Hide on bush#KR1 롤 보여줘", ("lol", "Hide on bush#KR1", "")), ("길동이 전적 보여줘", ("", "길동이", ""))])
def test_a_plain_request_is_read_without_the_model(text, want):
    assert read(text) == want


@pytest.mark.parametrize("text", [
    "컨트롤 보여줘", "가람이 롤 하는거 보여줘", "가람이 롤 안 보여줘도 됨", "롤이랑 발로 보여줘", "롤 하자", "가람이 롤", "롤 보여줄 수 있어?", "가람이 말고 지우 롤 보여줘", "점심 뭐먹지",
    "가람이 보여줘", "롤 보여줘 https://op.gg", "오늘 저녁에 가람이랑 롤 하기로 했는데 전에 하던 그 덱 좀 보여줘 봐봐 진짜로"])
def test_anything_more_than_a_request_is_left_alone(text):
    assert read(text) is None


def test_the_word_for_a_record_is_put_in_where_it_was_left_out():
    assert asking.parse("가람 오버워치 보여줘", KNOWN).spelled == "가람 오버워치 전적 보여줘"
    assert asking.parse("롤을 보여줘", KNOWN).spelled == "롤을 전적 보여줘"
    assert asking.parse("가람이 롤 티어 알려줘", KNOWN).spelled == "가람이 롤 티어 알려줘"       # it says what is wanted already


def test_who_is_meant():
    def people(text):
        return asking.people(asking.parse(text, KNOWN), ME, KNOWN, NAMES, REAL)
    assert people("롤 보여줘") == ([], []) and people("내꺼 롤 보여줘") == ([ME], [])
    assert people("가람씨 롤 보여줘") == ([(1, "박가람")], []) and people("윤수씨 롤 보여줘") == ([REAL], []) == people("니 롤 보여줘")
    assert people("길동이 롤 보여줘") == ([], ["길동이"]) and people("Foo#KR1 롤 보여줘") == ([], [])


@pytest.mark.parametrize("text, real", [("니 롤 전적", True), ("윤수씨 옵치 보여줘", True), ("윤수꺼 발로 보여줘", True), ("하이 윤수 니 롤 보여줘", True), ("우윤수 전적 보여줘", True),
                                        ("하이 윤수 롤 보여줘", False), ("윤수야 롤 보여줘", False), ("윤수봇 롤 보여줘", False), ("엄윤수 롤 보여줘", False), ("내 롤 보여줘", False)])
def test_the_bot_and_the_real_one_share_a_name(text, real):
    assert asking.about_real(text) is real


def test_accounts_asked_for_without_a_game_are_told_and_nobody_is_called(tmp_path, monkeypatch):
    stage = Stage(tmp_path, monkeypatch)
    stage.bot.responder._provider.complete = lambda *a, **kw: '[{"action": "query", "game": "overwatch", "owner": "박가람", "confidence": 0.99}]'
    stage.bot.accounts.learn(Teaching(JIWOO, "김지우", "riot", "Foo_bar_1#KR1"))
    stage.bot.accounts.learn(Teaching(JIWOO, "김지우", "steam", "76561190000000001"))
    link = "스팀 <https://steamcommunity.com/profiles/76561190000000001>"
    assert stage.turn("윤수봇 박가람 김지우 우윤수 계정 알려줘") == [
        f"박가람 계정은 아직 하나도 모름\n김지우: 이리 찌우 / 롤·발로 Foo\\_bar\\_1#KR1 / {link}\n우윤수 계정은 아직 하나도 모름"]
    assert stage.turn("내 계정 다 보여줘")[0].startswith("김지우: 이리 찌우") and stage.turn("지우형 닉 뭐임")[0].startswith("김지우: ")
    assert not stage.bot._acct_pending
    assert stage.turn("가람 옵치 계정 알려줘")[0].startswith("<@1> ")                          # the game was said: then he is asked


@pytest.mark.parametrize("text", ["가람이 계정 빌려줘", "내 계정 왜 안 알려줌", "계정 정지 당함", "가람 옵치 계정 알려줘", "내 계정은 Foo#KR1 알려줘", "가람이 스팀 아이디 뭐임",
                                  "가람 전적 보여줘", "닉값 하네", "가람 배틀태그 알려줘"])
def test_other_talk_about_accounts_is_not_a_list(text):
    assert not asking.for_accounts(text)
