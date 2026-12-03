"""The server's own Irem emojis, which the bot may send like 윤수's usual ones.

Every one of them is named "Irem" or "Irem_GIF", so the name says nothing about the face. Each image is captioned once by
the vision model (what the face/gesture is and when it fits in chat) and the caption is kept in
persona_data/server_emojis.json by emoji id, so the prompt can list them and incoming ones need no new caption call."""
import json
import logging
import re
from pathlib import Path
from typing import Callable, Iterable

log = logging.getLogger("yunsoo")

PREFIXES = ("irem",)       # server emojis the bot may send, by name (case-insensitive)
MAX_NEW_PER_START = 80     # captions made in one start (one vision call each); the rest wait for the next start
EMOJI_CAPTION_PROMPT = ("디스코드 서버 전용 이모지다 (이터널 리턴 캐릭터 이렘). 표정·몸짓·글자를 보고, 친구들 채팅에서 어떤 기분이나 "
                        "상황에 이 이모지를 쓰는지 '생김새 — 쓰는 상황' 꼴로 한국어 한 줄(35자 이내)만 써라. "
                        "예: '눈물 글썽이며 입 삐죽 — 억울하거나 서러울 때'. 설명만 출력.")
_ID_RE = re.compile(r"/emojis/(\d+)\.")


def wanted(name: str) -> bool:
    return name.lower().startswith(PREFIXES)


def emoji_url(emoji_id: int) -> str:
    return f"https://cdn.discordapp.com/emojis/{emoji_id}.png"


def emoji_id_of(url: str) -> int | None:
    m = _ID_RE.search(url)
    return int(m.group(1)) if m else None


class ServerEmojis:
    def __init__(self, path: Path):
        self._path = path
        try:
            self._captions: dict[str, str] = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self._captions = {}

    def caption(self, emoji_id: int | None) -> str | None:
        return self._captions.get(str(emoji_id)) if emoji_id is not None else None

    def refresh(self, emojis: Iterable[tuple[int, str]], describe: Callable[[str, str], str]) -> list[dict]:
        """`emojis`: (id, "<:Irem:id>") for the server's emojis the bot may send. Captions the ones not seen before (blocking:
        run it in a thread) and returns the prompt list, oldest first. One the model could not describe stays out (and is
        tried again on the next start)."""
        out, made = [], 0
        for eid, text in sorted(set(emojis)):
            cap = self._captions.get(str(eid))
            if not cap and made < MAX_NEW_PER_START:
                made += 1
                cap = " ".join((describe(emoji_url(eid), EMOJI_CAPTION_PROMPT) or "").split())
                if cap:
                    self._captions[str(eid)] = cap
            if cap:
                out.append({"emoji": text, "caption": cap})
        if made:
            self._save()
        return out

    def _save(self) -> None:
        try:
            tmp = self._path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self._captions, ensure_ascii=False, indent=1), encoding="utf-8")
            tmp.replace(self._path)
        except OSError:
            log.warning("could not save the server emoji captions", exc_info=True)
