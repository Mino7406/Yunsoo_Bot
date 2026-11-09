"""main.py's wiring of the other games and of account linking, with fake data (no network)."""
import asyncio
import random
from datetime import date
from types import SimpleNamespace

import bot.main as main
from bot.er.patchnote import PatchRequest
from bot.games.accounts import GameAccounts
from bot.games.ask import GameRequest
from bot.games.common import PatchEntry
from bot.people import People, Person
from bot.persona import ChatLine
from bot.responder import Outcome
from bot.session import ChannelSession
from config import load_config


def make_bot(tmp_path):
    people = People([Person(1, "이종률"), Person(2, "김민호")])
    bot = main.YunsooBot(load_config({"BOT_CHANNEL_ID": "5"}), SimpleNamespace(), lambda: ChannelSession(),
                         data=SimpleNamespace(people=people, settings={}), store=None)
    bot.accounts = GameAccounts(tmp_path / "accounts.json")
    return bot


def line(text, author="김민호", author_id=2):
    return ChatLine(author, text, "human", new=True, msg_id=1, author_id=author_id)


def flow(bot, text, **kw):
    return asyncio.run(bot._account_flow([line(text, **kw)], 5))


def test_a_friend_teaches_an_account_and_asks_for_it(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "describe_account", lambda name, game, acc: f"{name} {game}: {acc}")
    bot = make_bot(tmp_path)
    out = flow(bot, "하이 엄윤수 내 메이플 닉은 데스녀야")
    assert out.messages == ["ㅇㅋ 김민호 메이플 데스녀 외웠음"]
    assert bot.accounts.accounts(2) == {"maple": "데스녀"}
    assert flow(bot, "내 메이플 닉은 데스녀야").messages == ["ㅇㅋ 김민호 메이플 데스녀 알고 있음"]    # nothing new
    assert flow(bot, "메이플 전적 보여줘").messages == ["김민호 maple: 데스녀"]                       # no one named: the one asking
    assert flow(bot, "민호 메이플 닉 보여줘", author="이종률", author_id=1).messages == ["김민호 maple: 데스녀"]   # asked by someone else


def test_teaching_about_another_friend_by_name(tmp_path):
    bot = make_bot(tmp_path)
    out = flow(bot, "종률이 메이플 닉은 불꽃머리임")
    assert out.messages == ["ㅇㅋ 이종률 메이플 불꽃머리 외웠음"]
    assert bot.accounts.accounts(1) == {"maple": "불꽃머리"}           # kept under 종률's Discord ID, not the speaker's


def test_unknown_account_is_asked_for_and_the_next_message_is_the_answer(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "describe_account", lambda name, game, acc: f"{name} {game}: {acc}")
    bot = make_bot(tmp_path)
    assert flow(bot, "롤 계정 보여줘").messages == ["롤 닉 뭐임"]
    out = flow(bot, "Hide#KR1")                                        # their next words are the answer
    assert out.messages[0] in ("ㅇㅋ 외웠음", "알겠음 외움") and out.messages[1] == "김민호 lol: Hide#KR1"
    assert bot.accounts.accounts(2) == {"lol": "Hide#KR1"}
    assert flow(bot, "Hide#KR1") is None                               # no longer pending: ordinary talk again
    assert flow(bot, "종률이 롤 닉 보여줘").messages == ["이종률 롤 닉은 아직 모름. 알려주셈"]


def test_someone_elses_pending_question_is_not_answered_by_a_stranger(tmp_path):
    bot = make_bot(tmp_path)
    flow(bot, "롤 계정 보여줘")                                         # 민호 is asked
    assert flow(bot, "Hide#KR1", author="이종률", author_id=1) is None   # 종률's message is not 민호's answer
    assert bot.accounts.accounts(2) == {} and bot.accounts.accounts(1) == {}


def test_ordinary_talk_is_not_an_account_flow(tmp_path):
    bot = make_bot(tmp_path)
    assert flow(bot, "메이플 하자") is None
    assert flow(bot, "점심 뭐먹지") is None


class FakeAdapter:
    key, subject = "lol", "롤 챔피언"

    def patches(self):
        return [PatchEntry("u2", "26.22 패치 노트", "https://x/2", date(2026, 11, 4)),
                PatchEntry("u1", "26.21 패치 노트", "https://x/1", date(2026, 10, 21))]

    def heroes(self):
        return ["케일"]

    def facts(self, name):
        return f"[{name}] 기본 체력 670"

    def patch_text(self, entry):
        return ["케일", "재사용 대기시간: 12초 ⇒ 10초"]


def test_patch_request_sends_only_the_link(tmp_path):
    bot = make_bot(tmp_path)
    bot._rng = random.Random(0)
    out = asyncio.run(bot._answer_game_request([], GameRequest("patch", FakeAdapter(), patch=PatchRequest())))
    assert out.messages[1] == "**26.22 패치 노트**\nhttps://x/2" and len(out.messages) == 2
    old = asyncio.run(bot._answer_game_request([], GameRequest("patch", FakeAdapter(), patch=PatchRequest(previous=True))))
    assert old.messages[1].startswith("**26.21")
    near = asyncio.run(bot._answer_game_request([], GameRequest("patch", FakeAdapter(), patch=PatchRequest(day=date(2026, 10, 25)))))
    assert near.messages[0] == "그 날짜 건 없고 제일 가까운 거 가져옴"


def test_hero_request_gets_facts_and_patch_lines_for_the_commentary(tmp_path):
    bot = make_bot(tmp_path)
    seen = {}

    def answer(history, facts, subject="", live=False, max_lines=3):
        seen.update(facts=facts, subject=subject)
        return Outcome(["케일 쎔"], None, False)

    bot.responder = SimpleNamespace(answer_character=answer)
    out = asyncio.run(bot._answer_game_request([], GameRequest("hero", FakeAdapter(), names=["케일"])))
    assert out.messages == ["케일 쎔"] and seen["subject"] == "롤 챔피언"
    assert "기본 체력 670" in seen["facts"][0] and "재사용 대기시간: 12초 ⇒ 10초" in seen["facts"][0]   # numbers and the patch line


def test_a_failing_source_is_a_shrug_not_a_crash(tmp_path):
    bot = make_bot(tmp_path)
    bot._rng = random.Random(0)

    class Broken(FakeAdapter):
        def patches(self):
            raise main.NewsError("down")

    out = asyncio.run(bot._answer_game_request([], GameRequest("patch", Broken(), patch=PatchRequest())))
    assert len(out.messages) == 1 and "https" not in out.messages[0]


def test_trend_question_is_answered_from_the_galleries(tmp_path):
    from bot.er.community import GalleryRow
    from bot.er.trends import TrendWatcher

    class G:
        def rows(self, recommended=False, page=1):
            return [GalleryRow(1, "리오 너프 소식", "icon_txt", 1100, 18, 43, "2026-11-09 16:00:00"),
                    GalleryRow(2, "점심 추천좀", "icon_txt", 300, 2, 4, "2026-11-09 16:01:00")]

    bot = make_bot(tmp_path)
    bot.trend_watchers = {"eternal_return": TrendWatcher(G()), "internet": TrendWatcher(G())}
    seen = {}

    def answer(history, facts, subject="", live=False, max_lines=3, extra=""):
        seen.update(facts=facts, subject=subject, live=live, lines=max_lines, extra=extra)
        return Outcome(["리오 너프 얘기 많음"], None, False)

    bot.responder = SimpleNamespace(answer_character=answer)
    out = asyncio.run(bot._answer_trend([], ["eternal_return"]))
    assert out.messages == ["리오 너프 얘기 많음"] and seen["live"] and seen["lines"] == 4
    assert "[이리갤 개념글" in seen["facts"][0] and "리오 너프 소식 (추천 18, 조회 1,100, 댓글 43)" in seen["facts"][0]
    assert "욕설·선정적" in seen["extra"]                                   # the brief says what not to repeat

    assert bot._trend_request([line("요즘 이리갤 뭐 얘기함")], 5) == ["eternal_return"]
    assert bot._trend_request([line("점심 뭐먹지")], 5) is None


def test_trend_with_nothing_available_is_a_shrug(tmp_path):
    from bot.er.news import NewsError

    class Down:
        def snapshot(self, pages=2):
            raise NewsError("down")

    bot = make_bot(tmp_path)
    bot._rng = random.Random(0)
    bot.trend_watchers = {"lol": Down()}
    out = asyncio.run(bot._answer_trend([], ["lol"]))
    assert len(out.messages) == 1 and "갤러리" in out.messages[0] or "트렌드" in out.messages[0]


def test_a_game_term_question_is_searched_when_only_character_names_show_the_game(tmp_path):
    from bot.gameinfo import detect_info_question
    assert detect_info_question("마커스 매그너스 맷돌 돌리기가 뭔지알아?").game == "eternal_return"   # 마커스 is one of its keywords
    assert detect_info_question("그게 뭔지 알아?") is None                                           # no game anywhere
    bot = make_bot(tmp_path)
    bot.charinfo = SimpleNamespace(names=lambda: ["매그너스", "아야", "리오"])
    assert bot._info_question("매그너스 맷돌 뭔지알아?").game == "eternal_return"                       # a character that is not also a word
    assert bot._info_question("아야 뭔지알아?") is None                                               # "아야" is also "ouch"
    assert bot._info_question("매그너스 밥먹음") is None                                              # no question
