"""The keys of the services records come from, as an admin types them into /설정: whether the service takes a key, keeping it in .env for the
next start, and using it at once. A key is never shown again and never logged (Steam's stands in the address, and so in the text of its errors)."""
import dataclasses
import logging
import re
import threading

from dotenv import set_key

import config
from bot.er.news import NewsError
from bot.games.common import http_error_text, http_status, http_text

log = logging.getLogger(__name__)
_SHAPE = re.compile(r"[A-Za-z0-9_-]{8,200}")
_writing = threading.Lock()


@dataclasses.dataclass(frozen=True)
class Key:
    field: str              # in config.Config; in capitals its name in .env
    label: str
    what: str
    page: str               # where one is given out
    example: str
    url: str                # answers any key that works, whoever is or is not registered there
    header: str = ""        # what the key is sent as; without one it goes into the address

    @property
    def env(self) -> str:
        return self.field.upper()


KEYS = (
    Key("riot_api_key", "라이엇", "롤 전적 카드 · 개발용 키는 24시간마다 꺼짐", "https://developer.riotgames.com", "RGAPI-...",
        "https://kr.api.riotgames.com/lol/status/v4/platform-data", "X-Riot-Token"),
    Key("nexon_api_key", "넥슨", "메이플 캐릭터 카드", "https://openapi.nexon.com", "live_...",
        "https://open.api.nexon.com/maplestory/v1/notice", "x-nxopen-api-key"),
    Key("steam_api_key", "스팀", "플레이타임 카드", "https://steamcommunity.com/dev/apikey", "영문과 숫자 32자리",
        "https://api.steampowered.com/ISteamUser/GetPlayerSummaries/v2/?steamids=76561197960435530&key="),
    Key("henrik_api_key", "HenrikDev", "발로란트 전적 카드", "https://docs.henrikdev.xyz", "HDEV-...",
        "https://api.henrikdev.xyz/valorant/v1/status/kr", "Authorization"),
)


def find(field: str) -> Key:
    return next(k for k in KEYS if k.field == field)


def on_file(bot, key: Key) -> str:
    return getattr(bot.cfg, key.field, "")


def check(key: Key, value: str, get=http_text) -> str:
    """Ask the service: "ok", "denied" (wrong or run out), "rate" (asked too often just now) or "unavailable" (no telling)."""
    try:
        get(key.url if key.header else key.url + value, {key.header: value} if key.header else {})
    except NewsError as e:
        if "OPENAPI00005" in http_error_text(e):                             # Nexon's no to a key, which comes as a 400 like much else
            return "denied"
        return {401: "denied", 403: "denied", 429: "rate"}.get(http_status(e), "unavailable")
    return "ok"


def put(bot, key: Key, typed: str, get=http_text, who: object = "?") -> str:
    """Take a new key if its service does. -> "ok", what check() said, "malformed" or "unsaved"; with anything but "ok" the old key stays."""
    value = typed.strip()
    state = check(key, value, get) if _SHAPE.fullmatch(value) else "malformed"
    if state == "ok":
        try:
            with _writing:
                set_key(config.ENV_FILE, key.env, value, quote_mode="never")
                bot.cfg = dataclasses.replace(bot.cfg, **{key.field: value})
        except OSError as e:
            log.error("could not write %s: %s", config.ENV_FILE, e)
            state = "unsaved"
    log.info("new api key for %s from %s: %s", key.label, who, state)
    return state
