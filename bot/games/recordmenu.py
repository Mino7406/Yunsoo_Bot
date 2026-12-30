""""전적 보여줘" with no game named: a card to pick from instead of a question back. One row for each game the person has an account
on file for (the nickname, and a button that shows it), then two lists: the games still unknown, to add one, and the other friends.
Only the one who asked can press it, and it goes away once the record is posted. `bot` is the running bot (YunsooBot)."""
import asyncio
import logging
import re

import discord

from bot.er.intent import JEONJEOK, ErPlayer, ErRequest
from bot.games import card as card_mod, maplepick, steam
from bot.games.accounts import WARFRAME_KEYS, Teaching
from bot.names import HANGING, find as find_name, join_titles, plain_self
from bot.responder import Outcome

log = logging.getLogger(__name__)
COLOR = 0xF5C518                                 # the yellow of /설정
OPEN_S = 180                                     # untouched this long, the card is taken down
MAX_FRIENDS = 25                                 # what a Discord list holds

# game -> (its name, what announcements call it (for its logo), a plain emoji while there is no logo, what to type for an account)
GAMES = {
    "er": ("이터널 리턴", "이터널 리턴", "🏝️", "게임 안 닉네임 (#태그 없이)"),
    "lol": ("롤", "롤", "⚔️", "이름#태그 (예: Foo#KR1)"),
    "valorant": ("발로란트", "발로란트", "🎯", "이름#태그 (예: Foo#KR1)"),
    "overwatch": ("오버워치", "오버워치", "🛡️", "배틀태그 (예: Foo#1234)"),
    "maple": ("메이플", "메이플스토리", "🍁", "캐릭터 이름"),
    "warframe": ("워프레임", "워프레임", "🚀", "계정 코드 24자리"),
    "steam": ("스팀", "스팀", "🎮", "스팀 닉네임이나 프로필 링크"),
}
_CODE = re.compile(r"[0-9A-Fa-f]{24}")

# ------------------------------------------------------------------------------------------------------------ who is asked about
_VERB = re.compile(r"좀?(?:보여|알려|띄워|찾아|뽑아|꺼내|가져와|검색|조회|확인|까봐|봐줘|봐봐|보자|보고\s?싶|볼래|ㄱ)\S{0,8}")
_FILLER = re.compile(r"좀|한번|한\s?번|빨리|얼른|게임|메뉴|창|것|거|걸|을|를|이|도|나와|줘|주셈|윤수봇\S{0,1}|엄윤수\S{0,1}|야|저기|ㅇㅇ|[ㅋㅎㅠㅜ]+")
_MINE = re.compile(r"(?:내|제|나|저|나의|저의|본인)(?:꺼|거|것)?")
_REAL = re.compile(rf"(?:니|네|너|너의|본체)(?:꺼|거|것|의)?|(?:진짜|본체|우)?윤수{HANGING}")
_NOT_ASKING = re.compile(r"수\s?있|가능|할까|말고|왜|하지\s?마|않|못|안\s")


def parse_ask(text: str, speaker: tuple[int, str], roster: dict[str, int], names: dict[int, str], real: tuple[int, str] | None = None,
              addressed: bool = False) -> tuple[int, str] | None:
    """Whose records "전적 보여줘" wants: the speaker's, a friend's ("가람이 전적 보여줘") or the real 윤수's ("니 전적"). None as soon as
    anything else is said (a game, a day, a nickname): those have their own answers. Just "전적" is enough when said to the bot."""
    if not re.search(JEONJEOK, text) or len(text) > 40 or _NOT_ASKING.search(text):
        return None
    text = plain_self(text)
    who, asked = None, addressed or bool(re.search(r"(?<!\S)(?:내|나)(?!\S)", text)) and not re.search(r"[ㅋㅎㅠㅜ]", text)      # "내 전적"
    for word in re.split(r"[\s,.!~?;]+", join_titles(re.sub(rf"(?:{JEONJEOK})(?:을|를|이|도)?(?![가-힣]*적)", " ", text), roster)):
        if not word or _FILLER.fullmatch(word):
            continue
        if _VERB.fullmatch(word):
            asked = True
            continue
        name = find_name(word, roster)
        found = speaker if _MINE.fullmatch(word) else (roster[name], names.get(roster[name], name)) if name else real if _REAL.fullmatch(word) else None
        if found is None or who not in (None, found):
            return None
        who = found
    return (who or speaker) if asked else None


# ----------------------------------------------------------------------------------------------------------- what is on file
def on_file(bot, person: tuple[int, str]) -> dict[str, tuple[str, str]]:
    """game -> (what the row says, the account) for every game this person can be looked up in right now."""
    pid, name = person
    mine = bot.accounts.accounts(pid) if bot.accounts else {}
    out = {}
    er = bot.er_players.for_discord(pid) if bot.er_players and bot.er_service else None
    if er:
        out["er"] = (er.nicknames[0], er.nicknames[0])
    for game in ("lol", "valorant"):             # one Riot ID covers both
        account = mine.get(game) or mine.get("riot")
        if account:
            out[game] = (account, account)
    if mine.get("overwatch"):
        out["overwatch"] = (mine["overwatch"], mine["overwatch"])
    if mine.get("maple"):                        # one person has several characters
        out["maple"] = (", ".join(bot.accounts.characters(pid)), mine["maple"])
    codes = bot.accounts.ids(pid) if bot.accounts else {}
    key = next((k for k in WARFRAME_KEYS if k in codes), None)
    if key:
        out["warframe"] = ("계정 코드 외워둠", key)   # the code itself is not for everyone to read
    named = bot.steam_book.named(name)
    ref = mine.get("steam") or (named[0] if named else None)
    if ref:
        out["steam"] = ("프로필 외워둠" if ref.isdigit() else ref, ref)
    return out


def friends(bot) -> list[tuple[int, str]]:
    """Everyone with something on file, by name."""
    names = bot.known_people()[1]
    return sorted(((pid, name) for pid, name in names.items() if on_file(bot, (pid, name))), key=lambda p: p[1])


def logo(game: str) -> str:
    return card_mod.EMOJIS.get(GAMES[game][1]) or GAMES[game][2]


# --------------------------------------------------------------------------------------------------------------- the records
async def record(bot, person: tuple[int, str], game: str, account: str, line, history, channel_id: int) -> Outcome:
    """The same answer as asking for that game in words."""
    bot._card_facts, bot._acct_history = [], history
    if game == "er":
        player = bot.er_players.for_discord(person[0]) if bot.er_players else None
        if player is None or account not in player.nicknames:
            player = ErPlayer(person[0], person[1], [account])
        bot.note_er(channel_id, [player])
        return await bot._answer_er(history, (ErRequest("recent", [player]), line), channel_id)
    if game == "warframe":
        lines, files = await asyncio.to_thread(bot._wf_fetch, account, bot.accounts.ids(person[0])[account], "summary")
    else:
        lines, files = await bot._show_account(person[1], game, account)
    verdict = await bot._verdict(history, f"{person[1]}의 {GAMES[game][0]} 전적", files)
    return Outcome([*lines, *verdict], None, False, files=files)


async def _er_name(bot, typed: str) -> tuple[str | None, str]:
    """(the nickname as the game spells it, "") or (None, what is wrong)."""
    try:
        found = await asyncio.to_thread(bot.er_service.lookup_name, typed)
    except Exception as e:
        log.warning("could not check the nickname from the menu: %s", e)
        return None, "이리 서버가 지금 안 열림. 좀 이따 다시 해보셈"
    return (found, "") if found else (None, "이터널 리턴에 그런 닉 없음")


async def look_up(bot, person: tuple[int, str], game: str, typed: str, line, history, channel_id: int, keep: bool) -> tuple[Outcome | None, str]:
    """A nickname typed into the card: (its record, "") or (None, what is wrong). keep: remember it as this person's, but only once a
    record came out, so a typo is never remembered."""
    typed = typed.strip()
    if game == "er":
        found, problem = await _er_name(bot, typed)
        if found is None:
            return None, problem
        owner = bot.er_players.owner_of(found)
        if keep and owner is not None and owner.discord_id != person[0]:
            return None, f"{found} 은(는) {owner.name} 닉임"
        if keep and bot.registrar is not None:
            bot.registrar.register(bot.er_players, person[0], person[1], found)
        out = await record(bot, person if keep else (0, found), game, found, line, history, channel_id)
        return (out, "") if out.files else (None, "이리 전적을 못 가져옴. 좀 이따 다시 해보셈")
    if game == "warframe":
        code = _CODE.fullmatch(typed)
        if not code:
            return None, "워프 코드는 영어·숫자 24자리임. warframe.com 로그인하고 warframe.com/api/user-data 의 \"user_id\" 값만 복사하면 됨"
        bot._card_facts, bot._acct_history = [], history
        lines, files = await asyncio.to_thread(bot._wf_fetch, "warframe", typed, "summary")
        if not files:
            return None, lines[0]
        await asyncio.to_thread(bot.accounts.learn_id, person[0], person[1], "warframe", typed)
        return Outcome([*lines, *await bot._verdict(history, f"{person[1]}의 워프레임 프로필", files)], None, False, files=files), ""
    if game == "steam":
        hit = await asyncio.to_thread(bot.steam_book.by_nickname, typed, bot.cfg.steam_api_key, bot._steam_known())
        typed = hit[0] if hit else steam.clean_ref(typed)
    out = await record(bot, person if keep else (0, typed), game, typed, line, history, channel_id)
    if not out.files:
        return None, out.messages[0] if out.messages else "전적을 못 가져옴"
    if keep:
        await asyncio.to_thread(bot.accounts.learn, Teaching(person[0], person[1], game, typed))
    return out, ""


# ---------------------------------------------------------------------------------------------------------------- the card
class NickModal(discord.ui.Modal):
    """One nickname: of the game picked in the list (it is remembered), or of any game picked in here (it is not)."""

    def __init__(self, menu: "RecordMenu", game: str | None):
        super().__init__(title=f"{menu.person[1]} {GAMES[game][0]} 추가"[:45] if game else "닉으로 전적 찾기")
        self._menu, self._game = menu, game
        if game is None:
            self.pick = discord.ui.Select(placeholder="게임 고르기", options=[
                discord.SelectOption(label=GAMES[g][0], value=g, description=GAMES[g][3], emoji=logo(g)) for g in menu.games if g != "warframe"])
            self.add_item(discord.ui.Label(text="게임", component=self.pick))
        self.nick = discord.ui.TextInput(placeholder=GAMES[game][3] if game else "닉네임 (롤·발로·옵치는 #태그까지)", max_length=100)
        self.add_item(discord.ui.Label(text=GAMES[game][3].split(" (")[0] if game else "닉네임", component=self.nick))

    async def on_submit(self, interaction: discord.Interaction) -> None:
        game = self._game or self.pick.values[0]
        await self._menu.run(interaction, game, self._menu.person[1] if game == "warframe" else self.nick.value.strip(),      # (a code is private)
                             lambda m: look_up(m.bot, m.person, game, self.nick.value, m.line, m.history, m.channel.id, keep=self._game is not None))


class RecordMenu(discord.ui.LayoutView):
    def __init__(self, bot, person: tuple[int, str], line, history, channel):
        super().__init__(timeout=OPEN_S)
        self.bot, self.person, self.line, self.history, self.channel = bot, person, line, history, channel
        self.message: discord.Message | None = None
        self.games = [g for g in GAMES if g != "er" or (bot.er_players is not None and bot.er_service is not None)]
        self.draw()

    def draw(self, note: str = "") -> None:
        known = on_file(self.bot, self.person)
        self.clear_items()
        box = discord.ui.Container(accent_colour=discord.Colour(COLOR))
        box.add_item(discord.ui.TextDisplay(f"## {self.person[1]} 전적\n" + (
            f"⚠️ {note}" if note else "뭐 볼 거임" if known else "아직 아는 계정이 하나도 없음. 밑에서 게임 골라서 닉 알려주셈")))
        if known:
            box.add_item(discord.ui.Separator())
        for game in (g for g in self.games if g in known):
            show = discord.ui.Button(label="보기", style=discord.ButtonStyle.primary)
            show.callback = self._which if game == "maple" else self._show(game, known[game][1])
            box.add_item(discord.ui.Section(f"{logo(game)} **{GAMES[game][0]}**\n-# {discord.utils.escape_markdown(known[game][0])}", accessory=show))
        box.add_item(discord.ui.Separator())
        missing = [g for g in self.games if g not in known or g == "maple"]
        if missing:
            add = discord.ui.Select(placeholder=f"➕ {self.person[1]} 계정 추가", options=[
                discord.SelectOption(label="메이플 캐릭터 더 추가" if g in known else GAMES[g][0], value=g, description=GAMES[g][3], emoji=logo(g)) for g in missing])
            add.callback = self._add(add)
            box.add_item(discord.ui.ActionRow(add))
        others = [p for p in friends(self.bot) if p[0] != self.person[0]][:MAX_FRIENDS]
        if others:
            other = discord.ui.Select(placeholder="👥 다른 사람 보기", options=[
                discord.SelectOption(label=name, value=str(pid), description=" · ".join(GAMES[g][0] for g in GAMES if g in on_file(self.bot, (pid, name))))
                for pid, name in others])
            other.callback = self._switch(other, dict(others))
            box.add_item(discord.ui.ActionRow(other))
        find = discord.ui.Button(label="닉으로 찾기", emoji="🔍", style=discord.ButtonStyle.secondary)
        find.callback = self._find
        close = discord.ui.Button(label="닫기", style=discord.ButtonStyle.secondary)
        close.callback = self._close
        box.add_item(discord.ui.ActionRow(find, close))
        self.add_item(box)

    def draw_characters(self, names: list[str]) -> None:
        """Which of the person's characters? A button for each."""
        self.clear_items()
        box = discord.ui.Container(discord.ui.TextDisplay(f"## {logo('maple')} {self.person[1]} 메이플\n{self.bot._rng.choice(maplepick.ASKS)}"),
                                   accent_colour=discord.Colour(COLOR))
        buttons = []
        for i, name in enumerate(names, 1):
            button = discord.ui.Button(label=f"{i}. {name}", style=discord.ButtonStyle.primary)
            button.callback = self._show("maple", name, name)
            buttons.append(button)
        for at in range(0, len(buttons), 5):
            box.add_item(discord.ui.ActionRow(*buttons[at:at + 5]))
        back = discord.ui.Button(label="뒤로", emoji="⬅️", style=discord.ButtonStyle.secondary)
        back.callback = self._back
        box.add_item(discord.ui.ActionRow(back))
        self.add_item(box)

    def _wait(self, game: str, what: str) -> None:
        from bot.games.recordtabs import searching               # (it needs the logos from here)
        self.clear_items()
        self.add_item(discord.ui.Container(discord.ui.TextDisplay(f"{logo(game)} **{GAMES[game][0]}**\n{searching(discord.utils.escape_markdown(what))}"),
                                           accent_colour=discord.Colour(COLOR)))

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id == self.line.author_id:
            return True
        await interaction.response.send_message("이건 딴 사람이 부른 거임. '전적 보여줘' 하면 니 것도 띄워줌", ephemeral=True)
        return False

    # --- what the buttons and lists do ---------------------------------------------------------------------------------
    async def run(self, interaction: discord.Interaction, game: str, what: str, job, waiting: bool = False) -> None:
        """Say it is looking (unless the card is waiting already), then post the record and take the card down, or bring the card back with
        what went wrong."""
        if not waiting:
            self._wait(game, what)
            await interaction.response.edit_message(view=self)
        try:
            out, problem = await job(self)
        except Exception:
            log.exception("the record menu crashed on %s", game)
            out, problem = None, "뭔가 꼬였음. 다시 눌러보셈"
        if out is None:
            self.draw(problem.splitlines()[0])
            await interaction.edit_original_response(view=self)
            return
        await self.take_down()
        await self.bot._send(self.channel, out)
        session = self.bot.sessions.get(self.channel.id)
        if session is not None and session.active:
            session.mark_replied()

    def _show(self, game: str, account: str, what: str = "", waiting: bool = False):
        async def job(menu):
            out = await record(self.bot, self.person, game, account, self.line, self.history, self.channel.id)
            return (out, "") if out.files else (None, out.messages[0] if out.messages else "전적을 못 가져옴")

        async def callback(interaction: discord.Interaction) -> None:
            await self.run(interaction, game, what or self.person[1], job, waiting)
        return callback

    async def _which(self, interaction: discord.Interaction) -> None:
        """The only character is shown at once, of several one is picked first. Looking for them may take longer than a press can wait."""
        self._wait("maple", self.person[1])
        await interaction.response.edit_message(view=self)
        names = await maplepick.characters(self.bot, self.person[0])
        if len(names) == 1:
            await self._show("maple", names[0], waiting=True)(interaction)
            return
        self.draw_characters(names) if names else self.draw()
        await interaction.edit_original_response(view=self)

    async def _back(self, interaction: discord.Interaction) -> None:
        self.draw()
        await interaction.response.edit_message(view=self)

    def _add(self, menu: discord.ui.Select):
        async def callback(interaction: discord.Interaction) -> None:
            await interaction.response.send_modal(NickModal(self, menu.values[0]))
        return callback

    def _switch(self, menu: discord.ui.Select, others: dict[int, str]):
        async def callback(interaction: discord.Interaction) -> None:
            self.person = (int(menu.values[0]), others[int(menu.values[0])])
            self.draw()
            await interaction.response.edit_message(view=self)
        return callback

    async def _find(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(NickModal(self, None))

    async def _close(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        await self.take_down()

    async def take_down(self) -> None:
        self.stop()
        try:
            if self.message is not None:
                await self.message.delete()
        except discord.HTTPException:
            pass                                 # already gone

    async def on_timeout(self) -> None:
        await self.take_down()
