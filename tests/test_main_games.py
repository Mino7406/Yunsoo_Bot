"""main.py's wiring of the other games and of account linking, with fake data (no network)."""
import asyncio
import random
from datetime import date, datetime, timezone
from types import SimpleNamespace

import bot.main as main
from bot.er.news import Post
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
    people = People([Person(1, "이종률"), Person(2, "김민호"), Person(3, "우윤수", target=True)])
    bot = main.YunsooBot(load_config({"BOT_CHANNEL_ID": "5", "TARGET_USER_ID": "3"}), SimpleNamespace(), lambda: ChannelSession(),
                         data=SimpleNamespace(people=people, settings={}), store=None)
    bot.accounts = GameAccounts(tmp_path / "accounts.json")
    return bot


def line(text, author="김민호", author_id=2):
    return ChatLine(author, text, "human", new=True, msg_id=1, author_id=author_id)


def flow(bot, text, **kw):
    return asyncio.run(bot._account_flow([line(text, **kw)], 5))


def test_a_friend_teaches_an_account_and_asks_for_it(tmp_path, monkeypatch):
    monkeypatch.setattr(main.gameprofiles, "show", lambda name, game, acc, key="", get=None: ([f"{name} {game}: {acc}"], []))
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
    monkeypatch.setattr(main.gameprofiles, "show", lambda name, game, acc, key="", get=None: ([f"{name} {game}: {acc}"], []))
    bot = make_bot(tmp_path)
    assert flow(bot, "롤 계정 보여줘").messages == ["롤 닉 뭐임"]
    out = flow(bot, "Hide#KR1")                                        # their next words are the answer
    assert out.messages[0] in ("ㅇㅋ 외웠음", "알겠음 외움") and out.messages[1] == "김민호 lol: Hide#KR1"
    assert bot.accounts.accounts(2) == {"lol": "Hide#KR1"}
    assert flow(bot, "Hide#KR1") is None                               # no longer pending: ordinary talk again
    asked = flow(bot, "종률이 롤 닉 보여줘").messages                    # nobody knows it: the owner himself is asked
    assert asked[0] == "<@1> 롤 닉 뭐임" and "내 롤 닉은" in asked[1]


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
    assert out.cards == [("롤", "patch", "26.22 패치 노트", "https://x/2", date(2026, 11, 4))] and len(out.messages) == 1  # a card, not a bare link
    old = asyncio.run(bot._answer_game_request([], GameRequest("patch", FakeAdapter(), patch=PatchRequest(previous=True))))
    assert old.cards[0][2] == "26.21 패치 노트"
    near = asyncio.run(bot._answer_game_request([], GameRequest("patch", FakeAdapter(), patch=PatchRequest(day=date(2026, 10, 25)))))
    assert near.messages[0] == "그 날짜 건 없고 제일 가까운 거 가져옴"


def test_hero_request_gets_facts_and_patch_lines_for_the_commentary(tmp_path):
    bot = make_bot(tmp_path)
    seen = {}

    def answer(history, facts, subject="", game=""):
        seen.update(facts=facts, subject=subject)
        return Outcome(["케일 쎔"], None, False)

    bot.responder = SimpleNamespace(answer_character=answer)
    out = asyncio.run(bot._answer_game_request([], GameRequest("hero", FakeAdapter(), names=["케일"])))
    assert out.messages == ["케일 쎔"] and seen["subject"] == "롤 챔피언"
    assert "기본 체력 670" in seen["facts"][0] and "재사용 대기시간: 12초 ⇒ 10초" in seen["facts"][0]   # numbers and the patch line


class Asked:
    """The responder: what an answer about a patch is given, and whether the web is searched."""
    def __init__(self):
        self.calls = []

    def answer_game(self, history, question, given=None, asked=None, names=None):
        self.calls.append((question, given))
        return Outcome(["케일 버프"], None, False)


def changes(tmp_path, adapter, **asked):
    bot = make_bot(tmp_path)
    bot.responder = Asked()
    out = asyncio.run(bot._answer_game_request([], GameRequest("changes", adapter, patch=PatchRequest(**asked))))
    assert out.messages == ["케일 버프"]
    return bot.responder.calls


def test_what_changed_is_answered_from_the_whole_note(tmp_path):
    (question, given), = changes(tmp_path, FakeAdapter())
    assert question.game == "lol" and [(f.url, f.day) for f in given] == [("https://x/2", date(2026, 11, 4)), ("https://x/1", date(2026, 10, 21))]
    assert given[0].text == "26.22 패치 노트\n케일\n재사용 대기시간: 12초 ⇒ 10초"          # a short one: the note before it comes along
    (_, given), = changes(tmp_path, FakeAdapter(), previous=True)
    assert [f.url for f in given] == ["https://x/1"]                                        # one was asked for by name: only that one


def test_a_long_note_comes_alone_and_says_where_it_was_cut(tmp_path):
    class Long(FakeAdapter):
        def patch_text(self, entry):
            return ["케일의 체력이 670에서 650으로 감소했습니다."] * 5000
    (_, given), = changes(tmp_path, Long())
    assert len(given) == 1 and len(given[0].text) < 41_000 and given[0].text.endswith("(뒤는 너무 길어서 잘림)")


def test_a_note_that_cannot_be_read_is_looked_up_on_the_web(tmp_path):
    class Pictures(FakeAdapter):                # MapleStory's notes are pictures, ZZZ's pages are drawn by scripts
        def patch_text(self, entry):
            return []

    class Broken(FakeAdapter):
        def patches(self):
            raise main.NewsError("down")
    for adapter, asked in ((Pictures(), {}), (Broken(), {}), (FakeAdapter(), {"day": date(2026, 9, 1)})):   # ... and no note of that day
        (question, given), = changes(tmp_path, adapter, **asked)
        assert question.game == "lol" and question.domains and not given


def test_eternal_return_is_asked_the_same_way(tmp_path):
    bot = make_bot(tmp_path)
    post = Post(7, "2026.11.05 - 13.1 패치노트", "", datetime(2026, 11, 5, 5, tzinfo=timezone.utc), "patchnote", "https://er/7")
    news = SimpleNamespace(posts=lambda kind, page: [post] if page == 1 else [], text=lambda i: "레니\n공격력 30 -> 28")
    bot.patchnotes = main.PatchNotes(news)
    bot.game_adapters = [FakeAdapter()]
    req = bot._game_request([line("이리 이번 패치 누가 너프됨?")], 5)
    assert (req.kind, req.adapter.key) == ("changes", "eternal_return")
    bot.responder = Asked()
    asyncio.run(bot._answer_game_request([], req))
    (question, given), = bot.responder.calls
    assert question.game == "eternal_return" and "공격력 30 -> 28" in given[0].text and given[0].url == "https://er/7"
    assert bot._game_request([line("롤 이번 패치 누가 너프됨?")], 5).adapter.key == "lol"


def test_a_failing_source_is_a_shrug_not_a_crash(tmp_path):
    bot = make_bot(tmp_path)
    bot._rng = random.Random(0)

    class Broken(FakeAdapter):
        def patches(self):
            raise main.NewsError("down")

    out = asyncio.run(bot._answer_game_request([], GameRequest("patch", Broken(), patch=PatchRequest())))
    assert len(out.messages) == 1 and "https" not in out.messages[0]


def test_a_game_term_question_is_searched_when_only_character_names_show_the_game(tmp_path):
    from bot.gameinfo import detect_info_question
    assert detect_info_question("마커스 매그너스 맷돌 돌리기가 뭔지알아?").game == "eternal_return"   # 마커스 is one of its keywords
    assert detect_info_question("그게 뭔지 알아?") is None                                           # no game anywhere
    bot = make_bot(tmp_path)
    bot.charinfo = SimpleNamespace(names=lambda: ["매그너스", "아야", "리오"])
    assert bot._info_question("매그너스 맷돌 뭔지알아?").game == "eternal_return"                       # a character that is not also a word
    assert bot._info_question("아야 뭔지알아?") is None                                               # "아야" is also "ouch"
    assert bot._info_question("매그너스 밥먹음") is None                                              # no question


def test_the_bot_asks_the_owner_for_an_account_nobody_knows(tmp_path, monkeypatch):
    monkeypatch.setattr(main.gameprofiles, "show", lambda name, game, acc, key="", get=None: ([f"{name} {game}: {acc}"], []))
    bot = make_bot(tmp_path)
    out = flow(bot, "윤수 워프레임 닉 뭐임")
    assert out.messages[0] == "<@3> 워프레임 닉 뭐임" and "내 워프레임 닉은" in out.messages[1]      # the real 윤수 is asked, by mention
    assert bot._acct_pending[(5, 3)][0] == "warframe"

    again = flow(bot, "윤수 워프 닉 뭐임", author="이종률", author_id=1)
    assert "<@3>" not in again.messages[0] and "방금 본인한테 물어봤음" in again.messages[0]              # not nagged twice in an hour

    # he answers with just the nickname...
    answered = flow(bot, "Tenno7", author="우윤수", author_id=3)
    assert answered.messages[1] == "우윤수 warframe: Tenno7" and bot.accounts.accounts(3) == {"warframe": "Tenno7"}
    # ...and from then on anyone asking gets it
    assert flow(bot, "윤수 워프 닉 뭐임").messages == ["우윤수 warframe: Tenno7"]
    assert flow(bot, "진짜윤수 워프레임 계정 보여줘").messages == ["우윤수 warframe: Tenno7"]


def test_he_can_also_answer_in_a_full_sentence_later(tmp_path):
    bot = make_bot(tmp_path)
    flow(bot, "윤수 워프레임 닉 뭐임")
    out = flow(bot, "내 워프레임 닉은 Tenno7이야", author="우윤수", author_id=3)
    assert "외" in out.messages[0]                                      # "외웠음" / "알겠음 외움": it was remembered, either way
    assert bot.accounts.accounts(3) == {"warframe": "Tenno7"}          # the ending "이야" is not part of the name


def test_the_answer_window_for_someone_else_is_longer_and_then_it_expires(tmp_path, monkeypatch):
    bot = make_bot(tmp_path)
    t = {"now": 1_000_000.0}
    monkeypatch.setattr(main.time, "time", lambda: t["now"])
    flow(bot, "윤수 워프레임 닉 뭐임")
    t["now"] += 600                                              # ten minutes later: still waiting (he may have been away)
    assert (5, 3) in bot._acct_pending and flow(bot, "점심 뭐먹지", author="우윤수", author_id=3) is None
    assert (5, 3) in bot._acct_pending                           # an ordinary message does not use it up
    t["now"] += 400                                              # past 15 minutes
    flow(bot, "Tenno7", author="우윤수", author_id=3)
    assert bot.accounts.accounts(3) == {} and (5, 3) not in bot._acct_pending   # too late: just chat


def test_calling_the_bot_by_name_is_not_asking_about_the_real_one(tmp_path):
    bot = make_bot(tmp_path)
    out = flow(bot, "윤수야 메이플 전적 보여줘")                   # 야 = calling the bot: it is about the one asking
    assert out.messages == ["메이플 닉 뭐임"] and "<@3>" not in out.messages[0]


def test_a_stats_card_that_came_out_gets_a_verdict_under_it(tmp_path, monkeypatch):
    def show(name, game, acc, key="", get=None):
        main.cards.render_card("maple", acc, "라라", "Lv.284 · 월드 랭킹 680074위", None, [("레벨", "Lv.284")])   # what a real card does
        return [f"{name} {game}: {acc}"], [("maple.png", b"\x89PNG")]
    monkeypatch.setattr(main.gameprofiles, "show", show)
    seen = []
    bot = make_bot(tmp_path)
    bot.responder = SimpleNamespace(answer_character=lambda history, facts, subject, live, n, extra: (seen.append((facts, subject)), Outcome(["오 280 넘네"], None, False))[1])
    out = flow(bot, "정기검진 메이플 전적 보여줘")
    assert out.messages == ["정기검진 maple: 정기검진", "오 280 넘네"] and len(out.files) == 1
    assert "Lv.284" in " ".join(seen[0][0]) and "정기검진" in seen[0][1]
    bot.responder = SimpleNamespace(answer_character=lambda *a: 1 / 0)                  # a failing verdict never loses the card
    assert flow(bot, "정기검진 메이플 전적 보여줘").messages == ["정기검진 maple: 정기검진"]


def test_a_link_a_friend_hands_over_is_read_and_told(tmp_path, monkeypatch):
    bot = make_bot(tmp_path)
    history = [line("이거 읽고 정리해줘 https://example.com/news")]
    assert bot._link_request(history) == "https://example.com/news"
    monkeypatch.setattr(main.webread, "read", lambda url: ["주소: " + url, "스팀 겨울 세일이 시작됨", "할인율은 최대 90%"])
    seen = []
    bot.responder = SimpleNamespace(answer_character=lambda history, facts, subject, live, n, extra: (seen.append(facts), Outcome(["겨울 세일 시작이라 함"], None, False))[1])
    out = asyncio.run(bot._answer_link(history, "https://example.com/news"))
    assert out.messages == ["겨울 세일 시작이라 함"] and "할인율은 최대 90%" in seen[0]
    monkeypatch.setattr(main.webread, "read", lambda url: (_ for _ in ()).throw(ValueError("not a public address")))
    assert "링크" in asyncio.run(bot._answer_link(history, "http://127.0.0.1/x")).messages[0]            # a refused address is said plainly


class _Chan:
    id = 5

    def __init__(self, fail_views=False):
        self.sent, self.fail_views = [], fail_views

    def typing(self):
        class _T:
            async def __aenter__(self_): return None
            async def __aexit__(self_, *a): return False
        return _T()

    async def send(self, content=None, *, view=None, **kw):
        if view is not None and self.fail_views:
            raise RuntimeError("components v2 unsupported")
        self.sent.append(("view" if view is not None else "text", content))
        return SimpleNamespace(id=len(self.sent), content=content or "")


def test_a_requested_patch_note_goes_out_as_the_intro_and_then_a_card(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "TYPING_BEFORE_FIRST_S", 0)
    monkeypatch.setattr(main, "split_delays", lambda texts: [0] * len(texts))
    bot = make_bot(tmp_path)
    bot._rng = random.Random(0)
    out = asyncio.run(bot._answer_game_request([], GameRequest("patch", FakeAdapter(), patch=PatchRequest())))
    ch = _Chan()
    asyncio.run(bot._send(ch, out, False))
    assert [k for k, _ in ch.sent] == ["text", "view"]
    broken = _Chan(fail_views=True)           # an old library or a Discord hiccup: the plain link still goes out
    asyncio.run(bot._send(broken, out, False))
    assert broken.sent[-1] == ("text", "**26.22 패치 노트**\nhttps://x/2")


def test_eternal_return_patch_request_is_a_card_too(tmp_path):
    from bot.er.news import Post
    from bot.er.patchnote import PatchNotes
    from datetime import datetime, timezone
    post = Post(2, "2026.11.12 - 12.8 패치노트", "", datetime(2026, 11, 11, 20, tzinfo=timezone.utc), "patchnote", "https://er/2")
    bot = make_bot(tmp_path)
    bot._rng = random.Random(0)
    bot.patchnotes = PatchNotes(SimpleNamespace(posts=lambda category, page=1: [post] if page == 1 else []))
    out = asyncio.run(bot._answer_patch(PatchRequest()))
    assert out.cards == [("이터널 리턴", "patch", "2026.11.12 - 12.8 패치노트", "https://er/2", date(2026, 11, 12))] and len(out.messages) == 1


def test_reshow_sends_the_last_card_again_even_after_a_restart(tmp_path):
    bot = make_bot(tmp_path)
    marker = "[카드: 오버워치 · 새 패치노트 | 오버워치 패치 노트 - 2026년 11월 6일 | 11월 6일 게시 | https://x/ow]"
    history = [ChatLine("김민호", "옵치 패치노트 보여줘", "human"), ChatLine("윤수봇", "이거 보셈", "bot"), ChatLine("윤수봇", marker, "bot"),
               ChatLine("김민호", "다시 보여줘", "human", new=True)]
    spec = bot._reshow_card(history)[0]
    assert spec[:4] == ("오버워치", "patch", "오버워치 패치 노트 - 2026년 11월 6일", "https://x/ow") and spec[4].month == 11 and spec[4].day == 6
    assert bot._reshow_card(history[:3] + [ChatLine("김민호", "롤 하고 싶다", "human", new=True)]) is None
    assert bot._reshow_card([ChatLine("김민호", "다시 보여줘", "human", new=True)]) is None      # nothing to show again


def test_message_text_reads_a_card_from_its_components():
    from datetime import date as d
    from bot.games.card import notice_card
    from discord import components as c
    comps = [c._component_factory(x) for x in notice_card("롤", "patch", "26.21 패치 노트", "https://x/1", d(2026, 10, 29)).to_components()]
    msg = SimpleNamespace(content="", attachments=[], stickers=[], components=comps)
    assert main._message_text(msg).startswith("[카드: 롤 · 새 패치노트 | 26.21 패치 노트")
    assert main._message_text(SimpleNamespace(content="", attachments=[], stickers=[], components=[])) == "[임베드]"


def test_reshow_also_works_on_a_link_posted_before_cards_existed(tmp_path):
    bot = make_bot(tmp_path)
    history = [ChatLine("김민호", "옵치 패치노트 보여줘", "human"), ChatLine("윤수봇", "이거 보셈", "bot"),
               ChatLine("윤수봇", "**오버워치 패치 노트 - 2026년 11월 6일** https://overwatch.blizzard.com/ko-kr/news/patch-notes/live/2026/11/", "bot"),
               ChatLine("김민호", "다시보여줘", "human", new=True)]
    spec = bot._reshow_card(history)[0]
    assert spec[0] == "오버워치" and spec[1] == "patch" and spec[3].startswith("https://overwatch.blizzard.com")


def test_reshow_sends_every_part_of_a_multi_part_patch_note(tmp_path):
    bot = make_bot(tmp_path)
    marks = [f"[카드: 이터널 리턴 · 새 패치노트 | 13.0 패치노트 Part.{i} - {t} (2026.11.12) | 11월 11일 게시 | https://er/{i}]"
             for i, t in ((1, "메인"), (2, "실험체 및 아이템"), (3, "럼블 아웃"))]
    history = [ChatLine("윤수봇", m, "bot") for m in marks] + [ChatLine("김민호", "다시 보여줘", "human", new=True)]
    specs = bot._reshow_card(history)
    assert [s[3] for s in specs] == ["https://er/1", "https://er/2", "https://er/3"]


def test_a_patch_note_request_gives_all_parts_of_a_multi_part_patch(tmp_path):
    from types import SimpleNamespace as NS
    from bot.er.patchnote import PatchNotes
    bot = make_bot(tmp_path)
    bot._rng = random.Random(0)
    posts = [NS(id=3 - i, title=f"13.0 패치노트 Part.{3 - i} - x (2026.11.12)", url=f"https://er/{3 - i}", day=date(2026, 11, 11),
                created=3 - i) for i in range(3)]          # the board lists the newest first: Part.3 on top
    bot.patchnotes = PatchNotes(SimpleNamespace(posts=lambda category, page=1: posts if page == 1 else []))
    out = asyncio.run(bot._answer_patch(PatchRequest()))
    assert [c[3] for c in out.cards] == ["https://er/1", "https://er/2", "https://er/3"]


def test_a_game_name_alone_after_a_patch_card_asks_for_that_games_patch_note(tmp_path):
    from bot.games.ask import detect_game_request
    from bot.games.riot import LeagueOfLegends
    from bot.games.others import Overwatch
    bot = make_bot(tmp_path)
    bot.game_adapters = [LeagueOfLegends(), Overwatch()]
    marker = "[카드: 발로란트 · 새 패치노트 | 발로란트 13.10 패치 노트 | 11월 10일 게시 | https://playvalorant.com/x]"
    history = [ChatLine("윤수봇", marker, "bot"), ChatLine("김민호", "오버워치도", "human", new=True)]
    assert bot._also_patch(history, "오버워치도") == "오버워치 패치노트"
    req = detect_game_request(bot._also_patch(history, "오버워치도"), bot.game_adapters, context=None)
    assert req is not None and req.kind == "patch" and req.adapter.key == "overwatch"
    assert bot._also_patch(history, "이리도") == "이리 패치노트"                       # Eternal Return too
    assert bot._also_patch(history, "오버워치 하고 싶다") == "오버워치 하고 싶다"         # ordinary talk is left alone
    assert bot._also_patch([ChatLine("김민호", "오버워치도", "human", new=True)], "오버워치도") == "오버워치도"   # no patch note shown before
    assert bot._also_patch([ChatLine("윤수봇", "ㅋㅋ", "bot")], "오버워치도") == "오버워치도"


def test_coupon_question_is_answered_with_a_line_and_cards(tmp_path, monkeypatch):
    from bot.er.coupons import Coupon
    c = Coupon("ABC12345", None, "2026.11.30 23:59 (KST)까지", "가을 쿠폰", "https://x/1", 1, "https://img/c.png", posted=date(2026, 11, 3))
    monkeypatch.setattr(main, "coupon_answer", lambda archive, req, rng: ("지금 되는 쿠폰 이거임", [("coupon", c, False)]))
    monkeypatch.setattr(main, "TYPING_BEFORE_FIRST_S", 0)
    monkeypatch.setattr(main, "split_delays", lambda texts: [0] * len(texts))
    bot = make_bot(tmp_path)
    out = asyncio.run(bot._answer_coupons(SimpleNamespace()))
    assert out.messages == ["지금 되는 쿠폰 이거임"] and out.cards[0][1] is c
    ch = _Chan()
    asyncio.run(bot._send(ch, out, False))
    assert [k for k, _ in ch.sent] == ["text", "view"]
    broken = _Chan(fail_views=True)           # no cards available: the old text form still goes out
    asyncio.run(bot._send(broken, out, False))
    assert any("ABC12345" in (t or "") for _, t in broken.sent)


def test_stats_switch_off_makes_stat_questions_plain_chat(tmp_path, monkeypatch):
    monkeypatch.setattr(main.gameprofiles, "show", lambda name, game, acc, key="", get=None: ([f"{name} {game}: {acc}"], []))
    bot = make_bot(tmp_path)
    asks = ["내 메이플 닉은 데스녀야", "메이플 전적 보여줘", "롤 계정 보여줘", "종률이 메이플 닉은 불꽃머리임"]
    for text in asks:                                           # on: every one of them is answered (account flow)
        assert flow(bot, text) is not None, text
    (tmp_path / "off").mkdir()
    bot = make_bot(tmp_path / "off")
    bot.data.settings["stats_enabled"] = False
    for text in asks:                                           # off: nothing is taught, looked up or asked
        assert flow(bot, text) is None, text
    assert bot.accounts.accounts(2) == {} and bot.accounts.accounts(1) == {}
    bot.er_players, bot.er_service = object(), object()         # the Eternal Return lookup is not even tried
    assert bot._er_request([line("이리 전적 보여줘")], 5) is None


def test_a_stat_question_while_stats_are_off_gets_the_off_line_or_a_brush_off(tmp_path):
    from bot.responder import ER_REFUSALS
    bot = make_bot(tmp_path)
    called = lambda text: ChatLine("김민호", text, "human", new=True, msg_id=1, author_id=2, to_bot=True)
    assert bot._feature_off_line([called("윤수야 롤 전적 보여줘")]) is None                       # on: not this function's business
    bot.data.settings["stats_enabled"] = False
    seen = {bot._feature_off_line([called("윤수야 롤 전적 보여줘")]) for _ in range(80)}
    assert any("꺼져있음" in s for s in seen) and any(s in ER_REFUSALS for s in seen) and None not in seen
    assert bot._feature_off_line([called("윤수야 점심 뭐먹지")]) is None                            # other talk is untouched
    assert bot._feature_off_line([ChatLine("김민호", "롤 전적 보여줘", "human", new=True, msg_id=1, author_id=2)]) is None  # not addressed to him
