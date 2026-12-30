"""The bot must not bring up what nobody asked: patch notes for "업뎃 돌려놨지", or an answer to what one friend said to another."""
import asyncio
import random

import pytest

import bot.main as main
from bot.engage import should_answer
from bot.gameinfo import detect_info_question
from bot.llm import SearchAnswer
from bot.persona import ChatLine, _render_line
from bot.responder import NOT_ASKED, Outcome
from bot.trigger import typed
from tests.stage import BOT, GARAM, JIWOO, REAL, Stage
from tests.test_responder import FakeSearch, _game_history, responder

CAT = "놀란 표정의 고양이가 양손을 볼에 대고 있음"
CHAT = ["가람이 메이플 보여줘"]


@pytest.fixture
def st(tmp_path, monkeypatch):
    stage = Stage(tmp_path, monkeypatch)
    monkeypatch.setattr(main, "should_answer", lambda history, rng, p=0: should_answer(history, rng, 0))
    stage.searched = []

    def search(history, question, fallback=True):
        stage.searched.append(question.game)
        return Outcome(["패치노트"], None, False)
    stage.bot.responder.answer_game = search
    return stage


def hears(st, *said):
    """Several messages come in before the bot gets to them: (who, text, caption of a picture, message replied to)."""
    st.channel.sent.clear()
    for who, text, caption, reply in said:
        n = st.channel.say(who, {JIWOO: "지우", GARAM: "가람", REAL: "윤수"}[who], text, reply)
        if caption:
            st.bot._captions[n] = [caption]
        st.session.on_human_message(n, invoked=True, direct=False)
    asyncio.run(st.bot._step(5, st.session))
    return [text for text, _ in st.channel.sent]


@pytest.mark.parametrize("text", [
    "아맞다 업뎃 돌려놧지", "아맞다 업뎃 돌려놧지?", "메이플 업뎃 받는 중", "롤 업뎃 돌려놨음", "옵치 업뎃 왜이렇게 오래걸려", "업뎃 다함?", "롤 업뎃 언제 다 받냐 ㅋㅋ",
    "롤 티어 떡락함", "옵치 시즌 끝났네", "메이플 이름 바꿈", "롤 파티 모으는 중", "발로 티어 올렸다 ㅋㅋ", "워프 모드 다 팔았음", "검색 기능 추가함"])
def test_talk_about_ones_own_game_is_no_question(text):
    assert detect_info_question(text, CHAT) is None


@pytest.mark.parametrize("text", [
    "이번 업뎃 뭐 나옴", "메이플 업뎃 언제함", "메이플 업뎃 받았는데 뭐 바뀜", "롤 패치노트 요약좀", "옵치 티어표 줘", "롤 티어표", "워프 토리드 빌드", "롤 패치 언제 끝남"])
def test_real_questions_still_are(text):
    assert detect_info_question(text, CHAT) is not None


def test_only_what_a_friend_typed_counts_as_their_words():
    assert typed(f"업뎃 돌려놧지 [이미지: {CAT}]") == "업뎃 돌려놧지" and typed("[스티커:왜] [GIF] [사진/파일]") == ""
    assert typed("[공지] 이거 봐\n둘째 줄") == "[공지] 이거 봐\n둘째 줄"


def test_a_friends_sticker_does_not_turn_the_others_remark_into_a_question(st):
    st.turn("윤수봇 ㅎㅇ")
    st.channel.say(JIWOO, "지우", "가람이 메이플 보여줘")
    st.channel.say(BOT, "윤수봇", "여기")
    assert hears(st, (JIWOO, "아맞다 업뎃 돌려놧지", None, None), (GARAM, "", CAT + ", 업데이트 뭐임?", None)) != ["패치노트"]
    assert st.searched == []


def test_two_friends_words_are_not_read_as_one_question(st):
    st.channel.say(JIWOO, "지우", "가람이 메이플 보여줘")
    st.channel.say(BOT, "윤수봇", "여기")
    hears(st, (JIWOO, "나 업데이트 끝", None, None), (GARAM, "너 뭐함?", None, None))
    assert st.searched == []


def test_a_question_to_the_bot_is_still_looked_up(st):
    st.channel.say(JIWOO, "지우", "가람이 메이플 보여줘")
    st.channel.say(BOT, "윤수봇", "여기")
    assert hears(st, (JIWOO, "이번 업뎃 뭐 나옴", CAT, None)) == ["패치노트"] and st.searched == ["maple"]


def test_the_bot_stays_out_when_its_partner_turns_to_a_friend(st):
    st.channel.say(JIWOO, "지우", "윤수봇 뭐함")
    st.channel.say(BOT, "윤수봇", "숨쉼")
    theirs = st.channel.say(GARAM, "가람", "말도 못 알아듣네")
    assert hears(st, (JIWOO, "", "주먹 쥔 고양이", theirs), (JIWOO, "지금 나들을라고하는거지?", None, None), (JIWOO, "", "죽여주마", None)) == []
    assert hears(st, (JIWOO, "윤수봇 넌 어떻게 생각함", None, None)) == ["잡담"]        # called by name: back in
    assert hears(st, (JIWOO, "ㅋㅋ 그치", None, None)) == ["잡담"]                      # and the talk with the bot goes on


def test_who_a_line_is_said_to_is_shown_to_the_model(st):
    theirs = st.channel.say(GARAM, "가람", "말도 못 알아듣네")
    st.channel.say(JIWOO, "지우", "뭐래", reply=theirs)
    second = st.channel.say(JIWOO, "지우", "지금 나들을라고하는거지?")
    st.channel.say(GARAM, "가람", "ㅇㅇ")
    lines = asyncio.run(st.bot._history(st.channel, frozenset([second])))
    name = lines[0].author
    assert [l.aside for l in lines] == ["", name, name, ""]
    assert f"→{name}: 지금" in _render_line(lines[2], 3) and "→" not in _render_line(lines[3], 4)


def test_nobody_is_answered_when_all_was_said_to_a_friend():
    bot = ChatLine("윤수봇", "숨쉼", "bot", reply_to_author_id=2)
    aside = ChatLine("지우", "나 들으라고 하는 거지?", "human", new=True, author_id=2, aside="가람")
    assert not should_answer([bot, aside], random.Random(0), 1.0)
    assert should_answer([bot, aside, ChatLine("지우", "윤수봇 봤냐", "human", new=True, author_id=2, to_bot=True)], random.Random(0), 0)


def test_the_search_can_say_that_nothing_was_asked():
    question = detect_info_question("워프 이번 업뎃 뭐임")
    assert responder(FakeSearch(search=SearchAnswer([NOT_ASKED], "https://namu.wiki/w/x"))).answer_game(_game_history(), question) is None


def test_then_it_is_ordinary_talk(st):
    st.bot.responder.answer_game = lambda *a, **kw: None
    assert hears(st, (JIWOO, "윤수봇 메이플 이번 업뎃 뭐임", None, None)) == ["잡담"]
