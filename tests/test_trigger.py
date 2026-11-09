import pytest

from bot.trigger import is_invocation


@pytest.mark.parametrize("text", ["하이 윤수", "하이윤수", "하이 엄윤수", "하이 우윤수 밥먹냐",
                                  "  하이   윤수봇", "하이 윤수야", "하이~ 윤수"])
def test_invocations(text):
    assert is_invocation(text)


@pytest.mark.parametrize("text", ["윤수", "윤수 하이", "오하이오 윤수", "하이", "하이 민호",
                                  "<@833362212914987028> 윤수", ""])
def test_not_invocations(text):
    assert not is_invocation(text)


@pytest.mark.parametrize("text", ["이제 꺼져", "꺼져", "꺼지셈", "꺼1져", "ㄲㅈ", "윤수 꺼져라", "이제 가라"])
def test_dismissals(text):
    from bot.trigger import is_dismissal
    assert is_dismissal(text)


@pytest.mark.parametrize("text", ["하이 윤수", "불 꺼져있음", "게임 꺼짐", "가자", "이제 가자", "뭐함"])
def test_not_dismissals(text):
    from bot.trigger import is_dismissal
    assert not is_dismissal(text)


@pytest.mark.parametrize("text,expected", [
    ("윤수 안뇽", True), ("엄윤수 뭐함", True), ("야 우윤수", True), ("윤수봇 꺼져", True),
    ("업뎃중", False), ("ㄱㄷ", False), ("", False),
])
def test_mentions_bot(text, expected):
    from bot.trigger import mentions_bot
    assert mentions_bot(text) is expected


import pytest as _pytest

from bot.trigger import is_called, strip_invocation as _strip


@_pytest.mark.parametrize("text", [
    "하이 윤수", "윤수야", "윤수야 뭐해", "윤수야~ 점심 뭐먹냐", "야 윤수", "야 윤수봇 뭐함", "안녕 윤수", "ㅎㅇ 윤수",
    "윤수봇", "윤수봇 ㅎㅇ", "엄윤수 뭐함", "윤수 자냐?", "윤수 있냐", "점심 뭐먹지 윤수야", "이거 어케함 윤수?", "윤수~",
    "아 윤수봇 이거 좀 봐봐",
])
def test_recognizes_being_called_like_a_person(text):
    assert is_called(text)


@_pytest.mark.parametrize("text", [
    "윤수가 어제 롤함", "윤수는 안 왔냐", "어제 윤수 롤하더라", "윤수정 왔냐", "윤수한테 물어봐", "윤수 어제 롤하더라",
    "윤수 어제 뭐했냐", "윤수봇이 어제 이상한 말함", "점심 뭐먹지", "ㅋㅋ", "",
])
def test_talking_about_him_is_not_calling_him(text):
    assert not is_called(text)


def test_real_yunsoo_around_only_strong_calls_count():
    # the real 윤수 just spoke: "윤수야 뭐해" is almost surely meant for him, but "윤수봇" / "하이 윤수" are for the bot
    assert not is_called("윤수야 뭐해", real_active=True)
    assert not is_called("윤수 자냐?", real_active=True)
    assert is_called("윤수봇 뭐해", real_active=True)
    assert is_called("하이 윤수", real_active=True)


def test_strip_removes_the_calling_part():
    assert _strip("윤수야 점심 뭐먹냐") == "점심 뭐먹냐"
    assert _strip("야 윤수봇 뭐함") == "뭐함"
    assert _strip("안녕 윤수") == ""
    assert _strip("윤수야~") == ""
    assert _strip("하이 윤수 밥먹냐") == "밥먹냐"
    assert _strip("점심 뭐먹지 윤수야") == "점심 뭐먹지 윤수야"   # trailing call stays; nothing to strip
