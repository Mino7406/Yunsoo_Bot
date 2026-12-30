"""The buttons under a record: what they show, that anybody can press them, and that a page that is not there leaves the card as it was."""
import asyncio
from types import SimpleNamespace

import discord
import pytest

from bot.er.client import ErError
from bot.er.service import MODES, ErResult, ErService
from bot.games import gameprofiles, lol, overwatch, recordtabs as rt, valorant
from bot.games.gameprofiles import Page


def buttons(view):
    return [c for c in view.walk_children() if isinstance(c, discord.ui.Button)]


def said(view):
    return " ".join(c.content for c in view.walk_children() if isinstance(c, discord.ui.TextDisplay))


def blue(view):
    return [b.label for b in buttons(view) if b.style is discord.ButtonStyle.primary]


def test_every_game_has_its_pages_and_the_one_shown_is_blue():
    for game, (_, rows) in rt.TABS.items():
        for tab, label, _ in (t for row in rows for t in row):
            view = rt.card(game, tab, "Foo#KR1")
            assert blue(view) == [label] and view.total_children_count <= 40 and not any(b.disabled for b in buttons(view))
    assert [b.label for b in buttons(rt.card("lol", "all", "a"))] == ["전체", "솔랭", "자랭", "일반", "칼바람", "아레나"]


def test_the_pages_are_ones_the_sources_know():
    def keys(game):
        return {t[0] for row in rt.TABS[game][1] for t in row}
    assert keys("lol") <= set(lol.TABS) and keys("valorant") <= set(valorant.TABS) and keys("overwatch") <= set(overwatch.TABS)
    views = {rt.ER_VIEWS[k] for k in keys("er")}
    assert all(v in MODES or hasattr(ErService, f"_{v}") for v in views)


def test_no_lock_and_no_name_of_the_one_who_asked():
    view = rt.card("lol", "all", "Foo#KR1")
    assert not any("🔒" in str(b.emoji) for b in buttons(view)) and "요청자" not in said(view)


def test_an_account_too_long_for_a_button_goes_without():
    assert not buttons(rt.card("lol", "all", "가" * 90)) and all(len(b.custom_id) <= 100 for b in buttons(rt.card("valorant", "unrated", "가" * 75)))


class Press:
    def __init__(self, view, label, user=7):
        self.data = {"custom_id": next(b.custom_id for b in buttons(view) if b.label == label)}
        self.user, self.response, self.followup, self.shown, self.told = SimpleNamespace(id=user), self, self, [], []
        self.channel_id = 5
        self.type = discord.InteractionType.component

    async def edit_message(self, view):
        self.shown.append((view, None))

    async def edit_original_response(self, view, attachments=None):
        self.shown.append((view, attachments and attachments[0].fp.read()))

    async def send_message(self, text, ephemeral=False):
        self.told.append((text, ephemeral))

    async def send(self, text, ephemeral=False):
        self.told.append((text, ephemeral))


def make_bot(monkeypatch, **settings):
    def show(name, game, account, *a, tab="all", **kw):
        if tab == "arena":
            return ["그 닉으로는 전적이 안 나옴\nhttps://x"], []
        return [""], [("x.png", Page(f"{game} {account} {tab}".encode(), game, tab, account))]

    def lookup(view, nick):
        if view == "duo":
            raise ErError("unavailable")
        return ErResult(view, nick, [("x.png", f"{view} {nick}".encode())] if view != "playtime" else [])
    monkeypatch.setattr(gameprofiles, "show", show)

    def draw(name, game, account, tab):
        return show(name, game, account, tab=tab), []
    return SimpleNamespace(paused=False, data=SimpleNamespace(settings=settings), er_service=SimpleNamespace(lookup=lookup), draw_account=draw,
                           shown=(noted := []), note_record=lambda channel_id, files: noted.append((channel_id, *rt.game_of(*files[0]))))


def press(bot, game, tab, label, account="Foo Bar#KR1"):
    p = Press(rt.card(game, tab, account), label)
    assert rt.is_tab(p)
    asyncio.run(rt.press(bot, p))
    return p


def test_a_press_by_anybody_swaps_the_picture(monkeypatch):
    p = press(make_bot(monkeypatch), "lol", "all", "솔랭")
    waiting, (done, png) = p.shown[0][0], p.shown[1]
    assert "솔랭 전적 찾는 중" in said(waiting) and all(b.disabled for b in buttons(waiting)) and blue(waiting) == ["솔랭"]
    assert png == b"lol Foo Bar#KR1 solo" and blue(done) == ["솔랭"] and not p.told


def test_the_page_pressed_last_is_the_one_a_friend_is_shown_next(monkeypatch):
    bot = make_bot(monkeypatch)
    press(bot, "lol", "all", "솔랭")
    press(bot, "lol", "solo", "아레나")                                                   # there is none
    assert bot.shown == [(5, "lol", "solo")]


def test_a_page_that_is_not_there_leaves_the_card_and_tells_only_the_one_who_pressed(monkeypatch):
    bot = make_bot(monkeypatch)
    p = press(bot, "lol", "solo", "아레나")
    assert blue(p.shown[-1][0]) == ["솔랭"] and p.shown[-1][1] is None and p.told == [("그 닉으로는 전적이 안 나옴", True)]
    for label, why in (("듀오", "안 열림"), ("플레이타임", "기록이 없음")):
        p = press(bot, "er", "all", label, "찌우")
        assert blue(p.shown[-1][0]) == ["전체"] and why in p.told[0][0] and p.told[0][1]


def test_eternal_return_pages(monkeypatch):
    bot = make_bot(monkeypatch)
    assert press(bot, "er", "all", "코발트", "찌우").shown[-1][1] == b"cobalt \xec\xb0\x8c\xec\x9a\xb0"
    assert press(bot, "er", "cobalt", "실험체", "찌우").shown[-1][1].startswith(b"characters")
    (name, page), = rt.er_pages(ErResult("season", "찌우", [("s.png", b"x")]))
    assert (name, page, page.game, page.tab, page.account) == ("s.png", b"x", "er", "season", "찌우")


def test_switched_off_records_are_not_shown_by_old_buttons_either(monkeypatch):
    p = press(make_bot(monkeypatch, stats_enabled=False), "lol", "all", "솔랭")
    assert not p.shown and p.told == [("전적 검색 지금 꺼져있음", True)]


def test_a_card_that_will_not_send_goes_out_as_the_picture_alone():
    class Channel:
        def __init__(self):
            self.sent = []

        async def send(self, **kw):
            if "view" in kw:
                raise discord.HTTPException(SimpleNamespace(status=400, reason="no"), "no")
            self.sent.append(kw["file"].fp.read())
    channel = Channel()
    asyncio.run(rt.post(channel, Page(b"png", "lol", "all", "Foo#KR1")))
    assert channel.sent == [b"png"]


def test_icons_are_uploaded_once_and_kept_apart_from_the_logos(monkeypatch):
    monkeypatch.setattr(rt, "ICONS", {})
    made = []

    class Client:
        async def create_application_emoji(self, name, image):
            if name == "tab_lol_flex":
                raise RuntimeError("full")
            made.append(name)
            return f"<:{name}:12345678901234>"

    class Emoji(SimpleNamespace):
        def __str__(self):
            return f"<:{self.name}:1>"
    logo, there = Emoji(name="lol"), Emoji(name="tab_lol_solo")
    assert asyncio.run(rt.load_icons(Client(), [logo, there])) == [logo]
    assert "tab_lol_solo" not in made and rt.ICONS["lol_solo"] == "<:tab_lol_solo:1>" and "lol_flex" not in rt.ICONS and "loading" in rt.ICONS
    assert {str(b.emoji) for b in buttons(rt.card("lol", "all", "a")) if b.label == "자랭"} == {"👥"}      # a plain emoji in its place


@pytest.mark.parametrize("game", ["lol", "valorant", "overwatch"])
def test_the_page_asked_for_reaches_the_source(monkeypatch, game):
    got = {}
    module = {"lol": lol, "valorant": valorant, "overwatch": overwatch}[game]
    monkeypatch.setattr(module, "fetch", lambda *a, tab="all", **kw: got.setdefault("fetch", tab))
    monkeypatch.setattr(module, "card", lambda p, *a, tab="all", **kw: got.setdefault("card", tab).encode())
    tab = {"lol": "aram", "valorant": "tdm", "overwatch": "quick"}[game]
    _, files = gameprofiles.show("지우", game, "Foo#1234", "K", riot_key="R", tab=tab)
    page = files[0][1]
    assert got["card"] == tab and (page.game, page.tab, page.account) == (game, tab, "Foo#1234")
