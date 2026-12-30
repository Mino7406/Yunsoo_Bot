"""Whose records are meant, and what to do while the bot does not know them or their account: everyone it knows by every name they go by
(known), somebody it has not heard of, who becomes one of them while the message is answered (meet), the question for an account that is
not on file (ask), and the answer to it, which is looked up before it is remembered (answer). `bot` is the running bot (YunsooBot)."""
import asyncio
import logging
import re
import time
from typing import NamedTuple

from bot import holdon
from bot.er.client import ErError
from bot.er.intent import ErPlayer
from bot.er.register import parse_nickname_teaching
from bot.games import asking, gameprofiles, intent
from bot.games.accounts import LABELS, WAITING, Teaching, owners_in, platform_key, read_answer
from bot.names import SURNAMES, guest_id, has_title, newcomer, sayable
from bot.persona import ChatLine, line_called
from bot.responder import Outcome
from bot.trigger import strip_invocation

log = logging.getLogger(__name__)
ASK_S = 180                 # how long "롤 닉 뭐임?" waits for the answer
ASK_FOR_OTHER_S = 900       # when the question goes to someone else (he may be away a few minutes)
REASK_S = 3600              # the same person is not asked for the same account more than once an hour
MAX_TRIES = 2               # after so many accounts that do not exist it is left at that
_HOW = {**dict.fromkeys(("lol", "valorant", "riot"), "Foo#KR1 이런 식으로 말하면 됨"), "overwatch": "Foo#1234 이런 식으로 말하면 됨",
        "steam": "스팀 닉네임이나 프로필 링크 주면 됨"}
_BOT_NAMES = ("윤수", "엄윤수", "윤수봇")          # never anybody else's


class Asked(NamedTuple):
    """A question that is out ("롤 닉 뭐임"): somebody's next words are the answer."""
    game: str                               # or "wfid:<which>:<what>" for a Warframe code
    at: float
    wait: float
    about: tuple[int, str] | None = None    # whose account, when it is not that of the one who is to answer
    bare: bool = True                       # one word will do; else it takes a full account or the wording ("닉은 ○○")
    tab: str = ""                           # the page of the record they wanted
    tries: int = 0
    picks: tuple[str, ...] = ()             # a numbered list to pick from instead (maplepick.py)


def _given(name: str) -> str:
    """"홍길동" -> "길동"."""
    return name[1:] if re.fullmatch(r"[가-힣]{3}", name) and name[0] in SURNAMES else ""


def _same(one: str, other: str) -> bool:
    """The same name, one of them maybe without the surname. "홍길동" and "고길동" are two people."""
    return one == other or _given(one) == other or one == _given(other)


def known(bot) -> tuple[dict[str, int], dict[int, str]]:
    """(what people are called -> id, id -> name): the friends, whoever has an account on file, and the guests of this turn. Somebody
    known by name only has an id below zero."""
    people = bot.data.people
    roster = dict(people.id_map())
    names = {pid: people.name_for(pid, word) for word, pid in roster.items()}

    def add(pid: int, called) -> None:
        names.setdefault(pid, called[0])
        for word in called:
            for w in (word, _given(word), word.casefold()):
                if w and w not in _BOT_NAMES and sayable(w):
                    roster.setdefault(w, pid)
    for p in bot.er_players.players() if bot.er_players else []:
        add(p.discord_id, [p.name, *p.aliases])
    for pid, name in sorted(bot.accounts.people() if bot.accounts else [], key=lambda p: p[0] < 0):
        add(pid, [name])
    for called in bot.steam_book.people():
        add(next((roster[n] for n in called if n in roster), None) or guest_id(called[0]), called)
    for name, pid in bot._guests.items():
        add(pid, [name])
    return roster, names


# ------------------------------------------------------------------------------------------------- somebody nobody has heard of
def _characters(bot) -> set[str]:
    """Champions, agents, heroes and the like: a name beside a game may be one of theirs."""
    out: set[str] = set()
    for source in [*(a.heroes for a in bot.game_adapters), *([bot.charinfo.names] if bot.charinfo else [])]:
        try:
            out |= {re.sub(r"\s+", "", n) for n in source()}
        except Exception:
            log.warning("could not read a game's characters", exc_info=True)
    return out


async def _introduce(bot, word: str, game: str, line: ChatLine, history: list[ChatLine], told: bool = False) -> bool:
    """Is this word somebody the bot has not heard of? Then they are a guest from now on. The model has the say when the word alone does
    not tell ("고양이" is no 고양 with an 이 behind); in Eternal Return it may also be the nickname of a player who is nobody in here.
    told: their account is being told, not asked for."""
    roster, names = known(bot)
    likely = newcomer(word, roster)
    name = likely or newcomer(word, roster, strict=False)
    if name is None or (game == "maple" and not newcomer(word, roster, called_only=True)):      # any MapleStory name can be looked up: that comes first
        return False
    if not likely or not (told or has_title(word) or roster.get(_given(likely), 0) < 0):        # ("홍길동" once 길동 is known)
        if name in await asyncio.to_thread(_characters, bot):
            return False
        complete = getattr(getattr(bot.responder, "_provider", None), "complete", None)
        somebody = await asyncio.to_thread(intent.is_person, complete, line.text, word) if complete else None
        if not (somebody if somebody is not None else likely):
            if game == "er" and bot.er_service is not None:
                try:
                    found = await asyncio.to_thread(bot.er_service.lookup_name, name)
                    bot._er_nicks[line.msg_id] = ErPlayer(0, found, [found]) if found else None
                except ErError as e:
                    log.warning("could not look for the player %s: %s", name, e)
            return False
    here = {l.author_id: l.author for l in history if l.kind != "bot" and l.author_id}           # they may be right here, under that name
    pid = next((p for p, called in [*here.items(), *names.items()] if _same(called, name)), None) or guest_id(name)
    bot._guests[name] = pid
    log.info("a name nobody has yet: %s (%s)", name, pid)
    return True


async def meet(bot, history: list[ChatLine], channel_id: int = 0) -> None:
    """Before anything else reads the new messages: whoever they name that the bot has not heard of becomes one of the people for this
    turn, and "가람이 롤 보여줘" gets the word 전적 it leaves out (and "가람이 것도" the game that was shown before), so that every part of
    the bot understands them all."""
    bot._guests, bot._er_nicks = {}, {}
    if bot.accounts is None or getattr(bot.data, "people", None) is None:
        return
    on = bot.data.settings.get("stats_enabled", True)
    real = bot.real_person()
    for line in [l for l in history if l.new and l.kind != "bot"]:
        if pick(bot, channel_id, line) is not None:
            continue                                                                             # "김치전 보여줘" off the list is nobody new
        text = asking.said(line.text)
        me = (line.author_id, line.author)
        roster, names = known(bot)
        if typed(bot, channel_id, line, roster)[0]:
            continue
        last = bot._last_record.get(channel_id) if on else None
        further = asking.follow_up(text, roster, last)
        ask = further or asking.parse(text, roster)
        if ask is not None:
            strangers = asking.people(ask, me, roster, names, real)[1]
            words = dict.fromkeys([ask.who, *strangers]) if strangers else []
        else:
            told = parse_nickname_teaching(text)
            words = [w for w in [*owners_in(text), *([told.who] if told and not told.about_self else [])] if asking.whose(w, me, roster, names, real) is None]
        for word in words if on else []:
            game = "" if ask is None or further and ask.game == "maple" else ask.game             # ("길동 것도" is no nickname)
            if await _introduce(bot, word, game, line, history, told=ask is None):
                roster, names = known(bot)
                ask = (asking.follow_up(text, roster, last) or asking.parse(text, roster)) if ask else None
                if ask is None or not asking.people(ask, me, roster, names, real)[1]:
                    break
        if ask is None or not ask.game:
            continue
        if asking.people(ask, me, roster, names, real)[1] and not bot._er_nicks.get(line.msg_id):
            continue                                                                             # "롤 패치 보여줘"
        if on:
            bot._last_record[channel_id] = (ask.game.split("_")[0], ask.tab, time.time())        # even if it cannot be shown: "그럼 지우 것도"
        here = re.match(r"\s*이리\s", text) and not (line.to_bot or line_called(line))           # "이리 보여줘" may just mean "show it to me"
        about_real = asking.about_real(line.text)
        if ask.worded or ask.who or about_real or (ask.shows and not here):
            spelled = ask.spelled
            if ask.game == "er" and not ask.who and not about_real and (line.to_bot or line_called(line)):
                spelled = f"내 {spelled}"                                                        # "윤수봇 이리 전적 보여줘": the bot is only spoken to
            if spelled != text:
                line.text = line.text[:max(line.text.rfind(text), 0)] + spelled
    if bot.er_players is not None:
        bot.er_players.know(*known(bot))


# ----------------------------------------------------------------------------------------------- an account that is not on file
def ask(bot, person: tuple[int, str], game: str, speaker: tuple[int, str], channel_id: int, tab: str = "") -> list[str]:
    """What to say, with the question noted down so that the next words are taken as the answer."""
    pid, name = person
    label, now = LABELS.get(game, game), time.time()
    if bot.registrar is not None:
        bot.registrar.drop(channel_id, speaker[0])                                               # one question at a time
    if pid == speaker[0]:
        bot._acct_pending[(channel_id, pid)] = Asked(game, now, ASK_S, tab=tab)
        return [f"{label} 닉 뭐임"]
    if pid < 0:                                                                                  # nobody to turn to but the one who asks
        bot._acct_pending[(channel_id, speaker[0])] = Asked(game, now, ASK_S, person, tab=tab)
        return [f"{name} {label} 닉은 아직 모름. 알려주면 외워둠", *([_HOW[game]] if game in _HOW else [])]
    bot._acct_pending[(channel_id, speaker[0])] = Asked(game, now, ASK_FOR_OTHER_S, person, bare=False, tab=tab)   # the one asking may know it too
    if now - bot._acct_asked.get((pid, game), 0.0) < REASK_S:
        return [f"{name} {label} 닉은 아직 모름. 방금 본인한테 물어봤음 기다려보셈"]
    # nobody knows it: ask the owner himself, and take his next words in this channel as the answer
    bot._acct_asked[(pid, game)] = now
    bot._acct_pending[(channel_id, pid)] = Asked(game, now, ASK_FOR_OTHER_S, bare=False, tab=tab)
    log.info("asked %s for their %s account on behalf of %s", name, game, speaker[1])
    return [f"<@{pid}> {label} 닉 뭐임", f"친구가 궁금해함. '내 {label} 닉은 ○○' 하면 외움"]


def pending(bot, channel_id: int, author_id: int) -> Asked | None:
    """What this person was asked in here, unless that is too long ago."""
    asked = bot._acct_pending.get((channel_id, author_id))
    if asked is not None and time.time() - asked.at > asked.wait:
        del bot._acct_pending[(channel_id, author_id)]
        return None
    return asked


def pick(bot, channel_id: int, line: ChatLine) -> int | None:
    """What this message picks off the list its author was given, see asking.picked(). After the first pick it has to be "3번도"."""
    asked, text = pending(bot, channel_id, line.author_id), strip_invocation(line.text)
    if asked is None or not asked.picks or not asked.bare and not re.search(r"\S도(?=[\s?!.~]|$)", text):
        return None
    return asking.picked(text, asked.picks)


def typed(bot, channel_id: int, line: ChatLine, roster: dict[str, int]) -> tuple[list[str], bool]:
    """The character this message names that is not on the list its author was given, see asking.typed(). One word alone will only do right
    after the list, and after the first pick it has to be "○○도"."""
    asked, text = pending(bot, channel_id, line.author_id), strip_invocation(line.text)
    if asked is None or not asked.picks or not asked.bare and not re.search(r"\S도(?=[\s?!.~]|$)", text):
        return [], False
    names, sure = asking.typed(text, roster)
    if asked.tries and len(text.split()) == 1:
        return [], False
    return names if asked.bare else names[::-1], sure


def settle(bot, pid: int, game: str) -> None:
    """This account is known now: whoever was asked for it need not answer any more."""
    games = {"lol", "valorant", "riot"} if game == "riot" else {game}
    for key, asked in list(bot._acct_pending.items()):
        if asked.game in games and (asked.about[0] if asked.about else key[1]) == pid:
            del bot._acct_pending[key]


async def answer(bot, asked: Asked, text: str, speaker: tuple[int, str], channel_id: int, history: list[ChatLine]) -> Outcome | None:
    """The words after "롤 닉 뭐임": the account in them is looked up and, if it exists, remembered and shown. None: they are about
    something else."""
    key, person, game = (channel_id, speaker[0]), asked.about or speaker, platform_key(asked.game, text)
    roster, names = known(bot)
    if any(owner not in (None, person) for owner in (asking.whose(w, speaker, roster, names) for w in owners_in(text))):
        return None                                                                              # "내 롤 닉은 …" while asked for a friend's
    problem = ""
    for typed in read_answer(asked.game, text, asked.bare):
        account = typed
        if game == "steam" and not typed.isdigit():
            holdon.begin()
            hit = await asyncio.to_thread(bot.steam_book.by_nickname, typed, bot.cfg.steam_api_key, bot._steam_known())
            if hit is None and " " in typed:
                continue                                                                         # nobody's nickname: just talk
            account = hit[0] if hit else typed
        lines, files = await bot._show_account(person[1], game, account, *([asked.tab] if asked.tab else []))
        if not files and gameprofiles.refused(lines):
            problem = lines[0] + (". 프로필 링크로 주면 확실함" if game == "steam" else "")
            continue
        await asyncio.to_thread(bot.accounts.learn, Teaching(person[0], person[1], game, account))
        log.info("account learned after asking: %s %s", person[1], game)
        settle(bot, person[0], asked.game)
        if gameprofiles.ERRORS["hidden"] in lines:                                               # or the tag is wrong: the right one is still welcome
            bot._acct_pending[key] = asked._replace(at=time.time(), bare=False)
        bot._last_taught[key] = (person[0], game, account, time.time())
        verdict = await bot._verdict(history, f"{person[1]}의 {LABELS.get(game, game)} 전적", files)
        return Outcome([bot._rng.choice(("ㅇㅋ 외웠음", "알겠음 외움")), *lines, *verdict], None, False, files=files)
    if not problem:
        if asked.bare and not WAITING.search(text):
            bot._acct_pending[key] = asked._replace(bare=False)                                  # they moved on: a stray word is no answer now
        return None
    if asked.tries + 1 >= MAX_TRIES:
        del bot._acct_pending[key]
        return Outcome([problem, "정확히 알면 그때 다시 알려주셈"], None, False)
    bot._acct_pending[key] = asked._replace(at=time.time(), tries=asked.tries + 1)
    return Outcome([problem, "다시 말해보셈"], None, False)
