"""The buttons under a record, like the tabs of a page: the same player's card for one mode at a time (롤 솔랭, 자랭, 칼바람 …). Anybody may
press them. What a button shows stands in its id and nothing is kept in memory, so they work under old messages and after a restart."""
import asyncio
import io
import logging
import re
from pathlib import Path

import discord

from bot.er.client import ErError
from bot.er.render import RenderError
from bot.er.service import ErResult
from bot.games.gameprofiles import Page
from bot.games.recordmenu import logo

log = logging.getLogger(__name__)
PREFIX = "rec"
FILE = "record.png"
MAX_ID = 100                                     # characters in a button's id: a longer account has to do without the buttons
ICON_DIR = Path(__file__).resolve().parents[2] / "assets" / "tabs"
ICONS: dict[str, str] = {}                       # "lol_solo" -> the bot's own emoji for it, as written in a message; filled in at startup

# game -> (side color, its rows of buttons: (tab, label, plain emoji while there is no icon)); "" = the logo of the game
TABS = {
    "lol": (0x3B82F6, ((("all", "전체", ""), ("solo", "솔랭", "👤"), ("flex", "자랭", "👥")),
                       (("normal", "일반", "🎮"), ("aram", "칼바람", "❄️"), ("arena", "아레나", "⚔️")))),
    "valorant": (0xFF4655, ((("all", "전체", ""), ("comp", "경쟁전", "🏆"), ("unrated", "일반전", "🎮"), ("swift", "신속 플레이", "⚡")),
                            (("spike", "스파이크 돌격", "💣"), ("tdm", "팀 데스매치", "🔫"), ("dm", "데스매치", "🎯")))),
    "overwatch": (0xF99E1A, ((("all", "전체", ""), ("comp", "경쟁전", "🏆"), ("quick", "빠른 대전", "🎮"), ("season", "시즌", "📈")),)),
    "er": (0x2EA6E0, ((("all", "전체", ""), ("rank", "랭크", "🏆"), ("normal", "일반", "🎮"), ("cobalt", "코발트", "⚔️")),
                      (("season", "시즌", "📈"), ("chars", "실험체", "🧪"), ("duo", "듀오", "🤝"), ("time", "플레이타임", "⏱️")))),
}
ER_VIEWS = {"all": "recent", "rank": "rank", "normal": "normal", "cobalt": "cobalt", "season": "season", "chars": "characters", "duo": "duo", "time": "playtime"}
_ER_TABS = {view: tab for tab, view in ER_VIEWS.items()}


def label(game: str, tab: str) -> str:
    return next((name for row in TABS[game][1] for key, name, _ in row if key == tab), "전체")


def er_pages(result: ErResult) -> list[tuple[str, bytes]]:
    """The cards of an Eternal Return lookup, which know what they show."""
    return [(name, Page(png, "er", _ER_TABS.get(result.view, ""), result.nickname)) for name, png in result.files]


def game_of(name: str, data: bytes) -> tuple[str, str] | None:
    """(the game, the mode) of a picture that is posted, None if it is no record."""
    if isinstance(data, Page):
        return data.game, "" if data.tab == "all" else data.tab
    m = re.search(r"maple|steam|warframe", name)
    return (m.group(0), "") if m else None


def searching(what: str) -> str:
    """The line that stands there while a record is looked up, with something that moves on both sides."""
    return f"-# {ICONS.get('loading') or '⏳'} {what} 전적 찾는 중{ICONS.get('dots') or '...'}"


def card(game: str, tab: str, account: str, loading: str = "") -> discord.ui.LayoutView:
    """The picture (it goes along as record.png) and its buttons; the tab it shows is blue. loading: the tab being looked up, nothing can
    be pressed meanwhile."""
    color, rows = TABS[game]
    box = discord.ui.Container(accent_colour=discord.Colour(color))
    box.add_item(discord.ui.MediaGallery(discord.MediaGalleryItem(f"attachment://{FILE}")))
    box.add_item(discord.ui.TextDisplay(searching(label(game, loading)) if loading else "-# 🔍 그림 누르면 크게 보임"))
    for row in rows if len(f"{PREFIX}|{game}|normal|normal|{account}") <= MAX_ID else ():
        box.add_item(discord.ui.ActionRow(*(discord.ui.Button(
            label=name, emoji=ICONS.get(f"{game}_{key}") or plain or logo(game), disabled=bool(loading), custom_id=f"{PREFIX}|{game}|{key}|{tab}|{account}",
            style=discord.ButtonStyle.primary if key == (loading or tab) else discord.ButtonStyle.secondary) for key, name, plain in row)))
    view = discord.ui.LayoutView(timeout=None)
    view.add_item(box)
    view.stop()                                  # nothing to keep in memory: a press is read from the button's id
    return view


async def post(channel, page: Page) -> None:
    """A record with its buttons, or just the picture when that does not work."""
    try:
        await channel.send(view=card(page.game, page.tab, page.account), file=discord.File(io.BytesIO(page), filename=FILE))
    except discord.HTTPException:
        log.exception("could not post the record with its buttons")
        await channel.send(file=discord.File(io.BytesIO(page), filename=FILE))


# ------------------------------------------------------------------------------------------------------------- a button is pressed
def is_tab(interaction: discord.Interaction) -> bool:
    return str((interaction.data or {}).get("custom_id", "")).startswith(f"{PREFIX}|")


def _draw(bot, game: str, tab: str, account: str) -> tuple[bytes | None, str]:
    """(the picture, "") or (None, why there is none). Takes a few seconds."""
    if game != "er":
        (lines, files), _ = bot.draw_account(account, game, account, tab)
        return (files[0][1], "") if files else (None, lines[0].splitlines()[0])
    if bot.er_service is None:
        return None, "이리 전적은 지금 못 봄"
    try:
        result = bot.er_service.lookup(ER_VIEWS[tab], account)
    except (ErError, RenderError) as e:
        log.warning("eternal return %s for %s: %s", tab, account, e)
        return None, "그 닉이 이제 없음" if getattr(e, "kind", "") == "notfound" else "이리 서버가 지금 안 열림. 좀 이따 다시 눌러보셈"
    return (result.files[0][1], "") if result.files else (None, f"{label(game, tab)} 기록이 없음")


async def press(bot, interaction: discord.Interaction) -> None:
    """Show the page that was pressed in place of the one that is there; if there is none, tell the one who pressed and leave it."""
    _, game, tab, shown, account = interaction.data["custom_id"].split("|", 4)
    if bot.paused or not bot.data.settings.get("stats_enabled", True):
        await interaction.response.send_message("전적 검색 지금 꺼져있음", ephemeral=True)
        return
    await interaction.response.edit_message(view=card(game, shown, account, loading=tab))
    try:
        png, problem = await asyncio.to_thread(_draw, bot, game, tab, account)
    except Exception:
        log.exception("the %s page of a %s record crashed", tab, game)
        png, problem = None, "뭔가 꼬였음. 다시 눌러보셈"
    if png is None:
        await interaction.edit_original_response(view=card(game, shown, account))
        await interaction.followup.send(problem, ephemeral=True)
        return
    await interaction.edit_original_response(view=card(game, tab, account), attachments=[discord.File(io.BytesIO(png), filename=FILE)])
    bot.note_record(interaction.channel_id, [(FILE, Page(png, game, tab, account))])


# ---------------------------------------------------------------------------------------------------------------------- the icons
async def load_icons(client: discord.Client, emojis: list) -> list:
    """The icons on the buttons are the bot's own emojis; those it does not have yet are uploaded, once. Returns the other emojis."""
    have = {e.name: e for e in emojis if e.name.startswith("tab_")}
    for file in sorted(ICON_DIR.iterdir()) if ICON_DIR.is_dir() else ():
        name = f"tab_{file.stem}"
        try:
            emoji = have.get(name) or await client.create_application_emoji(name=name, image=await asyncio.to_thread(file.read_bytes))
            ICONS[file.stem] = str(emoji)
        except Exception:
            log.warning("could not add the button icon %s; a plain emoji is used", file.stem, exc_info=True)
    return [e for e in emojis if not e.name.startswith("tab_")]
