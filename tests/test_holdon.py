"""What the bot says while a record is being looked up."""
import asyncio
import random
import time
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest

from bot import holdon
from bot.games import gameprofiles
from bot.games.accounts import Teaching
from tests.stage import GARAM, Stage


@pytest.fixture
def quick(monkeypatch):
    monkeypatch.setattr(holdon, "AFTER_S", 0.05)
    monkeypatch.setattr(holdon, "AGAIN_S", 0.05)


class Channel:
    """Writes down what happens in it, in order."""

    def __init__(self, broken=False):
        self.log, self.broken = [], broken

    @asynccontextmanager
    async def typing(self):
        self.log.append("typing")
        yield
        self.log.append("typed")

    async def send(self, text):
        if self.broken:
            raise RuntimeError("no permission")
        self.log.append(text)
        await asyncio.sleep(0.01)                     # the answer may come right while it is being sent

        async def edit(content):
            self.log.append(content)

        async def delete():
            self.log.append("gone")
        return SimpleNamespace(id=1, edit=edit, delete=delete)


def look_up(channel, seconds, begins=True):
    async def run():
        async with holdon.waiting(channel, random.Random(1)):
            if begins:
                holdon.begin()
                holdon.begin()                        # two records in one message: still one word
            await asyncio.sleep(seconds)
            await holdon.over()
            channel.log.append("answer")
    asyncio.run(run())
    return channel.log


def test_a_word_is_said_when_it_takes_long_and_is_gone_with_the_answer(quick):
    typing, word, gone, typed, answer = look_up(Channel(), 0.08)
    assert (typing, gone, typed, answer) == ("typing", "gone", "typed", "answer") and word in holdon.WORDS


def test_the_word_changes_while_it_goes_on(quick):
    log = look_up(Channel(), 0.45)
    said = log[1:log.index("gone")]
    assert said[0] in holdon.WORDS and sorted(said[1:]) == sorted(holdon.STILL) and log.count("gone") == 1        # and then stays


def test_a_quick_answer_or_ordinary_talk_gets_no_word(quick):
    assert look_up(Channel(), 0.01) == ["typing", "typed", "answer"] and look_up(Channel(), 0.08, begins=False) == ["answer"]


def test_a_word_that_is_just_being_sent_when_the_answer_comes_does_not_stay(quick):
    log = look_up(Channel(), 0.055)
    assert log[-3:] == ["gone", "typed", "answer"] or log == ["typing", "typed", "answer"]


def test_the_answer_comes_even_if_the_word_cannot_be_said(quick):
    assert look_up(Channel(broken=True), 0.08)[-1] == "answer"
    holdon.begin()                                    # outside of a message, as when a button is pressed: nothing


def test_the_word_is_gone_when_the_lookup_crashes(quick):
    channel = Channel()

    async def run():
        async with holdon.waiting(channel, random.Random(1)):
            holdon.begin()
            await asyncio.sleep(0.08)
            raise ValueError
    with pytest.raises(ValueError):
        asyncio.run(run())
    assert "gone" in channel.log


@pytest.mark.parametrize("text", ["윤수봇 가람이 롤 보여줘", "윤수봇 가람이 스팀 보여줘", "윤수봇 가람이 메이플 보여줘", "윤수봇 가람이 이리 전적 보여줘"])
def test_every_record_asked_for_in_words_says_so_and_posts_only_the_picture(tmp_path, monkeypatch, quick, text):
    from bot.er.intent import ErPlayer
    stage = Stage(tmp_path, monkeypatch)
    for game, account in (("lol", "Foo#KR1"), ("steam", "76561190000000001"), ("maple", "도토리")):
        stage.bot.accounts.learn(Teaching(GARAM, "박가람", game, account))
    stage.bot.registrar.save(stage.bot.er_players, ErPlayer(GARAM, "박가람", ["떠돌이"]))
    show, look = stage.show, stage.bot.er_service.lookup
    monkeypatch.setattr(gameprofiles, "show", lambda *a, **kw: time.sleep(0.15) or show(*a, **kw))
    stage.bot.er_service.lookup = lambda *a, **kw: time.sleep(0.15) or look(*a, **kw)
    out = stage.turn(text)
    assert len(out) == 2 and out[0] in holdon.WORDS and not any(name in out[1] for name in ("박가람", "잡담")), out


def test_a_question_that_is_searched_on_the_web_says_so_too(tmp_path, monkeypatch, quick):
    from bot.responder import Outcome
    stage = Stage(tmp_path, monkeypatch)
    stage.bot.responder.answer_game = lambda *a, **kw: time.sleep(0.15) or Outcome(["하드 스우가 줌"], None, False)
    out = stage.turn("윤수봇 메이플 이번 업뎃 뭐임")
    assert len(out) == 2 and out[0] in holdon.WORDS and out[1] == "하드 스우가 줌", out


# ------------------------------------------------------------------------------------ talk that turns out to need the web
def chats(stage, *replies, search, during=lambda: None):
    """The bot with its real way of answering: only the model and the web are made up. during: what happens while it searches."""
    from bot.persona import ExampleIndex
    from bot.responder import Responder
    from tests.test_persona import data
    from tests.test_responder import FakeSearch
    d = data()
    d.settings.update(gif_enabled=False, reaction_enabled=False, sticker_enabled=False)
    model = FakeSearch(*replies, search=search)
    research = model.research

    def slow(*a, **kw):
        during()
        time.sleep(0.15)
        return research(*a, **kw)
    model.research = slow
    stage.bot.responder = Responder(d, ExampleIndex(d.examples), model, rng=random.Random(0))
    return model


def says(text, **over):
    from bot.llm import LLMReply
    return LLMReply(True, [text], None, **over)


def test_a_search_he_starts_in_the_middle_of_talk_says_so(tmp_path, monkeypatch, quick):
    from tests.test_responder import looked_up
    stage = Stage(tmp_path, monkeypatch)
    model = chats(stage, says("잘 모르겠음", look_up=True), says("ㄴㄴ T1이 이김"), search=looked_up("T1이 우승했다"))
    out = stage.turn("윤수봇 월드 파이널 제타가 우승한 거 맞지?")
    assert len(model.search_calls) == 1 and len(out) == 2 and out[0] in holdon.WORDS and out[1].startswith("ㄴㄴ T1이 이김"), out


def test_what_is_said_during_a_search_does_not_start_it_over(tmp_path, monkeypatch, quick):
    from tests.test_responder import looked_up
    stage = Stage(tmp_path, monkeypatch)
    model = chats(stage, says("잘 모르겠음", look_up=True), says("ㄴㄴ T1이 이김"), search=looked_up("T1이 우승했다"),
                  during=lambda: stage.session.on_human_message(stage.channel.say(GARAM, "가람", "멈췄냐"), invoked=False))
    out = stage.turn("윤수봇 월드 파이널 제타가 우승한 거 맞지?")
    assert out[-1].startswith("ㄴㄴ T1이 이김") and len(model.search_calls) == 1
    assert len(stage.session.take_pending()) == 1                 # answered on its own turn, not forgotten


def test_the_word_is_nothing_the_bot_has_said(tmp_path, monkeypatch, quick):
    from bot.responder import Outcome
    stage, seen = Stage(tmp_path, monkeypatch), []

    def respond(history):
        if not seen:
            stage.session.on_human_message(stage.channel.say(GARAM, "가람", "나도 궁금"), invoked=False)
        seen.append([l.text for l in history])
        return Outcome(["몰?루"], None, False)
    stage.bot.responder.respond = respond
    stage.bot.responder.answer_game = lambda *a, **kw: time.sleep(0.15)             # it finds that nothing was asked: back to talk
    out = stage.turn("윤수봇 메이플 이번 업뎃 뭐임")
    assert out[0] in holdon.WORDS and len(seen) == 2 and "나도 궁금" in seen[1] and out[0] not in seen[1]
