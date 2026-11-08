"""Discord entry point: python -m bot.main"""
import asyncio
import logging
import os
import sys
import time
from collections.abc import Callable

import discord

from bot.learning import LearnedStore, reaction_kind
from bot.llm import make_provider
from bot.persona import ChatLine, ExampleIndex, PersonaData
from bot.responder import Outcome, Responder, is_bare_invocation
from bot.session import ChannelSession
from bot.gameinfo import detect_info_question
from bot.trigger import is_dismissal, is_invocation, strip_invocation
from config import load_config
from persona.build import load_blocklist

HISTORY_LIMIT = 20
TICK_S = 0.25  # how often sessions are checked
GREET_TYPING_S = 0.6  # '입력 중...' shown before the instant greeting
log = logging.getLogger("yunsoo")


def to_chat_line(author_id: int, author_name: str, text: str, bot_id: int, target_id: int) -> ChatLine:
    kind = "bot" if author_id == bot_id else "real_target" if author_id == target_id else "human"
    return ChatLine(author_name, text, kind)


def is_allowed(channel_id: int, guild_id: int | None, allowed: frozenset[int]) -> bool:
    return channel_id in allowed or (guild_id is not None and guild_id in allowed)


def context_rows(msgs: list[tuple[int, str, str]], target_id: int, bot_id: int) -> list[dict]:
    """(author_id, name, text) oldest-first -> example context rows. The bot plays 윤수, so its lines count as his."""
    return [{"author": "윤수" if a in (target_id, bot_id) else name, "text": text, "is_target": a in (target_id, bot_id)}
            for a, name, text in msgs]


def split_delays(messages: list[str]) -> list[float]:
    """Typing pause before each message. The first goes out at once (typing was shown while the LLM thought)."""
    return [0.0 if i == 0 else min(1.5, 0.3 + 0.04 * len(m)) for i, m in enumerate(messages)]


def parse_timeout_range(value: str) -> tuple[float, float]:
    if not value.strip():
        return (300.0, 600.0)
    lo, hi = (float(x) for x in value.split(","))
    return (lo, hi)


def _message_text(m: discord.Message) -> str:
    parts = [m.content] if m.content else []
    parts += ["[사진/파일]" for _ in m.attachments]
    parts += [f"[스티커:{s.name}]" for s in m.stickers]
    return " ".join(parts) or "[임베드]"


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
        self._liked: set[int] = set()  # bot messages already learned from a like

    async def setup_hook(self) -> None:
        self.loop.create_task(self._tick())

    async def on_ready(self) -> None:
        log.info("logged in as %s; places %s; model %s/%s", self.user, sorted(self.cfg.bot_channel_ids),
                 self.cfg.llm_provider, self.cfg.llm_model)

    async def _context_before(self, channel, message, limit: int = 6) -> list[dict]:
        msgs = [m async for m in channel.history(limit=limit, before=message)]
        msgs.reverse()
        return context_rows([(m.author.id, m.author.display_name, _message_text(m)) for m in msgs],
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
        if kind is None or payload.user_id == self.user.id:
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

    async def on_message(self, message: discord.Message) -> None:
        if message.author.id == self.cfg.target_user_id and message.guild is not None:
            asyncio.create_task(self._learn_from_target(message))
        guild_id = message.guild.id if message.guild else None
        if message.author.bot or not is_allowed(message.channel.id, guild_id, self.cfg.bot_channel_ids):
            return
        session = self.sessions.get(message.channel.id)
        invoked = is_invocation(message.content)
        if session is None:
            if not invoked:
                return
            session = self.sessions[message.channel.id] = self.make_session()
        was_active = session.active
        session.on_human_message(message.id, invoked)
        if not was_active and invoked and is_bare_invocation([message.content]):
            session.take_batch()  # answered right here, not by the tick loop
            asyncio.create_task(self._greet(message.channel))

    async def _greet(self, channel) -> None:
        """Bare '하이 윤수': show '입력 중...' for a moment, then a canned 윤수 reaction. No history fetch, no LLM."""
        try:
            async with channel.typing():
                await asyncio.sleep(GREET_TYPING_S)
            await channel.send(self.responder.greet().messages[0])
        except Exception:
            log.exception("greeting failed")

    async def _history(self, channel, new_ids: frozenset[int] = frozenset(),
                       start_id: int | None = None) -> list[ChatLine]:
        msgs = [m async for m in channel.history(limit=HISTORY_LIMIT)]
        msgs.reverse()
        lines = []
        for m in msgs:
            line = to_chat_line(m.author.id, m.author.display_name, _message_text(m), self.user.id, self.cfg.target_user_id)
            line.new = m.id in new_ids
            line.session_start = m.id == start_id
            lines.append(line)
        return lines

    async def _send(self, channel, outcome: Outcome) -> None:
        for text, delay in zip(outcome.messages, split_delays(outcome.messages)):
            if delay:
                async with channel.typing():
                    await asyncio.sleep(delay)
            await channel.send(text)
        if outcome.gif:
            await channel.send(outcome.gif)

    async def _tick(self) -> None:
        await self.wait_until_ready()
        while not self.is_closed():
            for channel_id, session in list(self.sessions.items()):
                try:
                    await self._step(channel_id, session)
                except Exception:
                    log.exception("tick failed in channel %s", channel_id)
                    session.end()
            await asyncio.sleep(TICK_S)

    async def _step(self, channel_id: int, session: ChannelSession) -> None:
        channel = self.get_channel(channel_id)
        if channel is None:
            return
        if session.is_expired():
            outcome = await asyncio.to_thread(self.responder.farewell,
                                              await self._history(channel, start_id=session.start_id))
            await self._send(channel, outcome)
            session.end()
            log.info("session ended (idle) in %s; stats %s", channel_id, self.responder.stats)
            return
        batch = session.take_batch()
        if batch is None:
            return
        history = await self._history(channel, frozenset(batch), session.start_id)
        new_texts = [l.text for l in history if l.new]
        question = detect_info_question(" ".join(strip_invocation(t) for t in new_texts))
        if any(is_dismissal(t) for t in new_texts):
            # "이제 꺼져": say bye in 윤수's voice and leave the conversation
            async with channel.typing():
                outcome = await asyncio.to_thread(self.responder.farewell, history)
            await self._send(channel, outcome)
            session.end()
            log.info("session ended (dismissed) in %s", channel_id)
            return
        if is_bare_invocation(new_texts):
            outcome = self.responder.greet()  # instant, no LLM
        elif question is not None:
            started = time.monotonic()
            async with channel.typing():  # web search takes a few seconds
                outcome = await asyncio.to_thread(self.responder.answer_game, history, question)
            log.info("game search (%s) took %.1fs", question.game, time.monotonic() - started)
        else:
            started = time.monotonic()
            async with channel.typing():  # "입력 중..." while the LLM thinks
                outcome = await asyncio.to_thread(self.responder.respond, history)
            log.info("LLM took %.1fs", time.monotonic() - started)
        await self._send(channel, outcome)
        if outcome.end_session:
            session.end()
        log.info("replied %d msg(s), gif=%s; stats %s", len(outcome.messages), bool(outcome.gif), self.responder.stats)


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    cfg = load_config()
    if not cfg.discord_token:
        sys.exit(".env 에 DISCORD_TOKEN 을 넣어 주세요.")
    data = PersonaData.load(cfg.persona_dir)
    index = ExampleIndex(data.examples)
    responder = Responder(data, index, make_provider(cfg))
    store = LearnedStore(cfg.persona_dir / "learned.jsonl", index, load_blocklist())
    timeout = parse_timeout_range(os.getenv("SESSION_TIMEOUT_RANGE", ""))
    bot = YunsooBot(cfg, responder, lambda: ChannelSession(timeout_range=timeout), data, store)
    bot.run(cfg.discord_token, log_handler=None)


if __name__ == "__main__":
    main()
