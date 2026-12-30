"""What a friend sees for a game account: the right card for the game (lol.py, valorant.py, overwatch.py, maplechar.py, steam.py),
or one line saying why there is none. Also op.gg's page summary for LoL, which still works when Riot's API does not answer."""
import html
import json
import logging
import re
import urllib.parse
from dataclasses import dataclass, field

from bot.er.news import NewsError
from bot.games import cards, lol, overwatch, valorant
from bot.games.common import Cache, http_text
from bot.games.wfprofile import ProfileError

log = logging.getLogger(__name__)
_cache = Cache()
RIOT_TAG = "KR1"


def _fast_get(url: str, headers: dict[str, str] | None = None) -> str:
    """A short timeout: these pages answer in about 2 seconds or not at all (a connection that hangs is better retried than waited for)."""
    return http_text(url, headers, timeout=10)


def _retrying(get, url: str, headers: dict[str, str] | None = None) -> str:
    """One more try after a timeout (the source answers in seconds when it answers at all)."""
    call = (lambda: get(url, headers)) if headers else (lambda: get(url))
    try:
        return call()
    except NewsError as e:
        if "timed out" not in str(e):
            raise
        return call()


def _http_error(e: NewsError) -> ProfileError:
    msg = str(e)
    if any(c in msg for c in ("401", "403")):
        return ProfileError("denied", msg)
    if "404" in msg:
        return ProfileError("not_found", msg)
    return ProfileError("unavailable", msg)


class Page(bytes):
    """A card that has other pages (롤 솔랭, 자랭, 칼바람 …). It knows whose it is, so that the buttons under it can ask for another."""
    game: str
    tab: str
    account: str

    def __new__(cls, png: bytes, game: str, tab: str, account: str) -> "Page":
        page = super().__new__(cls, png)
        page.game, page.tab, page.account = game, tab, account
        return page


def split_riot_id(account: str) -> tuple[str, str]:
    name, _, tag = account.partition("#")
    return name.strip(), (tag.strip() or RIOT_TAG)


# ------------------------------------------------------------------------------------------------------------------ LoL
@dataclass
class LolProfile:
    name: str = ""
    tier: str = ""
    lp: int | None = None
    wins: int | None = None
    losses: int | None = None
    level: int | None = None
    champs: list[tuple[str, int, int]] = field(default_factory=list)   # (champion, wins, losses)


_CHAMP = re.compile(r"([^,/]+?) - (\d+)Win (\d+)Lose Win rate (\d+)%")


def parse_lol(description: str) -> LolProfile:
    """op.gg's page description: "Hide on bush#KR1 / Grandmaster 1,506 LP / 448Win 371Lose Win rate 55% / Yone - 31Win 32Lose
    Win rate 49%, Aurora - 33Win 23Lose Win rate 59%"."""
    d = html.unescape(description or "").strip()
    segs = [s.strip() for s in d.split(" / ")]
    if not segs or not segs[0]:
        raise ProfileError("not_found", "empty description")
    p = LolProfile(name=segs[0])
    for name, w, l, _ in _CHAMP.findall(d):
        p.champs.append((name.strip(), int(w), int(l)))
    rest = _CHAMP.sub("", " / ".join(segs[1:]))
    m = re.search(r"(\d+)Win (\d+)Lose Win rate (\d+)%", rest)
    if m:
        p.wins, p.losses = int(m.group(1)), int(m.group(2))
    m = re.search(r"([A-Za-z]+(?: \d)?) ([\d,]+) LP", rest)
    if m:
        p.tier, p.lp = m.group(1), int(m.group(2).replace(",", ""))
    elif re.search(r"Unranked", rest, re.I):
        p.tier = "Unranked"
    m = re.search(r"\bLv\. ?([\d,]+)", rest)
    if m:                                                                       # "Foo#KR2 / Lv. 310": all it says of somebody without a rank
        p.level, p.tier = int(m.group(1).replace(",", "")), p.tier or "Unranked"
    if p.wins is None and not p.champs and not p.tier:
        raise ProfileError("not_found", "nothing on the page")
    return p


_LOL_TIERS = {"Iron": "아이언", "Bronze": "브론즈", "Silver": "실버", "Gold": "골드", "Platinum": "플래티넘", "Emerald": "에메랄드",
              "Diamond": "다이아몬드", "Master": "마스터", "Grandmaster": "그랜드마스터", "Challenger": "챌린저", "Unranked": "언랭크"}


def _ko_tier(table: dict[str, str], text: str) -> str:
    return re.sub(r"[A-Za-z]+", lambda m: table.get(m.group(0), m.group(0)), text)


def _season(page: str) -> list[tuple[str, int, int]]:
    """This season's ranked games in the data op.gg's page is built from: (champion, wins, losses), the first one being all of them
    together. [] when they are not where they used to be."""
    try:
        data = "".join(json.loads(part) for part in re.findall(r'self\.__next_f\.push\(\[1,("(?:[^"\\]|\\.)*")\]\)', page))
        found = data.partition('"initialChampionStats":')[2]
        stats = json.JSONDecoder().raw_decode(found)[0] if found else []
        return [(str(s["name"]), s["win"], s["play"] - s["win"]) for s in sorted(stats, key=lambda s: not s.get("is_all_champions"))]
    except (ValueError, KeyError, TypeError, AttributeError):
        return []


def fetch_lol(account: str, get=_fast_get) -> LolProfile:
    name, tag = split_riot_id(account)
    url = f"https://www.op.gg/summoners/kr/{urllib.parse.quote(name)}-{urllib.parse.quote(tag)}"
    try:
        page = _cache.get(url, 300, lambda: _retrying(get, url))
    except NewsError as e:
        raise _http_error(e) from e
    m = (re.search(r'<meta[^>]+name="description"[^>]+content="([^"]*)"', page)
         or re.search(r'<meta[^>]+content="([^"]*)"[^>]+name="description"', page))
    if not m:
        raise ProfileError("not_found", "no description")
    p = parse_lol(m.group(1))
    p.name = p.name or f"{name}#{tag}"
    if p.wins is None and not p.champs:
        everything, *champs = _season(page) or [("", 0, 0)]
        if sum(everything[1:]):
            p.wins, p.losses, p.champs = everything[1], everything[2], champs
    return p


def _ddragon(get=http_text) -> tuple[str, dict[str, str]]:
    """(latest data version, normalised champion name -> icon id): "Kai'Sa" -> "kaisa" -> "Kaisa", "Wukong" -> "MonkeyKing"."""
    def load():
        version = json.loads(get("https://ddragon.leagueoflegends.com/api/versions.json"))[0]
        data = json.loads(get(f"https://ddragon.leagueoflegends.com/cdn/{version}/data/en_US/champion.json"))["data"]
        return version, {re.sub(r"[^a-z0-9]", "", c["name"].lower()): c["id"] for c in data.values()}
    return _cache.get("ddragon", 6 * 3600, load)


def champion_art_urls(names: list[str], get=http_text) -> list[str | None]:
    """The square cut of each champion's splash art (380 x 380)."""
    try:
        _, ids = _ddragon(get)
    except Exception:
        return [None] * len(names)
    out = []
    for n in names:
        key = re.sub(r"[^a-z0-9]", "", n.lower())
        out.append(f"https://ddragon.leagueoflegends.com/cdn/img/champion/tiles/{ids[key]}_0.jpg" if key in ids else None)
    return out


def tier_emblem_url(tier: str) -> str | None:
    base = re.match(r"[A-Za-z]+", tier or "")
    if not base or base.group(0).lower() == "unranked":
        return None
    return f"https://raw.communitydragon.org/latest/plugins/rcp-fe-lol-static-assets/global/default/images/ranked-emblem/emblem-{base.group(0).lower()}.png"


def card_lol(p: LolProfile, get=http_text) -> bytes:
    games = (p.wins or 0) + (p.losses or 0)
    tier = _ko_tier(_LOL_TIERS, p.tier) or "티어 정보 없음"
    champs = p.champs[:cards.MAX_ROWS]
    emblem, *arts = cards.fetch_icons([tier_emblem_url(p.tier), *champion_art_urls([c[0] for c in champs], get)])
    ranked = p.level is None
    stats = [("티어", tier), ("LP", f"{p.lp:,}" if p.lp is not None else "-") if ranked else ("레벨", f"{p.level:,}"), ("랭크 게임", f"{games:,}판" if games else "-")]
    rows = [cards.Row(name, f"{w + l}게임 · {w}승 {l}패", w / (w + l) if w + l else 0, f"{round(100 * w / (w + l)) if w + l else 0}%", art=art, record=(w, l))
            for (name, w, l), art in zip(champs, arts)]
    return cards.render_card("lol", p.name, "솔로랭크" if ranked else "이번 시즌 랭크", tier + (f" · {p.lp:,} LP" if p.lp is not None else ""), emblem, stats, rows,
                             "출처: op.gg · 데이터: Riot Data Dragon", "모스트 챔피언", art=arts[0] if arts else None,
                             record=(p.wins, p.losses or 0) if games else None)


ERRORS = {
    "bad_account": "배틀태그는 '이름#숫자' 형식이어야 함 (예: Foo#1234)",
    "denied": "전적 사이트가 접근을 막음. 나중에 다시 해보셈",
    "no_key": "발로 전적 이미지는 아직 준비 중임",
    "not_found": "그 닉으로는 전적이 안 나옴. 닉이 틀렸거나 비공개일 수 있음",
    "no_tag": "닉 뒤에 태그가 없어서 #KR1로 찾았는데 그런 계정이 없음. '내 롤 태그는 #KR2' 이런 식으로 태그까지 알려주셈",
    "hidden": "그 배틀태그로는 전적이 안 나옴. 대소문자까지 똑같은지 보고, 맞으면 오버워치 옵션 > 소셜에서 프로필을 공개로 바꿔야 함",
    "rate": "전적 조회가 지금 몰림. 2분쯤 뒤에 다시 물어보셈",
    "unavailable": "전적 사이트가 지금 안 열림. 나중에 다시 물어보셈",
    "private": "그 스팀 프로필은 게임 세부 정보가 비공개라 못 봄. 스팀 프로필 > 프로필 수정 > 개인정보 설정에서 '게임 세부 정보'를 공개로 바꿔야 함",
    "no_hours": "그 스팀은 플레이 시간을 숨겨 놔서 몇 시간 했는지 못 봄. 스팀 프로필 > 프로필 수정 > 개인정보 설정에서 '게임 세부 정보' 밑에 있는 "
                "총 플레이 시간 비공개 체크를 풀어야 나옴",
    "no_steam_key": "스팀 조회는 아직 준비 중임",
}


def refused(lines: list[str]) -> bool:
    """Do these lines say that there is no such account (and not that the source is down or the profile private)?"""
    return any(l in (ERRORS["not_found"], ERRORS["no_tag"], ERRORS["bad_account"]) for l in lines)


def _error_line(e: ProfileError) -> str:
    from bot.games.wfprofile import error_line
    return ERRORS.get(e.kind) or error_line(e)


def _places(rank) -> str:
    n = str(rank).replace(",", "")
    return f"{int(n):,}위" if n.isdigit() else f"{rank}위"


def _lol(account: str, riot_key: str, get, tab: str = "all") -> bytes:
    """Riot's own records; without a key, or while the API refuses or is down, the few numbers op.gg's page says."""
    if riot_key:
        try:
            return Page(lol.card(lol.fetch(*split_riot_id(account), riot_key, get, **_only(tab)), **_only(tab)), "lol", tab, account)
        except ProfileError as e:
            if e.kind == "not_found":
                raise
            log.warning("riot api: %s (%s)", e.kind, e)
    return card_lol(fetch_lol(account, get))


def _maple(account: str, nexon_key: str, get) -> bytes:
    """The whole character from Nexon's Open API; without a key, or while it is down, what the official ranking page says."""
    from bot.games import maplecard, maplechar
    from bot.games.accounts import maple_data
    if nexon_key:
        try:
            ranking = maple_data(account, get)                 # a bonus: the place, when the name is on the official ranking
        except Exception:
            ranking = None
        try:
            return maplechar.card_for(account, nexon_key, _places(ranking["rank"]) if ranking else "", get)
        except ProfileError as e:
            if e.kind == "not_found":
                raise
            log.warning("nexon api: %s", e)
        except Exception:
            log.exception("the maple card crashed")
    d = maple_data(account, get)
    if d is None:
        raise ProfileError("not_found", account)
    cards.add_facts([f"{d['name']} / {d['job']} / Lv.{d['level']}", f"월드 랭킹 {_places(d['rank'])}"])
    return maplecard.draw_ranking(d, cards.fetch_icons([d.get("avatar")])[0])


def _only(tab: str) -> dict:
    return {} if tab == "all" else {"tab": tab}


def _valorant(account: str, henrik_key: str, get, tab: str = "all") -> bytes:
    return Page(valorant.card(valorant.fetch(*split_riot_id(account), henrik_key, get), **_only(tab)), "valorant", tab, account)


def _overwatch(account: str, get, tab: str = "all") -> bytes:
    return Page(overwatch.card(overwatch.fetch(account, get), **_only(tab)), "overwatch", tab, account)


def show(name: str, game: str, account: str, henrik_key: str = "", get=_fast_get, nexon_key: str = "", steam_key: str = "",
         riot_key: str = "", tab: str = "all") -> tuple[list[str], list[tuple[str, bytes]]]:
    """What a friend sees for "종률이 롤 보여줘": a stats card, which says itself whose it is, wherever there is data to draw, and only when
    there is none the old text with the profile link, plus one line saying why. tab: the page of the card. Never raises."""
    from bot.games.accounts import describe
    files: list[tuple[str, bytes]] = []
    notes: list[str] = []

    def attempt(file: str, make) -> None:
        try:
            files.append((file, make()))
        except ProfileError as e:
            untagged = e.kind == "not_found" and game in ("lol", "riot", "valorant") and "#" not in account
            notes.append(ERRORS["no_tag"] if untagged else _error_line(e))
        except Exception:
            log.exception("stats card %s crashed", file)
            notes.append(_error_line(ProfileError("unavailable")))

    if game == "steam":
        from bot.games import steam
        if not steam_key:
            return [_error_line(ProfileError("no_steam_key"))], []
        attempt("steam.png", lambda: steam.card_for(account, steam_key))
        return notes, files
    if game in ("lol", "riot"):
        attempt("lol.png", lambda: _lol(account, riot_key, get, tab))
    if game == "valorant" or (game == "riot" and henrik_key):
        attempt("valorant.png", lambda: _valorant(account, henrik_key, get, tab))
    if game == "overwatch":
        attempt("overwatch.png", lambda: _overwatch(account, get, tab))
    if game == "maple":
        attempt("maple.png", lambda: _maple(account, nexon_key, get))
        if notes and nexon_key and not files:
            return notes, []
    if files:
        return notes, files
    return [*notes, describe(name, game, account, get)], []
