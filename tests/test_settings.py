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
