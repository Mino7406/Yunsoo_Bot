"""Runtime settings (persona_data/settings.json), changed with the /설정 command."""
import json
import random
import re
from pathlib import Path

from bot.unprompted import KIND_SETTINGS, KIND_WEIGHTS

DEFAULTS = {
    "gif_enabled": True,
    "gif_probability": 0.15,
    "emoji_enabled": True,
    "reaction_enabled": True,
    "reaction_probability": 0.15,          # while the bot is in a conversation (called)
    "ambient_reaction_probability": 0.05,  # a message nobody called the bot for: chance it asks the model whether to react
    "gif_reply_probability": 0.85,  # a GIF from a friend is answered with a GIF this often (otherwise an emoji)
    "burst_trim": 0.6,  # chance the second line of a two-line reply is dropped (he averages ~1.5 lines a time)
    "unprompted_enabled": True,  # speak up now and then without being called (edit settings.json to turn off)
    "er_watch_enabled": True,    # remark first (with the result card) when a friend's Eternal Return game is worth it
    "sticker_enabled": True,         # the server's own stickers, used now and then like emojis
    "sticker_probability": 0.15,     # chance a sticker the model picked is really sent
    "sticker_reply_probability": 0.5,  # ...and when a friend sent only a sticker
    "fact_learning_enabled": True,   # read the chat every few hours and keep what friends said about themselves (with proof)
    "meme_learning_enabled": False,  # the daily gallery meme pass (off: a small model guesses wrong meanings; new ones wait for approval)
    "stats_enabled": True,  # look up game stats (전적) when a friend asks; off = those messages are plain chat
    "news_paused": False,  # /설정 > 소식 설정: no notices are posted at all (they are skipped, not held back)
    "news_off": [],        # game keys (NEWS_GAMES) whose notices are switched off
    "paused": False,  # the red button in /설정: everything stops (replies, learning, unprompted posts, coupon alerts)
    # /설정 > 자발적 발언 비율: how its unprompted posts split over emoji / sticker / GIF / one-liner / 엄 (relative shares)
    **{KIND_SETTINGS[k]: w for k, w in KIND_WEIGHTS.items()},
}
# games whose official notices the bot posts: (key used by the watchers, name, what it announces)
NEWS_GAMES = (
    ("er", "이터널 리턴", "패치노트·점검·쿠폰"),
    ("lol", "롤", "패치노트"),
    ("valorant", "발로란트", "패치노트"),
    ("overwatch", "오버워치", "패치노트"),
    ("warframe", "워프레임", "패치노트"),
    ("maple", "메이플스토리", "패치노트·점검"),
    ("zzz", "젠레스 존 제로", "패치노트·점검"),
    ("wuwa", "명조", "패치노트·점검"),
    ("dnf", "던전앤파이터", "패치노트·점검"),
    ("cyphers", "사이퍼즈", "패치노트·점검"),
    ("uma", "우마무스메", "패치노트·점검"),
    ("limbus", "림버스 컴퍼니", "패치노트·점검"),
    ("mhwilds", "몬스터 헌터 와일즈", "패치노트·점검"),
    ("endfield", "명일방주: 엔드필드", "패치노트·점검"),
)
# the only Discord users who may open /설정 (and so stop or restart the bot)
ADMIN_IDS = frozenset({374042750682791938, 339993938679169024, 457437911869161472})


def is_admin(user_id: int) -> bool:
    return user_id in ADMIN_IDS
_CUSTOM_ID_RE = re.compile(r"<a?:\w+:(\d+)>")


def load_settings(path: Path) -> dict:
    stored = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    return {**DEFAULTS, **stored}


def save_settings(path: Path, settings: dict) -> None:
    path.write_text(json.dumps(settings, ensure_ascii=False, indent=2), encoding="utf-8")


def _pct(value: float) -> float:
    return max(0.0, min(1.0, value / 100))


def apply_changes(settings: dict, gif: bool | None = None, gif_percent: float | None = None,
                  reaction: bool | None = None, reaction_percent: float | None = None,
                  emoji: bool | None = None, paused: bool | None = None, sticker: bool | None = None,
                  sticker_percent: float | None = None, gif_reply_percent: float | None = None,
                  sticker_reply_percent: float | None = None, unprompted: bool | None = None,
                  fact_learning: bool | None = None, meme_learning: bool | None = None,
                  news_paused: bool | None = None, news_toggle: str | None = None, stats: bool | None = None,
                  er_watch: bool | None = None, ambient_reaction_percent: float | None = None,
                  unprompted_emoji_percent: float | None = None, unprompted_sticker_percent: float | None = None,
                  unprompted_gif_percent: float | None = None, unprompted_line_percent: float | None = None,
                  unprompted_eom_percent: float | None = None) -> dict:
    s = dict(settings)
    for key, value in (("sticker_enabled", sticker), ("paused", paused), ("gif_enabled", gif),
                       ("reaction_enabled", reaction), ("emoji_enabled", emoji), ("unprompted_enabled", unprompted),
                       ("fact_learning_enabled", fact_learning), ("meme_learning_enabled", meme_learning),
                       ("news_paused", news_paused), ("stats_enabled", stats), ("er_watch_enabled", er_watch)):
        if value is not None:
            s[key] = value
    for key, value in (("gif_probability", gif_percent), ("reaction_probability", reaction_percent),
                       ("ambient_reaction_probability", ambient_reaction_percent),
                       ("sticker_probability", sticker_percent), ("gif_reply_probability", gif_reply_percent),
                       ("sticker_reply_probability", sticker_reply_percent),
                       (KIND_SETTINGS["duck"], unprompted_emoji_percent), (KIND_SETTINGS["sticker"], unprompted_sticker_percent),
                       (KIND_SETTINGS["gif"], unprompted_gif_percent), (KIND_SETTINGS["line"], unprompted_line_percent),
                       (KIND_SETTINGS["eom"], unprompted_eom_percent)):
        if value is not None:
            s[key] = _pct(value)
    if news_toggle is not None:  # flip one game in news_off
        off = list(s.get("news_off") or [])
        s["news_off"] = [k for k in off if k != news_toggle] if news_toggle in off else off + [news_toggle]
    return s


def format_settings(s: dict) -> str:
    def onoff(v: bool) -> str:
        return "켜짐" if v else "꺼짐"
    return (f"GIF: {onoff(s['gif_enabled'])} ({round(s['gif_probability'] * 100)}%)\n"
            f"이모지 반응: {onoff(s['reaction_enabled'])} ({round(s['reaction_probability'] * 100)}%)\n"
            f"글에 이모지 쓰기: {onoff(s['emoji_enabled'])}")


def emoji_usable(emoji: str, usable_ids: set[int]) -> bool:
    m = _CUSTOM_ID_RE.fullmatch(emoji)
    return m is None or int(m.group(1)) in usable_ids


def choose_reaction(rng: random.Random, settings: dict, emojis: list[dict], usable_ids: set[int]) -> str | None:
    """Maybe pick one of 윤수's frequent emojis to react with (weighted by how often he used it)."""
    if not settings.get("reaction_enabled") or rng.random() >= float(settings.get("reaction_probability", 0)):
        return None
    pool = [e for e in emojis if emoji_usable(e["emoji"], usable_ids)]
    if not pool:
        return None
    return rng.choices([e["emoji"] for e in pool], weights=[e["count"] for e in pool])[0]
