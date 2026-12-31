"""What made a good answer come out awkward: a line cut off, an answer swapped for a random reaction, a search nobody needed, a check
that took a fitting line for a rude one."""
import logging
import random
from datetime import datetime, timedelta, timezone

import pytest

from bot.llm import ClaudeProvider, LLMReply, LLMUnavailable, Research, parse_reply
from bot.persona import RULES, ChatLine, ExampleIndex, build_prompt
from bot.responder import NO_ANSWER, UNSURE, Responder, is_echo_question, thin_out_names
from bot.settings import DEFAULTS
from tests.test_persona import data
from tests.test_responder import FakeSearch, looked_up

KST = timezone(timedelta(hours=9))


def says(*lines, **over):
    return LLMReply(True, list(lines), None, **over)


def asked(text, *before, to_bot=True):
    """before: (who, what), the bot's own lines as "윤수봇"."""
    lines = [ChatLine(who, what, "bot" if who == "윤수봇" else "human", msg_id=i, author_id=None if who == "윤수봇" else 1) for i, (who, what) in enumerate(before, 1)]
    return [*lines, ChatLine("민호", text, "human", new=True, msg_id=99, author_id=1, to_bot=to_bot)]


def reply(history, *results, search=AssertionError("searched"), **settings):
    d = data()
    d.settings.update(gif_enabled=False, reaction_enabled=False, sticker_enabled=False, **settings)
    p = FakeSearch(*results, search=search)
    return Responder(d, ExampleIndex(d.examples), p, rng=random.Random(0)).respond(history), p


# --------------------------------------------------------------------------------------------------------- nothing is cut off
def test_the_second_line_of_an_answer_is_never_dropped():
    out, _ = reply(asked("이거 너야"), says("ㅇㅇ 내 계정임", "근데 그거 프로필 공개로 해놨었네"), burst_trim=1.0)   # (an old settings.json still has it)
    assert out.messages == ["ㅇㅇ 내 계정임", "근데 그거 프로필 공개로 해놨었네"] and "burst_trim" not in DEFAULTS


# ------------------------------------------------------------------------------------- a check may be wrong: the model has the last word
@pytest.mark.parametrize("line,to", [("숙제 먼저 하고 하셈", "워프 하고 싶은데 숙제 있음"), ("내가 볼땐 종률이가 먼저 시작함", "아까 누가 먼저 시작함?"),
                                     ("무슨 뜻으로 한 말인지 솔직하게 물어보셈", "여친이 알아서 하라는데 어캄"), ("뭔 소리임 방금 답했는데", "왜 답 안 해줌")])
def test_a_fitting_answer_the_model_stands_by_goes_out_as_it_is(line, to):
    out, p = reply(asked(to), says(line, look_up=False), says(line, look_up=False))
    assert out.messages == [line] and len(p.prompts) == 2
    assert line in p.prompts[1] and "그대로 다시 써라" in p.prompts[1]          # it is shown what it wrote, and may keep it


@pytest.mark.parametrize("line,to", [("그럼 3시면 딱 맞겠네 ㅇㅇ", "2시 반에 출발함"), ("그럼 할부면 한 달에 5만원임", "60만원짜리 12개월이면?")])
def test_working_something_out_is_no_digging(line, to):
    out, p = reply(asked(to), says(line))
    assert out.messages == [line] and len(p.prompts) == 1


def test_a_wrong_fact_is_no_matter_of_opinion():
    _, p = reply(asked("워프 하냐"), says("워프 안 함"), says("ㅇㅇ 매일 함"))
    assert "워프 안 함" in p.prompts[1] and "그대로 다시 써라" not in p.prompts[1]


# --------------------------------------------------------------------------------------------- talking on about what was asked about
@pytest.mark.parametrize("question,answer", [("그거 왜 깎은거임?", "위도우 한 방이 너무 세서 그럼"), ("왜?", "위도우가 원래 사기였음"), ("ㄹㅇ? 누구?", "위도우")])
def test_an_answer_about_its_own_last_line_is_no_fixation(question, answer):
    out, p = reply(asked(question, ("민호", "패치 봄?"), ("윤수봇", "위도우 체력 깎임")), says(answer, look_up=False))
    assert out.messages == [answer] and len(p.prompts) == 1


def test_a_word_of_an_older_line_of_its_own_is_still_one():
    h = asked("오늘 뭐 먹지?", ("윤수봇", "위도우 체력 깎임"), ("민호", "ㅇㅎ"), ("윤수봇", "ㅇㅇ"))
    _, p = reply(h, says("위도우는 별로임", look_up=False), says("국밥 ㄱ", look_up=False))
    assert len(p.prompts) == 2 and "위도우" in p.prompts[1]


# ------------------------------------------------------------------------------------------------------------- what is an echo
def test_a_what_that_only_fills_in_is_no_question_about_the_word():
    h = asked("오늘 김치찌개 먹을까")
    for fine in ("김치찌개 뭐 나쁘지 않지?", "김치찌개 뭐 괜찮은데", "김치찌개면 뭐 그냥 먹는 거임"):
        assert not is_echo_question([fine], h), fine
    for echo in ("김치찌개가 뭐임", "김치찌개는 왜 먹냐", "김치찌개는 뭔데"):
        assert is_echo_question([echo], h), echo


# --------------------------------------------------------------------------------------------------- an interjection is answered
def test_a_comment_that_fits_an_interjection_is_not_swapped_for_a_random_reaction():
    said = "그거 방금 터진 거라 지금 들어가면 바로 받을 수 있음"
    before = (("윤수봇", "쿠폰 하나 떴음"),)
    assert reply(asked("헉", *before), says(said))[0].messages == [said]
    assert reply(asked("헉", *before), says("뭐가 헉임", "방금 터진 거임"))[0].messages == ["방금 터진 거임"]     # the line that fits, not a random one


# ------------------------------------------------------------------------------------------------- searching is the model's call
@pytest.mark.parametrize("question,answer", [("내일 뭐할거임?", "아직 모르겠음 워프나 할듯"), ("종률이 어제 뭐 먹었는지 알아?", "내가 그걸 어케 앎 모름")])
def test_a_personal_question_is_not_looked_up(question, answer):
    out, p = reply(asked(question), says(answer, look_up=False))
    assert out.messages == [answer] and p.search_calls == []


def test_a_fact_it_is_not_sure_of_is_looked_up():
    out, p = reply(asked("올해 롤드컵 누가 우승함"), says("그건 잘 모르겠음", look_up=True), says("BLG가 이김"), search=looked_up("BLG가 우승했다"))
    assert out.messages[0].startswith("BLG가 이김") and len(p.search_calls) == 1


def test_when_the_web_does_not_know_either_its_own_honest_line_goes_out():
    own = "그건 정확히 모르겠음 공지 안 뜬 듯"
    out, _ = reply(asked("다음 시즌 언제 시작함"), says(own, look_up=True), search=Research([]))
    assert out.messages == [own]
    out, _ = reply(asked("다음 시즌 언제 시작함"), says("1월 3일임", look_up=True), search=Research([]))      # a guess it was not sure of is none
    assert out.messages[0] in UNSURE


def test_the_model_is_asked_whether_to_look_something_up():
    schema = ClaudeProvider.SCHEMA
    assert schema["properties"]["look_up"] == {"type": "boolean"} and "look_up" in schema["required"] and '"look_up"' in RULES
    assert parse_reply('{"reply": true, "messages": ["ㅇㅇ"], "look_up": true}').look_up is True
    assert parse_reply('{"reply": true, "messages": ["ㅇㅇ"]}').look_up is None


# ------------------------------------------------------------------------------------------------------------- when a call fails
def test_a_question_is_not_answered_with_a_random_word_when_the_call_fails():
    out, _ = reply(asked("내일 비 옴?"), LLMUnavailable("down"))
    assert out.messages[0] in NO_ANSWER and not set(NO_ANSWER) & set(data().short_replies)
    out, _ = reply(asked("점심 뭐먹지", to_bot=False), LLMUnavailable("down"))
    assert out.messages == []                                                     # nobody asked the bot


# --------------------------------------------------------------------------------------------------------- what the model gets to see
def test_the_model_knows_what_time_it_is_and_how_long_ago_a_line_was():
    d, now = data(), datetime(2026, 12, 31, 15, 20, tzinfo=KST)
    h = [ChatLine("윤수봇", "나중에 하셈", "bot", at=now.timestamp() - 5 * 3600), ChatLine("민호", "이제 함?", "human", new=True, at=now.timestamp())]
    system, prompt = build_prompt(d, ExampleIndex(d.examples), h, now=now)
    assert "12월 31일 목요일 오후 3시 20분" in prompt and "12월 31일" not in system          # (the system part is cached: no clock in there)
    assert "5시간 지남" in prompt and prompt.index("5시간 지남") < prompt.index("이제 함?")


# ------------------------------------------------------------------------------------------------------------------- names
def test_only_a_name_that_calls_somebody_is_left_out():
    h = [ChatLine("윤수봇", "민호씨 하이", "bot"), ChatLine("김민호", "이거 누구 닉임", "human", new=True)]
    assert thin_out_names(["그거 민호씨 닉임"], h) == ["그거 민호씨 닉임"]                      # "그거 닉임" says nothing
    assert thin_out_names(["민호씨 그거 봤음"], h) == ["그거 봤음"]
    other = [ChatLine("윤수봇", "종률씨 하이", "bot"), ChatLine("김민호", "누가 그럼", "human", new=True)]
    assert thin_out_names(["종률씨 짓임"], other) == ["종률씨 짓임"]


# ------------------------------------------------------------------------------------------------------------------- the rules
def test_the_rules_say_what_wins_when_they_disagree():
    top = RULES.split("[게임 줄임말")[0]
    assert "[규칙끼리 부딪치면]" in top and top.index("방금 한 말") < top.index("말투가 제일 나중")
    assert "대상을 모를 때" in RULES                                                    # asking who is meant is allowed, asking what a word means is not
    assert "오늘 날짜·날씨" not in RULES


def test_what_was_changed_on_the_way_out_is_in_the_log(caplog):
    with caplog.at_level(logging.INFO, logger="yunsoo.responder"):
        reply(asked("헉", ("윤수봇", "쿠폰 떴음")), says("뭐가 헉임", "방금 터진 거임"))
        assert any("뭐가 헉임" in r.getMessage() and "sent" in r.getMessage() for r in caplog.records)
        caplog.clear()
        reply(asked("밥 먹음?"), says("ㅇㅇ 먹음", look_up=False))
        assert not any("sent" in r.getMessage() for r in caplog.records)


# ------------------------------------------------------------------------------------------------------------- what the retry keeps
def test_standing_by_a_line_does_not_hang_on_the_laugh_cut_off_its_end():
    lines = ["국밥 ㄱ", "위도우는 별로임 ㅋㅋ"]
    h = asked("오늘 뭐 먹지?", ("윤수봇", "위도우 체력 깎임"), ("민호", "ㅇㅎ"), ("윤수봇", "ㅇㅇ"))
    for seed in range(12):      # the laugh is cut at random, on the draft and on the second answer apart
        d = data()
        d.settings.update(gif_enabled=False, reaction_enabled=False, sticker_enabled=False)
        out = Responder(d, ExampleIndex(d.examples), FakeSearch(says(*lines, look_up=False), says(*lines, look_up=False)), rng=random.Random(seed)).respond(h)
        assert len(out.messages) == 2, seed


def test_the_second_try_still_knows_what_was_asked_the_first_time():
    h = asked("윤수봇 이 깡통새끼야")
    _, p = reply(h, says("니가 먼저 시작했잖음", look_up=False), says("깡통한테 말 거는 니는 뭐냐", look_up=False))
    assert "비하하거나 욕했다" in p.prompts[0] and "비하하거나 욕했다" in p.prompts[1]


def test_sending_a_question_for_experts_to_google_is_his_own_way_out():
    line = "그걸 왜 나한테 물어봄 구글에 치면 1초임"
    out, p = reply(asked("절연형 풀브릿지 컨버터 설명해봐"), says(line, look_up=False))
    assert out.messages == [line] and len(p.prompts) == 1


def test_today_is_the_day_in_korea(monkeypatch):
    from bot import responder as module

    class Morning(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 30, 20, 0, tzinfo=timezone.utc).astimezone(tz)      # 05:00 on the 31st in Korea
    monkeypatch.setattr(module.datetime, "datetime", Morning)
    assert module._today().isoformat() == "2026-12-31"


def test_what_a_search_said_without_a_source_is_in_the_log(caplog):
    with caplog.at_level(logging.INFO, logger="yunsoo.responder"):
        reply(asked("올해 롤드컵 누가 우승함"), says("모르겠음", look_up=True), search=Research([], text="BLG가 우승한 것 같다"))
    assert any("BLG가 우승한 것 같다" in r.getMessage() for r in caplog.records)
