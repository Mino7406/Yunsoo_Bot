"""Patch-note / maintenance / event announcements as a card (Discord components v2), like Arcade_BOT's:
a small header line, the title big, the posting day small, a colored side bar and a link button.
Thumbnails are optional: put an image URL for a game into THUMBNAILS and it appears at the card's right side."""
from datetime import date

import discord

from bot.games.notices import EVENT, MAINTENANCE, PATCH

DEFAULT_COLOR = 0x4FA3E0
# game name (as the announcements spell it) -> side bar color
COLORS = {
    "이터널 리턴": 0x2EA6E0, "롤": 0xC89B3C, "리그 오브 레전드": 0xC89B3C, "발로란트": 0xFF4655, "오버워치": 0xF99E1A,
    "워프레임": 0x6C8EBF, "메이플스토리": 0xF5A623, "젠레스 존 제로": 0xF2C94C, "명조": 0x6FA8DC,
}
# game name -> image URL for the right-side thumbnail; filled in by hand (empty = no thumbnail)
THUMBNAILS: dict[str, str] = {}

# words an emoji's name may contain for each game (lowercase); the first game whose word is in the name gets it
EMOJI_WORDS = {
    "이터널 리턴": ("이리", "이터널", "er", "eternal"), "롤": ("롤", "lol", "league"), "발로란트": ("발로", "valo"),
    "오버워치": ("오버워치", "옵치", "overwatch", "ow"), "워프레임": ("워프레임", "워프", "warframe", "wf"),
    "메이플스토리": ("메이플", "maple"), "젠레스 존 제로": ("젠존제", "젠레스", "zzz", "zenless"), "명조": ("명조", "wuwa", "wuthering"),
}


def thumbnails_from_emojis(emojis) -> dict[str, str]:
    """Match the bot's own (application) emojis to games by name -> {game: image url}. Games with no emoji are left out."""
    out: dict[str, str] = {}
    for e in emojis:
        name = e.name.lower()
        for game, words in EMOJI_WORDS.items():
            if game not in out and any(w == name or (len(w) > 2 and w in name) or name.startswith(w) for w in words):
                out[game] = e.url
                break
    return out


_HEAD = {PATCH: "📢 **{game}** · 새 패치노트", MAINTENANCE: "🛠️ **{game}** · 점검 공지", EVENT: "🎁 **{game}** · 새 이벤트"}
_BUTTON = {PATCH: "내용 보기", MAINTENANCE: "내용 보기", EVENT: "내용 보기"}


def day_text(day: date | None) -> str | None:
    return f"{day.month}월 {day.day}일 게시" if day else None


def notice_card(game: str, kind: str, title: str, url: str, day: date | None = None) -> discord.ui.LayoutView:
    title = title if len(title) <= 200 else title[:199] + "…"
    lines = [discord.ui.TextDisplay(f"-# {_HEAD[kind].format(game=game)}"), discord.ui.TextDisplay(f"### {title}")]
    sub = day_text(day)
    if sub:
        lines.append(discord.ui.TextDisplay(f"-# {sub}"))
    button = discord.ui.Button(style=discord.ButtonStyle.link, label=_BUTTON[kind], emoji="🔗", url=url)
    container = discord.ui.Container(accent_colour=discord.Colour(COLORS.get(game, DEFAULT_COLOR)))
    thumb = THUMBNAILS.get(game)
    if thumb:
        container.add_item(discord.ui.Section(*lines, accessory=discord.ui.Thumbnail(thumb, description=game)))
    else:
        for line in lines:
            container.add_item(line)
    container.add_item(discord.ui.ActionRow(button))
    view = discord.ui.LayoutView()
    view.add_item(container)
    return view


def coupon_card(c) -> discord.ui.LayoutView:
    """A coupon (bot.er.coupons.Coupon) as a card: the code alone in a fenced block (copy button), the reward and period,
    the official picture when there is one, and a button to the post. A gallery tip says it is not confirmed yet."""
    head = "🎁 **이터널 리턴** · 새 쿠폰" if c.verified else "👀 **이터널 리턴** · 갤러리 쿠폰 제보 (공식 확인 전)"
    name = c.name if len(c.name) <= 200 else c.name[:199] + "…"
    lines = [discord.ui.TextDisplay(f"-# {head}"), discord.ui.TextDisplay(f"### {name}"),
             discord.ui.TextDisplay(f"```\n{c.code}\n```")]
    facts = [f"**보상** {c.reward}" if c.reward else "", f"**기간** {c.expires}" if c.expires else ""]
    facts = [f for f in facts if f]
    if facts and not c.image:  # the official picture already has the reward and period; the text is only for a coupon without one
        lines.append(discord.ui.TextDisplay("\n".join(facts)))
    if day_text(c.posted):
        lines.append(discord.ui.TextDisplay(f"-# {day_text(c.posted)}"))
    container = discord.ui.Container(accent_colour=discord.Colour(COLORS["이터널 리턴"] if c.verified else 0x868E96))
    thumb = THUMBNAILS.get("이터널 리턴")
    if thumb:
        container.add_item(discord.ui.Section(*lines[:2], accessory=discord.ui.Thumbnail(thumb, description="이터널 리턴")))
        for line in lines[2:]:
            container.add_item(line)
    else:
        for line in lines:
            container.add_item(line)
    if c.image:
        container.add_item(discord.ui.MediaGallery(discord.MediaGalleryItem(c.image)))
    container.add_item(discord.ui.ActionRow(discord.ui.Button(style=discord.ButtonStyle.link, label="내용 보기", emoji="🔗", url=c.url)))
    view = discord.ui.LayoutView()
    view.add_item(container)
    return view
