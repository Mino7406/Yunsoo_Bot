"""Settings shared by the bot, the persona builder and the eval script."""
import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


@dataclass(frozen=True)
class Config:
    discord_token: str
    gemini_api_key: str
    llm_provider: str
    llm_model: str
    bot_channel_id: int
    target_user_id: int
    persona_dir: Path


def load_config(env: Mapping[str, str] | None = None) -> Config:
    if env is None:
        load_dotenv(".env")
        env = os.environ
    return Config(
        discord_token=env.get("DISCORD_TOKEN", "").strip(),
        gemini_api_key=env.get("GEMINI_API_KEY", "").strip(),
        llm_provider=env.get("LLM_PROVIDER", "").strip() or "gemini",
        llm_model=env.get("LLM_MODEL", "").strip() or "gemini-3.5-flash",
        bot_channel_id=int(env.get("BOT_CHANNEL_ID", "").strip() or 512513778663817253),
        target_user_id=int(env.get("TARGET_USER_ID", "").strip() or 339993938679169024),
        persona_dir=Path(env.get("PERSONA_DIR", "").strip() or "persona_data"),
    )
