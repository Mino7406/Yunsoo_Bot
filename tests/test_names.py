"""How friends' names are said, and which words are the name of somebody new."""
import pytest

from bot import names

KNOWN = {"박가람": 1, "가람": 1, "김지우": 2, "지우": 2, "우윤수": 3, "람쥐": 1}


@pytest.mark.parametrize("said, name", [
    ("가람", "가람"), ("가람이", "가람"), ("가람이가", "가람"), ("가람이는", "가람"), ("가람이의", "가람"), ("가람이꺼", "가람"), ("가람이꺼는", "가람"), ("가람이네", "가람"),
    ("가람씨", "가람"), ("가람씨의", "가람"), ("가람씨꺼", "가람"), ("가람님", "가람"), ("가람님은", "가람"), ("가람형", "가람"), ("가람이형", "가람"), ("가람이형꺼", "가람"),
    ("가람형님이랑", "가람"), ("가람누나", "가람"), ("가람아", "가람"), ("지우야", "지우"), ("지우랑", "지우"), ("지우한테", "지우"), ("지우쨩", "지우"), ("박가람씨", "박가람"),
    ("박가람이", "박가람"), ("우윤수씨", "우윤수"), ("람쥐님", "람쥐"), ("가람 씨", "가람"), ("가람이 형", "가람"), ("가람이 형꺼", "가람")])
def test_a_name_is_known_with_anything_people_hang_behind_it(said, name):
    assert names.find(said, KNOWN) == name


@pytest.mark.parametrize("word", ["지우개", "가람시", "우윤", "람", "이", "씨", "지우는게임", "아무개"])
def test_a_word_that_only_begins_like_a_name_is_another_word(word):
    assert names.find(word, KNOWN) is None


def test_a_title_written_apart_is_joined_to_a_known_name_only():
    assert names.join_titles("가람 씨 롤 닉은 Foo#KR1", KNOWN) == "가람씨 롤 닉은 Foo#KR1"
    assert names.join_titles("가람이 형꺼 스팀 보여줘", KNOWN) == "가람이형꺼 스팀 보여줘"
    assert names.join_titles("그 형 롤 닉은 Foo#KR1", KNOWN) == "그 형 롤 닉은 Foo#KR1"


@pytest.mark.parametrize("said, name", [("홍길동", "홍길동"), ("홍길동이", "홍길동"), ("홍길동꺼", "홍길동"), ("홍길동씨", "홍길동"), ("길동씨", "길동"), ("길동이", "길동"), ("길동이형", "길동"),
                                        ("철수님", "철수"), ("하늘이", "하늘"), ("길동 씨", "길동")])
def test_somebody_new_is_noticed(said, name):
    assert names.newcomer(said, KNOWN) == name


@pytest.mark.parametrize("word", ["가람이", "지우씨", "오늘", "이번주", "어제자", "신작", "할인", "재밌는", "좋은", "최신", "새로운", "아무개", "모르는사람", "친구", "저형", "내꺼", "정글", "이벤트",
                                  "패치노트", "보여줘", "어떻게", "전체", "한국", "모바일", "게임이", "닉네임", "7656", "ㅋㅋ", "a", "잘하는", "주간"])
def test_ordinary_words_and_friends_are_nobody_new(word):
    assert names.newcomer(word, KNOWN) is None and names.newcomer(word, KNOWN, strict=False) is None


def test_a_word_that_may_be_a_name_counts_only_where_little_else_can_stand():
    for word in ("철수", "바다문어", "페이커", "luma"):
        assert names.newcomer(word, KNOWN) is None and names.newcomer(word, KNOWN, strict=False) == word


def test_a_person_known_by_name_only_has_a_number_of_their_own():
    assert names.guest_id("홍길동") == names.guest_id(" 홍 길동") < 0 and names.guest_id("홍길동") != names.guest_id("홍길순")


def test_a_title_can_stand_alone_or_behind_a_name():
    assert names.is_title("형") and names.is_title("씨꺼") and not names.is_title("형광등")
    assert names.has_title("길동씨") and names.has_title("길동이 형") and not names.has_title("길동이") and not names.has_title("홍길동")


@pytest.mark.parametrize("name", ["아영", "야옹", "이제훈", "정보람", "공지영", "최신우", "Mino"])
def test_names_that_begin_like_other_words_are_still_names(name):
    known = {name: 1}
    assert names.sayable(name)
    for tail in ("", "이", "씨", "님", "꺼", "이형"):
        assert names.find(name + tail, known) == name, name + tail


@pytest.mark.parametrize("word", ["오늘", "이제", "정보창", "최신", "롤이랑", "스팀", "나", "이번주"])
def test_ordinary_words_are_nobody(word):
    assert names.newcomer(word, {}, strict=False) is None
