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
