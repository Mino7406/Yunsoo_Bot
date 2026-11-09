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


def test_settings_embed_shows_all_values():
    from bot.settings_ui import settings_embed
    e = settings_embed({**DEFAULTS, "gif_probability": 0.25, "reaction_enabled": False})
    fields = {f.name: f.value for f in e.fields}
    assert fields["GIF"] == "켜짐 · 25%"
    assert fields["이모지 반응"] == "꺼짐 · 15%"
    assert fields["답장에 이모지"] == "켜짐"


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

    from bot.settings_ui import SettingsView, settings_embed

    async def build(s):
        return SettingsView(s, save=None)

    running = asyncio.run(build(dict(DEFAULTS)))
    assert running.pause_btn.label == "윤수봇 중지" and running.pause_btn.style == discord.ButtonStyle.danger
    assert "작동 중" in settings_embed(dict(DEFAULTS)).fields[0].value

    paused = asyncio.run(build({**DEFAULTS, "paused": True}))
    assert paused.pause_btn.label == "윤수봇 재개" and paused.pause_btn.style == discord.ButtonStyle.success
    emb = settings_embed({**DEFAULTS, "paused": True})
    assert "중지됨" in emb.fields[0].value and emb.color.value == 0xE03131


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
