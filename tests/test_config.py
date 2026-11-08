from pathlib import Path

from config import load_config


def test_defaults():
    cfg = load_config({"DISCORD_TOKEN": "t", "GEMINI_API_KEY": "g"})
    assert cfg.discord_token == "t"
    assert cfg.gemini_api_key == "g"
    assert cfg.llm_provider == "gemini"
    assert cfg.llm_model == "gemini-3.5-flash"
    assert cfg.bot_channel_ids == frozenset({512513778663817253})
    assert cfg.target_user_id == 339993938679169024
    assert cfg.persona_dir == Path("persona_data")


def test_overrides():
    cfg = load_config({"DISCORD_TOKEN": "t", "GEMINI_API_KEY": "g",
                       "LLM_MODEL": "x", "BOT_CHANNEL_ID": "5"})
    assert cfg.llm_model == "x"
    assert cfg.bot_channel_ids == frozenset({5})


def test_multiple_places():
    cfg = load_config({"BOT_CHANNEL_ID": "512513778663817253, 1282694117255548963"})
    assert cfg.bot_channel_ids == frozenset({512513778663817253, 1282694117255548963})
