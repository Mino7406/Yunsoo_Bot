"""Read raw chat sources (KakaoTalk export, Discord jsonl) into reply turns."""
import json
import re
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

CONTEXT_SIZE = 6
MAX_REPLY = 3
BURST_GAP_S = 60

MEDIA_PLACEHOLDERS = frozenset({"사진", "이모티콘", "동영상", "파일",
                                "삭제된 메시지입니다.", "메시지가 삭제되었습니다."})
_MEDIA_RE = re.compile(r"^사진 \d+장$")
TENOR_RE = re.compile(r"https?://(?:www\.)?(?:tenor\.com/|klipy\.com/gifs/)\S+")  # Tenor and Klipy GIF links
_DISCORD_MARKER_RE = re.compile(r"\[(?:첨부|스티커):[^\]]*\]|\[임베드\]")
_DATE_RE = re.compile(r"^-+ (\d{4})년 (\d+)월 (\d+)일 .+ -+$")
_MSG_RE = re.compile(r"^\[(.+?)\] \[(\d\d):(\d\d)\] (.*)$")


@dataclass
class Line:
    author: str
    text: str
    is_target: bool
    time: datetime


@dataclass
class Turn:
    context: list[Line]
    reply: list[str]
    gifs: list[str] = field(default_factory=list)
    time: datetime | None = None
    source: str = ""


def is_media(text: str) -> bool:
    return text in MEDIA_PLACEHOLDERS or bool(_MEDIA_RE.match(text))


def parse_kakao(path: Path, target_name: str = "우윤수") -> list[Line]:
    lines: list[Line] = []
    day = None
    with open(path, encoding="utf-8") as f:
        for raw in f:
            raw = raw.rstrip("\n").rstrip("\r")
            m = _DATE_RE.match(raw)
            if m:
                day = (int(m[1]), int(m[2]), int(m[3]))
                continue
            m = _MSG_RE.match(raw)
            if m and day:
                t = datetime(*day, int(m[2]), int(m[3]))
                lines.append(Line(m[1], m[4], m[1] == target_name, t))
            elif lines and day:
                lines[-1].text += "\n" + raw
    return lines


def kakao_turns(lines: list[Line]) -> list[Turn]:
    turns: list[Turn] = []
    recent: deque[Line] = deque(maxlen=CONTEXT_SIZE)  # last non-media lines before the current point
    i = 0
    while i < len(lines):
        if not lines[i].is_target:
            if not is_media(lines[i].text):
                recent.append(lines[i])
            i += 1
            continue
        j = i
        while j < len(lines) and lines[j].is_target:
            j += 1
        burst = [l for l in lines[i:j] if not is_media(l.text)]
        reply = [l.text for l in burst][:MAX_REPLY]
        if reply:
            turns.append(Turn(list(recent), reply, [], lines[i].time, "kakao"))
        recent.extend(burst)
        i = j
    return turns


def _clean_discord(text: str) -> tuple[str, list[str]]:
    gifs = TENOR_RE.findall(text)
    text = _DISCORD_MARKER_RE.sub("", TENOR_RE.sub("", text)).strip()
    return text, gifs


def discord_turns(path: Path) -> list[Turn]:
    turns: list[Turn] = []
    prev_time = None
    with open(path, encoding="utf-8") as f:
        for raw in f:
            if not raw.strip():
                continue
            rec = json.loads(raw)
            t = datetime.fromisoformat(rec["time"])
            text, gifs = _clean_discord(rec["text"])
            for e in rec.get("embeds", []):
                url = e.get("url") or ""
                if TENOR_RE.match(url) and url not in gifs:
                    gifs.append(url)
            ctx = rec.get("context", [])
            follows_self = bool(ctx) and ctx[-1].get("is_target")
            if (turns and follows_self and prev_time is not None
                    and (t - prev_time).total_seconds() <= BURST_GAP_S):
                cur = turns[-1]
                if text and len(cur.reply) < MAX_REPLY:
                    cur.reply.append(text)
                cur.gifs.extend(g for g in gifs if g not in cur.gifs)
            elif text or gifs:
                lines = [Line(c["author"], c["text"], bool(c.get("is_target")), t) for c in ctx]
                turns.append(Turn(lines[-CONTEXT_SIZE:], [text] if text else [], gifs, t, "discord"))
            prev_time = t
    return turns
