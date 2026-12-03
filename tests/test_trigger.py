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
    "코드주면 그냥 윤수봇 통합해줄게", "윤수 이리하면 알림오게 만들었어",
    "젠장 우윤수", "아 젠장 우윤수", "ㅅㅂ 우윤수", "젠장 윤수",   # an exclamation before the name: a phrase, not a call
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


@_pytest.mark.parametrize("text", ["윤수씨 뭐해", "윤수님 뭐하세요", "윤수형 뭐함", "엄윤수씨 안녕", "야 윤수씨", "윤수씨~ 점심 뭐먹냐", "윤수씨"])
def test_calling_with_a_title_is_still_calling(text):
    assert is_called(text), text


@_pytest.mark.parametrize("text", ["윤수씨가 어제 롤함", "윤수님이 왔다", "윤수형은 안 왔냐", "윤수씨한테 물어봐"])
def test_a_title_followed_by_a_particle_is_talk_about_him(text):
    assert not is_called(text), text


def test_titled_call_with_the_real_yunsoo_around_is_his_not_the_bots():
    assert not is_called("윤수씨 뭐해", real_active=True)
    assert _strip("윤수씨 뭐해") == "뭐해" and _strip("엄윤수님 안녕") == "안녕"


from bot.trigger import is_dismissal as _dismissed


@_pytest.mark.parametrize("text", [
    "윤수씨 잠깐 나가있어", "윤수야 좀 빠져", "윤수 그만해", "윤수씨 나가줘", "윤수 비켜", "윤수님 잠깐 나가 있어줘",
    "윤수야 사라져", "하이 윤수 잠깐 나가있어", "야 윤수봇 닥쳐", "윤수씨 이제 그만하셈",
    "꺼져", "이제 꺼져", "윤수 저리 가", "ㄲㅈ",                                      # the old ones keep working, addressed or not
])
def test_being_sent_away_in_many_words_when_it_is_said_to_the_bot(text):
    assert _dismissed(text), text


@_pytest.mark.parametrize("text", [
    "잠깐 나가있어", "야 그만해 ㅋㅋ", "조용히 해라 좀", "비켜봐", "윤수가 어제 나가있었음", "윤수한테 나가라고 해", "나가자 밥먹으러",
    "점심 뭐먹냐", "윤수 어제 롤 하더라", "꺼져 있네",
])
def test_the_same_words_between_friends_are_not_a_dismissal(text):
    assert not _dismissed(text), text


def test_a_reply_to_the_bot_without_its_name_counts_when_flagged_as_addressed():
    assert _dismissed("잠깐 나가있어", addressed=True)
    assert _dismissed("야 그만해", addressed=True)
    assert not _dismissed("점심 뭐먹냐", addressed=True)


def test_a_bare_naga_counts_only_when_addressed():
    assert _dismissed("어 이제 됐으니깐 나가", addressed=True)
    assert _dismissed("나가 ㅋㅋ", addressed=True)
    assert not _dismissed("어 이제 됐으니깐 나가")
    assert not _dismissed("나가서 먹자", addressed=True)


from bot.trigger import mentions_bot as _mentions, refers_to_real as _real


@_pytest.mark.parametrize("text, expected", [
    ("윤수 안뇽", True), ("하이 윤수", True), ("윤수씨 경빈이잖아", True), ("윤수야 뭐해", True), ("야 우윤수", True),
    ("진짜 윤수씨 말로 직접 전하래", False), ("진짜윤수 왔네", False), ("진짜 우윤수한테 말해", False),
    ("윤수가 어제 롤함", False), ("윤수한테 물어봐", False), ("본체 윤수는 자는 중", False), ("업뎃중", False),
])
def test_a_name_inside_a_sentence_is_not_always_a_call(text, expected):
    assert _mentions(text) is expected, text


def test_the_real_person_is_recognised_in_a_message():
    assert _real("진짜 윤수씨 말로 직접 전하래") and _real("본체 윤수") and _real("진짜우윤수")
    assert not _real("윤수야 뭐해") and not _real("진짜 웃기네")


@_pytest.mark.parametrize("text", [
    "윤수씨는 진짜윤수 어떻게 생각해", "윤수씨는 뭐 좋아해", "윤수님은 어떻게 생각하세요", "윤수씨도 이리 해?", "엄윤수씨는 요즘 뭐함",
    "윤수형은 워프 얼마나 했음", "야 윤수씨는 어떻게 생각해",
])
def test_name_plus_title_plus_topic_particle_and_a_question_is_asking_the_bot(text):
    assert is_called(text), text
    assert _mentions(text), text


@_pytest.mark.parametrize("text", [
    "윤수씨는 어제 롤하더라", "윤수씨가 어떻게 생각하는지 모름", "윤수는 안 왔냐", "윤수는 어제 뭐했냐", "윤수씨는 자는 중", "진짜 윤수씨는 어떻게 생각해",
])
def test_the_same_shape_without_a_question_or_about_someone_else_is_not_a_call(text):
    assert not is_called(text), text


def test_asking_the_bot_what_it_thinks_of_the_real_yunsoo_is_answered_not_skipped():
    from bot.persona import ChatLine, ExampleIndex
    from bot.llm import LLMReply
    from bot.responder import Responder
    from tests.test_persona import data
    from tests.test_responder import Fake
    import random
    d = data()
    r = Responder(d, ExampleIndex(d.examples), Fake(LLMReply(True, ["본체? 워프에 미친 놈임"], None)), rng=random.Random(0))
    h = [ChatLine("루마", "윤수씨는 진짜윤수 어떻게 생각해", "human", new=True, msg_id=1)]
    assert r.respond(h).messages == ["본체? 워프에 미친 놈임"]                         # the text names the real 윤수, but it is asked of the bot


def test_an_exclamation_ending_in_his_name_is_neither_a_call_nor_a_mention():
    from bot.trigger import mentions_bot
    for text in ("젠장 우윤수", "ㅅㅂ 우윤수"):
        assert not is_called(text) and not mentions_bot(text)
    assert mentions_bot("우윤수") and mentions_bot("이거 어케함 윤수?") and mentions_bot("윤수 안뇽")


def test_a_call_on_a_later_line_is_still_a_call_and_leaves_the_request_clean():
    from bot.trigger import is_called, strip_invocation
    text = "너는 운영하는 쪽이 누군지 알아?\n하이 엄윤수, 너라면 어떤 프롬프트를 짤꺼야?"
    assert is_called(text) and strip_invocation(text) == "너는 운영하는 쪽이 누군지 알아?\n너라면 어떤 프롬프트를 짤꺼야?"
    assert strip_invocation("하이 엄윤수, 점심 뭐먹냐") == "점심 뭐먹냐"



def test_a_sticker_or_picture_saying_get_lost_is_no_dismissal():
    assert not _dismissed("[스티커:루미아섬에서 꺼져라]", addressed=True)
    assert not _dismissed("[이미지: '꺼져라'라고 적힌 고양이 짤]", addressed=True)
    assert _dismissed("꺼져 [스티커:루미아섬에서 꺼져라]", addressed=True)                # typed words still count


def test_only_a_bare_order_to_leave_is_clear_without_the_model():
    from bot.trigger import dismissal_is_clear
    for text in ("꺼져", "윤수봇 이제 꺼져 ㅋㅋ", "아 꺼져 시1발", "ㄲㅈ", "윤수씨 잠깐 나가있어", "저리 가"):
        assert dismissal_is_clear(text), text
    for text in ("스티커 이모지에 꺼져 글자 인식되던거 고쳣음", "꺼져라는 말 하지마", "윤수봇 할 말 없으면 꺼져"):
        assert not dismissal_is_clear(text), text
