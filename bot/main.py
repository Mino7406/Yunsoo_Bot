"""Discord entry point: python -m bot.main"""
import gc

gc.disable()  # start-up builds millions of objects; on a slow CPU the garbage collector would double the time
import asyncio
import dataclasses
import io
import logging
import os
import random
import re
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

import discord
from discord import app_commands

from bot.learning import FactStore, LearnedStore, reaction_kind
from bot.llm import RESEARCH, make_provider
from bot import persona as persona_mod
from bot.persona import ChatLine, ExampleIndex, PersonaData, build_reaction_book, demeans_bot, house_style, line_called
from bot.responder import Outcome, Responder, is_bare_invocation
from bot.server_emojis import ServerEmojis, emoji_id_of, wanted as wanted_server_emoji
from bot.session import ChannelSession
from bot.settings import is_admin, save_settings
from bot.featureoff import off_reply
from bot.settings_ui import SettingsHome
from bot.gameinfo import GAMES, InfoQuestion, _INFO_RE as _INFO_WORDS, asks, detect_info_question
from bot.er.charinfo import _AMBIGUOUS as _ER_AMBIGUOUS, find_character_names
from bot.unprompted import RecentUnprompted, UnpromptedSchedule, chat_is_alive, choose_kind
from bot.engage import should_answer
from bot.flow import FlowTracker
from bot.memory import ConversationMemory, summarize as summarize_conversation
from bot.ime import ImeFixer
from bot.learning import PINNED_REFUSALS, is_pinned_denial, looks_like_correction, teaching_candidate

PINNED_REFUSED = "__pinned_refused__"
from bot.friendchat import FriendChatStore, FriendChatTracker
from bot.er.charinfo import CharInfo, detect_character_request
from bot.er.client import DakClient, ErError
from bot.er.community import DcGallery
from bot.er.couponquery import CouponArchive, answer_cards as coupon_answer, describe as coupon_describe, detect_coupon_request
from bot.er.coupons import Coupon, CouponWatcher, announcement
from bot.er.news import KST, NewsError, OfficialNews
from bot.er.patchnote import PatchNotes, PatchWatcher, detect_patch_request
from bot import holdon, webread
from bot.games import (accounts as accounts_mod, analysis, asking, cards, gameprofiles, intent, maplechar, maplepick, newcomers, recordmenu, recordtabs, steam, steambook, versus,
                       wfprofile)
from bot.er.intent import _GAME_RE as ACCOUNT_ER_RE
from bot.games.accounts import LABELS as ACCOUNT_LABELS, WARFRAME_KEYS, detect_wf_code, detect_wf_stats, GameAccounts, Query, Teaching, detect_denials, detect_query, detect_teachings, profile_url, _people_in as people_in
from bot.names import find as find_name, guest_id, join_titles, newcomer
from bot.games.ask import GameRequest, context_adapter, detect_changes, detect_game_request, game_in, mode_follow_up
from bot import factlearn
from bot import memes as memes_mod
from bot.er.community import DcGallery as DcGalleryClient
from bot.er.memelearn import LearnedMemes, SYSTEM as MEME_SYSTEM, candidates as meme_candidates, parse_memes, prompt_for as meme_prompt
from bot.er.trends import GALLERIES, TrendWatcher
from bot.games.common import FeedWatcher, http_text, note_findings, pick_patch
from bot.games.noteparts import notes_of
from bot.games import card as card_mod
from bot.games.card import coupon_card, notice_card
from bot.games.notices import PATCH, CyphersFeed, DnfFeed, EndfieldFeed, EternalReturnFeed, MapleFeed, MonsterHunterWildsFeed, SteamFeed, UmamusumeFeed, WutheringFeed, ZenlessFeed
from bot.games.others import EternalReturn, MapleStory, Overwatch, Warframe
from bot.games.riot import LeagueOfLegends, Valorant, hero_mentions
from bot.er.intent import _GAME_RE as _GAME_WORD_RE, ErPlayer, ErPlayers, ErRequest, detect_er_request
from bot.er.register import NicknameRegistrar, is_denial, parse_nickname_answer, parse_nickname_teaching
from bot.er.render import RenderError
from bot.er.official import OfficialClient
from bot.er.service import ErService
from bot.er.watch import ErWatcher, POLL_S as ER_WATCH_POLL_S
from bot.trigger import dismissal_is_clear, is_called, is_dismissal, mentions_bot, strip_invocation, typed
from bot import weather
from config import load_config
from persona.build import _slug as gif_slug, load_blocklist
from persona.sources import TENOR_RE

HISTORY_LIMIT = 40  # how far back the bot reads the chat: enough to keep the thread of a real conversation
TICK_S = 0.25  # how often sessions are checked
AMBIENT_REACTION_GAP_S = 600  # an emoji on a message nobody called the bot for: at most this often per channel
GREET_TYPING_S = 0.6  # '입력 중...' shown before the instant greeting
TYPING_BEFORE_FIRST_S = 0.8  # short '입력 중...' right before the first line
MAX_CAPTIONS = 3  # images described per message
STATUS_TEXT = "우윤수 보고 배우는 중...📖"
GAME_POLL_S = 600     # patch-note lists of the other games: they change every week or two, no need to hurry
ACCOUNT_ASK_S = newcomers.ASK_S
GAME_NAMES = {"lol": "롤", "valorant": "발로란트", "overwatch": "오버워치", "warframe": "워프레임", "maple": "메이플스토리",
              "zzz": "젠레스 존 제로", "wuwa": "명조"}
COUPON_POLL_S = 30    # official boards: a new coupon should reach the server before most players see it
GALLERY_POLL_S = 45   # DCinside gallery tips
log = logging.getLogger("yunsoo")


def to_chat_line(author_id: int, author_name: str, text: str, bot_id: int, target_id: int) -> ChatLine:
    kind = "bot" if author_id == bot_id else "real_target" if author_id == target_id else "human"
    return ChatLine(author_name, text, kind)


def is_allowed(channel_id: int, guild_id: int | None, allowed: frozenset[int]) -> bool:
    return channel_id in allowed or (guild_id is not None and guild_id in allowed)


def context_rows(msgs: list[tuple[int, str, str]], target_id: int, bot_id: int) -> list[dict]:
    """(author_id, name, text) oldest-first -> example context rows. The bot's own lines are marked as the bot's: shown as
    '윤수' they made the examples teach the bot to copy itself instead of the real 윤수."""
    return [{"author": "윤수" if a == target_id else "윤수봇" if a == bot_id else name, "text": text, "is_target": a == target_id}
            for a, name, text in msgs]


def split_delays(messages: list[str]) -> list[float]:
    """Typing pause before each message. The first goes out at once (typing was shown while the LLM thought)."""
    return [0.0 if i == 0 else min(1.5, 0.3 + 0.04 * len(m)) for i, m in enumerate(messages)]


def parse_timeout_range(value: str) -> tuple[float, float]:
    if not value.strip():
        return (480.0, 900.0)  # 5~10 min ended talks before friends came back to answer the bot
    lo, hi = (float(x) for x in value.split(","))
    return (lo, hi)


_CUSTOM_EMOJI_RE = re.compile(r"<a?:\w+:(\d+)>")


def strip_unusable_emojis(text: str, usable_ids: set[int]) -> str:
    """Server emojis from a server the bot isn't in would show as raw text; drop them."""
    cleaned = _CUSTOM_EMOJI_RE.sub(lambda m: m.group(0) if int(m.group(1)) in usable_ids else "", text)
    return "\n".join(filter(None, (" ".join(line.split()) for line in cleaned.splitlines())))


_EMOJI_ID_RE = re.compile(r"<a?:\w+:(\d+)>")
_GOODNIGHT_RE = re.compile(r"잘\s?자(?![르랐라란고])|(?:나|난|이제|먼저)\s?(?:잔다|잘게|자야겠|자러)|자러\s?(?:감|간다|갈게)"
                           r"|굿\s?(?:밤|나잇)|좋은\s?꿈")
_FAREWELL_RE = re.compile(r"^\s*(?:ㅂㅂ+|ㅃㅃ+|ㅂㅇ|ㅇㅇ+|ㅇㅋ+|ㄱㄴ|ㅋ+|ㅎ+|바이|빠이|bye)?\s*[.!~]*\s*$", re.I)


def went_to_bed(recent: list[tuple[bool, str]]) -> bool:
    """`recent` = the channel's last few messages, newest first, as (from a bot, text). Someone said good night and since then
    there were only farewells ("ㅂㅂ") or the bot's own lines: the room has gone to bed."""
    for from_bot, text in recent:
        if _GOODNIGHT_RE.search(text or ""):
            return True
        if not from_bot and not _FAREWELL_RE.match(text or ""):
            return False   # the talk went on after any good night
    return False


def needs_reply_quote(history: list[ChatLine], target_id: int) -> bool:
    """Quote (Discord reply) only when it's not obvious who the answer is for: first exchange with that person,
    someone else spoke after them, or the bot was last talking to someone else."""
    idx = next((i for i, l in enumerate(history) if l.msg_id == target_id), None)
    if idx is None:
        return True
    target = history[idx]
    if any(l.kind != "bot" for l in history[idx + 1:]):
        return True
    bot_idx = next((i for i in range(idx - 1, -1, -1) if history[i].kind == "bot"), None)
    if bot_idx is None:
        return True
    if any(l.author != target.author for l in history[bot_idx + 1:idx] if l.kind != "bot"):
        return True
    talked_to = next((history[i].author for i in range(bot_idx - 1, -1, -1) if history[i].kind != "bot"), None)
    return talked_to != target.author


_BYE_RE = re.compile(r"ㅂㅂ|ㅃㅃ|ㅃㅇ|자러|간다|ㅅㄱ|꺼진다")
RESUME_WINDOW_S = 600
ASIDE_S = 120       # what somebody says this soon after replying to a friend is still said to that friend
ER_CONTEXT_S = 600  # a stats follow-up without the game name still counts this long after the last one
REAL_ACTIVE_S = 900  # real 윤수 spoke this recently -> "윤수야" is probably for him, not the bot


def resume_plan(msgs: list[tuple[int, int, str, float]], bot_id: int, now: float,
                window_s: float = RESUME_WINDOW_S) -> tuple[int | None, list[int]] | None:
    """After a restart: was the bot mid-conversation here? msgs = (id, author_id, text, unix_time), oldest first.
    Returns (start_id, ids that came in after the bot's last line) or None."""
    bot_lines = [m for m in msgs if m[1] == bot_id]
    if not bot_lines:
        return None
    last_bot = bot_lines[-1]
    if now - last_bot[3] > window_s or _BYE_RE.search(last_bot[2]):
        return None
    pending = [m[0] for m in msgs if m[3] > last_bot[3] and m[1] != bot_id]
    start = next((m[0] for m in reversed(msgs) if m[1] != bot_id and m[3] <= last_bot[3] and is_called(m[2])), None)
    return start, pending


def replies_to_bot(message, bot_user) -> bool:
    """A Discord reply to one of the bot's own messages (not just its name or an @mention)."""
    ref = getattr(message, "reference", None)
    replied_to = getattr(getattr(ref, "resolved", None), "author", None)
    return replied_to is not None and replied_to.id == bot_user.id


def is_direct_to_bot(message, bot_user) -> bool:
    """The message answers one of the bot's messages (Discord reply), @mentions it, or names it: said to the bot itself."""
    if replies_to_bot(message, bot_user):
        return True
    return bot_user in (getattr(message, "mentions", None) or []) or mentions_bot(getattr(message, "content", "") or "")


def answers_bot(message, bot_user) -> bool:
    """A Discord reply to one of the bot's messages, or an @mention of it: always meant for the bot, so it starts a
    conversation even when none is open (like answering a chat assistant at any time, without saying "하이 윤수" first)."""
    return replies_to_bot(message, bot_user) or bot_user in (getattr(message, "mentions", None) or [])


def answered_author(history: list[ChatLine], reply_to_id: int | None) -> int | None:
    """Whom the bot's answer was for: the author of the message it replied to, else the latest new speaker."""
    target = next((l for l in history if reply_to_id and l.msg_id == reply_to_id and l.kind != "bot"), None)
    target = target or next((l for l in reversed(history) if l.new and l.kind != "bot"), None)
    return (target.author_id or None) if target is not None else None


def needs_own_turn(lines: list[ChatLine], er_players, known: dict[str, int] | None = None, last: tuple[str, str, float] | None = None) -> bool:
    """Messages that arrived while a reply was being written. Most can just be folded into that reply, but a
    stats request, a game question or a "get lost" needs its own proper turn, or it would be answered as plain chat."""
    for l in lines:
        if l.kind == "bot":
            continue
        l = dataclasses.replace(l, text=typed(l.text))
        if (is_dismissal(l.text, l.to_bot) or detect_info_question(strip_invocation(l.text)) is not None
                or weather.detect_weather_request(strip_invocation(l.text)) is not None):
            return True
        if er_players is not None and detect_er_request(l.text, l.author_id, er_players) is not None:
            return True
        text, me = strip_invocation(l.text), (l.author_id, l.author)
        if recordmenu.parse_ask(text, me, known or {}, {}, (0, ""), l.to_bot):
            return True
        ask = asking.parse(text, known or {})
        if ask is not None and ask.game and (ask.worded or ask.who and not asking.people(ask, me, known or {}, {}, (0, ""))[1]):
            return True      # "가람이 롤 보여줘"
        if asking.follow_up(asking.said(l.text), known or {}, last):
            return True      # "가람이 것도"
    return False


def with_captions(text: str, captions: list[str]) -> str:
    """Attach image descriptions to a chat line so the model (and later turns) know what was posted."""
    tags = [f"[이미지: {c}]" if c else "[이미지]" for c in captions]
    return " ".join(p for p in [text.strip(), *tags] if p)


def describe_bot_gif(text: str, gifs: dict[str, dict]) -> str:
    """The bot's own GIF messages are just links; show the model what it actually sent."""
    url = text.strip()
    g = gifs.get(url)
    if g:
        return f"[네가 보낸 짤: {g['slug']}]"
    if TENOR_RE.fullmatch(url):
        return f"[네가 보낸 짤: {gif_slug(url)}]"
    return text


def image_urls(m) -> list[str]:
    """Everything visual in a message the model can look at: photos, stickers, server emojis, GIF previews."""
    urls = [a.url for a in m.attachments if (a.content_type or "").startswith("image/")]
    urls += [s.url for s in m.stickers if getattr(getattr(s, "format", None), "name", "") in ("png", "apng", "gif")]
    urls += [f"https://cdn.discordapp.com/emojis/{i}.png" for i in _EMOJI_ID_RE.findall(m.content or "")]
    for e in m.embeds:
        pic = getattr(e, "thumbnail", None) or getattr(e, "image", None)
        if e.type in ("gifv", "image", "rich", "article") and pic is not None and getattr(pic, "url", None):
            urls.append(pic.url)
    return urls


_IME: ImeFixer | None = None  # fixes words typed with the Korean input method off ("gma" -> "흠")


def fix_typing(text: str) -> str:
    return _IME.fix(text) if _IME is not None and text else text


def _is_gif(attachment) -> bool:
    return (getattr(attachment, "content_type", "") or "") == "image/gif" or (getattr(attachment, "filename", "") or "").lower().endswith(".gif")


_ALSO_RE = re.compile(r"^\s*(?:이터널\s?리턴|[가-힣A-Za-z0-9]{2,10}?)\s*(?:도|은|는|꺼|껀|거는|건)?\s*[?？!.ㅋㅎ]*\s*$")


def _message_text(m: discord.Message) -> str:
    parts = [fix_typing(m.content)] if m.content else []
    parts += ["[GIF]" if _is_gif(a) else "[사진/파일]" for a in m.attachments]
    parts += [f"[스티커:{s.name}]" for s in m.stickers]
    if not parts:  # a card has no text of its own: it is read back from its components
        parts = [card_mod.card_marker(getattr(m, "components", None)) or ""]
    return " ".join(p for p in parts if p) or "[임베드]"


class YunsooBot(discord.Client):
    def __init__(self, cfg, responder: Responder, make_session: Callable[[], ChannelSession],
                 data: PersonaData, store: LearnedStore):
        intents = discord.Intents.default()
        intents.message_content = True
        super().__init__(intents=intents,
                         allowed_mentions=discord.AllowedMentions(everyone=False, roles=False, users=True))
        self.cfg = cfg
        self.responder = responder
        self.make_session = make_session
        self.sessions: dict[int, ChannelSession] = {}  # one conversation mode per channel
        self.data = data
        self.store = store
        self.facts: FactStore | None = None
        self._captions: dict[int, list[str]] = {}  # message id -> image captions (kept for later turns)
        self.server_emojis: ServerEmojis | None = None  # captions of the server's Irem emojis (None = feature off)
        self._liked: set[int] = set()  # bot messages already learned from a like
        self._rng = random.Random()
        self.tree = app_commands.CommandTree(self)
        self._synced = False
        self._unprompted: UnpromptedSchedule | None = None
        self._recent_unprompted: RecentUnprompted | None = None  # what it dropped in lately, so it never repeats itself
        self._ambient_react_at: dict[int, float] = {}  # channel -> when it last asked the model about an uncalled reaction
        self.er_players: ErPlayers | None = None   # who is who in Eternal Return (None = feature off)
        self.er_watch: ErWatcher | None = None     # speaks up first about friends' streaks and swings (None = off)
        self.er_service: ErService | None = None
        self.registrar: NicknameRegistrar | None = None  # asks unknown friends for their nickname and remembers it
        self._flow = FlowTracker()  # watches whether the chat keeps going after the bot's answers
        self._friend_tracker = FriendChatTracker()  # spots exchanges between friends themselves
        self.friends: FriendChatStore | None = None  # where those exchanges are kept (reference only)
        self.memory: ConversationMemory | None = None  # a few lines per finished conversation, so later ones can pick it back up
        self._person_tokens: set[str] = set()  # names (full and given) of the friends, to spot "종률이가 제일 ~해"
        self._er_at: dict[int, float] = {}  # channel -> when Eternal Return stats were last asked for
        self._last_record: dict[int, tuple[str, str, float]] = {}   # channel -> (game, mode, when) of the record shown last: "가람이 것도 보여줘"
        self._er_last: dict[int, tuple[list, float]] = {}  # channel -> (players whose stats were last asked for, when)
        self._target_seen: dict[int, float] = {}  # channel -> when the real 윤수 last spoke there
        self.coupons: CouponWatcher | None = None  # tells the server about new Eternal Return coupons (None = off)
        self.coupon_archive: CouponArchive | None = None  # answers "지난 쿠폰 뭐였지"
        self.patchnotes: PatchNotes | None = None  # answers "이리 패치노트 보여줘"
        self.patchwatch: PatchWatcher | None = None  # posts a new official patch note as soon as it is listed
        self.charinfo: CharInfo | None = None  # a quick take on a character ("리오 요즘 어때")
        self.game_adapters: list = []                       # LoL, Valorant, Overwatch, Warframe, MapleStory, Zenless Zone Zero, Wuthering Waves
        self.game_watchers: dict[str, FeedWatcher] = {}     # a new patch note per game
        self._game_next: dict[str, float] = {}              # game -> when its patch list is read next
        self.notice_feeds: list = []                        # maintenance / event / update boards (ZZZ, Wuthering Waves, Maple, Eternal Return)
        self.notice_watchers: dict[tuple[str, str], FeedWatcher] = {}  # (game, kind) -> what is new
        self._notice_next: dict[str, float] = {}            # game -> when its notice board is read next
        self.news_status: dict[str, dict] = {}                # game key -> {"ok": last good read, "fails": in a row, "posted": last card}
        self._notice_listed: dict[str, list] = {}           # game -> what its notice board listed in the last read
        self.trend_watchers: dict[str, TrendWatcher] = {}   # what each game's DCinside gallery (and the whole internet) is talking about
        self.learned_memes: LearnedMemes | None = None      # memes and slang picked up from those galleries
        self._stickers: dict[int, dict[str, object]] = {}   # guild id -> {sticker name: sticker}: what it can send, per server
        self.fact_state: factlearn.State | None = None      # where the chat-reading fact learner stopped
        self.fact_pending: factlearn.Pending | None = None  # facts it found that a person still has to approve
        self.steam_book = steambook.SteamBook(None)          # "가람 스팀 보여줘": names and nicknames -> Steam profiles
        self.accounts: GameAccounts | None = None           # "내 배틀태그는 ~야" -> who plays under which account
        self._acct_history: list[ChatLine] = []
        self._card_facts: list[str] = []                    # what the stats cards just drawn said, for the verdict under them
        self._acct_pending: dict[tuple[int, int], newcomers.Asked] = {}  # (channel, person) -> what they were asked: their next words are the nickname
        self._guests: dict[str, int] = {}                   # somebody the bot has not heard of, named in the messages it is answering now
        self._er_nicks: dict[int, ErPlayer | None] = {}     # message -> the player it names who is nobody in here (None: the game has none)
        self._maple_doubt: dict[int, tuple[str, float]] = {}   # person -> (a character nobody could find, when): the next one told takes its place
        self._last_taught: dict[tuple[int, int], tuple] = {}   # (channel, speaker) -> (person id, game, account, when): what the bot just learned, a "아니야" undoes it
        self._acct_confirm: dict[tuple[int, int], tuple] = {}  # (channel, speaker) -> (Teaching, when): a name the model was only fairly sure of, waiting for "응"
        self._acct_asked: dict[tuple[int, str], float] = {}    # (person, game) -> when they were last asked on someone's behalf
        self._menus: dict[tuple[int, int], recordmenu.RecordMenu] = {}   # (channel, asker) -> the "전적 보여줘" card they have open

    async def setup_hook(self) -> None:
        self.tree.add_command(self._settings_command())
        try:  # the bot's own emojis are the games' card thumbnails (names are matched loosely; see card.EMOJI_WORDS)
            emojis = await self.fetch_application_emojis()
            emojis = await recordtabs.load_icons(self, emojis)
            card_mod.THUMBNAILS.update(card_mod.thumbnails_from_emojis(emojis))
            card_mod.EMOJIS.update({game: str(e) for game, e in card_mod.emojis_by_game(emojis).items()})
            log.info("card thumbnails: %s (bot emojis: %s)", sorted(card_mod.THUMBNAILS), [e.name for e in emojis])
        except Exception:
            log.exception("could not read the bot's emojis; cards go without thumbnails")
        self.loop.create_task(self._tick())
        if self.coupons is not None:
            self.loop.create_task(self._coupon_loop())
        if self.er_watch is not None:
            self.loop.create_task(self._er_watch_loop())

    async def _coupon_loop(self) -> None:
        """Poll the official boards (and now and then the gallery) and post every new coupon at once."""
        await self.wait_until_ready()
        last_gallery = 0.0
        while not self.is_closed():
            if self.paused:  # no polling, no announcements; whatever appears meanwhile is announced after the restart
                await asyncio.sleep(COUPON_POLL_S)
                continue
            found: list[Coupon] = []
            try:
                found += await asyncio.to_thread(self.coupons.check)
            except NewsError as e:
                log.warning("coupon watch: %s", e)
            except Exception:
                log.exception("coupon watch failed")
            if self.patchwatch is not None:
                try:
                    for post in await asyncio.to_thread(self.patchwatch.check):
                        if await self._post_everywhere(card=lambda post=post: notice_card("이터널 리턴", PATCH, post.title, post.url, post.day), key="er"):
                            self.patchwatch.confirm(post)
                            self._news_ok("er", posted=not self.news_muted("er"))
                            log.info("announced patch note %s", post.title)
                    self._news_ok("er")
                except NewsError as e:
                    self._news_fail("er")
                    log.warning("patch note watch: %s", e)
                except Exception:
                    self._news_fail("er")
                    log.exception("patch note watch failed")
            for adapter in self.game_adapters:  # a new patch note in any other game: title and link, like Eternal Return
                watcher = self.game_watchers.get(adapter.key)
                if watcher is None or time.monotonic() < self._game_next.get(adapter.key, 0.0):
                    continue
                self._game_next[adapter.key] = time.monotonic() + GAME_POLL_S
                try:
                    for entry in await asyncio.to_thread(watcher.check):
                        if await self._post_everywhere(card=lambda adapter=adapter, entry=entry: notice_card(
                                GAME_NAMES.get(adapter.key, adapter.key), PATCH, entry.title, entry.url, entry.day), key=adapter.key):
                            watcher.confirm(entry)
                            self._news_ok(adapter.key, posted=not self.news_muted(adapter.key))
                            log.info("announced %s patch note %s", adapter.key, entry.title)
                    self._news_ok(adapter.key)
                except NewsError as e:
                    self._news_fail(adapter.key)
                    log.warning("%s patch note watch: %s", adapter.key, e)
                except Exception:
                    self._news_fail(adapter.key)
                    log.exception("%s patch note watch failed", adapter.key)
            for feed in self.notice_feeds:  # maintenance / event / update notices of the games that have a notice board
                if time.monotonic() < self._notice_next.get(feed.key, 0.0):
                    continue
                self._notice_next[feed.key] = time.monotonic() + GAME_POLL_S
                try:
                    self._notice_listed[feed.key] = await asyncio.to_thread(feed.notices)  # one download; every kind's watcher reads it
                    for kind in feed.kinds:
                        watcher = self.notice_watchers.get((feed.key, kind))
                        if watcher is None:
                            continue
                        for notice in await asyncio.to_thread(watcher.check):
                            if await self._post_everywhere(card=lambda feed=feed, notice=notice: notice_card(
                                    feed.name, notice.kind, notice.title, notice.url, notice.day), key=feed.key):
                                watcher.confirm(notice)
                                self._news_ok(feed.key, posted=not self.news_muted(feed.key))
                                log.info("announced %s %s notice %s", feed.key, kind, notice.title)
                    self._news_ok(feed.key)
                except NewsError as e:
                    self._news_fail(feed.key)
                    log.warning("%s notice watch: %s", feed.key, e)
                except Exception:
                    self._news_fail(feed.key)
                    log.exception("%s notice watch failed", feed.key)
            if self.fact_state is not None and self.data.settings.get("fact_learning_enabled", True) and self.fact_state.due(time.time()):
                self.fact_state.save(time.time())  # not again for hours, whatever happens
                try:
                    await self._learn_facts_from_chat()
                except Exception:
                    log.exception("learning facts from the chat failed")
            if self.learned_memes is not None and self.data.settings.get("meme_learning_enabled") and self.learned_memes.due():
                self.learned_memes.last_run = time.time()  # not a second try for at least an hour, whatever happens
                try:
                    await asyncio.to_thread(self._learn_memes)
                except Exception:
                    log.exception("meme learning failed")
            if time.monotonic() - last_gallery >= GALLERY_POLL_S:
                last_gallery = time.monotonic()
                try:
                    found += await asyncio.to_thread(self.coupons.check_gallery)
                except NewsError as e:
                    log.warning("gallery watch: %s", e)
                except Exception:
                    log.exception("gallery watch failed")
            for coupon in found:
                try:
                    await self._announce_coupon(coupon)
                except Exception:
                    log.exception("could not announce coupon %s", coupon.code)
            await asyncio.sleep(COUPON_POLL_S)

    def _speak_up_ids(self) -> set[int]:
        """Where the bot may talk without being asked: the bot channels minus the quiet ones (the test server only gets answers)."""
        return set(self.cfg.bot_channel_ids) - set(self.cfg.quiet_ids)

    async def _er_watch_loop(self) -> None:
        """Look at the registered friends' newest games every few minutes; a streak, a big swing or a tier change gets a remark."""
        await self.wait_until_ready()
        await asyncio.sleep(90)                      # let the startup settle (and the first look only records where everyone is)
        while not self.is_closed():
            if not self.paused and self.data.settings.get("er_watch_enabled", True) and self.data.settings.get("stats_enabled", True):
                try:
                    events = await asyncio.to_thread(self.er_watch.check)
                except Exception:
                    log.exception("ER watch failed")
                    events = []
                for event in events:          # one friend per scan: the rest are still unsettled and come up on a later scan
                    try:
                        if await self._announce_er_event(event):
                            break
                    except Exception:
                        log.exception("could not announce %s for %s", event.kind, event.nickname)
            await asyncio.sleep(ER_WATCH_POLL_S)

    async def _awake(self, channel) -> bool:
        """Not in the small hours and not right after someone said good night: a remark about a friend's game then lands in
        an empty room (or wakes the thread back up after everyone said 잘자)."""
        if 2 <= datetime.now(KST).hour < 8:
            return False
        try:
            recent = [(m.author.bot, m.content or "") async for m in channel.history(limit=6)]
        except Exception:
            return True
        return not went_to_bed(recent)

    async def _announce_er_event(self, event) -> bool:
        channels = [c for c in (self.get_channel(i) for i in sorted(self._speak_up_ids())) if c is not None and hasattr(c, "send")]
        channels = [c for c in channels if await self._awake(c)]
        if not channels:
            # settled without a remark (no LLM call): it must not come back every scan, nor turn up in the morning as "방금 …"
            self.er_watch.skip(event)
            log.info("ER watch: chat is asleep, no remark about %s", event.nickname)
            return False
        lines = await asyncio.to_thread(self.responder.watch_comment, event.name, event.nickname, event.kind, event.facts)
        lines = [house_style(l) for l in lines or []]
        if not lines:
            log.info("ER watch: no remark written for %s (%s)", event.nickname, event.kind)
            return False
        card = None
        if self.er_service is not None:
            try:
                card = await asyncio.to_thread(self.er_service.watch_card, event.nickname, event.kind, event.game_id)
            except Exception:
                log.warning("ER watch: no result card for %s", event.nickname)
        sent = 0
        for channel in channels:
            try:
                for i, line in enumerate(lines):
                    if i == 0 and card:
                        await channel.send(line, file=discord.File(io.BytesIO(card), filename="er_watch.png"))
                    else:
                        await channel.send(line)
                sent += 1
            except Exception:
                log.exception("ER watch remark failed in %s", channel.id)
        if sent:
            self.er_watch.confirm(event)
            log.info("ER watch: %s (%s) -> %s", event.nickname, event.kind, lines)
        return bool(sent)

    async def _learn_facts_from_chat(self) -> None:
        """Read the recent chat once and keep what friends said about themselves (with proof); the rest waits for approval."""
        await self._approve_pending_facts()
        complete = getattr(getattr(self.responder, "_provider", None), "complete", None)
        people = getattr(self.data, "people", None)
        if complete is None or self.facts is None or people is None:
            return
        roster = [n for n in people.names() if n != "우윤수"]  # the real 윤수 is written "우윤수(본체)" so the bot's own name is not mixed in
        lines: list[factlearn.Line] = []
        for ch_id in sorted(self.cfg.bot_channel_ids):
            channel = self.get_channel(ch_id)
            if channel is None or not hasattr(channel, "history"):
                continue
            msgs = [m async for m in channel.history(limit=factlearn.MAX_LINES)]
            msgs.reverse()
            seen = self.fact_state.last_ids.get(str(ch_id), 0)
            if sum(1 for m in msgs if m.id > seen and not m.author.bot) < factlearn.MIN_NEW_MESSAGES:
                continue  # nothing much was said since last time
            first_new = next(i for i, m in enumerate(msgs) if m.id > seen)
            msgs_to_read = msgs[max(0, first_new - factlearn.CONTEXT_LINES):]  # what is new, plus a few lines before it for context
            lines += [factlearn.Line(m.author.id, self._name(m.author), _message_text(m), human=not m.author.bot) for m in msgs_to_read if _message_text(m)]
            self.fact_state.last_ids[str(ch_id)] = msgs[-1].id
        self.fact_state.save(time.time())
        if not lines:
            log.info("fact learning: not enough new chat")
            return
        known = list(self.facts.facts)
        raw = await asyncio.to_thread(complete, factlearn.SYSTEM, factlearn.prompt_for(lines, roster, known), 1200)
        found = factlearn.parse(raw, lines, roster, known, load_blocklist())
        saved = 0
        for f in found:  # approved automatically: the quote check and the filters in factlearn.parse / FactStore.add still apply
            if await asyncio.to_thread(self.facts.add, f.fact):
                self.data.facts = self.facts.facts
                saved += 1
                log.info("learned a fact from the chat: %s (%s: \"%s\")", f.fact, f.by, f.quote)
        log.info("fact learning: read %d lines, %d facts offered, %d saved", len(lines), len(found), saved)

    async def _approve_pending_facts(self) -> None:
        """Facts that were left waiting for approval before auto-approval existed: approve them all."""
        if self.fact_pending is None or self.facts is None:
            return
        for item in self.fact_pending.drain():
            if await asyncio.to_thread(self.facts.add, item["fact"]):
                self.data.facts = self.facts.facts
                log.info("approved a waiting fact: %s", item["fact"])

    def _learn_memes(self) -> None:
        """Once a day: collect what keeps coming up in the galleries' titles, ask one short LLM call which of it are memes, keep them."""
        complete = getattr(getattr(self.responder, "_provider", None), "complete", None)
        if complete is None:
            return
        titles: dict[str, list] = {}
        for key, watcher in self.trend_watchers.items():
            try:
                g = watcher._gallery
                titles[key] = [*g.rows(recommended=True), *g.rows()]
            except NewsError:
                continue
        names = set(self.charinfo.names()) if self.charinfo is not None else set()
        for a in self.game_adapters:
            try:
                names |= set(a.heroes()[:300])
            except Exception:
                pass
        cands = meme_candidates(titles, names, [m.name for m in self.learned_memes.as_memes()])
        if not cands:
            self.learned_memes.merge([], set())
            return
        raw = complete(MEME_SYSTEM, meme_prompt(cands), 1500, tier=RESEARCH)      # a small model guesses wrong meanings
        if not raw.strip():
            log.warning("meme learning: the model gave no text; trying again later")
            return
        found = parse_memes(raw, cands)
        seen = {c.phrase for c in cands}
        new = self.learned_memes.merge(found, seen)
        memes_mod.set_learned(self.learned_memes.as_memes())
        log.info("meme learning: %d candidates, %d new memes, %d kept: %s", len(cands), new, len(self.learned_memes.memes),
                 [f["phrase"] for f in found])

    def news_muted(self, key: str) -> bool:
        """/설정 > 소식 설정: all news paused, or this game switched off (its notices are then skipped, not held back)."""
        s = self.data.settings
        return bool(s.get("news_paused")) or key in (s.get("news_off") or [])

    def _news_ok(self, key: str, posted: bool = False) -> None:
        st = self.news_status.setdefault(key, {"ok": None, "fails": 0, "posted": None})
        st["ok"], st["fails"] = time.time(), 0
        if posted:
            st["posted"] = time.time()

    def _news_fail(self, key: str) -> None:
        self.news_status.setdefault(key, {"ok": None, "fails": 0, "posted": None})["fails"] += 1

    async def recent_news(self, limit: int = 10) -> list[tuple[int, int, str]]:
        """The bot's own newest notice cards in the bot channels: (channel id, message id, "game · kind | title"), newest first."""
        out: list[tuple[int, int, str, float]] = []
        for ch_id in sorted(self.cfg.bot_channel_ids):
            channel = self.get_channel(ch_id)
            if channel is None or not hasattr(channel, "history"):
                continue
            try:
                async for m in channel.history(limit=100):
                    if m.author.id != self.user.id:
                        continue
                    marker = card_mod.card_marker(getattr(m, "components", None))
                    if marker:
                        parts = marker.strip("[]").split(" | ")
                        out.append((ch_id, m.id, f"{parts[0][len('카드: '):]} | {parts[1]}", m.created_at.timestamp()))
            except Exception:
                log.exception("could not list notices in %s", ch_id)
        out.sort(key=lambda o: o[3], reverse=True)
        return [(c, m, label) for c, m, label, _ in out[:limit]]

    async def delete_bot_message(self, ref: tuple[int | None, int], guild, here) -> str:
        """Delete one of the bot's own messages named by id or link (a bare id: this channel first, then every channel of the
        server). Returns the line to show the admin."""
        channel_id, message_id = ref
        message = None
        candidates = [self.get_channel(channel_id)] if channel_id else [here, *(guild.text_channels if guild else [])]
        seen: set[int] = set()
        for channel in candidates:
            if channel is None or channel.id in seen or not hasattr(channel, "fetch_message"):
                continue
            seen.add(channel.id)
            try:
                message = await channel.fetch_message(message_id)
                break
            except discord.HTTPException:
                continue  # not here (or no access): try the next channel
        if message is None:
            return "⚠️ 메시지를 못 찾음. 봇이 볼 수 있는 채널의 메시지여야 함 (확실하지 않으면 메시지 링크로)"
        if message.author.id != self.user.id:
            return "⚠️ 봇이 보낸 메시지만 지울 수 있음"
        try:
            await message.delete()
        except discord.HTTPException as e:
            log.warning("could not delete message %s: %s", message_id, e)
            return f"⚠️ 지우지 못함 ({e})"
        log.info("bot message %s deleted from /설정", message_id)
        return "✅ 메시지를 지웠음"

    async def delete_news(self, channel_id: int, message_id: int) -> bool:
        channel = self.get_channel(channel_id)
        try:
            msg = await channel.fetch_message(message_id)
            if msg.author.id != self.user.id:  # only the bot's own posts
                return False
            await msg.delete()
            return True
        except Exception:
            log.exception("could not delete notice %s", message_id)
            return False

    def _news_channels(self) -> list:
        """The only channels automatic notices go to: NEWS_CHANNEL_ID."""
        return [self.get_channel(i) for i in sorted(self.cfg.news_channel_ids)]

    async def _post_everywhere(self, text: str | None = None, card: Callable[[], discord.ui.LayoutView] | None = None,
                               key: str | None = None) -> int:
        """Post a notice (plain text, or a card built fresh per channel) in every bot channel; returns in how many it went
        out (0 = try again next round). A muted game (key) counts as done: nothing is sent and the notice is remembered as told."""
        if self.paused:
            return 0
        if key is not None and self.news_muted(key):
            return 1
        sent = 0
        for channel in self._news_channels():
            if channel is None or not hasattr(channel, "send"):
                continue
            try:
                if card is not None:
                    await channel.send(view=card())
                else:
                    await channel.send(text)
                sent += 1
            except Exception:
                log.exception("notice failed in %s", channel.id)
        return sent

    async def _announce_coupon(self, coupon: Coupon) -> None:
        if self.paused:
            return  # not confirmed, so it is announced once the bot runs again
        if self.news_muted("er"):
            self.coupons.confirm(coupon)  # switched off in /설정: skipped, not held back
            return
        channels = [c for c in self._news_channels() if c is not None and hasattr(c, "send")]
        sent = 0
        for channel in channels:
            try:
                await channel.send(view=coupon_card(coupon))
                sent += 1
            except Exception:
                log.exception("coupon post failed in %s", channel.id)
        if sent:
            self.coupons.confirm(coupon)  # only now is it "told": a failed post is tried again next round
            log.info("announced coupon %s (%s) in %d channel(s)", coupon.code, "official" if coupon.verified else "gallery tip", sent)
        else:
            log.warning("coupon %s found but no channel to post in", coupon.code)

    def _settings_command(self) -> app_commands.Command:
        @app_commands.command(name="설정", description="윤수봇 AI 설정 · 소식 설정 (나만 보이는 설정창)")
        async def settings_cmd(interaction: discord.Interaction) -> None:
            if not is_admin(interaction.user.id):  # only the three admins may open it (and so stop the bot)
                log.info("/설정 refused for %s (%s)", interaction.user, interaction.user.id)
                await interaction.response.send_message("이 설정은 관리자만 쓸 수 있음", ephemeral=True)
                return

            async def save(new: dict) -> None:
                was_paused = self.paused
                self.data.settings.clear()
                self.data.settings.update(new)  # same dict the responder reads
                await asyncio.to_thread(save_settings, self.cfg.persona_dir / "settings.json", new)
                log.info("settings changed by %s: %s", interaction.user, new)
                if self.paused != was_paused:
                    log.warning("bot %s by %s", "PAUSED" if self.paused else "RESUMED", interaction.user)
                    await self._apply_pause()
            s = dict(self.data.settings)
            await interaction.response.send_message(view=SettingsHome(s, save, self), ephemeral=True)
        return settings_cmd

    async def _fix_wuwa_cards(self) -> None:
        """Once per start: 명조 cards posted with the old /ko/ link (a black page) are edited to the working /kr/ link."""
        fixed = 0
        for ch_id in sorted(self.cfg.bot_channel_ids):
            channel = self.get_channel(ch_id)
            if channel is None or not hasattr(channel, "history"):
                continue
            try:
                async for m in channel.history(limit=300):
                    if m.author.id != self.user.id:
                        continue
                    marker = card_mod.card_marker(getattr(m, "components", None))
                    if not marker or "kurogames.com/ko/" not in marker:
                        continue
                    spec = card_mod.parse_marker(marker)
                    if spec is None:
                        continue
                    game, kind, title, url, day = spec
                    await m.edit(view=card_mod.notice_card(game, kind, title, url.replace("kurogames.com/ko/", "kurogames.com/kr/"), day))
                    fixed += 1
            except Exception:
                log.exception("could not fix old 명조 cards in %s", ch_id)
        if fixed:
            log.info("fixed %d old 명조 card link(s)", fixed)

    @property
    def paused(self) -> bool:
        """The red button in /설정 was pressed: nothing is done until it is pressed again (it survives restarts)."""
        return bool((getattr(self.data, "settings", None) or {}).get("paused"))

    async def _apply_pause(self) -> None:
        """Show the state in Discord (red dot + a note) and drop whatever was going on."""
        if self.paused:
            self.sessions.clear()  # no conversations, no goodbyes, nothing half-finished
        try:
            if self.paused:
                await self.change_presence(status=discord.Status.dnd, activity=discord.CustomActivity(name="중지됨"))
            else:
                await self.change_presence(status=discord.Status.online, activity=discord.CustomActivity(name=STATUS_TEXT))
        except Exception:
            log.exception("could not set status")

    async def on_ready(self) -> None:
        log.info("logged in as %s; places %s; %s: chat %s, research %s, small jobs %s%s", self.user, sorted(self.cfg.bot_channel_ids),
                 self.cfg.llm_provider, self.cfg.llm_model, self.cfg.llm_research_model, self.cfg.llm_small_model,
                 " (PAUSED)" if self.paused else "")
        await self._apply_pause()
        await self._load_stickers()
        if self.er_service is not None and not self._synced:
            asyncio.create_task(asyncio.to_thread(self.er_service.warm))
        if not self._synced and not self.paused:
            await self._resume_conversations()
        if not self._synced:
            self._synced = True
            if self.cfg.steam_api_key:
                asyncio.create_task(asyncio.to_thread(self._own_steam))     # how long the real one has played by now, for ordinary talk
            asyncio.create_task(self._fix_wuwa_cards())
            asyncio.create_task(self._load_server_emojis())
            for guild in self.guilds:  # per-server sync shows the command right away
                if guild.id in self.cfg.bot_channel_ids or any(c.id in self.cfg.bot_channel_ids for c in guild.channels):
                    try:
                        self.tree.copy_global_to(guild=guild)
                        await self.tree.sync(guild=guild)
                        log.info("slash commands synced to %s", guild.name)
                    except Exception:
                        log.exception("command sync failed for %s", guild.name)

    async def _load_stickers(self) -> None:
        """The stickers of the server(s) the bot talks in: their names go into the prompt, the objects are what gets sent. A sticker
        can only be sent in its own server."""
        names: list[str] = []
        for guild in self.guilds:
            if not (guild.id in self.cfg.bot_channel_ids or any(c.id in self.cfg.bot_channel_ids for c in guild.channels)):
                continue
            try:
                found = await guild.fetch_stickers()
            except Exception:
                log.warning("could not read the stickers of %s", guild.name, exc_info=True)
                continue
            self._stickers[guild.id] = {s.name: s for s in found}
            for s in found:
                if s.name not in names:
                    names.append(s.name)
            log.info("stickers of %s: %d", guild.name, len(found))
        self.data.sticker_names = names[:40]

    async def _load_server_emojis(self) -> None:
        """The Irem emojis of the server(s) the bot talks in, each with a caption of its face (made once, then kept), so the
        bot can answer with one that fits. The list goes into the prompt in one go, so the cached prompt changes only once."""
        describe = getattr(self.responder._provider, "describe_image", None)
        if self.server_emojis is None or describe is None:
            return
        found = [(e.id, str(e)) for guild in self.guilds
                 if guild.id in self.cfg.bot_channel_ids or any(c.id in self.cfg.bot_channel_ids for c in guild.channels)
                 for e in guild.emojis if wanted_server_emoji(e.name) and e.available]
        try:
            self.data.server_emojis = await asyncio.to_thread(self.server_emojis.refresh, found, describe)
        except Exception:
            log.exception("could not caption the server emojis")
            return
        log.info("server emojis: %d of %d captioned", len(self.data.server_emojis), len(found))

    async def _caption(self, url: str, describe) -> str:
        """An Irem emoji already captioned needs no new vision call."""
        known = self.server_emojis.caption(emoji_id_of(url)) if self.server_emojis is not None else None
        return known or await asyncio.to_thread(describe, url)

    async def _resume_conversations(self) -> None:
        """After a restart, pick up conversations that were going on, so it doesn't feel cut off."""
        for ch_id in self.cfg.bot_channel_ids:
            channel = self.get_channel(ch_id)
            if channel is None or not hasattr(channel, "history"):
                continue  # a whole-server ID, or not visible
            try:
                msgs = [m async for m in channel.history(limit=30)]
                msgs.reverse()
                plan = resume_plan([(m.id, m.author.id, m.content or "", m.created_at.timestamp()) for m in msgs],
                                   self.user.id, time.time())
                if plan is not None:
                    session = self.make_session()
                    session.resume(*plan)
                    self.sessions[ch_id] = session
                    log.info("resumed conversation in %s (%d waiting)", ch_id, len(plan[1]))
            except Exception:
                log.exception("resume failed in %s", ch_id)

    def _usable_emoji_ids(self) -> set[int]:
        return {e.id for e in self.emojis}

    def _name(self, author) -> str:
        """Real name from the people roster, else the Discord display name."""
        people = getattr(self.data, "people", None)
        return people.name_for(author.id, author.display_name) if people else author.display_name

    async def _context_before(self, channel, message, limit: int = 6) -> list[dict]:
        msgs = [m async for m in channel.history(limit=limit, before=message)]
        msgs.reverse()
        return context_rows([(m.author.id, self._name(m.author), _message_text(m)) for m in msgs],
                            self.cfg.target_user_id, self.user.id)

    async def _learn_from_target(self, message: discord.Message) -> None:
        try:
            ctx = await self._context_before(message.channel, message)
            if await asyncio.to_thread(self.store.add, ctx, _message_text(message), "live"):
                log.info("learned a real 윤수 message")
        except Exception:
            log.exception("learning from target failed")

    async def on_raw_reaction_add(self, payload: discord.RawReactionActionEvent) -> None:
        kind = reaction_kind(str(payload.emoji))
        if self.paused or kind is None or payload.user_id == self.user.id:
            return
        if not is_allowed(payload.channel_id, payload.guild_id, self.cfg.bot_channel_ids):
            return
        try:
            channel = self.get_channel(payload.channel_id) or await self.fetch_channel(payload.channel_id)
            message = await channel.fetch_message(payload.message_id)
            if message.author.id != self.user.id or not message.content:
                return
            if kind == "dislike":
                await asyncio.to_thread(self.store.dislike, message.content)
                self.data.disliked = self.store.disliked
                log.info("disliked: %s", message.content)
            elif message.id not in self._liked:
                self._liked.add(message.id)
                ctx = await self._context_before(channel, message)
                if await asyncio.to_thread(self.store.add, ctx, message.content, "liked"):
                    log.info("learned a liked reply: %s", message.content)
        except Exception:
            log.exception("reaction handling failed")

    async def _maybe_learn_taught(self, history: list[ChatLine]) -> str | None:
        """Friends telling the bot something ("종률이랑 경빈이가 제일 빠삭해", "기억해둬 ~"): pull out the fact, keep it for good,
        and report it so the reply can say "기억해둠". None when there was nothing (new) to learn."""
        if self.facts is None or not teaching_candidate(history, self._person_tokens):
            return None
        fact = await asyncio.to_thread(self.responder.extract_fact, history)
        if fact and is_pinned_denial(fact):
            log.info("refused to learn: %s", fact)
            return PINNED_REFUSED  # said instead of "기억해둠", which would be a lie: nothing was saved
        if fact and await asyncio.to_thread(self.facts.add, fact):
            self.data.facts = self.facts.facts
            log.info("learned from what a friend told it: %s", fact)
            return fact
        return None

    async def _learn_correction(self, history: list[ChatLine]) -> None:
        """A friend put the bot right: keep the corrected fact so it is not repeated."""
        try:
            fact = await asyncio.to_thread(self.responder.extract_fact, history, list(self.facts.facts))
            if not fact:
                return
            old, _, new = fact.partition("=>")  # "wrong old fact => corrected fact" when the model says which saved fact was wrong
            old, new = old.strip(), new.strip()
            if new:
                changed = await asyncio.to_thread(self.facts.replace, old, new)
            else:
                changed = await asyncio.to_thread(self.facts.add, old)
            if changed:
                self.data.facts = self.facts.facts
                log.info("learned a correction: %s", fact)
        except Exception:
            log.exception("learning a correction failed")

    async def _watch_friends(self, message) -> None:
        """Friends talking to each other (not to the bot) leaves a short snippet to learn the vibe from, a little at a time."""
        if self.friends is None:
            return
        called = is_called(message.content or "", real_active=self._real_yunsoo_active(message.channel.id))
        snippet = self._friend_tracker.observe(
            message.channel.id, message.author.id, self._name(message.author), message.content or "", time.time(),
            direct=called or is_direct_to_bot(message, self.user))
        if snippet and await asyncio.to_thread(self.friends.add, snippet):
            self.data.friend_chats = self.friends.snippets
            log.info("kept a friends' exchange (%d lines)", len(snippet))

    def _real_yunsoo_active(self, channel_id: int) -> bool:
        """The real 윤수 spoke here a few minutes ago, so a bare "윤수야" is most likely meant for him."""
        return time.time() - self._target_seen.get(channel_id, float("-inf")) < REAL_ACTIVE_S

    async def _resolve_reference(self, message) -> None:
        """Discord leaves out the original of a reply to an old message, so fetch it: a reply to one of the bot's
        old messages must still count as said to the bot."""
        ref = getattr(message, "reference", None)
        if ref is None or ref.resolved is not None or not ref.message_id:
            return
        try:
            ref.resolved = await message.channel.fetch_message(ref.message_id)
        except Exception:
            log.debug("could not fetch replied-to message %s", ref.message_id)

    async def on_message(self, message: discord.Message) -> None:
        if self.paused:
            return  # stopped: not even learning from what is said
        if message.content and not message.author.bot:
            message.content = fix_typing(message.content)  # everything below sees what they meant to type
        if message.author.id == self.cfg.target_user_id:
            self._target_seen[message.channel.id] = time.time()
        if message.author.id == self.cfg.target_user_id and message.guild is not None:
            await self._resolve_reference(message)   # a reply to an old bot message (out of the cache) is said to the bot too
            if not is_direct_to_bot(message, self.user) and "윤수봇" not in (message.content or ""):
                # what he says TO the bot ("윤수봇 내 이리 전적좀") is no example of how he talks to friends
                asyncio.create_task(self._learn_from_target(message))
        guild_id = message.guild.id if message.guild else None
        if message.author.bot or not is_allowed(message.channel.id, guild_id, self.cfg.bot_channel_ids):
            return
        await self._resolve_reference(message)
        self._flow.human_message(message.channel.id, message.id, message.author.id, is_direct_to_bot(message, self.user),
                                 message.content or "", time.time(), reply_to_bot=replies_to_bot(message, self.user))
        await self._watch_friends(message)
        session = self.sessions.get(message.channel.id)
        invoked = (is_called(message.content, real_active=self._real_yunsoo_active(message.channel.id))
                   or answers_bot(message, self.user))
        if not invoked and (session is None or not session.active):
            self._maybe_ambient_react(message, guild_id)
        if session is None:
            if not invoked:
                return
            session = self.sessions[message.channel.id] = self.make_session()
        was_active = session.active
        session.on_human_message(message.id, invoked, direct=is_direct_to_bot(message, self.user))
        if not was_active and invoked and is_bare_invocation([message.content]):
            session.take_batch()  # answered right here, not by the tick loop
            asyncio.create_task(self._greet(message))

    def _maybe_ambient_react(self, message, guild_id: int | None) -> None:
        """A message nobody called the bot for: now and then (ambient_reaction_probability, at most once per
        AMBIENT_REACTION_GAP_S in a channel) ask the model whether 윤수 would put an emoji on it."""
        s = self.data.settings
        if not s.get("reaction_enabled", True) or not is_allowed(message.channel.id, guild_id, self._speak_up_ids()):
            return
        now = time.time()
        if now - self._ambient_react_at.get(message.channel.id, 0.0) < AMBIENT_REACTION_GAP_S:
            return
        if self._rng.random() >= float(s.get("ambient_reaction_probability", 0.05)):
            return
        self._ambient_react_at[message.channel.id] = now
        asyncio.create_task(self._ambient_react(message))

    async def _ambient_react(self, message) -> None:
        try:
            history = await self._history(message.channel, new_ids=frozenset({message.id}))
            emoji = await asyncio.to_thread(self.responder.ambient_reaction, history)
            if emoji and not self.paused and strip_unusable_emojis(emoji, self._usable_emoji_ids()):
                await message.add_reaction(emoji)
                log.info("ambient reaction %s on %s in %s", emoji, message.id, message.channel.id)
        except Exception:
            log.warning("ambient reaction failed", exc_info=True)

    async def on_interaction(self, interaction: discord.Interaction) -> None:
        """The buttons under a record: they carry what they show in their id, so those under old messages work after a restart too."""
        if interaction.type is discord.InteractionType.component and recordtabs.is_tab(interaction):
            await recordtabs.press(self, interaction)

    async def _greet(self, message) -> None:
        """Bare '하이 윤수': show '입력 중...' for a moment, then a canned 윤수 reaction. No history fetch, no LLM."""
        try:
            channel = message.channel
            async with channel.typing():
                await asyncio.sleep(GREET_TYPING_S)
            await channel.send(self.responder.greet().messages[0], reference=message, mention_author=False)
        except Exception:
            log.exception("greeting failed")

    async def _history(self, channel, new_ids: frozenset[int] = frozenset(),
                       start_id: int | None = None) -> list[ChatLine]:
        msgs = [m async for m in channel.history(limit=HISTORY_LIMIT) if m.id != holdon.word_id()]
        msgs.reverse()
        originals = {m.id: m for m in msgs}
        real_active = self._real_yunsoo_active(channel.id)  # "윤수씨" is for the real one while he is around
        lines = []
        for m in msgs:
            text = _message_text(m)
            if m.author.id == self.user.id and self.data is not None:
                text = describe_bot_gif(text, self.data.gifs)
            elif m.id in new_ids and m.id not in self._captions:
                urls = image_urls(m)[:MAX_CAPTIONS]
                describe = getattr(self.responder._provider, "describe_image", None)
                if urls and describe is not None:
                    self._captions[m.id] = [await self._caption(u, describe) for u in urls]
            if m.id in self._captions:
                text = with_captions("" if text in ("[사진/파일]", "[GIF]", "[임베드]") else text, self._captions[m.id])
            line = to_chat_line(m.author.id, self._name(m.author), text, self.user.id, self.cfg.target_user_id)
            line.new = m.id in new_ids
            line.session_start = m.id == start_id
            line.msg_id = m.id
            line.author_id = m.author.id
            line.at = m.created_at.timestamp()
            ref = m.reference.message_id if m.reference else None
            original = originals.get(ref) or getattr(m.reference, "resolved", None)
            author = getattr(original, "author", None)
            replying_to_bot = author is not None and author.id == self.user.id
            if ref:
                line.quoted_context = (f"{self._name(author)}: {_message_text(original)[:180]}" if author else "확인할 수 없음")
            line.to_bot = m.author.id != self.user.id and (
                replying_to_bot or self.user in m.mentions or is_called(m.content or "", real_active=real_active))
            line.real_active = real_active
            if ref and not line.to_bot:
                line.new = False  # A reply elsewhere is context, not a request for this bot.
                if author is not None and author.id != m.author.id:
                    line.aside = self._name(author)
            elif not ref and not line.to_bot and lines and lines[-1].aside and lines[-1].author_id == line.author_id and line.at - lines[-1].at < ASIDE_S:
                line.aside = lines[-1].aside  # the next thing they say, right behind that reply, goes to the same friend
            lines.append(line)
        by_message_id = {line.msg_id: line for line in lines}
        for i, (message, line) in enumerate(zip(msgs, lines)):
            if line.kind != "bot":
                continue
            target = by_message_id.get(message.reference.message_id) if message.reference else None
            if target is not None and target.kind != "bot":
                line.reply_to_author_id = target.author_id
                continue
            previous_bot = next((prior for prior in reversed(lines[:i]) if prior.kind == "bot"), None)
            previous_human = next((prior for prior in reversed(lines[:i]) if prior.kind != "bot"), None)
            if (previous_bot is not None and previous_bot.reply_to_author_id is not None and previous_human is not None
                    and previous_human.author_id == previous_bot.reply_to_author_id):
                line.reply_to_author_id = previous_bot.reply_to_author_id
        return lines

    async def _send(self, channel, outcome: Outcome, quote: bool = True) -> list:
        """Post the outcome. Returns the text messages that went out (so the flow of the conversation can be watched)."""
        sent = []
        if self.paused:
            return sent  # stopped while this answer was being written: it is dropped
        files = getattr(outcome, "files", None)
        for name, data in files or []:          # one message each: Discord squeezes pictures that share a message into small tiles
            if isinstance(data, gameprofiles.Page):
                await recordtabs.post(channel, data)
            else:
                await channel.send(file=discord.File(io.BytesIO(data), filename=name))
        self.note_record(channel.id, files or [])
        await holdon.over()
        usable = self._usable_emoji_ids()
        texts = [t for t in (strip_unusable_emojis(house_style(m), usable) for m in outcome.messages) if t]
        target = channel.get_partial_message(outcome.reply_to_id) if getattr(outcome, "reply_to_id", None) else None
        for i, (text, delay) in enumerate(zip(texts, split_delays(texts))):
            # '입력 중...' only once it is decided to speak (showing it and then staying silent looks like giving up)
            async with channel.typing():
                await asyncio.sleep(delay or TYPING_BEFORE_FIRST_S)
            if i == 0 and target is not None and quote:
                # a Discord reply ties the answer to the one person it is for
                sent.append(await channel.send(text, reference=target, mention_author=False))
            else:
                sent.append(await channel.send(text))
        for spec in getattr(outcome, "cards", None) or []:
            try:
                if spec[0] == "coupon":
                    await channel.send(view=coupon_card(spec[1], spec[2], asked=True))
                else:
                    await channel.send(view=notice_card(*spec))
            except Exception:
                log.exception("card failed; sending it as plain text")
                if spec[0] == "coupon":
                    for text in coupon_describe(spec[1], datetime.now(KST)):
                        await channel.send(text)
                else:
                    await channel.send(f"**{spec[2]}**\n{spec[3]}")
        if outcome.gif:
            await channel.send(outcome.gif)
        sticker_name = getattr(outcome, "sticker", None)
        if sticker_name:
            sticker = self._stickers.get(getattr(getattr(channel, "guild", None), "id", None), {}).get(sticker_name)
            if sticker is not None:
                try:
                    if target is not None and quote and not texts:  # a sticker as the whole answer ties itself to the message it answers
                        await channel.send(stickers=[sticker], reference=target, mention_author=False)
                    else:
                        await channel.send(stickers=[sticker])
                    log.info("sent sticker %s", sticker_name)
                except Exception:
                    log.warning("could not send sticker %s", sticker_name, exc_info=True)
        self._friend_tracker.observe(channel.id, 0, "", "", time.time(), is_bot=True)  # the bot spoke: not friends-only talk now
        reaction = house_style(getattr(outcome, "reaction", None) or "") or None
        if reaction and target is not None and strip_unusable_emojis(reaction, usable):
            try:
                await target.add_reaction(reaction)
            except Exception:
                log.warning("could not react with %s", reaction)
        return sent

    async def _tick(self) -> None:
        await self.wait_until_ready()
        while not self.is_closed():
            if self.paused:
                await asyncio.sleep(1.0)  # nothing to do while stopped
                continue
            for channel_id, session in list(self.sessions.items()):
                try:
                    await self._step(channel_id, session)
                except Exception:
                    log.exception("tick failed in channel %s", channel_id)
                    session.end()
            try:
                await self._learn_from_flow()
            except Exception:
                log.exception("learning from the flow failed")
            try:
                await self._maybe_unprompted()
            except Exception:
                log.exception("unprompted post failed")
            await asyncio.sleep(TICK_S)

    async def _learn_from_flow(self) -> None:
        """Answers after which the chat kept going become examples; ones that drew a "뭔소리" become 'don't say this'."""
        if self.store is None:
            return
        for verdict, ex in self._flow.harvest(time.time()):
            channel = self.get_channel(ex.channel_id)
            if channel is None:
                continue
            if verdict == "confused":
                await asyncio.to_thread(self.store.dislike, " ".join(ex.texts))
                self.data.disliked = self.store.disliked
                log.info("answer drew confusion, remembered as bad: %s", ex.texts)
            else:
                ctx = await self._context_before(channel, discord.Object(id=ex.first_msg_id))
                if await asyncio.to_thread(self.store.add, ctx, ex.texts, "flowed"):
                    log.info("conversation flowed after %s, learned", ex.texts)

    async def _chat_state(self, channel, now: float) -> tuple[int, float | None]:
        """(how many messages from people since the bot's own last message here, how old the newest of them is in seconds)."""
        humans, newest = 0, None
        async for m in channel.history(limit=50):  # newest first
            if m.author.id == self.user.id:
                break  # everything before this was said before the bot last spoke
            if m.author.bot:
                continue
            humans += 1
            if newest is None:
                newest = m.created_at.timestamp()
        return humans, (None if newest is None else max(0.0, now - newest))

    async def _maybe_unprompted(self) -> None:
        """Every couple of hours (never at night) drop a duck / 엄 / GIF / one-liner into a channel, then stay open
        a few minutes in case somebody answers."""
        if not self.data.settings.get("unprompted_enabled", True):
            return
        now = time.time()
        if self._recent_unprompted is None:
            self._recent_unprompted = RecentUnprompted(self.cfg.persona_dir / "unprompted_recent.json")
        recent = self._recent_unprompted
        if self._unprompted is None:
            self._unprompted = UnpromptedSchedule(self._rng, now, last_post_at=recent.last_at())
            log.info("next unprompted post at %s", time.strftime("%H:%M", time.localtime(self._unprompted.next_at)))
        if not self._unprompted.due(now):
            return
        channels = [c for c in (self.get_channel(i) for i in sorted(self._speak_up_ids()))
                    if c is not None and hasattr(c, "history")]
        ready = []
        for c in channels:
            session = self.sessions.get(c.id)
            if session is not None and session.active:
                continue  # already in a conversation here
            humans, age = await self._chat_state(c, now)
            if chat_is_alive(humans, age):
                ready.append(c)
            else:
                log.info("unprompted: not in %s (%d messages from people since the bot last spoke, newest %s ago)", c.id, humans,
                         "never" if age is None else f"{int(age // 60)} min")
        if not ready:
            self._unprompted.retry(now)  # a silent channel is left alone; look again soon, in case people turn up
            return
        self._unprompted.done(now)
        channel = self._rng.choice(ready)
        kind = choose_kind(self._rng, self.data.settings, bool(self.data.gifs), avoid_kind=recent.last_kind(),
                           has_stickers=bool(self._stickers.get(channel.guild.id))
                           if getattr(channel, "guild", None) is not None else False)  # not the same kind twice running
        if kind is None:
            log.info("unprompted: every kind it could use is set to 0%% in /설정, saying nothing")
            return
        history = await self._history(channel)
        self._recall(channel.id)
        outcome = await asyncio.to_thread(self.responder.unprompted, kind, history, recent.texts(), recent.gifs())
        await self._send(channel, outcome)
        recent.add(kind, outcome.messages, outcome.gif or (f"sticker:{outcome.sticker}" if outcome.sticker else None), at=now)
        session = self.make_session()
        session.open_unprompted()
        session.mark_replied()
        self.sessions[channel.id] = session
        log.info("unprompted %s in %s: %s %s", kind, channel.id, outcome.messages, outcome.gif or "")

    def _er_label(self, target, asker_line) -> str:
        """Name plus how the stats relate to the asker, so the comment talks to / about the right person."""
        if target.discord_id == asker_line.author_id:
            return f"{target.name} (질문한 본인)"
        if target.discord_id == self.cfg.target_user_id:
            return f"{target.name} (이건 바로 너 자신의 전적이다: 남 얘기가 아니라 네가 한 판들이다)"
        return target.name

    async def _teach_nickname(self, channel_id: int, history: list[ChatLine]) -> Outcome | None:
        """A friend tells the bot someone's Eternal Return nickname ("이희건 이리 닉은 ~야 기억해두고 전적 보여줘"): check it exists,
        save it for that person, and show their stats if that was asked too."""
        if self.registrar is None or self.er_players is None or self.er_service is None:
            return None
        for line in reversed([l for l in history if l.new and l.kind != "bot"]):
            teaching = parse_nickname_teaching(line.text, context_game=self._game_chat(history, channel_id) and accounts_mod.game_in(line.text) is None)
            if teaching is None:
                continue
            who = (line.author, line.author_id) if teaching.about_self else self.er_players.id_for_name(teaching.who)
            if who is None:
                continue  # a name nobody here has
            name, discord_id = who
            try:
                found = await asyncio.to_thread(self.er_service.lookup_name, teaching.nickname)
            except ErError as e:
                log.warning("could not check taught nickname %s: %s", teaching.nickname, e)
                return self.responder.er_refusal()
            if not found:
                return self.responder.er_nick_unknown()
            owner = self.er_players.owner_of(found)
            if owner is not None and owner.discord_id != discord_id:
                return self.responder.er_nick_taken(owner.name)
            player = self.registrar.register(self.er_players, discord_id, name, found)
            self.registrar.drop(channel_id, line.author_id)
            log.info("%s taught the Eternal Return nickname %s for %s", line.author, found, name)
            req = detect_er_request(line.text, line.author_id, self.er_players, context_game=True, context_targets=[player])
            if req is not None and req.targets:
                self._er_at[channel_id] = time.time()
                self._er_last[channel_id] = (req.targets, time.time())
                return await self._answer_er(history, (req, line), channel_id)
            return self.responder.er_nick_saved()
        return None

    async def _nickname_followup(self, channel_id: int, history: list[ChatLine]) -> Outcome | None:
        """The asker was just asked for their Eternal Return nickname: read what they said back."""
        if self.registrar is None or self.er_players is None or self.er_service is None:
            return None
        for line in reversed([l for l in history if l.new and l.kind != "bot"]):
            pend = self.registrar.pending(channel_id, line.author_id)
            if pend is None:
                continue
            if detect_er_request(line.text, line.author_id, self.er_players) is not None:
                self.registrar.drop(channel_id, line.author_id)  # a fresh request: handled the normal way
                return None
            if is_denial(line.text):
                self.registrar.drop(channel_id, line.author_id)
                return await asyncio.to_thread(self.responder.er_denial, history)
            candidates = parse_nickname_answer(line.text)
            if not candidates:
                self.registrar.drop(channel_id, line.author_id)  # they moved on to something else
                return None
            for nick in candidates[:2]:
                try:
                    found = await asyncio.to_thread(self.er_service.lookup_name, nick)
                except ErError as e:
                    log.warning("could not check nickname %s: %s", nick, e)
                    self.registrar.drop(channel_id, line.author_id)
                    return self.responder.er_refusal()
                owner = self.er_players.owner_of(found)
                if owner is not None and owner.discord_id != line.author_id:
                    # they named someone else's nickname ("윤수씨 플탐" -> "땝쭁쭁"): that player's stats, never saved as theirs
                    self.registrar.drop(channel_id, line.author_id)
                    log.info("nickname %s already belongs to %s: showing their stats", found, owner.name)
                    return await self._answer_er(history, (ErRequest(pend.view, [owner]), line), channel_id)
                if found:
                    who_name, who_id = pend.about if pend.about else (line.author, line.author_id)
                    player = self.registrar.register(self.er_players, who_id, who_name, found)
                    self.registrar.drop(channel_id, line.author_id)
                    log.info("registered Eternal Return nickname %s for %s", found, who_name)
                    return await self._answer_er(history, (ErRequest(pend.view, [player]), line), channel_id)
            if self.registrar.failed_attempt(channel_id, line.author_id) >= 2:
                self.registrar.drop(channel_id, line.author_id)
                return self.responder.er_nick_giveup()
            return self.responder.er_nick_unknown()
        return None

    def _game_chat(self, history: list[ChatLine], channel_id: int) -> bool:
        """Has this chat just been about Eternal Return? Then "어제자 니 전적도 보여줘" needs no game name."""
        if time.time() - self._er_at.get(channel_id, float("-inf")) < ER_CONTEXT_S:
            return True
        return any(_GAME_WORD_RE.search(l.text) for l in history[-8:] if l.kind != "bot")

    def _feature_off_line(self, history: list[ChatLine]) -> str | None:
        """"전적 보여줘" while 전적 검색 is off in /설정: "전적 검색 지금 꺼져있음 ㅇㅇ;;" or a usual brush-off (only when he was addressed)."""
        if self.data.settings.get("stats_enabled", True):
            return None
        for line in reversed([l for l in history if l.new and l.kind != "bot"]):
            if not (line.to_bot or line_called(line)):
                continue
            ER = self.er_players
            sharp = (lambda t: detect_er_request(t, line.author_id, ER) is not None) if ER is not None else None
            reply = off_reply(self.data.settings, line.text, self._rng, extra_ask=sharp)
            if reply is not None:
                return reply
        return None

    def note_er(self, channel_id: int, players: list) -> None:
        """The chat is about Eternal Return now, and about these players."""
        self._er_at[channel_id] = time.time()
        self._er_last[channel_id] = (players, time.time())

    def _menu_request(self, history: list[ChatLine]):
        """"전적 보여줘" with no game in the newest messages: (whose records, the message)."""
        people = getattr(self.data, "people", None)
        if self.accounts is None or people is None or not self.data.settings.get("stats_enabled", True):
            return None
        roster, names = self.known_people()
        real = self.real_person()
        for line in reversed([l for l in history if l.new and l.kind != "bot"]):
            me = (line.author_id, people.name_for(line.author_id, line.author))
            person = recordmenu.parse_ask(strip_invocation(line.text), me, roster, names, real, line.to_bot or line_called(line))
            if person is not None:
                return (real if person == me and real and asking.about_real(line.text) else person), line      # "윤수씨 전적 보여줘"
        return None

    def known_people(self) -> tuple[dict[str, int], dict[int, str]]:
        """(what people are called -> id, id -> name) of everyone the bot can be asked about."""
        return newcomers.known(self)

    def real_person(self) -> tuple[int, str] | None:
        """The real 우윤수, whom the bot imitates: (id, name)."""
        real = self.cfg.target_user_id
        return (real, self.data.people.name_for(real, "우윤수")) if real else None

    async def _open_menu(self, channel, person, line: ChatLine, history: list[ChatLine]) -> None:
        if self.paused:
            return
        old = self._menus.pop((channel.id, line.author_id), None)
        if old is not None:
            await old.take_down()      # asked again: one card per person is enough
        menu = self._menus[(channel.id, line.author_id)] = recordmenu.RecordMenu(self, person, line, history, channel)
        menu.message = await channel.send(view=menu)

    def _er_request(self, history: list[ChatLine], channel_id: int = 0):
        """An explicit Eternal Return stats request in the newest messages (None = just chat)."""
        if self.er_players is None or self.er_service is None or not self.data.settings.get("stats_enabled", True):
            return None
        context_targets = self._er_context_targets(history, channel_id)
        for line in reversed([l for l in history if l.new and l.kind != "bot"]):
            about_it = self._game_chat(history, channel_id) and accounts_mod.game_in(line.text) is None      # not "내 롤 전적 망함"
            req = detect_er_request(line.text, line.author_id, self.er_players, context_game=about_it, context_targets=context_targets)
            if req is not None and line.msg_id in self._er_nicks:      # "페이커 이리 전적": a player who is nobody in here
                nick = self._er_nicks[line.msg_id]
                req = ErRequest(req.view, [nick] if nick else [], day=req.day, unresolved=nick is None)
            if req is not None:
                self._er_at[channel_id] = time.time()
                if req.targets:
                    self._er_last[channel_id] = (req.targets, time.time())
                return req, line
        return None

    def _weather_request(self, history: list[ChatLine]):
        """"내일 비 와?", "날씨 알려줘": a weather question in the newest messages."""
        for line in reversed([l for l in history if l.new and l.kind != "bot"]):
            req = weather.detect_weather_request(strip_invocation(line.text))
            if req is not None:
                return req
        return None

    async def _answer_weather(self, history: list[ChatLine], req) -> Outcome:
        try:
            facts = await asyncio.to_thread(weather.fetch_facts, req)
        except LookupError:
            return Outcome([self._rng.choice(("그 동네는 어딘지 모르겠음", "거기 날씨는 못 찾겠음. 동네 이름 다시 말해봐"))], None, False)
        except Exception as e:
            log.warning("weather failed: %s", e)
            return Outcome([self._rng.choice(("날씨 지금 안 불러와짐. 폰으로 보셈", "날씨 서버 터진 듯 ㅋㅋ 좀 이따 다시 물어봐"))], None, False)
        log.info("weather for %s day=%s week=%s focus=%s", req.place, req.day, req.week, req.focus)
        return await asyncio.to_thread(self.responder.answer_character, history, [facts], "날씨", True, 3, weather.prompt_extra(req))

    def _also_patch(self, history: list[ChatLine], text: str) -> str:
        """"오버워치도", "이리는?" right after the bot showed a patch note: asking for that game's patch note too. Returns the text
        with "패치노트" added in that case, else the text unchanged."""
        if len(text) > 14 or not _ALSO_RE.match(text):
            return text
        core = re.sub(r"(?:도|은|는|꺼|껀|거는|건)?[?？!.ㅋㅎ\s]*$", "", text)  # "오버워치도" -> "오버워치"
        if not core or not (_GAME_WORD_RE.search(core) or game_in(core, self.game_adapters) is not None):
            return text
        for line in reversed([l for l in history if not l.new][-8:]):
            if line.kind == "bot":
                spec = card_mod.parse_marker(line.text) or card_mod.parse_legacy(line.text)
                if spec and spec[1] == PATCH:
                    return core + " 패치노트"
        return text

    def _patch_request(self, history: list[ChatLine], channel_id: int):
        """"이리 패치노트 보여줘" (maybe with a date) in the newest messages."""
        if self.patchnotes is None:
            return None
        game_chat = self._game_chat(history, channel_id)
        for line in reversed([l for l in history if l.new and l.kind != "bot"]):
            text = self._also_patch(history, line.text)
            req = detect_patch_request(text, context_game=game_chat, other_game=game_in(text, self.game_adapters) is not None)
            if req is not None:
                self._er_at[channel_id] = time.time()
                return req
        return None

    def _reshow_card(self, history: list[ChatLine]):
        """"다시 보여줘" right after the bot showed a patch / maintenance / event card: that card again (read back from the chat,
        so it works after a restart too). None when the message is something else or there is no such card nearby."""
        new = [l for l in history if l.new and l.kind != "bot"]
        if not new or not card_mod.is_reshow(new[-1].text):
            return None
        today = datetime.now(KST).date()
        specs = []
        for line in reversed([l for l in history if not l.new][-12:]):
            if line.kind != "bot":
                if specs:
                    break
                continue
            spec = card_mod.parse_marker(line.text, today) or card_mod.parse_legacy(line.text)
            if spec:
                # a note posted in parts (Part.1, Part.2, Part.3) is shown again as a whole: the cards right before it of the same kind belong to it
                if specs and (spec[0], spec[1], spec[4]) != (specs[0][0], specs[0][1], specs[0][4]):
                    break
                specs.append(spec)
            elif specs:
                break
        return list(reversed(specs)) or None

    def _coupon_request(self, history: list[ChatLine], channel_id: int):
        """"이리 지난 쿠폰 뭐였지": asking about coupons that already went out."""
        if self.coupon_archive is None:
            return None
        game_chat = self._game_chat(history, channel_id)
        for line in reversed([l for l in history if l.new and l.kind != "bot"]):
            req = detect_coupon_request(line.text, context_game=game_chat)
            if req is not None:
                self._er_at[channel_id] = time.time()
                return req
        return None

    def _character_request(self, history: list[ChatLine], channel_id: int):
        """"리오 요즘 어때": a question about an Eternal Return character in the newest messages (its names, or None)."""
        if self.charinfo is None:
            return None
        names = self.charinfo.names()
        if not names:
            return None
        game_chat = self._game_chat(history, channel_id)
        for line in reversed([l for l in history if l.new and l.kind != "bot"]):
            found = detect_character_request(line.text, names, context_game=game_chat)
            if found:
                self._er_at[channel_id] = time.time()
                return found
        return None

    async def _answer_character(self, history: list[ChatLine], names: list[str]) -> Outcome:
        facts = []
        for name in names:
            try:
                facts.append((await asyncio.to_thread(self.charinfo.facts, name)).text)
            except (ErError, NewsError) as e:
                log.warning("character facts for %s failed: %s", name, e)
            except Exception:
                log.exception("character facts for %s crashed", name)
        if not facts:
            return self.responder.er_refusal()
        log.info("character take for %s", names)
        return await asyncio.to_thread(lambda: self.responder.answer_character(history, facts, game="eternal_return"))

    def _game_request(self, history: list[ChatLine], channel_id: int):
        """A patch note, a take on a hero/champion/weapon, or Warframe's live state, for LoL / Valorant / Overwatch / Warframe /
        MapleStory. The game may be left out when the chat was just about it."""
        if not self.game_adapters:
            return None
        start = next((i for i in range(len(history) - 1, -1, -1) if history[i].session_start), 0)
        history = history[start:]
        before = [l.text for l in history if not l.new and l.kind != "bot"][-8:]
        context = context_adapter(before, self.game_adapters)
        for line in reversed([l for l in history if l.new and l.kind != "bot"]):
            req = detect_game_request(self._also_patch(history, line.text), self.game_adapters, context=context)
            if req is None:
                noted = [*self.game_adapters, *([EternalReturn(self.patchnotes)] if self.patchnotes is not None else [])]
                about = context_adapter(before, noted)
                req = detect_changes(line.text, noted, context=about) or mode_follow_up(line.text, before, noted, context=about)
            if req is not None:
                return req
        return None

    async def _what_changed(self, history: list[ChatLine], req: GameRequest) -> Outcome:
        """"최신 패치에서 누가 너프됨": told from the official note itself, and from the web only when there is no note to read."""
        key = req.adapter.key
        text = " ".join(l.text for l in history if l.new and l.kind != "bot")

        def read() -> list:
            return notes_of([req.adapter])(key, text) or note_findings(req.adapter, req.patch, datetime.now(KST).date(), req.asked)
        try:
            given = await asyncio.to_thread(read)
        except Exception as e:
            log.warning("patch note of %s not readable: %s", key, e)
            given = []
        log.info("what changed in %s%s: %s", key, req.asked or "", [f"{f.title} / {f.mode}" for f in given] or "no note to read, searching")
        question = InfoQuestion(key, GAMES[key].name, GAMES[key].domains)

        def names() -> dict[str, str]:
            try:
                heroes = self.charinfo.names() if key == "eternal_return" and self.charinfo is not None else req.adapter.heroes()
                return {n: n for n in heroes} | (getattr(req.adapter, "aliases", None) or {})
            except Exception:                              # (they only help to check the answer)
                return {}
        out = await asyncio.to_thread(lambda: self.responder.answer_game(history, question, given=given or None, asked=req.asked, names=names()))
        return out if out is not None else await asyncio.to_thread(self.responder.respond, history)

    async def _answer_game_request(self, history: list[ChatLine], req: GameRequest) -> Outcome:
        adapter = req.adapter
        if req.kind == "changes":
            holdon.begin()
            return await self._what_changed(history, req)
        try:
            if req.kind == "patch":
                entries = await asyncio.to_thread(adapter.patches)
                entry, exact = pick_patch(entries, req.patch, datetime.now(KST).date())
                intro = self._rng.choice(("ㅇㅇ 이거임", "이거 보셈", "가져옴")) if exact else "그 날짜 건 없고 제일 가까운 거 가져옴"
                log.info("%s patch note %s sent, exact=%s", adapter.key, entry.title, exact)
                card = (GAME_NAMES.get(adapter.key, adapter.key), PATCH, entry.title, entry.url, entry.day)
                return Outcome([intro], None, False, cards=[card])  # only a card with the link: the notes are far too long to post
            if req.kind == "world":
                facts = await asyncio.to_thread(adapter.world, req.topics)
                log.info("warframe live state %s", req.topics)
                return await asyncio.to_thread(self.responder.answer_character, history, [facts], adapter.subject + " 현재 상황", True, 4)

            def build(name: str) -> str:
                return "\n".join([adapter.facts(name), *hero_mentions(adapter, name)])
            facts = [await asyncio.to_thread(build, n) for n in req.names]
            log.info("%s take for %s", adapter.key, req.names)
            return await asyncio.to_thread(lambda: self.responder.answer_character(history, facts, adapter.subject, game=adapter.key))
        except NewsError as e:
            log.warning("%s %s failed: %s", adapter.key, req.kind, e)
        except Exception:
            log.exception("%s %s crashed", adapter.key, req.kind)
        return Outcome([self._rng.choice(("지금 못 불러옴. 사이트 터졌나", "그건 지금 안 열림", "나중에 다시 해보셈"))], None, False)

    def _info_question(self, text: str, context: list[str] | None = None):
        """A question about a game's terms. The game may only show through character names ("마커스 매그너스 맷돌 돌리기가
        뭔지알아?" is Eternal Return): two or more characters, or one that is not also an ordinary word, point to it."""
        found = detect_info_question(text, context)
        if found is not None or self.charinfo is None or not _INFO_WORDS.search(text) or not asks(text):
            return found
        names = [n for n in find_character_names(text, self.charinfo.names()) if n not in _ER_AMBIGUOUS]
        if names:
            game = GAMES["eternal_return"]
            return InfoQuestion("eternal_return", game.name, game.domains)
        return None

    def _asked_info(self, history: list[ChatLine]):
        """The game question in the new messages, each friend's taken by themselves. A game that is not named is only filled in from the chat
        when they are talking with the bot."""
        new = [l for l in history if l.new and l.kind != "bot" and not l.aside]
        with_bot = should_answer(history, self._rng, 0)
        before = [l.text for l in history if not l.new and l.kind != "bot"][-8:] if with_bot else []
        for author in dict.fromkeys((l.author_id or l.author) for l in reversed(new)):
            said = " ".join(strip_invocation(l.text) for l in new if (l.author_id or l.author) == author)
            found = self._info_question(said, before)
            if found is not None:
                return found
        return None

    async def _search(self, channel, history: list[ChatLine], question: InfoQuestion) -> Outcome | None:
        started = time.monotonic()
        holdon.begin()
        async with channel.typing():  # web search takes a few seconds
            outcome = await asyncio.to_thread(self.responder.answer_game, history, question)
        log.info("game search (%s) took %.1fs%s", question.game, time.monotonic() - started, "" if outcome else ": nothing was asked")
        return outcome

    def _link_request(self, history: list[ChatLine]) -> str | None:
        """"이 링크 읽고 정리해줘": the address of the page a friend handed over and asked about."""
        for line in reversed([l for l in history if l.new and l.kind != "bot"]):
            url = webread.link_request(line.text)
            if url:
                return url
        return None

    async def _answer_link(self, history: list[ChatLine], url: str) -> Outcome:
        """Open the page, read it, and tell what is on it in 윤수's voice (or say plainly that it would not open)."""
        try:
            facts = await asyncio.to_thread(webread.read, url)
        except Exception as e:
            log.info("link %s not readable: %s", url, e)
            return Outcome([self._rng.choice(("그 링크는 안 열림. 막아놨거나 주소가 이상함", "링크 못 읽음. 로그인해야 보이는 페이지인 듯"))], None, False)
        if len(facts) < 3:
            return Outcome(["열긴 했는데 글이 거의 없음. 영상이나 앱 화면 같음"], None, False)
        log.info("link read: %s (%d lines)", url, len(facts))
        extra = ("친구가 링크를 주고 내용을 물었다. [자료]는 그 페이지에서 읽은 글이다. 물은 것에 맞게 핵심만 3~4줄로 정리해라. "
                 "페이지에 없는 건 지어내지 마라. 로그인·쿠키·광고 문구는 무시해라.\n")
        return await asyncio.to_thread(self.responder.answer_character, history, facts, "링크 내용", True, 4, extra)

    async def _account_flow(self, history: list[ChatLine], channel_id: int) -> Outcome | None:
        """"내 배틀태그는 Foo#1234" is remembered under the friend's real name and Discord ID; "종률이 메이플 보여줘" (or just
        "메이플 전적 보여줘" for themselves) shows it. If the account is not known yet the friend is asked, and their next words
        are taken as the nickname, like for Eternal Return."""
        if self.accounts is None or self.data is None or getattr(self.data, "people", None) is None:
            return None
        if not self.data.settings.get("stats_enabled", True):
            return None  # 전적 검색 is off in /설정
        people = self.data.people
        roster, names = self.known_people()
        real = self.real_person()
        self._card_facts, self._acct_history = [], history
        for line in reversed([l for l in history if l.new and l.kind != "bot"]):
            speaker = (line.author_id, people.name_for(line.author_id, line.author))
            text = join_titles(strip_invocation(line.text), roster)
            tag = accounts_mod.retagged(text, speaker, roster, names, self.accounts.accounts, self._tag_game(history, channel_id, line.author_id))
            if tag is not None:                         # "내 롤 태그는 #KR2임": settled here, the model takes it for small talk
                return await self._retag(tag, text, channel_id, line.author_id, history)
            ask = asking.parse(text, roster)
            pend = newcomers.pending(self, channel_id, line.author_id)
            if pend and pend.picks:                     # "2번" off the list of somebody's characters
                at = newcomers.pick(self, channel_id, line)
                if at is not None:
                    return await maplepick.show(self, pend, at, speaker, channel_id, history)
                written, sure = newcomers.typed(self, channel_id, line, roster)     # "토끼굴탐험대": one that is not on it
                shown = await maplepick.typed(self, pend, written, sure, speaker, channel_id, history) if written else None
                if shown is not None:
                    return shown
                self._acct_pending[(channel_id, line.author_id)] = pend._replace(tries=1)     # they moved on: a stray word is no name now
            elif pend and pend.game.startswith("wfid:"):  # the answer to "워프 코드 알려주셈": a 24-character code
                _, pkey, pkind = pend.game.split(":")
                code = detect_wf_code(text, pend.about or speaker, roster, names, pending_key=pkey)
                if code is not None:
                    self._acct_pending.pop((channel_id, line.author_id), None)
                    return await self._wf_save_and_show(code, pkind)
            elif pend and ask is None:                  # the answer to "롤 닉 뭐임"
                answered = await newcomers.answer(self, pend, text, speaker, channel_id, history)
                if answered is not None:
                    return answered
            # "가람 스팀 보여줘" is settled here, without the model: it has to be quick and must not ask for a link
            steam_out, steam_query = await self._steam_flow(text, line.text, speaker, roster, names, history)
            if steam_out is not None:
                return steam_out
            # "가람이랑 지우 계정 알려줘": what is on file, in words. The model would guess a game from the talk before and call the friend for it
            if asking.for_accounts(text):
                asked = people_in(text, speaker, roster, names)
                if asked:
                    return Outcome(self._accounts_told(asked), None, False)
            wf_code = detect_wf_code(text, speaker, roster, names)
            if wf_code is not None:  # before the nickname teaching: "워프 아이디 <24자리>" is a code, not a nickname
                rest = re.sub(r"(?<![0-9A-Fa-f])[0-9A-Fa-f]{24}(?![0-9A-Fa-f])", " ", text)
                ask = detect_wf_stats(rest, speaker, roster, names, chat_is_warframe=True)   # "내 워프 코드는 … 인데 무기 사용 빈도 보여줘"
                return await self._wf_save_and_show(wf_code, ask.kind if ask else "summary")
            wf_req = detect_wf_stats(text, speaker, roster, names, chat_is_warframe=self._chat_is_warframe(history))
            if wf_req is not None:
                if real and real[0] not in dict(wf_req.people) and asking.about_real(line.text):  # "니 워프 전적": the real 우윤수's own account
                    wf_req = type(wf_req)([real], wf_req.key, wf_req.kind)
                return await self._wf_stats(wf_req, channel_id, line.author_id)
            learned_lines: list[str] = []
            qtext = text
            # was the bot just asking "○○ 맞음?" about a name it was only fairly sure of?
            confirm = self._acct_confirm.pop((channel_id, line.author_id), None)
            if confirm and time.time() - confirm[1] < ACCOUNT_ASK_S:
                if re.match(r"^(?=[응ㅇ웅넵네예ㄱ맞그넣y])(?:[응ㅇ웅넵네예ㄱ]+ㅋ*\s*)?(?:맞\S{0,3}|그래\S?|넣어\S*|yes)?(?=[\s,.!~ㅋㅎ]|$)", text.strip(), re.I):
                    t = confirm[0]
                    await asyncio.to_thread(self.accounts.learn, t)
                    self._last_taught[(channel_id, line.author_id)] = (t.person_id, t.game, t.account, time.time())
                    return Outcome([f"ㅇㅋ {t.person_name} {ACCOUNT_LABELS.get(t.game, t.game)} {t.account} 외웠음"], None, False)
            last = self._last_taught.get((channel_id, line.author_id))
            last = last if last and time.time() - last[3] < ACCOUNT_ASK_S else None
            chat_game = "maple" if any("메이플" in l.text for l in history[-8:]) else None   # "내 캐릭터는 ○○이야" in a chat about MapleStory
            plain = self._plain_query(ask, speaker, roster, names, real)      # nothing but "가람이 롤 보여줘": no need to ask the model
            plan = await self._account_plan(text, speaker, roster, names, history, last) if steam_query is None and plain is None else None
            if plain is not None:
                denials, teachings, unsure = [], [], []
                find_query = lambda qt, allow_nick: plain
            elif plan is None:   # the model could not be asked: the old pattern detection
                denials = detect_denials(text, speaker, roster, names, self.accounts.every, last)
                teachings = detect_teachings(text, speaker, roster, names, chat_game)
                unsure: list[Teaching] = []
                find_query = lambda qt, allow_nick: detect_query(qt, speaker, roster, names, allow_nick=allow_nick)
            else:
                denials, teachings, unsure = plan.denials, plan.teachings, plan.unsure
                find_query = lambda qt, allow_nick: plan.query if plan.query is not None and (allow_nick or not plan.query.nick) else None
            # "내 닉네임이 정보가 아니라 …", "최재열은 메이플 아예 안함", or a bare "아니야" right after it learned: that data was wrong, forget it
            for pid, pname, game, acc in denials:
                characters = self.accounts.characters(pid) if game == "maple" and acc is None else []
                wrong = maplepick.denied(characters, text, last[2] if last and last[:2] == (pid, game) else None) if characters else [acc]
                if not wrong and not teachings and len(characters) > 1 and intent.BARE_DENIAL.search(text):
                    return Outcome([f"{pname} 캐릭 중에 뭐가 틀림? 이름으로 말해주셈: {', '.join(characters)}"], None, False)
                for g, a in [gone for one in wrong for gone in await asyncio.to_thread(self.accounts.forget, pid, game, one)]:
                    log.info("account forgotten on denial: %s %s %s", pname, g, a)
                    learned_lines.append(f"ㅇㅋ {pname} {ACCOUNT_LABELS.get(g, g)} {a} 잘못 외운 거 잊음")
                    self._last_taught.pop((channel_id, line.author_id), None)
            taken_back = {(pid, game, acc) for pid, _, game, acc in denials}
            for teaching in [t for t in teachings if (t.person_id, t.game, t.account) not in taken_back]:       # ("내 메이플 닉 ○○ 아님" reads as both)
                typo = self._maple_doubt.pop(teaching.person_id, None) if teaching.game == "maple" else None
                if typo and typo[0] != teaching.account and time.time() - typo[1] < ACCOUNT_ASK_S:       # asked to say it again, and here it is
                    for g, a in await asyncio.to_thread(self.accounts.forget, teaching.person_id, "maple", typo[0]):
                        learned_lines.append(f"ㅇㅋ {teaching.person_name} {ACCOUNT_LABELS.get(g, g)} {a} 잘못 외운 거 잊음")
                changed = await asyncio.to_thread(self.accounts.learn, teaching)
                if teaching.person_id is not None:
                    log.info("account %s: %s %s -> %s", "learned" if changed else "already known", teaching.person_name, teaching.game, teaching.account)
                    word = "외웠음" if changed else "알고 있음"
                    learned_lines.append(f"ㅇㅋ {teaching.person_name} {ACCOUNT_LABELS.get(teaching.game, teaching.game)} {teaching.account} {word}")
                    self._last_taught[(channel_id, line.author_id)] = (teaching.person_id, teaching.game, teaching.account, time.time())
                    newcomers.settle(self, teaching.person_id, teaching.game)
                    if changed and teaching.game == "maple":
                        note = await asyncio.to_thread(self._maple_unseen_note, teaching.account)
                        if note:
                            learned_lines.append(note)
                            self._maple_doubt[teaching.person_id] = (teaching.account, time.time())
                    # the same message may also ask for it ("내 오버워치 이름은 Mino#31848 인데 전적 알려줘"): the accounts just taught are no part of the question
                    qtext = qtext.replace(teaching.account, " ")
            if unsure and not teachings:
                t = unsure[0]
                self._acct_confirm[(channel_id, line.author_id)] = (t, time.time())
                return Outcome([f"{t.person_name} {ACCOUNT_LABELS.get(t.game, t.game)} 닉 {t.account} 맞음? 맞으면 '응'"], None, False)
            if learned_lines and find_query(qtext, False) is None:
                return Outcome(learned_lines, None, False)
            query = steam_query or find_query(qtext, not learned_lines)   # (a name just taught is not also a lookup)
            page = (ask.tab,) if plain is not None and ask.tab else ()        # "가람이 롤 솔랭 보여줘"
            if query is not None and real and real[0] not in dict(query.people) and asking.about_real(line.text):
                # "윤수 워프 닉 뭐임": the bot is 윤수, but the account is the real 우윤수's (it is his own account, so ask him)
                query = Query([real], query.game)
            if query is not None and query.nick:   # "오교굣 메이플 전적 보여줘" / a Steam link: the name is said outright, no need to know whose it is
                shown, pics = await self._show_account(query.nick, query.game, query.nick, *page)
                name = newcomer(query.nick, roster) if query.game == "maple" and not pics and gameprofiles.refused(shown) else None
                if name:                           # no such character: then it is the name of somebody ("홍길동 메이플 보여줘")
                    return Outcome([*learned_lines, *newcomers.ask(self, (guest_id(name), name), "maple", speaker, channel_id)], None, False)
                verdict = await self._verdict(history, f"{query.nick}의 {ACCOUNT_LABELS.get(query.game, '게임')} 기록", pics)
                return Outcome([*learned_lines, *shown, *verdict], None, False, files=pics)
            if query is not None:
                out: list[str] = []
                pics: list[tuple[str, bytes]] = []
                for pid, pname in query.people:
                    accs = self.accounts.accounts(pid)
                    if query.game == "maple" and len(query.people) == 1:                        # one person, several characters: which of them?
                        characters = await maplepick.characters(self, pid)
                        said = maplepick.named(text, characters, roster)
                        if said:
                            accs["maple"] = said
                        elif len(characters) > 1:
                            out = await maplepick.ask(self, (pid, pname), characters, speaker, channel_id, history)
                            return Outcome([*learned_lines, *out.messages], None, False, files=out.files)
                    games = [query.game] if query.game else list(accs)
                    if query.game == "warframe":
                        games = [g for g in WARFRAME_KEYS if g in accs] or ["warframe"]  # every platform on file
                    if query.game == "lol" and "lol" not in accs and "riot" in accs:
                        games = ["riot"]  # one Riot ID covers LoL and Valorant
                    if query.game == "valorant" and "valorant" not in accs and "riot" in accs:
                        games = ["riot"]
                    shown = False
                    for g in games:
                        if g in accs:
                            lines, files = await self._show_account(pname, query.game if g == "riot" and query.game else g, accs[g], *page)
                            out += lines
                            pics += [(f"{len(pics)}_{n}", b) for n, b in files]
                            shown = True
                    if not shown and query.game:
                        out += newcomers.ask(self, (pid, pname), query.game, speaker, channel_id, *page)
                    elif not shown:
                        out.append(f"{pname} 계정은 아직 하나도 모름. '{'내' if pid == speaker[0] else pname} 배틀태그는 ~' 식으로 알려주면 외움")
                out[:0] = learned_lines
                if pics:
                    who = "·".join(n for _, n in query.people)
                    out += await self._verdict(history, f"{who}의 {ACCOUNT_LABELS.get(query.game, '게임') if query.game else '게임'} 전적", pics)
                return Outcome(out, None, False, files=pics) if out or pics else None
        return None

    def _accounts_told(self, asked: list[tuple[int, str]]) -> list[str]:
        """Every account on file of these people, a line for each, in as few messages as they fit in. Asks nobody."""
        out: list[str] = []
        for pid, name in asked:
            er = self.er_players.for_discord(pid) if self.er_players else None
            known = [("이리", nick) for nick in (er.nicknames if er else [])]
            accs = self.accounts.accounts(pid)
            if "maple" in accs:
                accs["maple"] = ", ".join(self.accounts.characters(pid))
            steam = accs.pop("steam", None) or (self.steam_book.named(name) or (None,))[0]
            known += [("롤·발로" if game == "riot" else ACCOUNT_LABELS.get(game, game), account) for game, account in accs.items()]
            line = " / ".join(f"{label} {discord.utils.escape_markdown(account)}" for label, account in known)
            if steam:
                line += f"{' / ' if line else ''}스팀 <{profile_url('steam', steam)}>"
            line = f"{name}: {line}" if line else f"{name} 계정은 아직 하나도 모름"
            if out and len(out[-1]) + len(line) < 1500:
                out[-1] += "\n" + line
            else:
                out.append(line)
        return out

    @staticmethod
    def _plain_query(ask, speaker, roster, names, real) -> Query | None:
        """What a message that is nothing but a request asks for, when the account of the game is a nickname ("가람이 롤 솔랭 보여줘",
        "Foo#KR1 발로 전적 보여줘")."""
        if ask is None or ask.game not in ("lol", "valorant", "overwatch", "maple"):
            return None
        if "#" in ask.who:
            return Query([], ask.game, ask.who) if ask.game != "maple" else None
        people, strangers = asking.people(ask, speaker, roster, names, real)
        return None if strangers else Query(people[:3] or [speaker], ask.game)

    async def _steam_flow(self, text, said, speaker, roster, names, history) -> tuple[Outcome | None, Query | None]:
        """"가람 스팀 보여줘" needs no link: the name is looked up in the register and among the Steam nicknames of everyone's friends.
        Registering many people takes one message. Returns (the answer, None), or (None, the query) for a friend whose profile is not
        known (they are then asked), or (None, None) when it is about something else."""
        entries = steambook.parse_register(text)
        if entries:
            holdon.begin()
            return await asyncio.to_thread(self._steam_register, entries, speaker, roster, names), None
        who = steambook.parse_ask(text)
        if who is None:
            return None, None
        real = self.real_person()
        if real and (asking.REAL.fullmatch(who) or who == "내" and asking.about_real(said)):
            person = real
        else:
            person = speaker if who == "내" else asking.whose(who, speaker, roster, names)
        holdon.begin()
        found = await asyncio.to_thread(self._steam_find, who, person)
        if found is None:
            return None, (Query([person], "steam") if person else None)
        shown, pics = await self._show_account(found[1], "steam", found[0])
        return Outcome([*shown, *await self._verdict(history, f"{found[1]}의 스팀 기록", pics)], None, False, files=pics), None

    def _steam_known(self) -> list[str]:
        """Every Steam profile on file, whose friends lists are looked through for a nickname."""
        return [a["steam"] for a in (self.accounts.accounts(pid) for pid, _ in self.accounts.people()) if a.get("steam")]

    def _steam_find(self, who: str, person: tuple[int, str] | None) -> tuple[str, str] | None:
        """(profile, name) of the one asked about: what they were registered under, else a Steam nickname, which for a friend may
        also be the name they use in another game."""
        words = [who]
        if person:
            mine = self.accounts.accounts(person[0])
            if mine.get("steam"):
                return mine["steam"], person[1]
            er = self.er_players.for_discord(person[0]) if self.er_players else None
            words = [person[1], *([] if who == "내" else [who])]
            others = [*(er.nicknames if er else []), *(a.split("#")[0] for a in mine.values())]
            if person[0] == self.cfg.target_user_id and getattr(self.data, "steam", None):
                others.insert(0, self.data.steam.get("name") or "")
        hit = next((h for h in map(self.steam_book.named, words) if h), None)
        if hit:
            return hit[0], person[1] if person else hit[1]
        for word in dict.fromkeys(words + (others if person else [])):
            hit = self.steam_book.by_nickname(word, self.cfg.steam_api_key, self._steam_known())
            if hit:
                return hit[0], person[1] if person else hit[1]
        return None

    def _steam_register(self, entries, speaker, roster, names) -> Outcome | None:
        saved, missing = [], []
        links_first = sorted(entries, key=lambda e: not e.is_link)                    # a nickname may be on the friends list of a link in the same message
        for e in links_first:
            pid = next((speaker[0] if n == "내" else roster[find_name(n, roster)] for n in e.names if n == "내" or find_name(n, roster)), None)
            person = None if pid is None else speaker[1] if pid == speaker[0] else names.get(pid)
            called = list(dict.fromkeys([*([person] if person else []), *(n for n in e.names if n != "내")]))
            if not called and e.is_link and len(entries) == 1:
                return None                                                            # a bare link: some other request
            ref = e.ref
            if not e.is_link:
                hit = self.steam_book.by_nickname(ref, self.cfg.steam_api_key, self._steam_known())
                if hit is None:
                    missing.append(ref)
                    continue
                ref = hit[0]
            if not called:
                continue
            self.steam_book.register(called, ref)
            if pid is not None:
                self.accounts.learn(Teaching(pid, person, "steam", ref))
            saved.append(called[0])
        log.info("steam register: %d saved, %d not found", len(saved), len(missing))
        out = [f"ㅇㅋ 스팀 {len(saved)}명 외웠음: {', '.join(saved)}. 이제 '{saved[0]} 스팀 보여줘' 하면 바로 나옴"] if saved else []
        if missing:
            out.append(f"{', '.join(missing)} 은(는) 스팀 친구 목록에서 못 찾음. 프로필 링크로 주셈")
        return Outcome(out, None, False) if out else None

    def _tag_game(self, history: list[ChatLine], channel_id: int, author_id: int) -> str | None:
        """Which game's account a tag is about when they do not say: the one the bot just learned, or could not find."""
        last = self._last_taught.get((channel_id, author_id))
        if last and time.time() - last[3] < ACCOUNT_ASK_S:
            return last[1]
        recent = history[-8:]
        if not any(l.kind == "bot" and any(gameprofiles.ERRORS[kind] in l.text for kind in ("not_found", "no_tag")) for l in recent):
            return None
        return next((game for l in reversed(recent) if l.kind != "bot" and (game := accounts_mod.game_in(l.text))), None)

    async def _retag(self, tag: Teaching, text: str, channel_id: int, author_id: int, history: list[ChatLine]) -> Outcome:
        label = ACCOUNT_LABELS.get(tag.game, tag.game)
        if tag.account.startswith("#"):                 # no nickname on file to put it behind
            return Outcome([f"{tag.person_name} {label} 닉을 아직 몰라서 태그만으로는 못 외움. '내 {label} 닉은 이름{tag.account}' 이렇게 말해주셈"], None, False)
        changed = await asyncio.to_thread(self.accounts.learn, tag)
        self._last_taught[(channel_id, author_id)] = (tag.person_id, tag.game, tag.account, time.time())
        newcomers.settle(self, tag.person_id, tag.game)
        log.info("account tag %s: %s %s", "changed" if changed else "already known", tag.person_name, tag.game)
        said = [f"ㅇㅋ {tag.person_name} {label} {tag.account} {'외웠음' if changed else '알고 있음'}"]
        if not accounts_mod._WANTS_RECORD.search(text):
            return Outcome(said, None, False)
        shown, pics = await self._show_account(tag.person_name, tag.game, tag.account)
        return Outcome([*said, *shown, *await self._verdict(history, f"{tag.person_name}의 {label} 전적", pics)], None, False, files=pics)

    async def _account_plan(self, text, speaker, roster, names, history, last):
        """The model's reading of the message (teach / query / deny, checked against the message and what is on file), or None when it
        is not worth or not possible to ask (no model, no game-account word, a link or Eternal Return talk): then the patterns decide."""
        complete = getattr(getattr(self.responder, "_provider", None), "complete", None)
        if complete is None or not intent.GATE.search(text) and not (last and intent.BARE_DENIAL.search(text)):
            return None
        if "steamcommunity.com" in text or ACCOUNT_ER_RE.search(text):
            return None
        recent = [f"{l.author}: {l.text}" for l in history[-8:] if l.text]
        last_bot = next((l.text for l in reversed(history) if l.kind == "bot"), None)
        return await asyncio.to_thread(intent.classify, complete, text, speaker, roster, names, self.accounts.every, recent, last_bot)

    def _maple_unseen_note(self, nick: str) -> str | None:
        """A line of doubt when Nexon knows no character of a just-saved name, or without a key when it is not on the official ranking (it
        may be a typo, or a character that is just unranked); None when it is there or the check could not run."""
        try:
            if self.cfg.nexon_api_key:
                return None if maplechar.exists(nick, self.cfg.nexon_api_key) else f"근데 {nick}은 넥슨 기록에서 안 보임. 오타면 다시 알려주셈"
            return None if accounts_mod.maple_data(nick) else f"근데 {nick}은 메이플 랭킹에서 안 보임. 오타면 다시 알려주셈"
        except Exception:
            return None

    def draw_account(self, name: str, game: str, account: str, tab: str = "all"):
        """A game account as a stats card where there is data to draw (else the link and why): ((lines, [(file name, png)]), what the card
        says). tab: the page of the card, see recordtabs.py. Takes a few seconds: run it in a thread."""
        cards.take_facts()
        extra = ({"nexon_key": self.cfg.nexon_api_key} if game == "maple" and self.cfg.nexon_api_key
                 else {"steam_key": self.cfg.steam_api_key} if game == "steam" and self.cfg.steam_api_key
                 else {"riot_key": self.cfg.riot_api_key} if game in ("lol", "riot") and self.cfg.riot_api_key else {})
        if tab != "all":
            extra["tab"] = tab
        with ThreadPoolExecutor(1) as side:
            own = side.submit(self._own_steam) if "steam_key" in extra else None                # meanwhile: his record to set beside it
            out = gameprofiles.show(name, game, account, self.cfg.henrik_api_key, **extra)
            facts = cards.take_facts()
            mine = own.result() if own else None
        real = self.real_person()
        if real and name == real[1]:
            facts.insert(0, versus.HIS_OWN)
        elif mine and out[1]:
            try:
                theirs = steam.fetch(account, self.cfg.steam_api_key)                           # (kept from drawing the card)
                facts += [versus.HIS_OWN] if theirs["id"] == mine["id"] else versus.rows(steam.compared(theirs), steam.compared(mine, top=1000))
            except Exception as e:
                log.warning("could not set his Steam record beside the friend's: %s", e)
        return out, facts

    def note_record(self, channel_id: int, files: list[tuple[str, bytes]]) -> None:
        """Keep in mind which game and mode was shown here last, for "가람이 것도 보여줘"."""
        shown = {recordtabs.game_of(name, data) for name, data in files} - {None}
        if shown:
            self._last_record.pop(channel_id, None)
        if len(shown) == 1:
            self._last_record[channel_id] = (*shown.pop(), time.time())

    def _own_steam(self) -> dict | None:
        """The real 윤수's Steam profile as it is now. What the bot goes by in ordinary talk is brought up to date with it."""
        real = self.real_person()
        try:
            found = self._steam_find(real[1], real) if real else None
            if found is None:
                return None
            profile = steam.fetch(found[0], self.cfg.steam_api_key)
            if self.data is not None:
                self.data.steam = steam.record_of(profile, getattr(self.data, "steam", None))
            return profile
        except Exception as e:
            log.warning("could not read his own Steam profile: %s", e)
            return None

    async def _show_account(self, name: str, game: str, account: str, tab: str = "all"):
        """draw_account, with what the card says kept for the verdict under it."""
        holdon.begin()
        out, facts = await asyncio.to_thread(self.draw_account, name, game, account, tab)
        if out[1]:
            self._card_facts += facts
        return out

    async def _verdict(self, history: list[ChatLine], subject: str, pics) -> list[str]:
        """What he makes of the stats card just posted (a card that came out, not a link or an error): the analysis of the record weighed up,
        or a remark on the numbers where there is none. Never raises."""
        facts, self._card_facts = self._card_facts, []
        if not pics or not facts:
            return []
        extra = ("방금 전적 카드를 보여줬다. 카드에 이미 보이는 수치를 줄줄이 반복하지 말고 눈에 띄는 한두 개(레벨·랭킹·티어·승률 등)를 짚어서 "
                 "친구한테 한마디 평가해라. 높으면 인정하거나 부러워하고, 낮거나 비어 있으면 가볍게 놀려라. 자료에 없는 건 지어내지 마라.\n" + versus.RULE)
        try:
            if analysis.games_in(facts):
                most, out = 3, await asyncio.to_thread(self.responder.judge_record, history, facts, subject, versus.RULE)
            else:
                most, out = 2, await asyncio.to_thread(self.responder.answer_character, history, facts, subject, False, 2, extra)
            wrong = [m for m in out.messages if not versus.honest(m, facts)]
            if wrong:
                log.info("left out of the verdict, not true of him: %s", wrong)
            return [m for m in out.messages if m and m not in wrong][:most]
        except Exception:
            log.exception("verdict on the stats card failed")
            return []

    def _chat_is_warframe(self, history: list[ChatLine]) -> bool:
        """Was the chat just about Warframe? (so "내 무기 사용 빈도 보여줘" needs no game name)"""
        before = [l.text for l in history if not l.new and l.kind != "bot"][-8:]
        return getattr(context_adapter(before, self.game_adapters), "key", None) == "warframe"

    def _wf_fetch(self, key: str, code: str, kind: str) -> tuple[list[str], list[tuple[str, bytes]]]:
        """The profile card for one account code: (lines, files). Never raises: a failure is a line saying so."""
        try:
            profile = wfprofile.fetch(code, key)
        except wfprofile.ProfileError as e:
            log.warning("warframe profile %s: %s", key, e)
            return [wfprofile.error_line(e)], []
        except Exception:
            log.exception("warframe profile crashed")
            return [wfprofile.error_line(wfprofile.ProfileError("unavailable"))], []
        adapter = next((a for a in self.game_adapters if getattr(a, "key", None) == "warframe"), None)

        def name_of(unique: str) -> str:
            try:
                return (adapter.weapon_name(unique) if adapter else None) or wfprofile.fallback_name(unique)   # (the card skips what has no name)
            except Exception:
                return wfprofile.fallback_name(unique)

        try:
            cards.take_facts()
            png = wfprofile.card(profile, name_of, kind, adapter.weapon_image_url if adapter else None)
            real = self.real_person()
            if real and code in self.accounts.ids(real[0]).values():
                self._card_facts.append(versus.HIS_OWN)
            self._card_facts += cards.take_facts()
        except Exception:
            log.exception("warframe card crashed")
            return (wfprofile.weapon_lines(profile, name_of) if kind == "weapons" else wfprofile.summary_lines(profile, name_of)), []
        return [], [(f"warframe_{key}.png", png)]

    async def _wf_save_and_show(self, code, kind: str) -> Outcome:
        await asyncio.to_thread(self.accounts.learn_id, code.person_id, code.person_name, code.key, code.code)
        log.info("warframe code saved for %s (%s)", code.person_name, code.key)
        holdon.begin()
        lines, files = await asyncio.to_thread(self._wf_fetch, code.key, code.code, kind)
        verdict = await self._verdict(self._acct_history, f"{code.person_name}의 워프레임 프로필", files)
        return Outcome([f"ㅇㅋ {code.person_name} {ACCOUNT_LABELS.get(code.key, code.key)} 코드 외웠음", *lines, *verdict], None, False, files=files)

    async def _wf_stats(self, req, channel_id: int, author_id: int) -> Outcome:
        """Someone's own Warframe numbers as a card. If their code is not on file yet they are asked for it, and their next words are it."""
        out: list[str] = []
        pics: list[tuple[str, bytes]] = []
        for pid, pname in req.people:
            ids = self.accounts.ids(pid)
            if req.key in ids:
                keys = [req.key]
            elif req.key != "warframe" and "warframe" in ids:
                keys = ["warframe"]
            elif req.key == "warframe":
                keys = [k for k in WARFRAME_KEYS if k in ids]
            else:
                keys = []
            if not keys:
                label = ACCOUNT_LABELS.get(req.key, "워프")
                here = pid > 0                      # somebody known by name only cannot be asked: the one who asks may have the code
                self._acct_pending[(channel_id, pid if here else author_id)] = newcomers.Asked(
                    f"wfid:{req.key}:{req.kind}", time.time(), newcomers.ASK_S if pid == author_id else newcomers.ASK_FOR_OTHER_S, None if here else (pid, pname))
                who = "" if pid == author_id else f"<@{pid}> " if here else f"{pname} "
                out.append(f"{who}{label} 코드(24자리) 아직 모름. 알려주면 바로 뽑아줌 ('{'내' if here else pname} 워프 코드는 ○○')")
                out.append("코드는 warframe.com 로그인하고 warframe.com/api/user-data 들어가서 \"user_id\" 뒤 24자리만 복사하면 됨 (PC·모바일 둘 다 됨, 다른 정보는 올리지 마셈)")
                continue
            holdon.begin()
            for k in keys:
                lines, files = await asyncio.to_thread(self._wf_fetch, k, ids[k], req.kind)
                if len(keys) > 1:
                    lines = [f"[{pname} {ACCOUNT_LABELS.get(k, k)}]", *lines]
                out += lines
                pics += [(f"{len(pics)}_{n}", b) for n, b in files]
        out += await self._verdict(self._acct_history, "·".join(n for _, n in req.people) + "의 워프레임 프로필", pics)
        return Outcome(out, None, False, files=pics)

    async def _answer_patch(self, req) -> Outcome:
        try:
            result = await asyncio.to_thread(self.patchnotes.lookup, req)
        except NewsError as e:
            log.warning("patch note lookup failed: %s", e)
            return Outcome([self._rng.choice(("패치노트 못 불러옴. 사이트 터졌나", "지금 패치노트가 안 열림", "그 패치노트는 못 찾겠음"))], None, False)
        intro = self._rng.choice(("ㅇㅇ 이거임", "이거 보셈", "가져옴")) if result.exact else "그 날짜 건 없고 제일 가까운 거 가져옴"
        shown = result.parts or (result.post,)   # "13.0 패치노트 Part.1~3": all the parts, not only one
        log.info("patch note %s (%s) sent, exact=%s", " + ".join(p.title for p in shown), result.day, result.exact)
        return Outcome([intro], None, False, cards=[("이터널 리턴", PATCH, p.title, p.url, result.day) for p in shown])

    async def _answer_coupons(self, req) -> Outcome:
        try:
            intro, cards = await asyncio.to_thread(coupon_answer, self.coupon_archive, req, self._rng)
        except NewsError as e:
            log.warning("coupon lookup failed: %s", e)
            return Outcome([self._rng.choice(("쿠폰 못 불러옴. 사이트 터졌나", "지금 쿠폰 목록이 안 열림"))], None, False)
        log.info("coupon question answered with %d card(s)", len(cards))
        return Outcome([intro], None, False, cards=cards)

    def _er_context_targets(self, history: list[ChatLine], channel_id: int):
        """Whose stats the chat was on: the last player asked about a few minutes ago, else the player named in the latest lines."""
        last = self._er_last.get(channel_id)
        if last and time.time() - last[1] < ER_CONTEXT_S:
            return last[0]
        for line in reversed([l for l in history if not l.new and l.kind != "bot"][-8:]):
            found = self.er_players.mentioned(line.text)
            if found:
                return found[:2]
        return None

    async def _answer_er(self, history: list[ChatLine], found, channel_id: int = 0) -> Outcome:
        """Look the player(s) up, post the cards, add 윤수's take. Anything that goes wrong is just a shrug."""
        req, line = found
        if (req.ask_about is not None or req.needs_speaker_nick) and self.registrar is not None:
            self._acct_pending.pop((channel_id, line.author_id), None)        # one question at a time
        if req.ask_about is not None and self.registrar is not None:
            self.registrar.ask(channel_id, line.author_id, req.view, about=req.ask_about)  # the next thing they say is that friend's nickname
            return self.responder.er_ask_nickname_of(req.ask_about[0])
        if req.needs_speaker_nick and self.registrar is not None:
            self.registrar.ask(channel_id, line.author_id, req.view)  # the next thing they say may be the nickname
            return self.responder.er_ask_nickname()
        if req.unresolved or not req.targets:
            log.info("ER request without a known player: %s", line.text[:40])
            return self.responder.er_nick_unknown() if line.msg_id in self._er_nicks else self.responder.er_refusal()
        holdon.begin()
        started = time.monotonic()
        loop = asyncio.get_running_loop()
        jobs = []                                   # (label, nickname, lookup task, future that fires when its facts are known)
        for target in req.targets:
            nick = target.nicknames[0]
            early = loop.create_future()

            def ready(partial, early=early):        # called from the lookup thread the moment the facts exist
                loop.call_soon_threadsafe(lambda: early.done() or early.set_result(partial))
            task = asyncio.ensure_future(asyncio.to_thread(self.er_service.lookup, req.view, nick, req.day, ready))
            jobs.append((self._er_label(target, line), nick, task, early))
        partials = []                               # facts only, in the asker's order: enough to start writing the take
        for label, nick, task, early in jobs:
            await asyncio.wait({task, early}, return_when=asyncio.FIRST_COMPLETED)
            if early.done():
                partials.append((label, early.result()))
            elif task.exception() is None:          # a lookup with nothing to draw ("한 판도 안 했음") finishes without `ready`
                partials.append((label, task.result()))
        if not partials:
            for _, nick, task, _ in jobs:           # nothing usable: report why, then give the usual shrug
                try:
                    await task
                except (ErError, RenderError) as e:
                    log.warning("ER %s lookup for %s failed: %s", req.view, nick, e)
                except Exception:
                    log.exception("ER %s lookup for %s crashed", req.view, nick)
            return self.responder.er_refusal()
        log.info("ER %s for %s (facts in %.1fs)", req.view, [r.nickname for _, r in partials], time.monotonic() - started)
        take = asyncio.ensure_future(asyncio.to_thread(self.responder.answer_er, history, partials))   # while the cards are still drawing
        files: list[tuple[str, bytes]] = []
        for label, nick, task, _ in jobs:
            try:
                files += recordtabs.er_pages(await task)
            except (ErError, RenderError) as e:
                log.warning("ER %s card for %s failed: %s", req.view, nick, e)
            except Exception:
                log.exception("ER %s card for %s crashed", req.view, nick)
        outcome = await take
        outcome.files = files
        log.info("ER %s answered in %.1fs", req.view, time.monotonic() - started)
        return outcome

    def _know_accounts(self, history: list[ChatLine]) -> None:
        """Tell the responder which game nicknames the people in this conversation already gave (so it never asks again)."""
        know = getattr(self.responder, "know_accounts", None)
        if know is None or self.accounts is None or self.data is None or getattr(self.data, "people", None) is None:
            return
        people, notes, seen = self.data.people, [], set()
        for l in history:
            if l.kind == "bot" or not l.author_id or l.author_id in seen:
                continue
            seen.add(l.author_id)
            name = people.name_for(l.author_id, l.author)
            notes += [f"{name} {ACCOUNT_LABELS.get(g, g)}: {a}" for g, a in self.accounts.every(l.author_id)]
        know(notes)

    def _recall(self, channel_id: int) -> None:
        recall = getattr(self.responder, "recall", None)
        if recall is not None:
            recall(self.memory.recall(channel_id) if self.memory is not None else [])

    def _remember(self, channel_id: int, history: list[ChatLine]) -> None:
        """A conversation just ended: sum it up in the background and keep it for the next one."""
        if self.memory is None or not history:
            return

        async def run() -> None:
            text = await asyncio.to_thread(summarize_conversation, self.responder._provider, history)
            if text:
                await asyncio.to_thread(self.memory.remember, channel_id, text)
                log.info("remembered the conversation in %s: %s", channel_id, text[:100])

        asyncio.create_task(run())

    async def _step(self, channel_id: int, session: ChannelSession) -> None:
        channel = self.get_channel(channel_id)
        if channel is not None:
            async with holdon.waiting(channel, self._rng):
                await self._answer(channel, channel_id, session)

    async def _answer(self, channel, channel_id: int, session: ChannelSession) -> None:
        self._recall(channel_id)
        if session.is_expired() and session.ends_quietly():
            session.end()  # an unprompted post nobody answered: no goodbye to nobody (and nothing to remember)
            log.info("unprompted conversation closed quietly in %s", channel_id)
            return
        if session.is_expired():
            ended = await self._history(channel, start_id=session.start_id)
            session.end()  # timed out: leave without a word (a goodbye is only said when told to leave)
            self._remember(channel_id, ended)
            log.info("session ended (idle) in %s; stats %s", channel_id, self.responder.stats)
            return
        batch = session.take_batch()
        if batch is None:
            return
        history = await self._history(channel, frozenset(batch), session.start_id)
        new_texts = [l.text for l in history if l.new]
        if not new_texts:
            return
        # what requests are read from: only what the friends typed, not the descriptions of their stickers and pictures
        asked = [dataclasses.replace(l, text=typed(l.text)) if l.kind != "bot" else l for l in history]
        await newcomers.meet(self, asked, channel_id)
        self._know_accounts(history)
        question = self._asked_info(asked)
        # a message right after the bot spoke is said to the bot, even without its name
        after_bot = {history[i].msg_id for i in range(1, len(history)) if history[i - 1].kind == "bot"}
        dismissing = [l for l in history if l.new and l.kind != "bot" and is_dismissal(l.text, l.to_bot or l.msg_id in after_bot)]
        if dismissing:
            # "이제 꺼져": say bye in 윤수's voice and leave the conversation. "꺼져" inside a longer sentence may only be talked
            # about ("스티커에 꺼져 글자 인식되던거 고쳤음"): the model decides, and if it was not meant the turn goes on as chat
            check = not any(dismissal_is_clear(l.text) for l in dismissing)
            async with channel.typing():
                outcome = await asyncio.to_thread(self.responder.farewell, history, check)
            if outcome is not None:
                await self._send(channel, outcome)
                session.end()
                self._remember(channel_id, history)
                log.info("session ended (dismissed) in %s", channel_id)
                return
            log.info("not a dismissal after all: %s", [l.text for l in dismissing])
        off_line = self._feature_off_line(asked)
        if off_line is not None:  # asked for something switched off in /설정: say so, look nothing up
            await self._send(channel, Outcome([off_line], None, False))
            session.mark_replied()
            log.info("feature off: said %r", off_line)
            return
        menu_request = self._menu_request(asked)
        if menu_request is not None:  # "전적 보여줘" and no game: a card to pick from
            await self._open_menu(channel, *menu_request, history)
            session.mark_replied()
            log.info("record menu opened for %s", menu_request[0][1])
            return
        teach_reply = await self._teach_nickname(channel_id, asked)
        nick_reply = None if teach_reply is not None else await self._nickname_followup(channel_id, asked)
        er_request = self._er_request(asked, channel_id)
        account_reply = None
        if teach_reply is None and nick_reply is None:
            account_reply = await self._account_flow(asked, channel_id)
        patch_request = self._patch_request(asked, channel_id)
        reshow = None if patch_request is not None else self._reshow_card(asked)
        coupon_request = None if patch_request is not None or reshow is not None else self._coupon_request(asked, channel_id)
        character_request = None
        if patch_request is None and coupon_request is None:
            character_request = self._character_request(asked, channel_id)
        game_request = None
        weather_request = None
        if teach_reply is None and nick_reply is None and account_reply is None:
            weather_request = self._weather_request(asked)
        link_request = None if account_reply is not None else self._link_request(asked)
        if patch_request is None and coupon_request is None and character_request is None and account_reply is None:
            try:
                game_request = await asyncio.to_thread(self._game_request, asked, channel_id)
            except Exception:
                log.exception("game request detection failed; continuing with chat")
        plain_chat = False  # only ordinary conversation answers are worth learning from
        taught = None
        if teach_reply is not None:
            outcome = teach_reply
        elif nick_reply is not None:
            outcome = nick_reply
        elif is_bare_invocation(new_texts):
            outcome = self.responder.greet()  # instant, no LLM
        elif account_reply is not None:
            outcome = account_reply
        elif weather_request is not None:
            async with channel.typing():  # Open-Meteo answers in a second, then one short LLM call
                outcome = await self._answer_weather(history, weather_request)
        elif game_request is not None:
            async with channel.typing():  # the game's site or API, then maybe one short LLM call
                outcome = await self._answer_game_request(history, game_request)
        elif patch_request is not None:
            async with channel.typing():  # the official site answers in a second or two
                outcome = await self._answer_patch(patch_request)
        elif reshow is not None:
            outcome = Outcome([self._rng.choice(("ㅇㅇ 다시 보셈", "여깄음", "다시 가져옴"))], None, False, cards=list(reshow))
        elif coupon_request is not None:
            async with channel.typing():
                outcome = await self._answer_coupons(coupon_request)
        elif character_request is not None:
            async with channel.typing():  # dak.gg numbers + the patch notes, then one short LLM call
                outcome = await self._answer_character(history, character_request)
        elif er_request is not None:
            async with channel.typing():  # fetching from dak.gg and drawing the cards takes a few seconds
                outcome = await self._answer_er(history, er_request, channel_id)
        elif link_request is not None:
            async with channel.typing():  # the page, then one short LLM call
                outcome = await self._answer_link(history, link_request)
        elif question is not None and (searched := await self._search(channel, history, question)) is not None:
            outcome = searched
        else:
            plain_chat = True
            started = time.monotonic()
            taught = await self._maybe_learn_taught(history)
            if taught == PINNED_REFUSED:
                outcome = Outcome([self._rng.choice(PINNED_REFUSALS)], None, False)
            elif taught:
                outcome = await asyncio.to_thread(self.responder.acknowledge, history, taught)
            elif should_answer(history, self._rng):
                outcome = await asyncio.to_thread(self.responder.respond, history)
            else:
                outcome = Outcome([], None, False)  # friends talking among themselves: a real person stays out of it
                log.info("staying out of a conversation between friends")
            # what was said while he searched ("ㅇㅋ", "멈췄냐") gets a turn of its own, as with a record: writing the answer anew would
            # throw away what was found and search all over again
            late = [] if getattr(outcome, "looked_up", False) else session.take_pending()
            if late:
                # someone kept talking while the reply was being written: answer the latest state once,
                # instead of sending a stale reply and then a second one right after
                fresh = await self._history(channel, frozenset(batch + late), session.start_id)
                more = [l for l in fresh if l.msg_id in late]
                if (needs_own_turn(more, self.er_players if self.er_service is not None else None,
                                   self.known_people()[0] if self.accounts is not None else None, self._last_record.get(channel_id))
                        or any(newcomers.pick(self, channel_id, l) is not None for l in more)):
                    session.requeue(late)  # the next tick handles it properly: says bye, looks up stats, searches
                elif all((l.aside or not l.new) and l.aside not in {h.author for h in history if h.new} for l in more):
                    # all of it was said to somebody who asked nothing: the answer stands, writing it anew would only cost a second call
                    history = fresh
                else:
                    history = fresh
                    if should_answer(history, self._rng):
                        outcome = await asyncio.to_thread(self.responder.respond, history)
                    else:
                        outcome = Outcome([], None, False)
            log.info("LLM took %.1fs (late msgs: %d)", time.monotonic() - started, len(late))
        if getattr(outcome, "learn", None) and self.facts is not None:
            if await asyncio.to_thread(self.facts.add, outcome.learn):
                self.data.facts = self.facts.facts
                log.info("learned a fact: %s", outcome.learn)
        quote = needs_reply_quote(history, outcome.reply_to_id) if getattr(outcome, "reply_to_id", None) else False
        sent = await self._send(channel, outcome, quote)
        if (plain_chat and not taught and self.facts is not None and not getattr(outcome, "learn", None)
                and any(l.new and l.kind != "bot" and (l.to_bot or line_called(l)) and looks_like_correction(l.text) for l in history)):
            asyncio.create_task(self._learn_correction(history))  # after the reply, so it never slows the answer
        if plain_chat and sent and not outcome.end_session:
            self._flow.bot_replied(channel_id, sent[0].id, [m.content for m in sent], time.time(),
                                   to_author=answered_author(history, getattr(outcome, "reply_to_id", None)),
                                   fight=demeans_bot(history))
        if outcome.messages or outcome.gif or getattr(outcome, "files", None) or getattr(outcome, "sticker", None) or getattr(outcome, "cards", None):
            session.mark_replied()  # give the chat a few seconds before answering again
        if outcome.end_session:
            session.end()
        log.info("replied %d msg(s), gif=%s; stats %s", len(outcome.messages), bool(outcome.gif), self.responder.stats)
        if outcome.messages:  # what was actually said, so the next round of tuning can start from real replies (server log only)
            log.info("said: %s", " ⏎ ".join(m.replace("\n", " ")[:120] for m in outcome.messages[:4]))


def _load_helpers(responder: Responder, data: PersonaData, sig: str) -> None:
    """The typo fixer and the per-interjection reaction book: ready within seconds of login, so they are not waited for."""
    global _IME
    try:
        _IME = ImeFixer.cached(data.examples[:data.n_base_examples], Path("cache") / "ime.pkl", sig)
        responder.reaction_book = build_reaction_book(data.examples)
        log.info("typo fixer and reaction book ready")
    except Exception:
        log.exception("could not load the typo fixer / reaction book")


def _examples_signature(path: Path) -> str:
    """Changes whenever examples.jsonl does, so a stale search index is never reused."""
    try:
        st = path.stat()
        return f"{st.st_size}:{st.st_mtime_ns}"
    except OSError:
        return "none"


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    cfg = load_config()
    if not cfg.discord_token:
        sys.exit(".env 에 DISCORD_TOKEN 을 넣어 주세요.")
    data = PersonaData.load(cfg.persona_dir)
    sig = _examples_signature(cfg.persona_dir / "examples.jsonl")
    index = ExampleIndex.cached(data.examples, data.n_base_examples, Path("cache") / "example_index.pkl", sig)
    responder = Responder(data, index, make_provider(cfg))
    store = LearnedStore(cfg.persona_dir / "learned.jsonl", index, load_blocklist())
    timeout = parse_timeout_range(os.getenv("SESSION_TIMEOUT_RANGE", ""))
    bot = YunsooBot(cfg, responder, lambda: ChannelSession(timeout_range=timeout), data, store)
    bot.facts = FactStore(cfg.persona_dir / "facts.json", blocklist=load_blocklist())
    bot.server_emojis = ServerEmojis(cfg.persona_dir / "server_emojis.json")
    bot.er_players = ErPlayers.load(cfg.persona_dir / "er_players.json", data.people.names(), cfg.target_user_id,
                                    data.people.id_map())
    dak = DakClient()  # shared: one cache for the stat cards and the character takes
    if cfg.er_api_key:  # player records come from the official API; without a key the stat cards stay off
        official = OfficialClient(cfg.er_api_key)
        bot.er_service = ErService(official)
        bot.er_watch = ErWatcher(official, lambda: [p for p in bot.er_players.players() if p.discord_id > 0],   # only those who are in here
                                 cfg.persona_dir / "er_watch.json",
                                 names=official.character_names, killer_names=official.killer_names)
    else:
        log.warning("ER_API_KEY 가 없어 이터널 리턴 전적 카드를 끕니다.")
    news = OfficialNews()  # one client (and one article cache) for the watcher, the coupon questions and the patch notes
    bot.coupons = CouponWatcher(news, cfg.persona_dir / "coupons.json", gallery=DcGallery())
    bot.coupon_archive = CouponArchive(news, history=bot.coupons.history)
    bot.patchnotes = PatchNotes(news)
    bot.patchwatch = PatchWatcher(news, cfg.persona_dir / "patchwatch.json")
    bot.charinfo = CharInfo(dak, bot.patchnotes)
    zzz, wuwa = ZenlessFeed(), WutheringFeed()  # notice boards that are also game adapters (patch notes on request and as a watcher)
    bot.game_adapters = [LeagueOfLegends(), Valorant(), Overwatch(), Warframe(), MapleStory(), zzz, wuwa]
    responder.notes = notes_of(bot.game_adapters)
    bot.game_watchers = {a.key: FeedWatcher(a.patches, cfg.persona_dir / f"patchwatch_{a.key}.json") for a in bot.game_adapters}
    bot.notice_feeds = [zzz, wuwa, MapleFeed(), EternalReturnFeed(news), DnfFeed(), CyphersFeed(), UmamusumeFeed(),
                        EndfieldFeed(), SteamFeed("limbus", "림버스 컴퍼니", 1973530), MonsterHunterWildsFeed()]
    bot.notice_watchers = {(f.key, k): FeedWatcher(lambda f=f, k=k: [n for n in bot._notice_listed.get(f.key, []) if n.kind == k],
                                                   cfg.persona_dir / f"notices_{f.key}_{k}.json")
                           for f in bot.notice_feeds for k in f.kinds}
    bot.accounts = GameAccounts(cfg.persona_dir / "game_accounts.json")
    bot.steam_book = steambook.SteamBook(cfg.persona_dir / "steam_friends.json")
    bot.fact_state = factlearn.State(cfg.persona_dir / "factlearn_state.json")
    bot.fact_pending = factlearn.Pending(cfg.persona_dir / "facts_pending.json")
    bot.learned_memes = LearnedMemes(cfg.persona_dir / "learned_memes.json")
    memes_mod.set_learned(bot.learned_memes.as_memes())
    heroes_of = {a.key: a.heroes for a in bot.game_adapters}
    heroes_of["eternal_return"] = bot.charinfo.names
    blocked = load_blocklist()
    bot.trend_watchers = {key: TrendWatcher(DcGalleryClient(gallery_id=gid), heroes_of.get(key, lambda: []), blocked)
                          for key, (gid, _label) in GALLERIES.items()}
    bot._person_tokens = set(data.people.id_map())
    persona_mod.FRIEND_NAMES |= bot._person_tokens  # so an insult that names a friend is known to be about that friend
    bot.registrar = NicknameRegistrar(cfg.persona_dir / "er_players.json")
    threading.Thread(target=_load_helpers, args=(responder, data, sig), daemon=True).start()  # needed a little later, not at login
    bot.memory = ConversationMemory(cfg.persona_dir / "conversation_memory.json")
    bot.friends = FriendChatStore(cfg.persona_dir / "friends_chat.jsonl", load_blocklist())
    data.friend_chats = bot.friends.snippets
    gc.freeze()  # what was loaded stays; the collector no longer has to walk it on every pass
    gc.enable()
    bot.run(cfg.discord_token, log_handler=None)


if __name__ == "__main__":
    main()
