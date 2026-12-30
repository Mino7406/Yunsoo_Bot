"""Which of somebody's MapleStory characters is meant. One person has several: the ones the bot was told of, and with a Nexon key the
others that stand in the same union. "가람이 메이플 보여줘" gets them as a picture with numbers, and the next "2번" of whoever asked is the
pick; one that is not on it can be had by its name. `bot` is the running bot (YunsooBot)."""
import asyncio
import logging
import re
import time

from bot import holdon
from bot.games import asking, gameprofiles, maplecard, maplechar, newcomers
from bot.games.accounts import _NOT_PLAYING, Teaching, _is_request_word
from bot.games.intent import BARE_DENIAL
from bot.names import find as find_name
from bot.responder import Outcome

log = logging.getLogger(__name__)
ASKS = ("ㅇㅇ 뭐 보여줄까", "어떤거", "뭐 볼 거임", "어떤 캐릭 보여줌", "ㅇㅋ 뭐 보여줌", "캐릭 골라보셈")
MAX_LISTED = 20
DRAW_S = 15                 # a list that takes longer to draw is written out


async def characters(bot, pid: int) -> list[str]:
    """The characters of this person: the ones on file first, then what Nexon knows of."""
    if bot.accounts is None:
        return []
    if bot.accounts.characters(pid) and bot.cfg.nexon_api_key:
        holdon.begin()
        await find(bot, pid)
    return bot.accounts.characters(pid)[:MAX_LISTED]


async def find(bot, pid: int) -> bool:
    """Looks for the characters Nexon knows of besides the ones on file, and puts them there too. True if there were any."""
    if not bot.cfg.nexon_api_key:
        return False
    found: list[str] = []
    for name in bot.accounts.characters(pid):
        if name.casefold() not in map(str.casefold, found):                 # (else it is in a union that has been read)
            found += await asyncio.to_thread(maplechar.others, name, bot.cfg.nexon_api_key)
    return bot.accounts.add_characters(pid, found[:MAX_LISTED])


async def find_all(bot) -> bool:
    """find() for everybody on file."""
    if getattr(bot, "accounts", None) is None:
        return False
    return any(await asyncio.gather(*(find(bot, pid) for pid, _ in bot.accounts.people())))


def named(text: str, names: list[str], roster: dict[str, int]) -> str | None:
    """The character a request names itself ("가람이 메이플 불꽃머리 보여줘"). One that is called like a friend is not named by saying whose it is."""
    return next((name for name in sorted(names, key=len, reverse=True) if not find_name(name, roster) and not _is_request_word(name)
                 and re.search(rf"(?<![가-힣A-Za-z0-9]){re.escape(name)}(?={asking._AFTER}(?:이야|야|임|인데)?(?:[\s,.!?~]|$))", text, re.I)), None)


def listed(names: list[str]) -> str:
    return "\n".join(f"{i}. {name}" for i, name in enumerate(names, 1))


def pictures(owner: str, names: list[str], key: str = "") -> tuple[list[str], list[tuple[str, bytes]]]:
    """The list as the character selection of the game, ten to a picture: (who is on it, the files). A character nothing is known of has no
    record either and is left out; of a single one there is no picture. (The files are not called maple: that would make them a record
    that has been shown.)"""
    people = [p for p in maplechar.lineup(names, key) if p["job"]]
    size = maplecard.LIST_PAGE
    return [p["name"] for p in people], [] if len(people) < 2 else [(f"characters{at // size + 1}.png", maplecard.draw_list(people[at:at + size], owner, at + 1)) for at in range(0, len(people), size)]


async def ask(bot, person: tuple[int, str], names: list[str], speaker: tuple[int, str], channel_id: int, history) -> Outcome:
    """The list (written out if there is no picture of it), noted down so that the next number or name of whoever asked is taken as the pick."""
    holdon.begin()
    try:
        shown, files = await asyncio.wait_for(asyncio.to_thread(pictures, person[1], names, bot.cfg.nexon_api_key), DRAW_S)
    except Exception:
        log.exception("no picture of the character list")
        shown, files = [], []
    names = shown or names
    if bot.registrar is not None:
        bot.registrar.drop(channel_id, speaker[0])                           # one question at a time
    asked = bot._acct_pending[(channel_id, speaker[0])] = newcomers.Asked("maple", time.time(), newcomers.ASK_S, person, picks=tuple(names))
    if len(names) == 1:
        return await show(bot, asked, 0, speaker, channel_id, history)
    question = bot._rng.choice(ASKS)
    return Outcome([question if files else f"{question}\n{listed(names)}"], None, False, files=files)


async def typed(bot, asked: "newcomers.Asked", names: list[str], sure: bool, speaker: tuple[int, str], channel_id: int, history) -> Outcome | None:
    """The answer to a name that is not on the list: names, sure: newcomers.typed(). It goes on the list once somebody says that it belongs
    there. None: nobody is called that, so it was just talk."""
    key, person = (channel_id, speaker[0]), asked.about or speaker
    lines, files = [], []
    for name in names:
        lines, files = await bot._show_account(person[1], "maple", name)
        if files or not gameprofiles.refused(lines):
            break
    if not files and not sure and gameprofiles.refused(lines):
        return None
    bot._acct_pending[key] = asked._replace(at=time.time(), bare=not files, tries=0)
    if not files:
        return Outcome(lines, None, False)
    lines = [*lines, *await bot._verdict(history, f"{person[1]}의 메이플 기록", files)]
    if not any(name.casefold() in map(str.casefold, bot.accounts.characters(pid)) for pid, _ in bot.accounts.people()):
        bot._acct_confirm[key] = (Teaching(*person, "maple", name), time.time())
        lines.append(f"{name}도 {person[1]} 목록에 넣어둠? 맞으면 '응'")
    return Outcome(lines, None, False, files=files)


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
