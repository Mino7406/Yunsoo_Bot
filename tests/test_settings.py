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
