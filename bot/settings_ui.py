"""/설정 as components-v2 cards only the caller sees. The home card has two rows, each with its button at the right:
AI 설정 (one row per switch, the percentages in one form, the red stop button) and 소식 설정 (pause all notices, one row per
game with its last check, refresh, delete a wrongly posted notice), then 등록 현황 (everyone's game accounts, and correcting them), API 키 (whether
each works, and typing in a new one) and deleting one of the bot's messages. `ctx` is the bot (news_status, recent_news, delete_news, cfg.persona_dir)."""
import asyncio
import io
import logging
import re
import time
from collections.abc import Awaitable, Callable

import discord

from bot import apikeys, version
from bot.games import maplepick, roster as roster_mod
from bot.settings import NEWS_GAMES, apply_changes, is_admin
from bot.unprompted import KIND_SETTINGS, KIND_WEIGHTS, kind_weights
from tools import account_list

log = logging.getLogger(__name__)
_NUM_RE = re.compile(r"-?\d+")
Save = Callable[[dict], Awaitable[None]]


def _current(ctx, fallback: dict) -> dict:
    """The settings as they are right now: several admins may have /설정 open, and a card is only a snapshot from when it was drawn,
    so a button changes the live settings (not the card's old copy) and never undoes what another admin just did."""
    live = getattr(getattr(ctx, "data", None), "settings", None)
    return dict(live) if isinstance(live, dict) and live else fallback


def parse_percent(text: str) -> int | None:
    m = _NUM_RE.search(text or "")
    return None if m is None else max(0, min(100, int(m.group())))


def _onoff(v: bool) -> str:
    return "켜짐" if v else "꺼짐"


def _pct(s: dict, key: str, default: float) -> int:
    return round(float(s.get(key, default)) * 100)


_KIND_NAMES = (("duck", "이모지"), ("sticker", "스티커"), ("gif", "GIF"), ("line", "한마디"), ("eom", "엄"))


def unprompted_mix(s: dict) -> str:
    """The 자발적 발언 row: how its posts split, as the real chance of each (the shares are relative)."""
    w = kind_weights(s)
    total = sum(w.values())
    if total <= 0:
        return "비율이 모두 0%라 아무것도 안 함"
    return " · ".join(f"{name} {round(w[k] / total * 100)}%" for k, name in _KIND_NAMES)


# (apply_changes keyword, settings key, default, title, how the row reads given the settings)
SWITCHES = (
    ("gif", "gif_enabled", True, "GIF", lambda s: f"확률 {_pct(s, 'gif_probability', 0.15)}% · GIF에 GIF로 답 {_pct(s, 'gif_reply_probability', 0.85)}%"),
    ("reaction", "reaction_enabled", True, "이모지 반응", lambda s: f"호출 시 {_pct(s, 'reaction_probability', 0.15)}% · 호출 없을 때 {_pct(s, 'ambient_reaction_probability', 0.05)}%"),
    ("emoji", "emoji_enabled", True, "답장에 이모지", lambda s: "답장에 🦆 같은 이모지를 씀"),
    ("sticker", "sticker_enabled", True, "스티커", lambda s: f"확률 {_pct(s, 'sticker_probability', 0.15)}% · 스티커에 스티커로 답 {_pct(s, 'sticker_reply_probability', 0.5)}%"),
    ("unprompted", "unprompted_enabled", True, "자발적 발언", lambda s: f"봇이 심심할 때 가끔 아무 말이나 함 · {unprompted_mix(s)}"),
    ("er_watch", "er_watch_enabled", True, "게임 결과 알림", lambda s: "친구가 이터널 리턴 판을 끝내면 연승·연패·눈에 띄는 판을 카드와 함께 먼저 말함"),
    ("fact_learning", "fact_learning_enabled", True, "사실 학습", lambda s: "몇 시간마다 대화를 읽고 이야기를 기억/학습"),
    ("meme_learning", "meme_learning_enabled", False, "밈 학습", lambda s: "매일 인터넷 밈을 훑고 기억/학습"),
    ("stats", "stats_enabled", True, "전적 검색", lambda s: "친구가 물어보면 게임 전적을 찾아서 카드로 보여줌"),
)


# a Discord modal holds at most 5 inputs, so the probabilities are split over two modals (two buttons)
PERCENT_FIELDS = (("gif_percent", "gif_probability", 0.15, "GIF 확률 (0~100)"),
                  ("reaction_percent", "reaction_probability", 0.15, "이모지 반응 확률: 호출 시 (0~100)"),
                  ("ambient_reaction_percent", "ambient_reaction_probability", 0.05, "이모지 반응 확률: 호출 없을 때 (0~100)"),
                  ("sticker_percent", "sticker_probability", 0.15, "스티커 확률 (0~100)"))
REPLY_PERCENT_FIELDS = (("gif_reply_percent", "gif_reply_probability", 0.85, "GIF에 GIF로 답할 확률 (0~100)"),
                        ("sticker_reply_percent", "sticker_reply_probability", 0.5, "스티커에 스티커로 답할 확률 (0~100)"))
# what an unprompted post is: relative shares, so they need not add up to 100 (each one's real chance shows on the card)
UNPROMPTED_PERCENT_FIELDS = tuple((f"unprompted_{name}_percent", KIND_SETTINGS[kind], KIND_WEIGHTS[kind], label) for name, kind, label in (
    ("emoji", "duck", "이모지 (물음표 이렘·🦆) 비율 (0~100)"),
    ("sticker", "sticker", "스티커 비율 (0~100)"),
    ("gif", "gif", "GIF 비율 (0~100)"),
    ("line", "line", "상황 보고 한마디 비율 (0~100)"),
    ("eom", "eom", "엄·엄준 같은 짧은 밈 비율 (0~100)")))


class PercentModal(discord.ui.Modal, title="확률 바꾸기"):
    def __init__(self, settings: dict, save: Save, ctx=None, fields=PERCENT_FIELDS, title: str | None = None):
        super().__init__(**({"title": title} if title else {}))
        self._settings, self._save, self._ctx = settings, save, ctx
        self._inputs: dict[str, discord.ui.TextInput] = {}
        for kw, key, default, label in fields:
            box = discord.ui.TextInput(label=label, default=str(_pct(settings, key, default)), max_length=3, required=False)
            self._inputs[kw] = box
            self.add_item(box)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        new = apply_changes(_current(self._ctx, self._settings), **{kw: parse_percent(box.value) for kw, box in self._inputs.items()})
        await self._save(new)
        await interaction.response.edit_message(view=SettingsView(new, self._save, self._ctx))


class SettingsView(discord.ui.LayoutView):
    """AI 설정."""

    def __init__(self, settings: dict, save: Save, ctx=None):
        super().__init__(timeout=300)
        self._settings, self._save, self._ctx = settings, save, ctx
        paused = bool(settings.get("paused"))
        box = discord.ui.Container(accent_colour=discord.Colour(0xE03131 if paused else 0xF5C518))
        box.add_item(discord.ui.TextDisplay("## AI 설정\n" + ("🔴 **중지됨** (모든 기능 정지)" if paused else "🟢 **작동 중**")))
        box.add_item(discord.ui.Separator())
        for kw, key, default, title, detail in SWITCHES:
            on = bool(settings.get(key, default))
            btn = discord.ui.Button(label=_onoff(on), style=discord.ButtonStyle.success if on else discord.ButtonStyle.secondary)
            btn.callback = self._toggler(kw, key, default)
            box.add_item(discord.ui.Section(f"**{title}**\n-# {detail(settings)}", accessory=btn))
        box.add_item(discord.ui.Separator())
        self.percent_btn = discord.ui.Button(label="확률 바꾸기", emoji="🎲", style=discord.ButtonStyle.primary)
        self.percent_btn.callback = self._percent
        self.reply_percent_btn = discord.ui.Button(label="받아치기 확률", emoji="🔁", style=discord.ButtonStyle.primary)
        self.reply_percent_btn.callback = self._reply_percent
        self.unprompted_percent_btn = discord.ui.Button(label="자발적 발언 비율", emoji="💬", style=discord.ButtonStyle.primary)
        self.unprompted_percent_btn.callback = self._unprompted_percent
        self.pause_btn = discord.ui.Button(label="윤수봇 재개" if paused else "윤수봇 중지", emoji="▶️" if paused else "⏹️",
                                           style=discord.ButtonStyle.success if paused else discord.ButtonStyle.danger)  # danger = red
        self.pause_btn.callback = self._pause
        back = discord.ui.Button(label="뒤로", emoji="⬅️", style=discord.ButtonStyle.secondary)
        back.callback = _go_home(settings, save, ctx)
        box.add_item(discord.ui.ActionRow(self.percent_btn, self.reply_percent_btn, self.unprompted_percent_btn, self.pause_btn, back))
        self.add_item(box)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if is_admin(interaction.user.id):
            return True
        await interaction.response.send_message("이 설정은 관리자만 쓸 수 있음", ephemeral=True)
        return False

    async def _apply(self, interaction: discord.Interaction, **change) -> None:
        new = apply_changes(_current(self._ctx, self._settings), **change)
        await self._save(new)
        await interaction.response.edit_message(view=SettingsView(new, self._save, self._ctx))

    def _toggler(self, kw: str, key: str, default: bool):
        async def callback(interaction: discord.Interaction) -> None:
            await self._apply(interaction, **{kw: not _current(self._ctx, self._settings).get(key, default)})
        return callback

    async def _percent(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(PercentModal(_current(self._ctx, self._settings), self._save, self._ctx))

    async def _reply_percent(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(PercentModal(_current(self._ctx, self._settings), self._save, self._ctx,
                                                           fields=REPLY_PERCENT_FIELDS, title="받아치기 확률"))

    async def _unprompted_percent(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(PercentModal(_current(self._ctx, self._settings), self._save, self._ctx,
                                                           fields=UNPROMPTED_PERCENT_FIELDS, title="자발적 발언 비율 (합이 100이 아니면 비율대로)"))

    async def _pause(self, interaction: discord.Interaction) -> None:
        await self._apply(interaction, paused=not _current(self._ctx, self._settings).get("paused", False))


_LINK_RE = re.compile(r"discord(?:app)?\.com/channels/(?:\d+|@me)/(\d+)/(\d+)")


def parse_message_ref(text: str) -> tuple[int | None, int] | None:
    """(channel id or None, message id) from a message link or a bare id, else None."""
    text = (text or "").strip()
    m = _LINK_RE.search(text)
    if m:
        return int(m.group(1)), int(m.group(2))
    return (None, int(text)) if re.fullmatch(r"\d{15,25}", text) else None


class BotMessageModal(discord.ui.Modal, title="봇 메시지 삭제"):
    def __init__(self, ctx):
        super().__init__()
        self._ctx = ctx
        self.ref = discord.ui.TextInput(label="삭제할 메시지 ID 또는 링크", placeholder="다른 채널이면 메시지 링크를 붙여넣으세요", max_length=200)
        self.add_item(self.ref)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        if not is_admin(interaction.user.id):
            await interaction.response.send_message("이 설정은 관리자만 쓸 수 있음", ephemeral=True)
            return
        ref = parse_message_ref(self.ref.value)
        if ref is None:
            await interaction.response.send_message("⚠️ 올바른 메시지 ID나 링크가 아님", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)  # a bare id may make the bot look through every channel
        await interaction.followup.send(await self._ctx.delete_bot_message(ref, interaction.guild, interaction.channel), ephemeral=True)


def _go_home(settings: dict, save: Save, ctx):
    async def callback(interaction: discord.Interaction) -> None:
        await interaction.response.edit_message(view=SettingsHome(_current(ctx, settings), save, ctx))
    return callback


def _rel(t: float) -> str:
    return f"<t:{int(t)}:R>"  # Discord draws it as "3분 전" and keeps it current


def source_line(name: str, st: dict | None) -> str:
    """One line of "출처별 마지막 확인", as in 길드봇/아케이드봇: ✅ last good read, ⚠️ failures in a row, ⏳ not checked yet."""
    if st and st.get("fails"):
        return f"⚠️ **{name}** — 연속 {st['fails']}회 실패" + (f" (마지막 성공 {_rel(st['ok'])})" if st.get("ok") else "")
    if st and st.get("ok"):
        return f"✅ **{name}** — {_rel(st['ok'])}"
    return f"⏳ **{name}** — 아직 확인 전"


class _AdminView(discord.ui.LayoutView):
    used = False            # something on it was pressed

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if is_admin(interaction.user.id):
            self.used = True
            return True
        await interaction.response.send_message("이 설정은 관리자만 쓸 수 있음", ephemeral=True)
        return False


class SettingsHome(_AdminView):
    """The first card: AI 설정, 소식 설정, 등록 현황 and API 키, each with its button at the right."""

    def __init__(self, settings: dict, save: Save, ctx=None):
        super().__init__(timeout=300)
        paused = bool(settings.get("paused"))
        box = discord.ui.Container(accent_colour=discord.Colour(0xE03131 if paused else 0xF5C518))
        box.add_item(discord.ui.TextDisplay("## 윤수봇 설정\n" + ("🔴 **중지됨** (모든 기능 정지)" if paused else "🟢 **작동 중**") + "\n" + version.line()))
        box.add_item(discord.ui.Separator())
        ai = discord.ui.Button(label="열기", emoji="📂", style=discord.ButtonStyle.primary)
        ai.callback = self._open(lambda: SettingsView(_current(ctx, settings), save, ctx))
        box.add_item(discord.ui.Section("**AI 설정**\n-# GIF · 이모지 · 스티커 · 자발적 발언 · 학습 · 확률 · 중지", accessory=ai))
        off = len(settings.get("news_off") or [])
        news = discord.ui.Button(label="열기", emoji="📂", style=discord.ButtonStyle.primary)
        news.callback = self._open(lambda: NewsView(_current(ctx, settings), save, ctx))
        state = "⏸️ 전체 일시정지" if settings.get("news_paused") else "▶️ 작동 중" + (f" · {off}개 꺼짐" if off else "")
        box.add_item(discord.ui.Section(f"**소식 설정**\n-# 패치노트 · 점검 · 쿠폰 알림 — {state}", accessory=news))
        roster = discord.ui.Button(label="열기", emoji="📂", style=discord.ButtonStyle.primary)
        roster.callback = _open_roster(settings, save, ctx)
        box.add_item(discord.ui.Section("**등록 현황**\n-# 누가 어떤 게임에 어떤 계정으로 등록됐는지 · txt로 받기", accessory=roster))
        keys = discord.ui.Button(label="열기", emoji="📂", style=discord.ButtonStyle.primary)
        keys.callback = _open_keys(settings, save, ctx)
        box.add_item(discord.ui.Section("**API 키**\n-# 롤 · 메이플 · 스팀 · 발로란트 전적용 키가 되는지 보고 새로 넣기", accessory=keys))
        box.add_item(discord.ui.Separator())
        wipe = discord.ui.Button(label="삭제", emoji="🗑️", style=discord.ButtonStyle.secondary)
        wipe.callback = self._wipe(ctx)
        box.add_item(discord.ui.Section("**봇 메시지 삭제**\n-# 메시지 ID나 링크로 봇이 보낸 메시지를 지움", accessory=wipe))
        self.add_item(box)

    @staticmethod
    def _wipe(ctx):
        async def callback(interaction: discord.Interaction) -> None:
            await interaction.response.send_modal(BotMessageModal(ctx))
        return callback

    @staticmethod
    def _open(make):
        async def callback(interaction: discord.Interaction) -> None:
            await interaction.response.edit_message(view=make())
        return callback


ROSTER_CHARS = 3000   # on one page (Discord allows 4000 in one message)


def roster_pages(people: dict, games: dict, limit: int = ROSTER_CHARS) -> list[list[str]]:
    """Every game with who is registered and who is not yet, as the blocks of each page. A game too long for one page goes on in the next."""
    esc = discord.utils.escape_markdown
    blocks: list[str] = []
    for label, rows, missing in account_list.sections(people, games):
        title = f"### {label} · {len(rows)}명"
        block = title
        for line in [*(f"**{esc(name)}** {esc(accounts)}" for name, accounts in rows), *([f"-# 아직 없음: {esc(', '.join(missing))}"] if missing else [])]:
            line = line[:limit // 2]
            if len(block) + 1 + len(line) > limit:
                blocks.append(block)
                block = f"{title} (이어서)"
            block += "\n" + line
        blocks.append(block)
    pages: list[list[str]] = [[]]
    for block in blocks:
        if pages[-1] and sum(map(len, pages[-1])) + len(block) > limit:
            pages.append([])
        pages[-1].append(block)
    return pages


def _open_roster(settings: dict, save: Save, ctx, page: int = 0):
    """Reads the files anew every time: somebody may just have been registered. Then it is seen who has more MapleStory characters than are on
    file, and if so drawn again, unless the admin has moved on."""
    async def draw() -> RosterView:
        return RosterView(_current(ctx, settings), save, ctx, await asyncio.to_thread(account_list.collect, ctx.cfg.persona_dir), page)

    async def callback(interaction: discord.Interaction) -> None:
        view = await draw()
        await interaction.response.edit_message(view=view)
        if await maplepick.find_all(ctx) and not view.used:
            await interaction.edit_original_response(view=await draw())
    return callback


class RosterView(_AdminView):
    """등록 현황: every game with everyone's account, page by page, or all of it as a text file. Only the admin who opened it sees it."""

    def __init__(self, settings: dict, save: Save, ctx, found: tuple[dict, dict], page: int = 0):
        super().__init__(timeout=300)
        self._found = found
        pages = roster_pages(*found)
        page = max(0, min(page, len(pages) - 1))
        box = discord.ui.Container(accent_colour=discord.Colour(0x4DABF7))
        box.add_item(discord.ui.TextDisplay(f"## 등록 현황\n-# 명단 {len(found[0])}명"))
        for block in pages[page]:
            box.add_item(discord.ui.Separator())
            box.add_item(discord.ui.TextDisplay(block))
        box.add_item(discord.ui.Separator())
        if len(pages) > 1:
            prev = discord.ui.Button(label="이전", emoji="◀️", style=discord.ButtonStyle.primary, disabled=page == 0)
            prev.callback = _open_roster(settings, save, ctx, page - 1)
            here = discord.ui.Button(label=f"{page + 1} / {len(pages)}", style=discord.ButtonStyle.secondary, disabled=True)
            nxt = discord.ui.Button(label="다음", emoji="▶️", style=discord.ButtonStyle.primary, disabled=page >= len(pages) - 1)
            nxt.callback = _open_roster(settings, save, ctx, page + 1)
            box.add_item(discord.ui.ActionRow(prev, here, nxt))
        back = discord.ui.Button(label="뒤로", emoji="⬅️", style=discord.ButtonStyle.secondary)
        back.callback = _go_home(settings, save, ctx)
        refresh = discord.ui.Button(label="새로고침", emoji="🔄", style=discord.ButtonStyle.secondary)
        refresh.callback = _open_roster(settings, save, ctx, page)
        edit = discord.ui.Button(label="수정", emoji="✏️", style=discord.ButtonStyle.primary)
        edit.callback = _open_people(settings, save, ctx)
        txt = discord.ui.Button(label="txt로 받기", emoji="📄", style=discord.ButtonStyle.success)
        txt.callback = self._send_text
        box.add_item(discord.ui.ActionRow(back, refresh, edit, txt))
        self.add_item(box)

    async def _send_text(self, interaction: discord.Interaction) -> None:
        said = account_list.text(*self._found).replace("\n", "\r\n").encode("utf-8-sig")   # (so that Notepad reads it right)
        await interaction.response.send_message(file=discord.File(io.BytesIO(said), filename="등록현황.txt"), ephemeral=True)


def _open_people(settings: dict, save: Save, ctx):
    async def callback(interaction: discord.Interaction) -> None:
        await interaction.response.edit_message(view=PeopleView(_current(ctx, settings), save, ctx, roster_mod.everyone(ctx)))
    return callback


class PeopleView(_AdminView):
    """등록 현황 > 수정: whose accounts or name."""

    def __init__(self, settings: dict, save: Save, ctx, people: list[tuple[int, str]], note: str = ""):
        super().__init__(timeout=300)
        self._settings, self._save, self._ctx = settings, save, ctx
        box = discord.ui.Container(accent_colour=discord.Colour(0x4DABF7))
        box.add_item(discord.ui.TextDisplay("## 누구 걸 고칠까요?\n-# " + (note or "사람을 고르면 게임별 닉과 이름을 고칠 수 있음")))
        for i in range(0, min(len(people), 100), 25):           # Discord allows 25 in one menu
            part = people[i:i + 25]
            menu = discord.ui.Select(placeholder="사람 고르기" if len(people) <= 25 else f"{part[0][1]} ~ {part[-1][1]}"[:150], options=[
                discord.SelectOption(label=name[:100], value=str(pid), description=self._games(pid, name)) for pid, name in part])
            menu.callback = self._pick(menu)
            box.add_item(discord.ui.ActionRow(menu))
        back = discord.ui.Button(label="뒤로", emoji="⬅️", style=discord.ButtonStyle.secondary)
        back.callback = _open_roster(settings, save, ctx)
        box.add_item(discord.ui.ActionRow(back))
        self.add_item(box)

    def _games(self, pid: int, name: str) -> str:
        have = roster_mod.on_file(self._ctx, (pid, name))
        return " · ".join(label for _, label, fields in roster_mod.ROWS if any(key in have for key, _, _ in fields))[:100] or "아직 없음"

    def _pick(self, menu):
        async def callback(interaction: discord.Interaction) -> None:
            who = roster_mod.find(self._ctx, menu.values[0])
            view = (PersonView(self._settings, self._save, self._ctx, who) if who else
                    PeopleView(self._settings, self._save, self._ctx, roster_mod.everyone(self._ctx), "그 사이 명단에서 빠진 사람임"))
            await interaction.response.edit_message(view=view)
        return callback


class PersonView(_AdminView):
    """One person: the name and a row for every game, each with its button."""

    def __init__(self, settings: dict, save: Save, ctx, who: tuple[int, str], note: str = ""):
        super().__init__(timeout=300)
        self._settings, self._save, self._ctx, self._who = settings, save, ctx, who
        esc = discord.utils.escape_markdown
        have = roster_mod.on_file(ctx, who)
        box = discord.ui.Container(accent_colour=discord.Colour(0x4DABF7))
        named = discord.ui.Button(label="이름 바꾸기", emoji="✏️", style=discord.ButtonStyle.secondary)
        named.callback = self._ask(RenameModal)
        box.add_item(discord.ui.Section(f"## {esc(who[1])}\n{note or '-# 고칠 게임의 수정을 누르기'}", accessory=named))
        box.add_item(discord.ui.Separator())
        for row in roster_mod.ROWS:
            said = esc(roster_mod.said(row, have))
            btn = discord.ui.Button(label="수정" if said else "추가", style=discord.ButtonStyle.primary if said else discord.ButtonStyle.secondary)
            btn.callback = self._ask(AccountModal, row, have)
            box.add_item(discord.ui.Section(f"**{row[1]}**\n{said or '-# 아직 없음'}", accessory=btn))
        box.add_item(discord.ui.Separator())
        other = discord.ui.Button(label="다른 사람", emoji="👥", style=discord.ButtonStyle.secondary)
        other.callback = _open_people(settings, save, ctx)
        back = discord.ui.Button(label="등록 현황", emoji="⬅️", style=discord.ButtonStyle.secondary)
        back.callback = _open_roster(settings, save, ctx)
        box.add_item(discord.ui.ActionRow(back, other))
        self.add_item(box)

    def _ask(self, modal, *args):
        async def callback(interaction: discord.Interaction) -> None:
            await interaction.response.send_modal(modal(self, *args))
        return callback

    async def changed(self, interaction: discord.Interaction, who: tuple[int, str], wrong: str, done: str) -> None:
        """Draw the card again: with what is wrong, or with what was done."""
        note = f"⚠️ {wrong}. 바뀐 건 없음" if wrong else f"✅ {done}"
        log.info("roster: %s, %s: %s", interaction.user, who, wrong or done)
        await interaction.edit_original_response(view=PersonView(_current(self._ctx, self._settings), self._save, self._ctx, who, note))


class AccountModal(discord.ui.Modal):
    """The accounts of one game, as they are on file."""

    def __init__(self, card: PersonView, row: tuple, have: dict[str, str]):
        super().__init__(title=f"{card._who[1]} · {row[1]}"[:45])
        self._card, self._row, self._have = card, row, have
        self._inputs = {}
        for key, label, example in row[2]:
            box = discord.ui.TextInput(label=f"{label} · 비우면 지움"[:45], default=have.get(key) or None, placeholder=example, max_length=400, required=False)
            self._inputs[key] = box
            self.add_item(box)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        if not is_admin(interaction.user.id):
            return
        await interaction.response.defer()           # looking a nickname up can take longer than 3 seconds
        typed = {key: box.value for key, box in self._inputs.items() if (box.value or "").strip() != self._have.get(key, "")}
        wrong = await roster_mod.save(self._card._ctx, self._card._who, typed)
        await self._card.changed(interaction, self._card._who, wrong, f"{self._row[1]} 저장함" if typed else "그대로 둠")


class RenameModal(discord.ui.Modal, title="이름 바꾸기"):
    def __init__(self, card: PersonView):
        super().__init__()
        self._card = card
        self._name = discord.ui.TextInput(label="이름", default=card._who[1][:16], max_length=16)
        self.add_item(self._name)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        if not is_admin(interaction.user.id):
            return
        await interaction.response.defer()
        wrong, who = roster_mod.rename(self._card._ctx, self._card._who, self._name.value)
        await self._card.changed(interaction, who, wrong, "이름 바꿈")


KEY_STATES = {"": "➖ 키 없음", "asking": "⏳ 확인 중", "ok": "✅ 작동 중", "denied": "❌ 거절됨 · 새 키가 필요함",
              "rate": "⚠️ 조회 한도를 다 써서 잠깐 막힘", "unavailable": "⚠️ 지금은 확인이 안 됨"}


def _put_note(label: str, state: str) -> str:
    """What became of a key somebody typed in."""
    if state == "ok":
        return f"✅ {label} 키 저장함. 지금부터 바로 씀"
    why = {"denied": f"{label}에서 이 키를 거절함", "rate": f"{label} 조회 한도가 차서 확인을 못 함. 잠시 뒤에 다시 넣기", "malformed": "키처럼 안 생김",
           "unsaved": "키는 맞는데 서버 파일에 저장을 못 함"}.get(state, f"{label} 응답이 없어서 확인을 못 함. 잠시 뒤에 다시 넣기")
    return f"⚠️ {why}. 바뀐 건 없음"


async def _show_keys(interaction: discord.Interaction, settings: dict, save: Save, ctx, states: dict[str, str] | None = None, note: str = "") -> None:
    """Draw the keys with what is known, ask the services about the others and draw them again, unless the admin has moved on."""
    states = dict(states or {})
    view = KeysView(settings, save, ctx, states, note)
    await interaction.edit_original_response(view=view)
    open_ones = [(key, value) for key in apikeys.KEYS if (value := apikeys.on_file(ctx, key)) and key.field not in states]
    if not open_ones:
        return
    found = await asyncio.gather(*(asyncio.to_thread(apikeys.check, key, value) for key, value in open_ones))
    if not view.used:
        states.update((key.field, state) for (key, _), state in zip(open_ones, found))
        await interaction.edit_original_response(view=KeysView(settings, save, ctx, states, note))


def _open_keys(settings: dict, save: Save, ctx):
    async def callback(interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        await _show_keys(interaction, _current(ctx, settings), save, ctx)
    return callback


class KeysView(_AdminView):
    """API 키: whether each key works, with a button to type in a new one. The keys themselves are never on it."""

    def __init__(self, settings: dict, save: Save, ctx, states: dict[str, str] | None = None, note: str = ""):
        super().__init__(timeout=300)
        self._settings, self._save, self._ctx, self._states = settings, save, ctx, states or {}
        box = discord.ui.Container(accent_colour=discord.Colour(0x4DABF7))
        box.add_item(discord.ui.TextDisplay(f"## API 키\n{note or '-# 넣은 키는 서버에만 저장되고 다시 보여주지 않음. 채팅에는 올리지 말 것'}"))
        box.add_item(discord.ui.Separator())
        for key in apikeys.KEYS:
            have = bool(apikeys.on_file(ctx, key))
            btn = discord.ui.Button(label="바꾸기" if have else "넣기", emoji="🔑", style=discord.ButtonStyle.primary if have else discord.ButtonStyle.secondary)
            btn.callback = self._ask(key)
            state = KEY_STATES[self._states.get(key.field, "asking") if have else ""]
            box.add_item(discord.ui.Section(f"**{key.label}**\n-# {key.what} · [발급받는 곳]({key.page})\n{state}", accessory=btn))
        box.add_item(discord.ui.Separator())
        back = discord.ui.Button(label="뒤로", emoji="⬅️", style=discord.ButtonStyle.secondary)
        back.callback = _go_home(settings, save, ctx)
        refresh = discord.ui.Button(label="새로고침", emoji="🔄", style=discord.ButtonStyle.secondary)
        refresh.callback = _open_keys(settings, save, ctx)
        box.add_item(discord.ui.ActionRow(back, refresh))
        self.add_item(box)

    def _ask(self, key: apikeys.Key):
        async def callback(interaction: discord.Interaction) -> None:
            self.used = False                       # a form over the card is no moving on: it may be closed again
            await interaction.response.send_modal(KeyModal(self, key))
        return callback

    async def put(self, interaction: discord.Interaction, key: apikeys.Key, typed: str) -> None:
        self.used = True
        state = await asyncio.to_thread(apikeys.put, self._ctx, key, typed, who=interaction.user)
        states = {**self._states, key.field: "ok"} if state == "ok" else self._states
        await _show_keys(interaction, _current(self._ctx, self._settings), self._save, self._ctx, states, _put_note(key.label, state))


class KeyModal(discord.ui.Modal):
    def __init__(self, card: KeysView, key: apikeys.Key):
        super().__init__(title=f"{key.label} API 키")
        self._card, self._key = card, key
        self._inputs = {"key": discord.ui.TextInput(label="새 키 붙여넣기", placeholder=key.example, max_length=200)}
        self.add_item(self._inputs["key"])

    async def on_submit(self, interaction: discord.Interaction) -> None:
        if not is_admin(interaction.user.id):
            return
        await interaction.response.defer()           # the service is asked first, which can take longer than 3 seconds
        await self._card.put(interaction, self._key, self._inputs["key"].value or "")


NEWS_PER_PAGE = 7  # Discord allows 40 components in one message: a game row costs three, so seven rows per page


def _status_text(st: dict | None) -> str:
    """The short last-check note shown under a game's name: ✅ last good read, ⚠️ failures in a row, ⏳ not checked yet."""
    if st and st.get("fails"):
        return f"⚠️ 연속 {st['fails']}회 실패"
    if st and st.get("ok"):
        return f"✅ {_rel(st['ok'])}"
    return "⏳ 확인 전"


class NewsView(_AdminView):
    """소식 설정: pause every notice, switch single games on and off (their last check shown), refresh, delete a wrong post.
    The games are listed seven to a page."""

    def __init__(self, settings: dict, save: Save, ctx=None, page: int = 0):
        super().__init__(timeout=300)
        self._settings, self._save, self._ctx = settings, save, ctx
        pages = (len(NEWS_GAMES) + NEWS_PER_PAGE - 1) // NEWS_PER_PAGE
        self._page = max(0, min(page, pages - 1))
        status = getattr(ctx, "news_status", {}) or {}
        paused = bool(settings.get("news_paused"))
        off = set(settings.get("news_off") or [])
        box = discord.ui.Container(accent_colour=discord.Colour(0xED4245 if paused else 0x57F287))
        box.add_item(discord.ui.TextDisplay("## 소식 설정"))
        pause = discord.ui.Button(label="재개" if paused else "일시정지", emoji="▶️" if paused else "⏸️",
                                  style=discord.ButtonStyle.success if paused else discord.ButtonStyle.danger)
        pause.callback = self._apply_with(news_paused=not paused)
        box.add_item(discord.ui.Section(
            "**소식 알림**\n" + ("⏸️ 일시정지 중 (그 사이 올라온 소식은 알리지 않고 넘김)" if paused else "▶️ 작동 중"), accessory=pause))
        box.add_item(discord.ui.Separator())
        start = self._page * NEWS_PER_PAGE
        for key, name, what in NEWS_GAMES[start:start + NEWS_PER_PAGE]:
            on = key not in off
            btn = discord.ui.Button(label=_onoff(on), style=discord.ButtonStyle.success if on else discord.ButtonStyle.secondary)
            btn.callback = self._apply_with(news_toggle=key)
            box.add_item(discord.ui.Section(f"**{name}**\n-# {what} ·{_status_text(status.get(key))}", accessory=btn))
        box.add_item(discord.ui.Separator())
        back = discord.ui.Button(label="뒤로", emoji="⬅️", style=discord.ButtonStyle.secondary)
        back.callback = _go_home(settings, save, ctx)
        refresh = discord.ui.Button(label="새로고침", emoji="🔄", style=discord.ButtonStyle.secondary)
        refresh.callback = self._apply_with()
        delete = discord.ui.Button(label="소식 삭제", emoji="🗑️", style=discord.ButtonStyle.secondary)
        delete.callback = self._delete
        if pages > 1:  # first row: previous / page / next; second row: back, refresh, delete
            prev = discord.ui.Button(label="이전", emoji="◀️", style=discord.ButtonStyle.primary, disabled=self._page == 0)
            prev.callback = self._go_page(self._page - 1)
            here = discord.ui.Button(label=f"{self._page + 1} / {pages}", style=discord.ButtonStyle.secondary, disabled=True)
            nxt = discord.ui.Button(label="다음", emoji="▶️", style=discord.ButtonStyle.primary, disabled=self._page >= pages - 1)
            nxt.callback = self._go_page(self._page + 1)
            box.add_item(discord.ui.ActionRow(prev, here, nxt))
        box.add_item(discord.ui.ActionRow(back, refresh, delete))
        self.add_item(box)

    def _go_page(self, page: int):
        async def callback(interaction: discord.Interaction) -> None:
            await interaction.response.edit_message(view=NewsView(_current(self._ctx, self._settings), self._save, self._ctx, page))
        return callback

    def _apply_with(self, **change):
        async def callback(interaction: discord.Interaction) -> None:
            new = apply_changes(_current(self._ctx, self._settings), **change) if change else _current(self._ctx, self._settings)
            if change:
                await self._save(new)
            await interaction.response.edit_message(view=NewsView(new, self._save, self._ctx, self._page))
        return callback

    async def _delete(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()  # reading the channel history can take longer than 3 seconds
        posts = await self._ctx.recent_news() if self._ctx is not None else []
        await interaction.edit_original_response(view=DeleteView(_current(self._ctx, self._settings), self._save, self._ctx, posts))


class DeleteView(_AdminView):
    """Pick one of the bot's last notice cards, confirm, delete it from the channel."""

    def __init__(self, settings: dict, save: Save, ctx, posts: list, picked: tuple | None = None, note: str = ""):
        super().__init__(timeout=300)
        self._settings, self._save, self._ctx, self._posts = settings, save, ctx, posts
        box = discord.ui.Container(accent_colour=discord.Colour(0xED4245))
        box.add_item(discord.ui.TextDisplay("## 소식 삭제\n" + (note or ("지울 소식을 고르세요. (봇이 올린 최근 소식 10개)" if posts else "지울 수 있는 최근 소식이 없음"))))
        back = discord.ui.Button(label="뒤로", emoji="⬅️", style=discord.ButtonStyle.secondary)
        back.callback = self._back
        if picked is not None:
            box.add_item(discord.ui.TextDisplay(f"이 소식을 지울까요? 되돌릴 수 없음\n**{picked[2][:200]}**"))
            yes = discord.ui.Button(label="지우기", emoji="🗑️", style=discord.ButtonStyle.danger)
            yes.callback = self._confirm(picked)
            box.add_item(discord.ui.ActionRow(yes, back))
        else:
            if posts:
                menu = discord.ui.Select(placeholder="최근 올라온 소식", options=[
                    discord.SelectOption(label=label[:100], value=str(i)) for i, (_, _, label) in enumerate(posts)])
                menu.callback = self._pick(menu)
                box.add_item(discord.ui.ActionRow(menu))
            box.add_item(discord.ui.ActionRow(back))
        self.add_item(box)

    async def _back(self, interaction: discord.Interaction) -> None:
        await interaction.response.edit_message(view=NewsView(_current(self._ctx, self._settings), self._save, self._ctx))

    def _pick(self, menu):
        async def callback(interaction: discord.Interaction) -> None:
            picked = self._posts[int(menu.values[0])]
            await interaction.response.edit_message(view=DeleteView(_current(self._ctx, self._settings), self._save, self._ctx, self._posts, picked=picked))
        return callback

    def _confirm(self, picked):
        async def callback(interaction: discord.Interaction) -> None:
            await interaction.response.defer()
            ok = await self._ctx.delete_news(picked[0], picked[1])
            rest = [p for p in self._posts if p[1] != picked[1]] if ok else self._posts
            await interaction.edit_original_response(view=DeleteView(
                _current(self._ctx, self._settings), self._save, self._ctx, rest, note="지웠음" if ok else "못 지웠음 (이미 지워졌거나 권한이 없음)"))
        return callback
