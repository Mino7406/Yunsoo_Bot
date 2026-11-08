"""'하이 윤수' style invocation detection."""
import re

NICKNAMES: tuple[str, ...] = ("엄윤수", "우윤수", "윤수봇", "윤수")

_INVOKE_RE = re.compile(r"^\s*하이[\s~!.,]*(?:" + "|".join(NICKNAMES) + ")")


def is_invocation(text: str) -> bool:
    return bool(_INVOKE_RE.match(text))


def strip_invocation(text: str) -> str:
    """'하이 엄윤수 점심 뭐먹냐' -> '점심 뭐먹냐'."""
    return _INVOKE_RE.sub("", text, count=1).lstrip(" ~!.,야아") if is_invocation(text) else text


# "이제 꺼져" family: someone sends the bot away -> it says bye and leaves the conversation
_DISMISS_RE = re.compile(r"꺼1?져(?!\s*있)|꺼지셈|ㄲㅈ|이제\s*가라|저리\s*가")


def is_dismissal(text: str) -> bool:
    return bool(_DISMISS_RE.search(text))


_NAME_RE = re.compile("|".join(NICKNAMES))


def mentions_bot(text: str) -> bool:
    """Any of the bot's names in the message ("윤수 안뇽") — during a conversation that means it's talking to the bot."""
    return bool(_NAME_RE.search(text or ""))
