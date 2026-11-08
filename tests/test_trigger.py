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
