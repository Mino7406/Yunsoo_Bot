import json
import random
from pathlib import Path

from bot.settings import DEFAULTS, apply_changes, choose_reaction, format_settings, load_settings, save_settings


def test_load_merges_defaults(tmp_path: Path):
    p = tmp_path / "settings.json"
    p.write_text('{"gif_probability": 0.5}', encoding="utf-8")
    s = load_settings(p)
    assert s["gif_probability"] == 0.5 and s["reaction_enabled"] is True and s == {**DEFAULTS, "gif_probability": 0.5}


def test_apply_changes_takes_percent_and_clamps():
    s = apply_changes(dict(DEFAULTS), gif=False, gif_percent=150, reaction=True, reaction_percent=30, emoji=False)
    assert s["gif_enabled"] is False and s["gif_probability"] == 1.0
    assert s["reaction_enabled"] is True and s["reaction_probability"] == 0.3 and s["emoji_enabled"] is False


def test_apply_changes_none_keeps_values():
    s = apply_changes(dict(DEFAULTS))
    assert s == DEFAULTS


def test_save_roundtrip(tmp_path: Path):
    p = tmp_path / "settings.json"
    save_settings(p, {**DEFAULTS, "gif_probability": 0.4})
    assert json.loads(p.read_text(encoding="utf-8"))["gif_probability"] == 0.4


def test_format_settings_shows_percent():
    text = format_settings({**DEFAULTS, "gif_probability": 0.25})
    assert "GIF" in text and "25%" in text


def test_choose_reaction_respects_switch_probability_and_usability():
    emojis = [{"emoji": "<:stopass:862308255850168340>", "count": 260}, {"emoji": "🦆", "count": 742}]
    on = {**DEFAULTS, "reaction_enabled": True, "reaction_probability": 1.0}
    assert choose_reaction(random.Random(0), {**on, "reaction_enabled": False}, emojis, set()) is None
    assert choose_reaction(random.Random(0), {**on, "reaction_probability": 0.0}, emojis, set()) is None
    # custom emoji not usable here -> only 🦆
    assert {choose_reaction(random.Random(i), on, emojis, set()) for i in range(30)} == {"🦆"}
    picks = {choose_reaction(random.Random(i), on, emojis, {862308255850168340}) for i in range(60)}
    assert picks == {"🦆", "<:stopass:862308255850168340>"}


def _texts(view):
    out = []

    def walk(c):
        if isinstance(getattr(c, "content", None), str):
            out.append(c.content)
        for ch in getattr(c, "children", None) or []:
            walk(ch)
        if getattr(c, "accessory", None) is not None:
            out.append("BTN:" + (c.accessory.label or ""))
        if getattr(c, "label", None) and getattr(c, "url", None) is None and type(c).__name__ == "Button":
            out.append("BTN:" + c.label)
    for c in view.children:
        walk(c)
    return " | ".join(out)


def test_settings_panel_shows_all_values():
    import asyncio
    from bot.settings_ui import SettingsView

    async def build(s):
        return SettingsView(s, save=None)
    t = _texts(asyncio.run(build({**DEFAULTS, "gif_probability": 0.25, "reaction_enabled": False})))
    assert "확률 25%" in t and "BTN:꺼짐" in t and "자발적 발언" in t and "게임 결과 알림" in t and "사실 학습" in t and "밈 학습" in t


def test_apply_changes_new_switches_and_percents():
    s = apply_changes(dict(DEFAULTS), unprompted=False, fact_learning=False, meme_learning=True,
                      sticker_percent=40, gif_reply_percent=200, sticker_reply_percent=0)
    assert (s["unprompted_enabled"], s["fact_learning_enabled"], s["meme_learning_enabled"]) == (False, False, True)
    assert (s["sticker_probability"], s["gif_reply_probability"], s["sticker_reply_probability"]) == (0.4, 1.0, 0.0)
    assert s["er_watch_enabled"] is True and s["unprompted_enabled"] is False  # separate switches
    assert apply_changes(s, er_watch=False)["er_watch_enabled"] is False


def test_parse_percent():
    from bot.settings_ui import parse_percent
    assert parse_percent("30") == 30 and parse_percent(" 7% ") == 7
    assert parse_percent("150") == 100 and parse_percent("-3") == 0
    assert parse_percent("") is None and parse_percent("많이") is None


# --- the red 중지 button and who may use /설정 --------------------------------------

def test_only_the_three_admins_may_use_settings():
    from bot.settings import ADMIN_IDS, is_admin
    assert ADMIN_IDS == {374042750682791938, 339993938679169024, 457437911869161472}
    assert all(is_admin(i) for i in ADMIN_IDS)
    assert not is_admin(123) and not is_admin(0)


def test_pause_is_off_by_default_and_toggles_through_apply_changes():
    assert DEFAULTS["paused"] is False
    s = apply_changes(dict(DEFAULTS), paused=True)
    assert s["paused"] is True and apply_changes(s)["paused"] is True       # untouched when not asked
    assert apply_changes(s, paused=False)["paused"] is False


def test_panel_shows_state_and_a_red_stop_button_that_turns_green_to_resume():
    import asyncio

    import discord

    from bot.settings_ui import SettingsView

    async def build(s):
        return SettingsView(s, save=None)

    running = asyncio.run(build(dict(DEFAULTS)))
    assert running.pause_btn.label == "윤수봇 중지" and running.pause_btn.style == discord.ButtonStyle.danger
    assert "작동 중" in _texts(running)

    paused = asyncio.run(build({**DEFAULTS, "paused": True}))
    assert paused.pause_btn.label == "윤수봇 재개" and paused.pause_btn.style == discord.ButtonStyle.success
    assert "중지됨" in _texts(paused) and paused.children[0].accent_colour.value == 0xE03131


def test_panel_buttons_refuse_everyone_but_the_admins():
    import asyncio
    from types import SimpleNamespace

    from bot.settings_ui import SettingsView

    sent = []

    async def respond(text, ephemeral):
        sent.append((text, ephemeral))

    def interaction(uid):
        return SimpleNamespace(user=SimpleNamespace(id=uid), response=SimpleNamespace(send_message=respond))

    async def run():
        view = SettingsView(dict(DEFAULTS), save=None)
        return (await view.interaction_check(interaction(374042750682791938)),
                await view.interaction_check(interaction(42)))

    allowed, denied = asyncio.run(run())
    assert allowed is True and denied is False
    assert sent == [("이 설정은 관리자만 쓸 수 있음", True)]


def test_home_and_news_panels_build_and_toggle_games():
    import asyncio

    from bot.settings import NEWS_GAMES
    from bot.settings_ui import DeleteView, NewsView, SettingsHome, source_line

    async def build():
        s = dict(DEFAULTS)
        home = SettingsHome(s, None)
        news = NewsView({**s, "news_off": ["lol"]}, None)
        news2 = NewsView({**s, "news_off": ["lol"]}, None, page=1)
        dele = DeleteView(s, None, None, [(1, 2, "롤 | 패치")], picked=(1, 2, "롤 | 패치"))
        return home, news, news2, dele
    home, news, news2, dele = asyncio.run(build())
    assert "AI 설정" in _texts(home) and "소식 설정" in _texts(home)
    t = _texts(news)
    t2 = _texts(news2)
    # seven games to a page, two pages; each game row has its on/off button (롤 is switched off)
    assert all(name in t + t2 for _, name, _ in NEWS_GAMES) and t.count("BTN:켜짐") + t.count("BTN:꺼짐") == 7
    assert "BTN:꺼짐" in t and "BTN:꺼짐" not in t2 and "BTN:1 / 2" in t and "BTN:2 / 2" in t2
    assert "지울까요" in _texts(dele)
    assert news.to_components() and news2.to_components()  # each page builds under discord's component limits
    assert source_line("롤", None) == "⏳ **롤** — 아직 확인 전"
    assert source_line("롤", {"ok": 100, "fails": 0}) == "✅ **롤** — <t:100:R>"
    assert source_line("롤", {"ok": 100, "fails": 2}) == "⚠️ **롤** — 연속 2회 실패 (마지막 성공 <t:100:R>)"
    assert t.count("⏳ 확인 전") == 7 and t2.count("⏳ 확인 전") == len(NEWS_GAMES) - 7


def test_apply_changes_news_toggle_and_pause():
    s = apply_changes(dict(DEFAULTS), news_toggle="lol")
    assert s["news_off"] == ["lol"] and apply_changes(s, news_toggle="lol")["news_off"] == []
    assert apply_changes(s, news_paused=True)["news_paused"] is True and DEFAULTS["news_off"] == []


def test_parse_message_ref_and_home_has_the_delete_row():
    import asyncio

    from bot.settings_ui import SettingsHome, parse_message_ref
    assert parse_message_ref("https://discord.com/channels/1/22/333") == (22, 333)
    assert parse_message_ref(" 123456789012345678 ") == (None, 123456789012345678)
    assert parse_message_ref("abc") is None and parse_message_ref("12") is None

    async def build():
        return SettingsHome(dict(DEFAULTS), None)
    assert "봇 메시지 삭제" in _texts(asyncio.run(build()))


def _roster_bot(folder, friends=2):
    import json
    from types import SimpleNamespace
    people = [{"discord_id": i + 1, "name": f"친구{i:02d}"} for i in range(friends)]
    (folder / "people.json").write_text(json.dumps(people), encoding="utf-8")
    (folder / "game_accounts.json").write_text(json.dumps({str(p["discord_id"]): {"name": p["name"], "accounts": {
        "riot": f"Foo_bar_{p['discord_id']}#KR1", "overwatch": f"Foo#{p['discord_id']:04d}"}} for p in people[:-1]}), encoding="utf-8")
    return SimpleNamespace(cfg=SimpleNamespace(persona_dir=folder))


class _Press:
    """An admin (or somebody else) pressing a button."""

    def __init__(self, user_id):
        from types import SimpleNamespace
        self.user, self.response, self.view, self.sent = SimpleNamespace(id=user_id), self, None, []

    async def edit_message(self, view):
        self.view = view

    async def send_message(self, content=None, file=None, ephemeral=False):
        self.sent.append((content, file, ephemeral))


def _button(view, label):
    return next(b for b in view.walk_children() if getattr(b, "label", None) == label)


def test_the_roster_lists_every_game_with_who_is_on_file_and_who_is_not(tmp_path):
    import asyncio

    from bot.settings import ADMIN_IDS
    from bot.settings_ui import SettingsHome

    async def run():
        bot, press = _roster_bot(tmp_path), _Press(next(iter(ADMIN_IDS)))
        home = SettingsHome(dict(DEFAULTS), None, bot)
        assert "등록 현황" in _texts(home) and home.to_components()
        row = next(s for s in home.walk_children() if type(s).__name__ == "Section" and "등록 현황" in s.children[0].content)
        await row.accessory.callback(press)
        seen = press.view
        await _button(seen, "txt로 받기").callback(press)
        await _button(seen, "뒤로").callback(press)
        return seen, press, await seen.interaction_check(_Press(1))
    seen, press, stranger = asyncio.run(run())
    t = _texts(seen)
    assert seen.to_components() and "명단 2명" in t and "이터널 리턴 · 0명" in t and "롤 · 1명" in t and "발로란트 · 1명" in t
    assert r"**친구00** Foo\_bar\_1#KR1" in t and "-# 아직 없음: 친구01" in t                    # an account's underscores are no italics
    (_, file, private), = press.sent
    said = file.fp.read().decode("utf-8-sig")
    assert private and file.filename.endswith(".txt") and "[롤] 1명 등록됨\r\n친구00 = Foo_bar_1#KR1" in said
    assert "봇 메시지 삭제" in _texts(press.view) and not stranger


def test_the_roster_gets_the_characters_nexon_knows_of(tmp_path, monkeypatch):
    """It is there at once with what is on file; who has more MapleStory characters is looked up behind it."""
    import asyncio
    import dataclasses

    from bot.games import maplechar
    from bot.settings_ui import SettingsHome
    from tools import account_list
    st, admin = _editor(tmp_path, monkeypatch)
    st.bot.cfg, views = dataclasses.replace(st.bot.cfg, nexon_api_key="K"), []
    monkeypatch.setattr(account_list, "collect", lambda folder: ({"1": "박가람"}, {"maple": {"1": st.bot.accounts.characters(1)}}))

    async def draw(view):
        views.append(view)
    admin.edit_message = admin.edit_original_response = draw

    async def run(found, during=None):
        monkeypatch.setattr(maplechar, "others", lambda name, key: (during and during(), found)[1])
        views.clear()
        row = next(s for s in SettingsHome(dict(DEFAULTS), None, st.bot).walk_children() if type(s).__name__ == "Section" and "등록 현황" in s.children[0].content)
        await row.accessory.callback(admin)
        return ["불꽃머리" in _texts(v) for v in views]
    assert asyncio.run(run([])) == [False]                                       # nobody new: it is not drawn again
    assert asyncio.run(run(["불꽃머리"])) == [False, True]
    assert asyncio.run(run(["불꽃머리"])) == [True]
    st.bot.accounts.forget(1, "maple", "불꽃머리")
    leave = lambda: asyncio.run(views[-1].interaction_check(admin))
    assert asyncio.run(run(["단풍잎"], leave)) == [False] and "단풍잎" in st.bot.accounts.characters(1)     # the admin went on meanwhile


def test_a_long_roster_goes_over_pages_that_fit_and_leaves_nobody_out(tmp_path):
    import asyncio

    from bot.settings_ui import RosterView, roster_pages
    from tools.account_list import collect

    async def run():
        found = collect(_roster_bot(tmp_path, 90).cfg.persona_dir)
        views = [RosterView(dict(DEFAULTS), None, None, found, page) for page in range(len(roster_pages(*found)))]
        for v in views:
            v.to_components()
        return views
    views = asyncio.run(run())
    assert len(views) > 2 and all(v.content_length() <= 4000 and v.total_children_count <= 40 for v in views)
    everything = "".join(_texts(v) for v in views)
    assert all(everything.count(f"Foo#{i:04d}") == 1 and everything.count(f"_{i}#KR1") == 2 for i in range(1, 90))
    assert _button(views[0], "이전").disabled and not _button(views[0], "다음").disabled and _button(views[-1], "다음").disabled


def test_stats_switch_in_settings_and_panel():
    import asyncio

    from bot.settings_ui import SettingsView
    assert DEFAULTS["stats_enabled"] is True and apply_changes(dict(DEFAULTS), stats=False)["stats_enabled"] is False

    async def build():
        return SettingsView({**DEFAULTS, "stats_enabled": False}, None)
    t = _texts(asyncio.run(build()))
    assert "전적 검색" in t and t.index("밈 학습") < t.index("전적 검색")


def test_two_admins_with_the_panel_open_do_not_undo_each_other():
    import asyncio
    from types import SimpleNamespace

    from bot.settings_ui import SettingsView

    live = dict(DEFAULTS)
    ctx = SimpleNamespace(data=SimpleNamespace(settings=live))

    async def save(new):
        live.clear()
        live.update(new)

    async def edit_message(view):
        pass
    click = SimpleNamespace(user=SimpleNamespace(id=1), response=SimpleNamespace(edit_message=edit_message))

    async def run():
        a = SettingsView(dict(live), save, ctx)      # both opened from the same snapshot
        b = SettingsView(dict(live), save, ctx)
        await a._apply(click, gif=False)             # one admin turns GIF off ...
        await b._toggler("sticker", "sticker_enabled", True)(click)   # ... the other turns stickers off from the old card
    asyncio.run(run())
    assert live["gif_enabled"] is False and live["sticker_enabled"] is False


def test_reaction_chance_is_set_apart_for_called_and_uncalled():
    import asyncio
    from bot.settings_ui import PERCENT_FIELDS, REPLY_PERCENT_FIELDS, SettingsView
    s = apply_changes(dict(DEFAULTS), reaction_percent=30, ambient_reaction_percent=7)
    assert (s["reaction_probability"], s["ambient_reaction_probability"]) == (0.3, 0.07)

    async def build(st):
        return SettingsView(st, save=None)
    t = _texts(asyncio.run(build(s)))
    assert "호출 시 30%" in t and "호출 없을 때 7%" in t and "BTN:받아치기 확률" in t
    for fields in (PERCENT_FIELDS, REPLY_PERCENT_FIELDS):   # Discord: at most 5 inputs a modal, labels up to 45 characters
        assert len(fields) <= 5 and all(len(f[3]) <= 45 for f in fields)
    assert {f[0] for f in PERCENT_FIELDS + REPLY_PERCENT_FIELDS} >= {"gif_percent", "reaction_percent", "ambient_reaction_percent",
                                                                    "sticker_percent", "gif_reply_percent", "sticker_reply_percent"}


def test_unprompted_kinds_get_their_own_shares_in_settings():
    import asyncio
    import inspect
    from bot.settings_ui import UNPROMPTED_PERCENT_FIELDS, SettingsView
    from bot.unprompted import KIND_WEIGHTS
    assert sum(KIND_WEIGHTS.values()) == 1.0     # the defaults read as plain percentages
    s = apply_changes(dict(DEFAULTS), unprompted_emoji_percent=50, unprompted_sticker_percent=0, unprompted_gif_percent=10,
                      unprompted_line_percent=30, unprompted_eom_percent=10)
    assert (s["unprompted_emoji_share"], s["unprompted_sticker_share"], s["unprompted_line_share"]) == (0.5, 0.0, 0.3)
    assert apply_changes(s)["unprompted_emoji_share"] == 0.5                     # untouched when not asked

    async def build(st):
        return SettingsView(st, save=None)
    t = _texts(asyncio.run(build(dict(DEFAULTS))))
    assert "이모지 32% · 스티커 4% · GIF 20% · 한마디 20% · 엄 24%" in t and "BTN:자발적 발언 비율" in t
    t = _texts(asyncio.run(build(apply_changes(dict(DEFAULTS), unprompted_emoji_percent=100, unprompted_sticker_percent=0,
                                               unprompted_gif_percent=0, unprompted_line_percent=100, unprompted_eom_percent=0))))
    assert "이모지 50% · 스티커 0% · GIF 0% · 한마디 50% · 엄 0%" in t               # relative shares: the real chance is shown
    params = inspect.signature(apply_changes).parameters
    assert len(UNPROMPTED_PERCENT_FIELDS) <= 5 and all(len(f[3]) <= 45 and f[0] in params for f in UNPROMPTED_PERCENT_FIELDS)
    assert len("자발적 발언 비율 (합이 100이 아니면 비율대로)") <= 45                 # Discord's modal title limit


# ----------------------------------------------------------------------------------------------- 등록 현황 > 수정
def _editor(tmp_path, monkeypatch):
    """A bot with two friends on file, and an admin who presses things."""
    import dataclasses

    from bot.er.intent import ErPlayer
    from bot.games.accounts import Teaching
    from bot.settings import ADMIN_IDS
    from tests.stage import GARAM, JIWOO, Stage

    class Admin(_Press):
        async def defer(self):
            pass

        async def send_modal(self, modal):
            self.modal = modal

        async def edit_original_response(self, view):
            self.view = view

        async def open(self, view, label, **typed):
            """Press the button (by its row, or its own label), type into the form that comes and send it off. -> the card afterwards."""
            row = next((s for s in view.walk_children() if type(s).__name__ == "Section" and f"**{label}**" in s.children[0].content), None)
            await (row.accessory if row else _button(view, label)).callback(self)
            self.offered = {key: box.default for key, box in getattr(self.modal, "_inputs", {}).items()}
            for key, box in self.modal._inputs.items() if hasattr(self.modal, "_inputs") else [("name", self.modal._name)]:
                box._value = typed.get(key, box.default or "")
            await self.modal.on_submit(self)
            self.view.to_components()
            return self.view
    st = Stage(tmp_path, monkeypatch, er_nicks=("찌우", "떠돌이", "불꽃머리"))
    st.bot.cfg = dataclasses.replace(st.bot.cfg, persona_dir=tmp_path)
    for game, account in (("riot", "Foo#KR1"), ("maple", "도토리"), ("steam", "76561190000000001")):
        st.bot.accounts.learn(Teaching(GARAM, "박가람", game, account))
    st.bot.steam_book.register(["박가람", "람쥐"], "76561190000000001")
    st.bot.registrar.save(st.bot.er_players, ErPlayer(JIWOO, "김지우", ["찌우"], ("지우개",)))
    return st, Admin(next(iter(ADMIN_IDS)))


def test_a_person_is_picked_from_the_roster_and_every_game_can_be_corrected_or_deleted(tmp_path, monkeypatch):
    import asyncio
    import json

    from bot.settings_ui import RosterView
    from tests.stage import GARAM, JIWOO
    from tools.account_list import collect
    st, admin = _editor(tmp_path, monkeypatch)

    async def run():
        roster = RosterView(dict(DEFAULTS), None, st.bot, collect(tmp_path))
        await _button(roster, "수정").callback(admin)
        people = admin.view
        people.to_components()
        menu = next(c for c in people.walk_children() if type(c).__name__ == "Select")
        assert [o.label for o in menu.options] == ["김지우", "박가람", "우윤수"]
        assert [o.description for o in menu.options] == ["이터널 리턴", "롤 · 발로란트 · 메이플 · 스팀", "아직 없음"]
        menu._values = [str(GARAM)]
        await menu.callback(admin)
        card = admin.view
        assert "**롤 · 발로란트**\nFoo#KR1" in _texts(card) and "**이터널 리턴**\n-# 아직 없음" in _texts(card)
        assert card.total_children_count <= 40 and not await card.interaction_check(_Press(1))

        card = await admin.open(card, "롤 · 발로란트", valorant="Bar#KR2")
        assert admin.offered == {"lol": "Foo#KR1", "valorant": "Foo#KR1"}
        assert "✅ 롤 · 발로란트 저장함" in _texts(card) and "롤 Foo#KR1 / 발로란트 Bar#KR2" in _texts(card)
        card = await admin.open(card, "메이플", maple="")                                        # emptied = deleted
        card = await admin.open(card, "오버워치", overwatch=" Foo#1234 ")
        card = await admin.open(card, "이터널 리턴", er="떠돌이")
        card = await admin.open(card, "워프레임 계정 코드", **{"code:warframe": "0123456789ABCDEF01234567"})
        assert "0123" not in _texts(card) and "등록됨" in _texts(card)
        card = await admin.open(card, "스팀", steam="https://steamcommunity.com/id/foo_bar/")
        return card
    card = asyncio.run(run())
    assert "https://steamcommunity.com/id/foo" in _texts(card)
    assert json.loads((tmp_path / "accounts.json").read_text(encoding="utf-8"))[str(GARAM)] == {
        "name": "박가람", "accounts": {"steam": "foo_bar", "lol": "Foo#KR1", "valorant": "Bar#KR2", "overwatch": "Foo#1234"},
        "ids": {"warframe": "0123456789abcdef01234567"}}
    assert json.loads((tmp_path / "steam.json").read_text(encoding="utf-8")) == {"foo_bar": ["박가람", "람쥐"]}       # the nickname moves along
    assert [p.nicknames for p in st.bot.er_players.players()] == [["찌우"], ["떠돌이"]]
    assert st.turn("윤수봇 박가람 옵치 보여줘")[0] == "overwatch: Foo#1234 (all)" and st.turn("윤수봇 람쥐 스팀 보여줘")[0] == "steam foo_bar"

    async def empty():
        from bot.settings_ui import PersonView
        view = PersonView(dict(DEFAULTS), None, st.bot, (JIWOO, "김지우"))
        return await admin.open(view, "이터널 리턴", er="")
    assert "**이터널 리턴**\n-# 아직 없음" in _texts(asyncio.run(empty()))
    assert [r["name"] for r in json.loads((tmp_path / "er_players.json").read_text(encoding="utf-8"))] == ["박가람"]


def test_a_mistyped_account_is_told_and_changes_nothing(tmp_path, monkeypatch):
    import asyncio

    from bot.settings_ui import PersonView
    from tests.stage import GARAM
    st, admin = _editor(tmp_path, monkeypatch)
    before = {f.name: f.read_bytes() for f in tmp_path.iterdir()}

    async def run():
        for label, typed, wrong in (("롤 · 발로란트", {"lol": "Foo"}, "닉네임#KR1"), ("오버워치", {"overwatch": "Foo"}, "닉네임#1234"),
                                    ("이터널 리턴", {"er": "없는닉"}, "없는닉 닉이 없음"), ("이터널 리턴", {"er": "찌우"}, "이미 김지우 닉"),
                                    ("스팀", {"steam": "20201234567"}, "17자리"), ("메이플", {"maple": "도토리 묵"}, "띄어쓰기 없이"),
                                    ("워프레임 계정 코드", {"code:warframe": "abc"}, "24자리")):
            card = await admin.open(PersonView(dict(DEFAULTS), None, st.bot, (GARAM, "박가람")), label, **typed)
            assert "⚠️" in _texts(card) and wrong in _texts(card) and "바뀐 건 없음" in _texts(card), label
        card = await admin.open(PersonView(dict(DEFAULTS), None, st.bot, (GARAM, "박가람")), "메이플")
        assert "그대로 둠" in _texts(card)
    asyncio.run(run())
    assert {f.name: f.read_bytes() for f in tmp_path.iterdir()} == before


def test_a_name_is_changed_wherever_it_stands(tmp_path, monkeypatch):
    import asyncio
    import json

    from bot.games.accounts import Teaching
    from bot.names import guest_id
    from bot.people import People
    from bot.settings_ui import PersonView
    from tests.stage import GARAM
    st, admin = _editor(tmp_path, monkeypatch)
    (tmp_path / "people.json").write_text(json.dumps([{"discord_id": GARAM, "name": "박가람", "note": "n"}]), encoding="utf-8")
    st.bot.accounts.learn(Teaching(guest_id("람보"), "람보", "maple", "불꽃머리"))

    async def rename(who, name):
        return _texts(await admin.open(PersonView(dict(DEFAULTS), None, st.bot, who), "이름 바꾸기", name=name))
    assert "이미 다른 사람임" in asyncio.run(rename((GARAM, "박가람"), "김지우")) and "이름으로 못 씀" in asyncio.run(rename((GARAM, "박가람"), "오늘"))
    assert "## 최하늘" in asyncio.run(rename((GARAM, "박가람"), " 최하늘 "))
    people = People.load(tmp_path / "people.json")
    assert people.names() == ["최하늘"] and people.name_for(GARAM, "") == "최하늘" and "n" in people.roster_text()
    assert st.bot.steam_book.names_of("76561190000000001") == ["최하늘", "람쥐"]
    assert st.turn("윤수봇 하늘이 메이플 보여줘")[0] == "maple 도토리"

    asyncio.run(rename((guest_id("람보"), "람보"), "고길동"))                    # known by name only: nobody else gets that number
    assert (guest_id("고길동"), "고길동") in st.bot.accounts.people() and not st.bot.accounts.accounts(guest_id("람보"))
    assert st.turn("윤수봇 고길동 메이플 보여줘")[0] == "maple 불꽃머리"


def _keys(tmp_path, monkeypatch, answers):
    """A bot that has a Riot and a Nexon key, an admin, and services that answer the way `answers` says for each key."""
    import dataclasses

    from bot import apikeys
    st, admin = _editor(tmp_path, monkeypatch)
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text("RIOT_API_KEY=RGAPI-old-0000\n", encoding="utf-8")
    st.bot.cfg = dataclasses.replace(st.bot.cfg, riot_api_key="RGAPI-old-0000", nexon_api_key="live_old_0000", steam_api_key="", henrik_api_key="")
    admin.asked, admin.drawn = [], []
    monkeypatch.setattr(apikeys, "check", lambda key, value, get=None: (admin.asked.append(value), answers[value])[1])

    async def draw(view):
        admin.view = view
        admin.drawn.append(_texts(view))
        assert not any(value in str(view.to_components()) for value in answers)         # no key is ever shown again
    admin.edit_message = admin.edit_original_response = draw
    return st, admin


def _row(view, label):
    return next(s for s in view.walk_children() if type(s).__name__ == "Section" and f"**{label}**" in s.children[0].content)


def test_the_key_card_says_which_keys_work(tmp_path, monkeypatch):
    import asyncio

    from bot.settings_ui import SettingsHome
    st, admin = _keys(tmp_path, monkeypatch, {"RGAPI-old-0000": "denied", "live_old_0000": "ok"})

    async def run():
        await _row(SettingsHome(dict(DEFAULTS), None, st.bot), "API 키").accessory.callback(admin)
        return {label: (_row(admin.view, label).children[0].content.rsplit("\n", 1)[1], _row(admin.view, label).accessory.label)
                for label in ("라이엇", "넥슨", "스팀", "HenrikDev")}
    rows = asyncio.run(run())
    assert rows == {"라이엇": ("❌ 거절됨 · 새 키가 필요함", "바꾸기"), "넥슨": ("✅ 작동 중", "바꾸기"),
                    "스팀": ("➖ 키 없음", "넣기"), "HenrikDev": ("➖ 키 없음", "넣기")}
    assert len(admin.drawn) == 2 and admin.drawn[0].count("⏳ 확인 중") == 2              # it is there at once, the answers come behind it
    assert sorted(admin.asked) == ["RGAPI-old-0000", "live_old_0000"]


def test_a_key_is_typed_into_the_settings_and_works_from_then_on(tmp_path, monkeypatch):
    import asyncio

    from bot.settings_ui import SettingsHome
    st, admin = _keys(tmp_path, monkeypatch, {"RGAPI-old-0000": "denied", "live_old_0000": "ok", "RGAPI-new-0000": "ok", "RGAPI-bad-0000": "denied"})

    async def run():
        await _row(SettingsHome(dict(DEFAULTS), None, st.bot), "API 키").accessory.callback(admin)
        admin.asked.clear()
        refused = _texts(await admin.open(admin.view, "라이엇", key="RGAPI-bad-0000"))
        kept = st.bot.cfg.riot_api_key
        offered = admin.offered
        nonsense = _texts(await admin.open(admin.view, "라이엇", key="그냥 말"))
        taken = _texts(await admin.open(admin.view, "라이엇", key=" RGAPI-new-0000 "))
        await _button(admin.view, "뒤로").callback(admin)
        return refused, kept, offered, nonsense, taken
    refused, kept, offered, nonsense, taken = asyncio.run(run())
    assert "라이엇에서 이 키를 거절함" in refused and "바뀐 건 없음" in refused and kept == "RGAPI-old-0000"
    assert offered == {"key": None}                                                       # the form does not hold the old one
    assert "키처럼 안 생김" in nonsense and "바뀐 건 없음" in nonsense
    assert "라이엇 키 저장함" in taken and "거절됨" not in taken and taken.count("✅ 작동 중") == 2
    assert st.bot.cfg.riot_api_key == "RGAPI-new-0000" and (tmp_path / ".env").read_text(encoding="utf-8") == "RIOT_API_KEY=RGAPI-new-0000\n"
    assert admin.asked == ["RGAPI-bad-0000", "RGAPI-new-0000"]                            # what is known already is not asked again
    assert "윤수봇 설정" in _texts(admin.view)


def test_the_key_card_is_not_drawn_over_what_the_admin_went_on_to(tmp_path, monkeypatch):
    import asyncio

    from bot import apikeys
    from bot.settings_ui import SettingsHome
    st, admin = _keys(tmp_path, monkeypatch, {"RGAPI-old-0000": "ok", "live_old_0000": "ok"})

    async def run(press):
        """The card is opened, and while the services are asked something on it is pressed."""
        gate, loop = asyncio.Event(), asyncio.get_running_loop()
        monkeypatch.setattr(apikeys, "check", lambda key, value, get=None: (asyncio.run_coroutine_threadsafe(gate.wait(), loop).result(5), "ok")[1])
        opening = asyncio.create_task(_row(SettingsHome(dict(DEFAULTS), None, st.bot), "API 키").accessory.callback(admin))
        while not admin.view or "확인 중" not in _texts(admin.view):
            await asyncio.sleep(0)
        assert await admin.view.interaction_check(admin)
        await press(admin.view)
        gate.set()
        await opening
        return _texts(admin.view)
    assert "윤수봇 설정" in asyncio.run(run(lambda card: _button(card, "뒤로").callback(admin)))
    assert "✅ 작동 중" in asyncio.run(run(lambda card: _row(card, "라이엇").accessory.callback(admin)))    # a form lies over the card, the card goes on


def test_only_an_admin_gets_a_key_in(tmp_path, monkeypatch):
    import asyncio

    from bot.settings_ui import KeysView
    st, admin = _keys(tmp_path, monkeypatch, {"RGAPI-old-0000": "ok", "live_old_0000": "ok", "RGAPI-new-0000": "ok"})

    async def run():
        card = KeysView(dict(DEFAULTS), None, st.bot)
        stranger = _Press(1)
        assert not await card.interaction_check(stranger)
        await _row(card, "라이엇").accessory.callback(admin)
        admin.modal._inputs["key"]._value = "RGAPI-new-0000"
        await admin.modal.on_submit(stranger)
    asyncio.run(run())
    assert st.bot.cfg.riot_api_key == "RGAPI-old-0000" and not admin.asked
