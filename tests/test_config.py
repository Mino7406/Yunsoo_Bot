from pathlib import Path

from config import load_config


def test_defaults():
    cfg = load_config({"DISCORD_TOKEN": "t", "GEMINI_API_KEY": "g"})
    assert cfg.discord_token == "t"
    assert cfg.gemini_api_key == "g"
    assert cfg.llm_provider == "claude"
    assert cfg.llm_model == "claude-opus-5-6"             # what the friends read
    assert cfg.llm_research_model == "claude-sonnet-5-6"  # web search, what a meme means
    assert cfg.llm_small_model == "claude-haiku-5-5"      # what runs behind the scenes
    assert cfg.bot_channel_ids == frozenset({512513778663817253})
    assert cfg.target_user_id == 339993938679169024
    assert cfg.persona_dir == Path("persona_data")


def test_overrides():
    cfg = load_config({"DISCORD_TOKEN": "t", "GEMINI_API_KEY": "g",
                       "LLM_MODEL": "x", "BOT_CHANNEL_ID": "5"})
    assert cfg.llm_model == "x"
    assert cfg.bot_channel_ids == frozenset({5})


def test_each_kind_of_job_can_have_its_own_model():
    cfg = load_config({"LLM_MODEL": "a", "LLM_RESEARCH_MODEL": "b", "LLM_SMALL_MODEL": " c "})
    assert (cfg.llm_model, cfg.llm_research_model, cfg.llm_small_model) == ("a", "b", "c")


def test_gemini_does_every_job_with_its_one_model():
    cfg = load_config({"LLM_PROVIDER": "gemini", "LLM_MODEL": "g"})
    assert (cfg.llm_model, cfg.llm_research_model, cfg.llm_small_model) == ("g", "g", "g")


def test_multiple_places():
    cfg = load_config({"BOT_CHANNEL_ID": "512513778663817253, 1282694117255548963"})
    assert cfg.bot_channel_ids == frozenset({512513778663817253, 1282694117255548963})
