"""Conversation memory across sessions: when a conversation ends, a few lines of what was talked about are kept per
channel and shown in later prompts, so the bot can pick a thread back up ("아까 그 얘기", "어제 ~한다며") the way a
chat assistant remembers the earlier part of a conversation instead of starting from zero every time."""
import json
import logging
import threading
from datetime import datetime
from pathlib import Path

from bot.persona import ChatLine, render_history

log = logging.getLogger("yunsoo.memory")

try:
    from zoneinfo import ZoneInfo

    KST = ZoneInfo("Asia/Seoul")
except Exception:  # no tz database (bare Windows): local time is close enough for "어제/아까"
    KST = None

PER_CHANNEL = 8        # summaries kept per channel (oldest dropped)
SHOWN = 4              # how many of them go into a prompt
MIN_HUMAN_LINES = 3    # a "하이 윤수" / "왜" exchange is not worth remembering
MAX_SUMMARY_CHARS = 220

SUMMARY_SYSTEM = (
    "디스코드 단톡방에서 친구들과 '윤수봇'(친구 우윤수 말투 봇)이 나눈 대화를 보고, 나중에 윤수봇이 이어서 얘기할 수 있게 "
    "기억해 둘 내용만 한국어로 짧게 정리한다.\n"
    "- 누가 무슨 얘기를 했는지(실명), 결론·약속·계획(예: '민호 내일 이리 같이 하기로 함'), 친구가 알려준 근황·취향, "
    "윤수봇이 한 말 중 이어질 만한 것, 반복된 드립을 적는다.\n"
    "- 1~3줄, 합쳐서 150자 안팎. 음슴체. 인사·잡담뿐이라 기억할 게 없으면 '없음'만 출력.\n"
    "- 전화번호·주소·계좌 같은 신상정보와 자해 관련 내용은 적지 마라. 정리만 출력."
)


def _stamp(now: datetime | None = None) -> str:
    now = now or (datetime.now(KST) if KST else datetime.now())
    return f"{now.month}/{now.day} {now.hour}시"


def session_lines(history: list[ChatLine]) -> list[ChatLine]:
    """The part of the history that belongs to the conversation that just ended (from its opening message on)."""
    start = next((i for i, l in enumerate(history) if l.session_start), 0)
    return history[start:]


def worth_remembering(lines: list[ChatLine]) -> bool:
    humans = [l for l in lines if l.kind != "bot" and (l.text or "").strip()]
    return len(humans) >= MIN_HUMAN_LINES and any(l.kind == "bot" for l in lines)


def summarize(provider, history: list[ChatLine]) -> str | None:
    """A few lines on what the conversation was about, or None (nothing worth keeping, or the call failed)."""
    lines = session_lines(history)
    if not worth_remembering(lines) or getattr(provider, "complete", None) is None:
        return None
    try:
        text = provider.complete(SUMMARY_SYSTEM, "[대화]\n" + render_history(lines) + "\n\n위 대화에서 기억해 둘 것만 정리해라.",
                                 max_tokens=400)
    except Exception as e:  # rate limit, server down, block: memory is a nice-to-have, never an error
        log.warning("could not summarise the conversation: %s", e)
        return None
    text = " ".join((text or "").split())
    if not text or text.strip(" .") in ("없음", "없다"):
        return None
    return text[:MAX_SUMMARY_CHARS]


class ConversationMemory:
    def __init__(self, path: Path, per_channel: int = PER_CHANNEL):
        self._path = path
        self._per_channel = per_channel
        self._lock = threading.Lock()
        try:
            raw = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        except (OSError, json.JSONDecodeError):
            log.warning("conversation memory unreadable, starting empty")
            raw = {}
        self._data: dict[str, list[dict]] = raw if isinstance(raw, dict) else {}

    def recall(self, channel_id: int, n: int = SHOWN) -> list[str]:
        """The latest few summaries for this channel, oldest first, each prefixed with when it was."""
        rows = self._data.get(str(channel_id), [])[-n:]
        return [f"({r.get('at', '?')}) {r.get('text', '')}" for r in rows if r.get("text")]

    def remember(self, channel_id: int, text: str, now: datetime | None = None) -> None:
        text = (text or "").strip()
        if not text:
            return
        with self._lock:
            rows = self._data.setdefault(str(channel_id), [])
            if rows and rows[-1].get("text") == text:
                return
            rows.append({"at": _stamp(now), "text": text})
            del rows[:-self._per_channel]
            tmp = self._path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self._data, ensure_ascii=False, indent=1), encoding="utf-8")
            tmp.replace(self._path)
