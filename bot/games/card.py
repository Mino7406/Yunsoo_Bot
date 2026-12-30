"""Patch-note / maintenance / event announcements as a card (Discord components v2), like Arcade_BOT's:
a small header line, the title big, the posting day small, a colored side bar and a link button.
Thumbnails are optional: put an image URL for a game into THUMBNAILS and it appears at the card's right side."""
import re
from datetime import date

import discord

from bot.games.notices import EVENT, MAINTENANCE, PATCH

DEFAULT_COLOR = 0x4FA3E0
# game name (as the announcements spell it) -> side bar color
COLORS = {
    "이터널 리턴": 0x2EA6E0, "롤": 0xC89B3C, "리그 오브 레전드": 0xC89B3C, "발로란트": 0xFF4655, "오버워치": 0xF99E1A,
    "워프레임": 0x6C8EBF, "메이플스토리": 0xF5A623, "젠레스 존 제로": 0xF2C94C, "명조": 0x6FA8DC,
    "던전앤파이터": 0xC0392B, "우마무스메": 0xFF8FB1, "사이퍼즈": 0x8B0F1A, "림버스 컴퍼니": 0xD4AF37, "몬스터 헌터 와일즈": 0xE67E22, "명일방주: 엔드필드": 0xF2D024,
}
# game name -> image URL for the right-side thumbnail; filled in by hand (empty = no thumbnail)
THUMBNAILS: dict[str, str] = {}
# game name -> the bot's own emoji for it, as it is written in a message ("<:er:123>"); filled in at startup
EMOJIS: dict[str, str] = {}

# words an emoji's name may contain for each game (lowercase); the first game whose word is in the name gets it
EMOJI_WORDS = {
    "이터널 리턴": ("이리", "이터널", "er", "eternal"), "롤": ("롤", "lol", "league"), "발로란트": ("발로", "valo"),
    "오버워치": ("오버워치", "옵치", "overwatch", "ow"), "워프레임": ("워프레임", "워프", "warframe", "wf"),
    "메이플스토리": ("메이플", "maple"), "젠레스 존 제로": ("젠존제", "젠레스", "zzz", "zenless"), "명조": ("명조", "wuwa", "wuthering"),
    "던전앤파이터": ("던파", "dnf"), "사이퍼즈": ("사이퍼즈", "cyphers"), "우마무스메": ("말딸", "우마", "uma", "umamusume"),
    "림버스 컴퍼니": ("림버스", "limbus"), "몬스터 헌터 와일즈": ("몬헌", "와일즈", "mhwilds", "wilds"),
    "명일방주: 엔드필드": ("엔드필드", "endfield"), "스팀": ("스팀", "steam"),
}


def emojis_by_game(emojis) -> dict:
    """Match the bot's own (application) emojis to games by name -> {game: emoji}. Games with no emoji are left out."""
    out: dict = {}
    for e in emojis:
        name = e.name.lower()
        for game, words in EMOJI_WORDS.items():
            if game not in out and any(w == name or (len(w) > 2 and w in name) or name.startswith(w) for w in words):
                out[game] = e
                break
    return out


def thumbnails_from_emojis(emojis) -> dict[str, str]:
    return {game: e.url for game, e in emojis_by_game(emojis).items()}


_HEAD = {PATCH: "📢 **{game}** · 새 패치노트", MAINTENANCE: "🛠️ **{game}** · 점검 공지", EVENT: "🎁 **{game}** · 새 이벤트"}
_BUTTON = {PATCH: "내용 보기", MAINTENANCE: "내용 보기", EVENT: "내용 보기"}


def day_text(day: date | None) -> str | None:
    return f"{day.month}월 {day.day}일 게시" if day else None


def ko_link(url: str) -> str:
    """An Eternal Return post link that always opens in Korean (without ?hl the site follows the visitor's browser language)."""
    if "playeternalreturn.com/posts/" in url and "hl=" not in url:
        return url + ("&" if "?" in url else "?") + "hl=ko-KR"
    return url


def notice_card(game: str, kind: str, title: str, url: str, day: date | None = None) -> discord.ui.LayoutView:
    title = title if len(title) <= 200 else title[:199] + "…"
    lines = [discord.ui.TextDisplay(f"-# {_HEAD[kind].format(game=game)}"), discord.ui.TextDisplay(f"### {title}")]
    sub = day_text(day)
    if sub:
        lines.append(discord.ui.TextDisplay(f"-# {sub}"))
    button = discord.ui.Button(style=discord.ButtonStyle.link, label=_BUTTON[kind], emoji="🔗", url=ko_link(url))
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


STATE_WORDS = {True: "⏰ 기간 끝남", False: "✅ 아직 사용 가능"}


def coupon_card(c, over: bool | None = None, asked: bool = False) -> discord.ui.LayoutView:
    """A coupon (bot.er.coupons.Coupon) as a card: the code alone in a fenced block (copy button), the reward and period,
    the official picture when there is one, and a button to the post. A gallery tip says it is not confirmed yet."""
    # asked=True: shown because a friend asked for coupons (not announced as new), so it says whether it still works
    head = ("🎁 **이터널 리턴** · 쿠폰" if asked else "🎁 **이터널 리턴** · 새 쿠폰") if c.verified else "👀 **이터널 리턴** · 갤러리 쿠폰 제보 (공식 확인 전)"
    name = c.name if len(c.name) <= 200 else c.name[:199] + "…"
    lines = [discord.ui.TextDisplay(f"-# {head}"), discord.ui.TextDisplay(f"### {name}"),
             discord.ui.TextDisplay(f"```\n{c.code}\n```")]
    facts = [f"**보상** {c.reward}" if c.reward else "", f"**기간** {c.expires}" if c.expires else ""]
    facts = [f for f in facts if f]
    if facts and not c.image:  # the official picture already has the reward and period; the text is only for a coupon without one
        lines.append(discord.ui.TextDisplay("\n".join(facts)))
    foot = [STATE_WORDS.get(over) if asked else None, day_text(c.posted)]
    if any(foot):
        lines.append(discord.ui.TextDisplay("-# " + " · ".join(f for f in foot if f)))
    container = discord.ui.Container(accent_colour=discord.Colour(0x868E96 if (not c.verified or (asked and over)) else COLORS["이터널 리턴"]))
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
    if c.url:
        container.add_item(discord.ui.ActionRow(discord.ui.Button(style=discord.ButtonStyle.link, label="내용 보기", emoji="🔗", url=ko_link(c.url))))
    view = discord.ui.LayoutView()
    view.add_item(container)
    return view


# --- reading a card back (the chat history only sees a card as components, never as words) -----------------------------------
_KIND_OF_WORDS = {"새 패치노트": PATCH, "점검 공지": MAINTENANCE, "새 이벤트": EVENT}


def _walk(c, texts: list[str], urls: list[str]) -> None:
    content = getattr(c, "content", None)
    if isinstance(content, str):
        texts.append(content)
    url = getattr(c, "url", None)
    if isinstance(url, str) and url.startswith("http"):
        urls.append(url)
    for attr in ("children", "components"):
        for child in getattr(c, attr, None) or []:
            _walk(child, texts, urls)
    if getattr(c, "accessory", None) is not None:
        _walk(c.accessory, texts, urls)


def card_marker(components) -> str | None:
    """The words a posted card stands for in the chat history: "[카드: 롤 · 새 패치노트 | 26.21 패치 노트 | 10월 29일 게시 | https://…]"."""
    texts: list[str] = []
    urls: list[str] = []
    for c in components or []:
        _walk(c, texts, urls)
    if len(texts) < 2 or not texts[0].startswith("-# ") or not texts[1].startswith("### ") or not urls:
        return None
    head = re.sub(r"^\S+\s+", "", texts[0][3:].replace("**", "").strip())  # drop the leading icon
    day = next((t[3:].strip() for t in texts[2:] if t.startswith("-# ") and t.endswith("게시")), "")
    return f"[카드: {head} | {texts[1][4:].strip()} | {day} | {urls[-1]}]"


_MARKER_RE = re.compile(r"\[카드: (.+?) · (새 패치노트|점검 공지|새 이벤트) \| (.+?) \| (.*?) \| (https?://\S+?)\]")


def parse_marker(text: str, today: date | None = None) -> tuple | None:
    """(game, kind, title, url, day) for a patch / maintenance / event card marker in `text`, else None (coupons are not re-sent)."""
    m = _MARKER_RE.search(text)
    if not m:
        return None
    game, words, title, day_words, url = m.groups()
    d = re.match(r"(\d{1,2})월 (\d{1,2})일", day_words)
    day = None
    if d:
        today = today or date.today()
        try:
            day = date(today.year, int(d.group(1)), int(d.group(2)))
        except ValueError:
            day = None
    return game, _KIND_OF_WORDS[words], title, url, day


_RESHOW_RE = re.compile(r"^[\s\W]*(?:윤수야?[,\s]*)?(?:(?:그거|그것|그|아까\s?그거|방금\s?그거|저거)\s*)?(?:다시|한\s?번\s?더|또)\s*(?:좀\s*)?(?:보여|보내|줘|올려|띄워|가져)\S*[\s\W]*$")


def is_reshow(text: str) -> bool:
    """"다시 보여줘", "한 번 더", "그거 다시 줘": asking for what was just shown (short messages only)."""
    return len(text) <= 24 and bool(_RESHOW_RE.match(text))


# the plain "**제목**\n링크" messages the bot posted before there were cards: still in the chat, still worth showing again
_GAME_OF_HOST = (("overwatch.blizzard.com", "오버워치"), ("overwatch.nexon.com", "오버워치"), ("leagueoflegends.com", "롤"), ("playvalorant.com", "발로란트"),
                 ("warframe.com", "워프레임"), ("maplestory.nexon.com", "메이플스토리"), ("hoyoverse.com", "젠레스 존 제로"),
                 ("kurogames.com", "명조"), ("playeternalreturn.com", "이터널 리턴"))
_LEGACY_RE = re.compile(r"\*\*(.+?)\*\*\s*(https?://\S+)")


def parse_legacy(text: str) -> tuple | None:
    """(game, kind, title, url, None) for an old plain "**제목** 링크" post of a known game's site, else None."""
    m = _LEGACY_RE.search(text)
    if not m:
        return None
    title, url = m.group(1).strip(), m.group(2)
    game = next((g for host, g in _GAME_OF_HOST if host in url), None)
    if game is None:
        return None
    kind = MAINTENANCE if "점검" in title else EVENT if "이벤트" in title and "패치" not in title else PATCH
    d = re.search(r"(20\d{2})\s*[.\-/년]\s*(\d{1,2})\s*[.\-/월]\s*(\d{1,2})", title)  # the day is often in the title itself
    day = None
    if d:
        try:
            day = date(int(d.group(1)), int(d.group(2)), int(d.group(3)))
        except ValueError:
            day = None
    return game, kind, title, url, day
