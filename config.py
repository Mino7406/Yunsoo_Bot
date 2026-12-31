"""Settings shared by the bot, the persona builder and the eval script."""
import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


ENV_FILE = ".env"
DEFAULT_MODELS = {"gemini": "gemini-3.5-flash", "claude": "claude-opus-5-6"}   # what the friends read
RESEARCH_MODELS = {"claude": "claude-sonnet-5-6"}                               # web search, what a meme means
SMALL_MODELS = {"claude": "claude-haiku-5-5"}                                   # behind the scenes: memory, facts, captions, sorting


@dataclass(frozen=True)
class Config:
    discord_token: str
    gemini_api_key: str
    anthropic_api_key: str
    llm_provider: str
    llm_model: str
    bot_channel_ids: frozenset[int]  # channel IDs and/or whole-server (guild) IDs
    target_user_id: int
    persona_dir: Path
    news_channel_ids: frozenset[int] = frozenset()  # the only channels where automatic notices (patch notes, maintenance, coupons) are posted
    steam_api_key: str = ""  # (optional) Steam Web API key: playtime cards
    er_api_key: str = ""  # Eternal Return official Open API key (x-api-key): player record cards
    nexon_api_key: str = ""  # (optional) Nexon Open API key: full MapleStory character cards
    riot_api_key: str = ""  # (optional) Riot Games API key (the same one as the arcade bot's): League of Legends cards
    llm_research_model: str = ""  # (Gemini does every kind of job with llm_model)
    llm_small_model: str = ""
    henrik_api_key: str = ""  # (optional) HenrikDev API key: VALORANT stats cards
    quiet_ids: frozenset[int] = frozenset()  # channels (or servers) where the bot only answers: no unprompted posts, no ER watch remarks (the test server)


def load_config(env: Mapping[str, str] | None = None) -> Config:
    if env is None:
        load_dotenv(ENV_FILE)
        env = os.environ
    provider = env.get("LLM_PROVIDER", "").strip() or "claude"
    chat_model = env.get("LLM_MODEL", "").strip() or DEFAULT_MODELS.get(provider, "")
    return Config(
        discord_token=env.get("DISCORD_TOKEN", "").strip(),
        gemini_api_key=env.get("GEMINI_API_KEY", "").strip(),
        anthropic_api_key=env.get("ANTHROPIC_API_KEY", "").strip(),
        llm_provider=provider,
        llm_model=chat_model,
        llm_research_model=env.get("LLM_RESEARCH_MODEL", "").strip() or RESEARCH_MODELS.get(provider, chat_model),
        llm_small_model=env.get("LLM_SMALL_MODEL", "").strip() or SMALL_MODELS.get(provider, chat_model),
        bot_channel_ids=frozenset(int(x) for x in (env.get("BOT_CHANNEL_ID", "").strip() or "512513778663817253")
                                  .replace(" ", "").split(",") if x),
        target_user_id=int(env.get("TARGET_USER_ID", "").strip() or 339993938679169024),
        persona_dir=Path(env.get("PERSONA_DIR", "").strip() or "persona_data"),
        news_channel_ids=frozenset(int(x) for x in (env.get("NEWS_CHANNEL_ID", "").strip() or "1570271993004032020")
                                   .replace(" ", "").split(",") if x),
        steam_api_key=env.get("STEAM_API_KEY", "").strip(),
        er_api_key=env.get("ER_API_KEY", "").strip(),
        nexon_api_key=env.get("NEXON_API_KEY", "").strip(),
        riot_api_key=env.get("RIOT_API_KEY", "").strip(),
        henrik_api_key=env.get("HENRIK_API_KEY", "").strip(),
        quiet_ids=frozenset(int(x) for x in (env.get("QUIET_CHANNEL_ID", "").strip() or "1282694117255548963")
                            .replace(" ", "").split(",") if x),
    )
