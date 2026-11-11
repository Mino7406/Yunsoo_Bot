import pytest

from bot.trigger import is_dismissal
from bot import weather
from bot.weather import detect_weather_request as d


@pytest.mark.parametrize("text", [
    "날씨 알려주는 기능있어?", "오늘 날씨 어때", "내일 서울 날씨 알려줘", "부산 날씨 어떰", "내일 비 와?", "비 오냐",
    "우산 챙겨야함?", "오늘 추워?", "내일 더움?", "미세먼지 어때", "지금 몇도임", "이번주 날씨 어때", "내일 대전 비 올까",
    "날씨 뭐임", "날씨 좀 알려줘봐", "오늘 패딩 입어야함?", "밖에 눈 옴?"])
def test_weather_questions(text):
    assert d(text) is not None


@pytest.mark.parametrize("text", ["날씨 좋다", "비 와서 게임함", "우산 샀음", "눈 와서 롤 안함", "오늘 덥다 ㅅㅂ", "비 오는 날 좋아함"])
def test_weather_chatter_ignored(text):
    assert d(text) is None


def test_weather_details():
    assert d("내일 부산 날씨 어때").place == "부산" and d("내일 부산 날씨 어때").day == 1
    assert d("우산 챙겨야함?").focus == "umbrella"
    assert d("이번주 날씨 어때").week
    assert d("날씨 알려주는 기능있어?").feature_q
    assert d("오늘 날씨 어때").place is None


def test_locate_table():
    assert weather.locate("제주")[0] == "제주"
    assert weather.locate(None)[0] == "서울"


def test_sticker_request_with_dismissal_word_is_not_dismissal():
    assert not is_dismissal("루미아 섬에서 꺼져라 콘 달아줘")
    assert is_dismissal("이제 꺼져")
