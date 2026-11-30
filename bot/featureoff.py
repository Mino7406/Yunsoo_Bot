"""What 윤수 says when someone asks for a game stat (전적) while 전적 검색 is switched off in /설정: "전적 검색 지금 꺼져있음
ㅇㅇ;;" or one of his usual brush-offs ("귀찮음", "나중에" ...). Only 전적 works this way; the other switches just stop doing their thing.
No LLM, nothing is looked up: the question is recognised by words and answered with a short canned line in his voice."""
import random
import re
from dataclasses import dataclass

from bot.responder import ER_REFUSALS  # his usual brush-offs ("귀찮음", "나중에" ...), also used when a lookup fails


@dataclass(frozen=True)
class Feature:
    key: str            # the settings key that switches it
    name: str           # how he calls it
    asks: re.Pattern    # a message that wants this feature
    lines: tuple[str, ...]  # {name} = the feature's name


_ASK_STATS = re.compile(
    r"(?:(?<!사)전적(?!으로)|승률|티어|랭크|전투력|닉네임|계정|닉\s?(?:알려|보여|뭐|좀))"
    r".*(?:보여|알려|찾아|검색|확인|어때|어떰|뭐야|뭐임|뭐냐|좀|줘)|"
    r"(?:보여|알려|찾아|검색|확인).*(?:(?<!사)전적(?!으로)|승률|티어|랭크|전투력|닉네임|계정)")

OFF_SHARE = 0.6  # of the answers: "…지금 꺼져있음 ㅇㅇ;;"; the rest are his usual brush-offs
FEATURES = (
    Feature("stats_enabled", "전적 검색", _ASK_STATS,
            ("{name} 지금 꺼져있음 ㅇㅇ;;", "{name} 그거 지금 꺼져있음 ㅇㅇ", "지금 {name} 꺼놔서 못 봄 ㅇㅇ;;", "{name} 꺼져있음 ㅇㅇ;; 나중에")),
)


def off_reply(settings: dict, text: str, rng: random.Random | None = None, extra_ask=None) -> str | None:
    """The line to say if `text` asks for a feature that is off (None = it is on, or the text asks for none).
    extra_ask(text) -> bool lets the caller add a sharper detector (e.g. Eternal Return's) for the stats question."""
    rng = rng or random
    for f in FEATURES:
        if settings.get(f.key, True):
            continue
        if f.asks.search(text) or (f.key == "stats_enabled" and extra_ask is not None and extra_ask(text)):
            if rng.random() < OFF_SHARE:
                return rng.choice(f.lines).format(name=f.name)
            return rng.choice(ER_REFUSALS)
    return None
