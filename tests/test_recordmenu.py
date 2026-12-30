""""전적 보여줘" with no game: who it is about, what the card holds, and what its buttons, lists and forms do. No network."""
import asyncio
from types import SimpleNamespace

import pytest

import bot.main as main
from bot.er.intent import ErPlayer, ErPlayers
from bot.er.register import NicknameRegistrar
from bot.games import recordmenu as rm
from bot.games.accounts import Teaching
from bot.people import People, Person
from bot.persona import ChatLine
from bot.responder import Outcome
from tests.test_main_games import line, make_bot

ROSTER = {"박가람": 1, "가람": 1, "김지우": 2, "지우": 2, "우윤수": 3}
NAMES = {1: "박가람", 2: "김지우", 3: "우윤수"}
ME, REAL = (2, "김지우"), (3, "우윤수")


def ask(text, addressed=False):
    return rm.parse_ask(text, ME, ROSTER, NAMES, REAL, addressed)


@pytest.mark.parametrize("text", ["전적 보여줘", "전적보여줘", "내 전적 보여줘", "내전적보여줘", "전적 좀 보여줘", "전적 검색", "전적 조회해줘", "게임 전적 띄워줘", "전적 ㄱㄱ", "전적을 알려주셈"])
def test_asking_without_a_game_is_about_the_one_asking(text):
    assert ask(text) == ME


def test_a_friend_or_the_real_one_can_be_named():
    for text in ("가람이 전적 보여줘", "박가람 전적 좀 보여줘", "가람이꺼 전적 보여줘", "전적 보여줘 가람"):
        assert ask(text) == (1, "박가람"), text
    assert ask("니 전적 보여줘") == REAL and ask("우윤수 전적 보여줘") == REAL


@pytest.mark.parametrize("text", ["이리 전적 보여줘", "롤 전적 보여줘", "어제 전적 보여줘", "아무개 전적 보여줘", "리오 전적 보여줘", "사전적 의미 알려줘", "전적으로 동의함 알려줘",
                                  "전적 보여줄 수 있음?", "전적 왜 안 보여줘", "가람이 말고 지우 전적 보여줘", "점심 뭐먹지", "전적 ㅋㅋ", "전적 처참하네"])
def test_anything_more_than_that_is_left_to_the_other_answers(text):
    assert ask(text) is None


def test_the_bare_word_counts_only_when_said_to_the_bot():
    assert ask("전적") is None and ask("전적", addressed=True) == ME


# ---------------------------------------------------------------------------------------------------------------- the card
class Message:
    def __init__(self):
        self.deleted = False

    async def delete(self):
        self.deleted = True


class Channel:
    id = 5

    def __init__(self):
        self.views, self.messages = [], []

    async def send(self, view=None, **kw):
        self.views.append(view)
        self.messages.append(Message())
        return self.messages[-1]


class Press:
    """A Discord interaction by `user`, noting what was answered."""

    def __init__(self, user=2):
        self.user, self.edits, self.said, self.modal = SimpleNamespace(id=user), [], [], None
        self.response = self

    async def edit_message(self, view):
        self.edits.append(texts(view))

    async def edit_original_response(self, view):
        self.edits.append(texts(view))

    async def send_message(self, text, ephemeral=False):
        self.said.append((text, ephemeral))

    async def send_modal(self, modal):
        self.modal = modal

    async def defer(self):
        pass


def texts(view) -> str:
    return "\n".join(c.content for c in view.walk_children() if hasattr(c, "content"))


def find(view, what):
    return next(c for c in view.walk_children() if what in (getattr(c, "label", None) or getattr(c, "placeholder", None) or ""))


def shows(view):
    """The game of each "보기" button, top to bottom."""
    return [c.children[0].content.split("**")[1] for c in view.walk_children() if type(c).__name__ == "Section"]


@pytest.fixture
def bot(tmp_path, monkeypatch):
    bot = make_bot(tmp_path)
    bot.data.people = People([Person(1, "박가람"), Person(2, "김지우"), Person(3, "우윤수", target=True)])
    bot.er_service = SimpleNamespace(lookup_name=lambda n: None if n == "없는닉" else n)
    bot.er_players = ErPlayers([ErPlayer(2, "김지우", ["찌우"])], set())
    bot.registrar = NicknameRegistrar(None)
    for t in ((2, "김지우", "riot", "Jiwoo#KR1"), (2, "김지우", "steam", "76561190000000000"), (1, "박가람", "maple", "가_람")):
        bot.accounts.learn(Teaching(*t))
    bot.posted = []

    async def send(channel, outcome, quote=True):
        bot.posted.append(outcome)
        return []

    async def answer_er(history, found, channel_id=0):
        return Outcome([f"er {found[0].targets[0].nicknames[0]}"], None, False, files=[("er.png", b"x")])

    async def show(name, game, account):
        return ([f"{name} {game} {account}"], [(f"{game}.png", b"x")]) if "#0000" not in account else (["그 닉으로는 전적이 안 나옴"], [])
    monkeypatch.setattr(bot, "_send", send)
    monkeypatch.setattr(bot, "_answer_er", answer_er)
    monkeypatch.setattr(bot, "_show_account", show)
    return bot


def run(coro):
    return asyncio.run(coro)


def test_the_card_lists_what_is_on_file_and_leaves_the_rest_to_a_list(bot):
    async def go():
        view = rm.RecordMenu(bot, ME, line("전적 보여줘"), [], Channel())
        assert shows(view) == ["이터널 리턴", "롤", "발로란트", "스팀"]                      # one Riot ID covers two games
        said = texts(view)
        assert "김지우 전적" in said and "Jiwoo#KR1" in said and "76561190000000000" not in said   # a Steam number tells nobody anything
        assert [o.value for o in find(view, "계정 추가").options] == ["overwatch", "maple", "warframe"]
        others = find(view, "다른 사람").options
        assert [(o.label, o.description) for o in others] == [("박가람", "메이플")]
        assert view.total_children_count <= 40
    run(go())


def test_a_full_house_still_fits_in_one_message(bot):
    async def go():
        for g in ("overwatch", "maple"):
            bot.accounts.learn(Teaching(2, "김지우", g, "x"))
        bot.accounts.learn_id(2, "김지우", "warframe", "a" * 24)
        view = rm.RecordMenu(bot, ME, line("전적 보여줘"), [], Channel())
        assert len(shows(view)) == 7 and view.total_children_count <= 40
        assert "a" * 24 not in str(view.to_components())                                  # the Warframe code stays between them and the bot
    run(go())


def test_pressing_show_posts_the_record_and_takes_the_card_down(bot):
    async def go():
        channel = Channel()
        await bot._open_menu(channel, ME, line("전적 보여줘"), [])
        view, press = channel.views[0], Press()
        await next(c for c in view.walk_children() if type(c).__name__ == "Section" and "롤" in c.children[0].content).accessory.callback(press)
        assert "찾는 중" in press.edits[0]
        assert bot.posted[0].messages == ["김지우 lol Jiwoo#KR1"] and bot.posted[0].files and channel.messages[0].deleted
    run(go())


def test_the_card_waits_with_the_same_moving_icons_as_the_buttons_under_a_record(bot, monkeypatch):
    from bot.games import recordtabs
    monkeypatch.setitem(recordtabs.ICONS, "loading", "<a:tab_loading:1>")
    monkeypatch.setitem(recordtabs.ICONS, "dots", "<a:tab_dots:2>")

    async def go():
        view = rm.RecordMenu(bot, ME, line("전적 보여줘"), [], Channel())
        view._wait("steam", "바다_문어")
        said = str(view.to_components())
        assert "<a:tab_loading:1> 바다\\\\_문어 전적 찾는 중<a:tab_dots:2>" in said and "**스팀**" in said and "잠만" not in said
        press = Press()
        await submit(rm.NickModal(view, "warframe"), press, "A1" * 12)
        assert "김지우 전적 찾는 중" in press.edits[0] and "A1" * 12 not in press.edits[0]          # the code is not for everyone to read
    run(go())


def test_eternal_return_goes_through_its_own_answer(bot):
    async def go():
        view = rm.RecordMenu(bot, ME, line("전적 보여줘"), [], Channel())
        await view._show("er", "찌우")(Press())
        assert bot.posted[0].messages == ["er 찌우"]
        assert [p.name for p in bot._er_last[5][0]] == ["김지우"]                           # "어제는?" after it is about the same player
    run(go())


def test_a_record_that_does_not_come_out_brings_the_card_back(bot):
    async def go():
        bot.accounts.learn(Teaching(2, "김지우", "lol", "Gone#0000"))
        view, press = rm.RecordMenu(bot, ME, line("전적 보여줘"), [], Channel()), Press()
        await view._show("lol", "Gone#0000")(press)
        assert not bot.posted and "⚠️ 그 닉으로는 전적이 안 나옴" in press.edits[-1] and "롤" in press.edits[-1]
    run(go())


def test_only_the_one_who_asked_can_press(bot):
    async def go():
        view = rm.RecordMenu(bot, ME, line("전적 보여줘"), [], Channel())
        stranger = Press(user=1)
        assert await view.interaction_check(stranger) is False and stranger.said[0][1] is True   # said to them alone
        assert await view.interaction_check(Press(user=2)) is True
    run(go())


def test_picking_another_friend_redraws_the_card_for_them(bot):
    async def go():
        view, press = rm.RecordMenu(bot, ME, line("전적 보여줘"), [], Channel()), Press()
        menu = find(view, "다른 사람")
        menu._values = ["1"]
        await menu.callback(press)
        assert view.person == (1, "박가람") and shows(view) == ["메이플"] and "박가람 전적" in press.edits[0]
    run(go())


def submit(modal, press, nick, game=None):
    modal.nick._value = nick
    if game:
        modal.pick._values = [game]
    return modal.on_submit(press)


def test_an_added_nickname_is_remembered_only_when_its_record_came_out(bot):
    async def go():
        view, press = rm.RecordMenu(bot, ME, line("전적 보여줘"), [], Channel()), Press()
        await submit(rm.NickModal(view, "overwatch"), press, "Jiwoo#0000")
        assert "overwatch" not in bot.accounts.accounts(2) and "⚠️" in press.edits[-1] and not bot.posted
        await submit(rm.NickModal(view, "overwatch"), Press(), " Jiwoo#1234 ")
        assert bot.accounts.accounts(2)["overwatch"] == "Jiwoo#1234" and bot.posted[0].files
    run(go())


def test_an_eternal_return_nickname_is_checked_and_never_taken_from_its_owner(bot):
    async def go():
        view = rm.RecordMenu(bot, (1, "박가람"), line("전적 보여줘"), [], Channel())
        for nick, said in (("없는닉", "그런 닉 없음"), ("찌우", "김지우 닉임")):
            press = Press()
            await submit(rm.NickModal(view, "er"), press, nick)
            assert said in press.edits[-1] and bot.er_players.for_discord(1) is None
        await submit(rm.NickModal(view, "er"), Press(), "람쥐")
        assert bot.er_players.for_discord(1).nicknames == ["람쥐"] and bot.posted[0].messages == ["er 람쥐"]
    run(go())


def test_looking_a_nickname_up_remembers_nothing(bot):
    async def go():
        view = rm.RecordMenu(bot, ME, line("전적 보여줘"), [], Channel())
        modal = rm.NickModal(view, None)
        assert "warframe" not in [o.value for o in modal.pick.options]                    # that one goes by a private code
        await submit(modal, Press(), "딴사람#KR1", "lol")
        await submit(rm.NickModal(view, None), Press(), "남의닉", "er")
        assert [o.messages[0] for o in bot.posted] == ["딴사람#KR1 lol 딴사람#KR1", "er 남의닉"]
        assert bot.accounts.accounts(2) == {"riot": "Jiwoo#KR1", "steam": "76561190000000000"} and bot.er_players.for_discord(2).nicknames == ["찌우"]
    run(go())


def test_a_warframe_code_has_to_look_like_one(bot, monkeypatch):
    monkeypatch.setattr(bot, "_wf_fetch", lambda key, code, kind: (["Tenno 워프레임 프로필"], [("wf.png", b"x")]))

    async def go():
        view, press = rm.RecordMenu(bot, ME, line("전적 보여줘"), [], Channel()), Press()
        await submit(rm.NickModal(view, "warframe"), press, "Tenno")
        assert "24자리" in press.edits[-1] and bot.accounts.ids(2) == {}
        await submit(rm.NickModal(view, "warframe"), Press(), "A1" * 12)
        assert bot.accounts.ids(2) == {"warframe": "a1" * 12} and bot.posted
    run(go())


def test_asking_again_closing_and_waiting_too_long_take_the_card_down(bot):
    async def go():
        channel = Channel()
        for _ in range(2):
            await bot._open_menu(channel, ME, line("전적 보여줘"), [])
        assert [m.deleted for m in channel.messages] == [True, False]
        await find(channel.views[1], "닫기").callback(Press())
        assert channel.messages[1].deleted
        await bot._open_menu(channel, ME, line("전적 보여줘"), [])
        await channel.views[2].on_timeout()
        assert channel.messages[2].deleted
    run(go())


def test_the_bot_opens_it_for_a_bare_request_only(bot):
    def wanted(text):
        got = bot._menu_request([line(text)])
        return got and got[0]
    assert wanted("윤수봇 전적 보여줘") == ME and wanted("하이 엄윤수 가람이 전적 보여줘") == (1, "박가람")
    assert wanted("롤 전적 보여줘") is None
    bot.data.settings["stats_enabled"] = False                                            # 전적 검색 is off in /설정
    assert wanted("윤수봇 전적 보여줘") is None


def test_a_request_that_came_in_while_the_bot_was_writing_gets_its_own_turn():
    late = ChatLine("김지우", "전적 보여줘", "human", new=True, msg_id=1, author_id=2)
    assert main.needs_own_turn([late], None)
