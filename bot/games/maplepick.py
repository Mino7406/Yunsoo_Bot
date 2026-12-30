"""Which of somebody's MapleStory characters is meant. One person has several: the ones the bot was told of, and with a Nexon key the
others that stand in the same union. "가람이 메이플 보여줘" gets them as a numbered list, and the next "2번" of whoever asked is the pick.
`bot` is the running bot (YunsooBot)."""
import asyncio
import re
import time

from bot import holdon
from bot.games import asking, maplechar, newcomers
from bot.games.accounts import _NOT_PLAYING, _is_request_word
from bot.games.intent import BARE_DENIAL
from bot.names import find as find_name
from bot.responder import Outcome

ASKS = ("ㅇㅇ 뭐 보여줄까", "어떤거", "뭐 볼 거임", "어떤 캐릭 보여줌", "ㅇㅋ 뭐 보여줌", "캐릭 골라보셈")
MAX_LISTED = 20


async def characters(bot, pid: int) -> list[str]:
    """The characters of this person: the ones on file first, then what Nexon knows of."""
    names = bot.accounts.characters(pid) if bot.accounts else []
    if names and bot.cfg.nexon_api_key:
        holdon.begin()
        for name in list(names):
            names += [n for n in await asyncio.to_thread(maplechar.others, name, bot.cfg.nexon_api_key) if n.casefold() not in map(str.casefold, names)]
    return names[:MAX_LISTED]


def named(text: str, names: list[str], roster: dict[str, int]) -> str | None:
    """The character a request names itself ("가람이 메이플 불꽃머리 보여줘"). One that is called like a friend is not named by saying whose it is."""
    return next((name for name in sorted(names, key=len, reverse=True) if not find_name(name, roster) and not _is_request_word(name)
                 and re.search(rf"(?<![가-힣A-Za-z0-9]){re.escape(name)}(?={asking._AFTER}(?:이야|야|임|인데)?(?:[\s,.!?~]|$))", text, re.I)), None)


def listed(names: list[str]) -> str:
    return "\n".join(f"{i}. {name}" for i, name in enumerate(names, 1))


def ask(bot, person: tuple[int, str], names: list[str], speaker: tuple[int, str], channel_id: int) -> str:
    """The list, noted down so that the next number or name of whoever asked is taken as the pick."""
    if bot.registrar is not None:
        bot.registrar.drop(channel_id, speaker[0])                           # one question at a time
    bot._acct_pending[(channel_id, speaker[0])] = newcomers.Asked("maple", time.time(), newcomers.ASK_S, person, picks=tuple(names))
    return f"{bot._rng.choice(ASKS)}\n{listed(names)}"


async def show(bot, asked: "newcomers.Asked", at: int, speaker: tuple[int, str], channel_id: int, history) -> Outcome:
    """The answer to a pick. at: its place on the list, below zero for a number that is not on it."""
    key, person = (channel_id, speaker[0]), asked.about or speaker
    if at < 0:
        bot._acct_pending[key] = asked._replace(at=time.time())
        return Outcome([f"1~{len(asked.picks)}번 중에 고르셈"], None, False)
    lines, files = await bot._show_account(person[1], "maple", asked.picks[at])
    bot._acct_pending[key] = asked._replace(at=time.time(), bare=not files)  # picked: a number alone is no pick now, "3번도" still is
    return Outcome([*lines, *await bot._verdict(history, f"{person[1]}의 메이플 기록", files)], None, False, files=files)


def denied(names: list[str], text: str, taught: str | None) -> list[str]:
    """Which characters a "no" that names none is about: all of somebody who does not play, the one just told, or the only one there is."""
    if _NOT_PLAYING.search(text):
        return names
    if not BARE_DENIAL.search(text):
        return []
    return [taught] if taught in names else names if len(names) == 1 else []
