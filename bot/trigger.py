"""'하이 윤수' style invocation detection."""
import re

NICKNAMES: tuple[str, ...] = ("엄윤수", "우윤수", "윤수봇", "윤수")

_INVOKE_RE = re.compile(r"^\s*하이[\s~!.,]*(?:" + "|".join(NICKNAMES) + ")")


def is_invocation(text: str) -> bool:
    return bool(_INVOKE_RE.match(text))
