"""Settings shared by the bot, the persona builder and the eval script."""
import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


DEFAULT_MODELS = {"gemini": "gemini-3.5-flash", "claude": "claude-haiku-5-5"}
DEFAULT_STRONG_MODELS = {"claude": "claude-sonnet-5-5"}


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
    henrik_api_key: str = ""  # (optional) HenrikDev API key: VALORANT stats cards
    quiet_ids: frozenset[int] = frozenset()  # channels (or servers) where the bot only answers: no unprompted posts, no ER watch remarks (the test server)
    llm_strong_model: str = ""  # Claude only: the bigger model for answers aimed at the bot; everything else stays on llm_model


def _strong_model(raw: str, provider: str) -> str:
    """Blank = the provider's default; "none" = turn the split off and use LLM_MODEL for everything."""
    raw = raw.strip()
    return "" if raw.lower() == "none" else raw or DEFAULT_STRONG_MODELS.get(provider, "")


def load_config(env: Mapping[str, str] | None = None) -> Config:
    if env is None:
        load_dotenv(".env")
        env = os.environ
    provider = env.get("LLM_PROVIDER", "").strip() or "claude"
    return Config(
        discord_token=env.get("DISCORD_TOKEN", "").strip(),
        gemini_api_key=env.get("GEMINI_API_KEY", "").strip(),
        anthropic_api_key=env.get("ANTHROPIC_API_KEY", "").strip(),
        llm_provider=provider,
        llm_model=env.get("LLM_MODEL", "").strip() or DEFAULT_MODELS.get(provider, ""),
        bot_channel_ids=frozenset(int(x) for x in (env.get("BOT_CHANNEL_ID", "").strip() or "512513778663817253")
                                  .replace(" ", "").split(",") if x),
        target_user_id=int(env.get("TARGET_USER_ID", "").strip() or 339993938679169024),
        persona_dir=Path(env.get("PERSONA_DIR", "").strip() or "persona_data"),
        news_channel_ids=frozenset(int(x) for x in (env.get("NEWS_CHANNEL_ID", "").strip() or "1570271993004032020")
                                   .replace(" ", "").split(",") if x),
        steam_api_key=env.get("STEAM_API_KEY", "").strip(),
        er_api_key=env.get("ER_API_KEY", "").strip(),
        nexon_api_key=env.get("NEXON_API_KEY", "").strip(),
        henrik_api_key=env.get("HENRIK_API_KEY", "").strip(),
        quiet_ids=frozenset(int(x) for x in (env.get("QUIET_CHANNEL_ID", "").strip() or "1282694117255548963")
                            .replace(" ", "").split(",") if x),
        llm_strong_model=_strong_model(env.get("LLM_STRONG_MODEL", ""), provider),
    )
