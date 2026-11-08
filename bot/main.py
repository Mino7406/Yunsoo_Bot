"""Discord entry point: python -m bot.main"""
import asyncio
import logging
import os
import random
import re
import sys
import time
from collections.abc import Callable

import discord
from discord import app_commands

from bot.learning import LearnedStore, reaction_kind
from bot.llm import make_provider
from bot.persona import ChatLine, ExampleIndex, PersonaData
from bot.responder import Outcome, Responder, is_bare_invocation
from bot.session import ChannelSession
from bot.settings import apply_changes, format_settings, save_settings
from bot.gameinfo import detect_info_question
from bot.trigger import is_dismissal, is_invocation, strip_invocation
from config import load_config
from persona.build import load_blocklist

HISTORY_LIMIT = 20
TICK_S = 0.25  # how often sessions are checked
GREET_TYPING_S = 0.6  # '입력 중...' shown before the instant greeting
STATUS_TEXT = "✏️ 우윤수 보고 배우는 중..."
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


_CUSTOM_EMOJI_RE = re.compile(r"<a?:\w+:(\d+)>")


def strip_unusable_emojis(text: str, usable_ids: set[int]) -> str:
    """Server emojis from a server the bot isn't in would show as raw text; drop them."""
    cleaned = _CUSTOM_EMOJI_RE.sub(lambda m: m.group(0) if int(m.group(1)) in usable_ids else "", text)
    return " ".join(cleaned.split())


_EMOJI_ID_RE = re.compile(r"<a?:\w+:(\d+)>")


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
        self._rng = random.Random()
        self.tree = app_commands.CommandTree(self)
        self._synced = False

    async def setup_hook(self) -> None:
        self.tree.add_command(self._settings_command())
        self.loop.create_task(self._tick())

    def _settings_command(self) -> app_commands.Command:
        @app_commands.command(name="설정", description="윤수봇 GIF·이모지 설정 보기 / 바꾸기 (옵션 없이 쓰면 지금 설정 보기)")
        @app_commands.describe(gif="GIF 보내기", gif_확률="답장에 GIF가 붙을 확률 (%)", 이모지반응="친구 메시지에 이모지 반응 달기",
                               반응_확률="이모지 반응 확률 (%)", 이모지="답장에 이모지 쓰기")
        async def settings_cmd(interaction: discord.Interaction, gif: bool | None = None,
                               gif_확률: app_commands.Range[int, 0, 100] | None = None,
                               이모지반응: bool | None = None,
                               반응_확률: app_commands.Range[int, 0, 100] | None = None,
                               이모지: bool | None = None) -> None:
            changed = any(v is not None for v in (gif, gif_확률, 이모지반응, 반응_확률, 이모지))
            if changed:
                new = apply_changes(self.data.settings, gif=gif, gif_percent=gif_확률, reaction=이모지반응,
                                    reaction_percent=반응_확률, emoji=이모지)
                self.data.settings.clear()
                self.data.settings.update(new)  # same dict the responder reads
                await asyncio.to_thread(save_settings, self.cfg.persona_dir / "settings.json", new)
                log.info("settings changed by %s: %s", interaction.user, new)
            head = "설정 바꿈 ㅇㅇ" if changed else "지금 설정"
            await interaction.response.send_message(f"{head}\n{format_settings(self.data.settings)}")
        return settings_cmd

    async def on_ready(self) -> None:
        log.info("logged in as %s; places %s; model %s/%s", self.user, sorted(self.cfg.bot_channel_ids),
                 self.cfg.llm_provider, self.cfg.llm_model)
        try:
            await self.change_presence(activity=discord.CustomActivity(name=STATUS_TEXT))
        except Exception:
            log.exception("could not set status")
        if not self._synced:
            self._synced = True
            for guild in self.guilds:  # per-server sync shows the command right away
                if guild.id in self.cfg.bot_channel_ids or any(c.id in self.cfg.bot_channel_ids for c in guild.channels):
                    try:
                        self.tree.copy_global_to(guild=guild)
                        await self.tree.sync(guild=guild)
                        log.info("slash commands synced to %s", guild.name)
                    except Exception:
                        log.exception("command sync failed for %s", guild.name)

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
        bot_msg_ids = {m.id for m in msgs if m.author.id == self.user.id}
        lines = []
        for m in msgs:
            line = to_chat_line(m.author.id, self._name(m.author), _message_text(m), self.user.id, self.cfg.target_user_id)
            line.new = m.id in new_ids
            line.session_start = m.id == start_id
            line.msg_id = m.id
            ref = m.reference.message_id if m.reference else None
            line.to_bot = m.author.id != self.user.id and (
                ref in bot_msg_ids or self.user in m.mentions or "윤수봇" in (m.content or "") or is_invocation(m.content or ""))
            if line.new:
                line.images = image_urls(m)
            lines.append(line)
        return lines

    async def _send(self, channel, outcome: Outcome) -> None:
        usable = self._usable_emoji_ids()
        texts = [t for t in (strip_unusable_emojis(m, usable) for m in outcome.messages) if t]
        target = channel.get_partial_message(outcome.reply_to_id) if getattr(outcome, "reply_to_id", None) else None
        for i, (text, delay) in enumerate(zip(texts, split_delays(texts))):
            if delay:
                async with channel.typing():
                    await asyncio.sleep(delay)
            if i == 0 and target is not None:
                # a Discord reply ties the answer to the one person it is for
                await channel.send(text, reference=target, mention_author=False)
            else:
                await channel.send(text)
        if outcome.gif:
            await channel.send(outcome.gif)
        reaction = getattr(outcome, "reaction", None)
        if reaction and target is not None and strip_unusable_emojis(reaction, usable):
            try:
                await target.add_reaction(reaction)
            except Exception:
                log.warning("could not react with %s", reaction)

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
        if outcome.messages or outcome.gif:
            session.mark_replied()  # give the chat a few seconds before answering again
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
