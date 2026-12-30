"""Correcting by hand what is on file about somebody (/설정 > 등록 현황 > 수정): the accounts in every game and the name. What was typed is
checked before anything is changed, and it goes through the objects the bot is using, so it counts at once and survives a restart."""
import asyncio
import re

import bot.persona as persona_mod
from bot.er.client import ErError
from bot.er.intent import ErPlayer
from bot.games import newcomers
from bot.games.accounts import profile_url
from bot.games.steambook import profile_in
from bot.names import guest_id, sayable

Who = tuple[int, str]            # the id (below zero for somebody known by name only) and the name
RIOT = ("lol", "valorant")
CODE = "code:"                   # before the platform: the 24 characters the Warframe records are looked up with
# a row of the card: its key, the game, and what can be typed (key on file, label, an example)
ROWS = (("er", "이터널 리턴", (("er", "닉네임 (여러 개면 쉼표로)", "닉네임"),)),
        ("riot", "롤 · 발로란트", (("lol", "롤", "닉네임#KR1"), ("valorant", "발로란트", "닉네임#KR1"))),
        ("overwatch", "오버워치", (("overwatch", "배틀태그", "닉네임#1234"),)),
        ("maple", "메이플", (("maple", "캐릭터 이름 (여러 개면 쉼표로)", "캐릭터 이름"),)),
        ("warframe", "워프레임", (("warframe", "닉네임", "닉네임"), ("warframe_pc", "PC 닉네임 (따로 있으면)", "닉네임"),
                              ("warframe_mobile", "모바일 닉네임 (따로 있으면)", "닉네임"))),
        ("warframe_code", "워프레임 계정 코드", tuple((f"{CODE}{key}", f"{what}계정 코드{more}", "영어·숫자 24자리") for key, what, more in (
            ("warframe", "", ""), ("warframe_pc", "PC ", " (따로 있으면)"), ("warframe_mobile", "모바일 ", " (따로 있으면)")))),
        ("steam", "스팀", (("steam", "프로필 링크 또는 17자리 번호", "https://steamcommunity.com/profiles/…"),)))
_SHAPES = {"lol": (r"[^#]{2,22}#[0-9A-Za-z가-힣]{2,6}", "롤 닉은 닉네임#KR1 모양이어야 함"),
           "valorant": (r"[^#]{2,22}#[0-9A-Za-z가-힣]{2,6}", "발로란트 닉은 닉네임#KR1 모양이어야 함"),
           "overwatch": (r"[^#\s]{2,24}#\d{3,8}", "배틀태그는 닉네임#1234 모양이어야 함"),
           "maple": (r"[가-힣A-Za-z0-9]{2,12}", "메이플 캐릭터 이름은 띄어쓰기 없이 2~12자 (여러 개면 쉼표로)"),
           **dict.fromkeys(("warframe", "warframe_pc", "warframe_mobile"), (r"\S{2,30}", "워프레임 닉은 띄어쓰기 없이 2~30자"))}


def everyone(bot) -> list[Who]:
    """Everybody who is in the list, by name."""
    names = newcomers.known(bot)[1]
    passing = {pid for pid in bot._guests.values() if not on_file(bot, (pid, names[pid]))}     # only named in a message just now
    return sorted(((pid, name) for pid, name in names.items() if pid not in passing), key=lambda who: who[1])


def _shape(key: str) -> tuple[str, str]:
    return (r"[0-9A-Fa-f]{24}", "워프레임 계정 코드는 영어·숫자 24자리임") if key.startswith(CODE) else _SHAPES[key]


def _steam(bot, who: Who) -> str:
    return bot.accounts.accounts(who[0]).get("steam") or (bot.steam_book.named(who[1]) or ("",))[0]


def on_file(bot, who: Who) -> dict[str, str]:
    """{key: account} as it is shown and typed: several nicknames or characters with commas, Steam as a link."""
    out = {game: account for game, account in bot.accounts.accounts(who[0]).items() if game not in ("riot", "steam")}
    if out.get("maple"):
        out["maple"] = ", ".join(bot.accounts.characters(who[0]))
    out |= {f"{CODE}{key}": code for key, code in bot.accounts.ids(who[0]).items()}
    both = bot.accounts.accounts(who[0]).get("riot")
    if both:
        out = {**dict.fromkeys(RIOT, both), **out}
    player = bot.er_players.for_discord(who[0]) if bot.er_players else None
    if player and player.nicknames:
        out["er"] = ", ".join(player.nicknames)
    if _steam(bot, who):
        out["steam"] = profile_url("steam", _steam(bot, who))
    return out


def said(row: tuple, have: dict[str, str]) -> str:
    """What the card says is on file for one game: the account, and what it is for where that is not clear."""
    values = [(label.split(" (")[0], "등록됨" if key.startswith(CODE) else have[key]) for key, label, _ in row[2] if have.get(key)]
    if len({value for _, value in values}) == 1 and (len(values) == len(row[2]) or row[2][0][0] in have and row[0] != "riot"):
        return values[0][1]
    return " / ".join(f"{label} {value}" for label, value in values)


async def _check_er(bot, who: Who, typed: str) -> tuple[list[str], str]:
    """(the nicknames as the game spells them, what is wrong)."""
    have = bot.er_players.for_discord(who[0]) if bot.er_players else None
    out: list[str] = []
    for nick in filter(None, (n.strip() for n in typed.split(","))):
        if not (have and nick in have.nicknames):
            try:
                found = await asyncio.to_thread(bot.er_service.lookup_name, nick)
            except ErError:
                return [], "지금은 이터널 리턴 닉이 맞는지 확인이 안 됨. 조금 뒤에 다시 해보셈"
            if not found:
                return [], f"이터널 리턴에 {nick} 닉이 없음"
            nick = found
            owner = bot.er_players.owner_of(nick)
            if owner is not None and owner.discord_id != who[0]:
                return [], f"{nick} 은(는) 이미 {owner.name} 닉으로 등록돼 있음"
        if nick not in out:
            out.append(nick)
    return out, ""


async def save(bot, who: Who, typed: dict[str, str]) -> str:
    """Takes over what was typed for these keys (an empty one is deleted). Returns what is wrong; then nothing was changed."""
    before = on_file(bot, who)
    new = {key: re.sub(r"\s+", " ", value or "").strip() for key, value in typed.items()}
    new = {key: value for key, value in new.items() if value != before.get(key, "")}
    if not new:
        return ""
    nicks: list[str] = []
    characters = bot.accounts.characters(who[0])
    if "maple" in new:
        characters = list({n.strip().casefold(): n.strip() for n in new["maple"].split(",") if n.strip()}.values())
    for key, value in new.items():
        if key == "er" and (bot.er_players is None or bot.registrar is None or bot.er_service is None):
            return "이터널 리턴 기능이 꺼져 있어서 고칠 수 없음"
        if not value:
            continue
        if key == "er":
            nicks, wrong = await _check_er(bot, who, value)
            if wrong:
                return wrong
        elif key == "steam":
            new[key] = profile_in(value) or ""
            if not new[key]:
                return "스팀은 프로필 링크나 7656으로 시작하는 17자리 번호로 적어야 함"
        elif not all(re.fullmatch(_shape(key)[0], one) for one in (characters if key == "maple" else [value])):
            return _shape(key)[1]
    if "er" in new:
        if nicks:
            old = bot.er_players.for_discord(who[0])
            bot.registrar.save(bot.er_players, ErPlayer(who[0], who[1], nicks, old.aliases if old else ()))
        else:
            bot.registrar.forget(bot.er_players, who[0])
    if "steam" in new:
        called = [who[1]]
        for ref in {bot.accounts.accounts(who[0]).get("steam"), (bot.steam_book.named(who[1]) or (None,))[0]} - {None}:
            called += bot.steam_book.names_of(ref)                                         # the nicknames move along
            if ref != new["steam"]:
                bot.steam_book.forget(ref)
        if new["steam"]:
            bot.steam_book.register(list(dict.fromkeys(called)), new["steam"])
    accounts = {**bot.accounts.accounts(who[0])}
    if new.keys() & set(RIOT):
        both = {game: new.get(game, before.get(game, "")) for game in RIOT}
        same = both["lol"] and both["lol"] == both["valorant"]                             # one Riot ID for both, as it is taught in a chat
        accounts |= {"riot": both["lol"], "lol": "", "valorant": ""} if same else {"riot": "", **both}
    accounts |= {key: value for key, value in new.items() if key not in ("er", *RIOT) and not key.startswith(CODE)}
    codes = bot.accounts.ids(who[0]) | {key[len(CODE):]: value.lower() for key, value in new.items() if key.startswith(CODE)}
    bot.accounts.put(who[0], who[1], {game: account for game, account in accounts.items() if account}, {key: code for key, code in codes.items() if code}, characters)
    for key in new:
        newcomers.settle(bot, who[0], key)
    return ""


def rename(bot, who: Who, typed: str) -> tuple[str, Who]:
    """Somebody's name from now on, wherever it stands. Returns (what is wrong, the person as they are now)."""
    name = typed.strip()
    if name == who[1]:
        return "", who
    if name in newcomers._BOT_NAMES or not sayable(name):
        return "그건 이름으로 못 씀 (띄어쓰기 없이 2~16자, 평소에 쓰는 낱말은 안 됨)", who
    taken = newcomers.known(bot)[0].get(name)
    if taken is not None and taken != who[0]:
        return f"{name} 은(는) 이미 다른 사람임", who
    if who[0] > 0:
        now = who[0], name
        bot.data.people.rename(*now, bot.cfg.persona_dir / "people.json")
        bot._person_tokens = set(bot.data.people.id_map())
        persona_mod.FRIEND_NAMES |= bot._person_tokens
    else:
        now = guest_id(name), name                    # somebody known by name only: the number comes from the name
    player = bot.er_players.for_discord(who[0]) if bot.er_players else None
    if player is not None and bot.registrar is not None:
        bot.registrar.forget(bot.er_players, who[0])
        bot.registrar.save(bot.er_players, ErPlayer(*now, player.nicknames, player.aliases))
    bot.accounts.rename(who[0], *now)
    bot.steam_book.rename(who[1], name)
    return "", now


def find(bot, key: str) -> Who | None:
    """The person with this id, as the menu names them."""
    return next((who for who in everyone(bot) if str(who[0]) == key), None)
