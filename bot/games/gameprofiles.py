"""A player's numbers for LoL (op.gg's page summary), Overwatch (Blizzard's public career page) and VALORANT (HenrikDev API,
needs a key), each parsed into a small record and drawn as a card. Every failure is a ProfileError (wfprofile's), so the
caller can say in one line why there is no picture."""
import html
import json
import re
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from bot.er.news import NewsError
from bot.games import cards
from bot.games.common import Cache, http_text
from bot.games.wfprofile import ProfileError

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


def _hours(text: str) -> int:
    """"371:15:48" -> 371 (hours)."""
    m = re.match(r"(\d[\d,]*):(\d\d):(\d\d)", text or "")
    return int(m.group(1).replace(",", "")) if m else 0


def _num(text: str) -> int:
    try:
        return int(re.sub(r"[^\d]", "", text or "") or 0)
    except ValueError:
        return 0


def _http_error(e: NewsError) -> ProfileError:
    msg = str(e)
    if any(c in msg for c in ("401", "403")):
        return ProfileError("denied", msg)
    if "404" in msg:
        return ProfileError("not_found", msg)
    return ProfileError("unavailable", msg)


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
    if p.wins is None and not p.champs and not p.tier:
        raise ProfileError("not_found", "nothing on the page")
    return p


_LOL_TIERS = {"Iron": "아이언", "Bronze": "브론즈", "Silver": "실버", "Gold": "골드", "Platinum": "플래티넘", "Emerald": "에메랄드",
              "Diamond": "다이아몬드", "Master": "마스터", "Grandmaster": "그랜드마스터", "Challenger": "챌린저", "Unranked": "언랭크"}


def _ko_tier(table: dict[str, str], text: str) -> str:
    return re.sub(r"[A-Za-z]+", lambda m: table.get(m.group(0), m.group(0)), text)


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
    stats = [("티어", tier), ("LP", f"{p.lp:,}" if p.lp is not None else "-"), ("랭크 게임", f"{games:,}판" if games else "-")]
    rows = [cards.Row(name, f"{w + l}게임 · {w}승 {l}패", w / (w + l) if w + l else 0, f"{round(100 * w / (w + l)) if w + l else 0}%", art=art, record=(w, l))
            for (name, w, l), art in zip(champs, arts)]
    return cards.render_card("lol", p.name, "솔로랭크", tier + (f" · {p.lp:,} LP" if p.lp is not None else ""), emblem, stats, rows,
                             "출처: op.gg · 데이터: Riot Data Dragon", "모스트 챔피언", art=arts[0] if arts else None,
                             record=(p.wins, p.losses or 0) if games else None)


# ------------------------------------------------------------------------------------------------------------ Overwatch
@dataclass
class OwProfile:
    name: str = ""
    title: str = ""
    ranks: list[tuple[str, str, str]] = field(default_factory=list)   # (role, tier, division)
    hours: int | None = None
    games: int | None = None
    wins: int | None = None
    losses: int | None = None
    heroes: list[tuple[str, int]] = field(default_factory=list)       # (hero, hours)
    hero_icons: list[str] = field(default_factory=list)
    rank_icon: str = ""
    rank_icons: list[str] = field(default_factory=list)               # one per entry of `ranks`
    avatar: str = ""
    namecard: str = ""
    mode: str = "경쟁전"


_OW_TIERS = {"Bronze": "브론즈", "Silver": "실버", "Gold": "골드", "Platinum": "플래티넘", "Diamond": "다이아몬드", "Master": "마스터",
             "Grandmaster": "그랜드마스터", "Champion": "챔피언"}
_OW_ROLES = {"tank": "돌격", "damage": "공격", "support": "지원", "open": "개방"}


def parse_overwatch(page: str) -> OwProfile:
    m = re.search(r'Profile-player--name">([^<]*)<', page)
    if not m:
        raise ProfileError("not_found", "no player name")
    p = OwProfile(name=html.unescape(m.group(1)).strip())
    t = re.search(r'Profile-player--title">([^<]*)<', page)
    p.title = html.unescape(t.group(1)).strip() if t else ""
    a = re.search(r'Profile-player--portrait" src="([^"]*)"', page)
    p.avatar = a.group(1) if a else ""
    # ranks (keyboard/mouse view): each role block names its role, tier and division in image file names
    cut = page.find("controller-view Profile-playerSummary--rankWrapper")
    head = page[:cut] if cut > 0 else page[:20000]
    for blk in re.findall(r'Profile-playerSummary--roleWrapper.*?(?=Profile-playerSummary--roleWrapper|$)', head, re.S):
        role = re.search(r"icons/role/(\w+)\.", blk)
        tier = re.search(r"Rank_(\w+?)Tier", blk)
        div = re.search(r"TierDivision_(\d)", blk)
        if role and tier:
            p.ranks.append((role.group(1), tier.group(1), div.group(1) if div else ""))
            badge = re.search(r'src="([^"]*icons/rank/Rank_\w+?Tier[^"]*\.png)"', blk)
            p.rank_icons.append(badge.group(1) if badge else "")
    ri = re.search(r'src="([^"]*icons/rank/Rank_\w+?Tier[^"]*\.png)"', head)
    p.rank_icon = ri.group(1) if ri else ""
    comp_hero = page.find("Profile-heroSummary--view competitive-view")
    quick_stats = page.find('blz-section class="stats quickPlay-view')
    comp_stats = page.find('blz-section class="stats competitive-view')

    def stat(section: str, label: str) -> str | None:
        mm = re.search(re.escape(label) + r'</p><p class="value">([^<]*)<', section)
        return mm.group(1) if mm else None

    comp_sec = page[comp_stats:] if comp_stats >= 0 else ""
    quick_sec = page[quick_stats:comp_stats] if quick_stats >= 0 and comp_stats > quick_stats else (page[quick_stats:] if quick_stats >= 0 else "")
    for sec, mode in ((comp_sec, "경쟁전"), (quick_sec, "빠른 대전")):
        games = stat(sec, "치른 게임")
        if games and _num(games):
            p.mode, p.games, p.wins, p.losses = mode, _num(games), _num(stat(sec, "승리한 게임") or ""), _num(stat(sec, "패배한 게임") or "")
            p.hours = _hours(stat(sec, "플레이 시간") or "")
            break
    hero_secs = [page[comp_hero:quick_stats if quick_stats > comp_hero else None]] if comp_hero >= 0 else []
    hero_secs.append(page[:comp_hero] if comp_hero > 0 else page)
    for sec in hero_secs if p.mode == "경쟁전" else hero_secs[::-1]:
        pairs = re.findall(r'Profile-progressBar--icon" src="([^"]*)">.*?Profile-progressBar-title">([^<]*)</div><div class="Profile-progressBar-description">([^<]*)<', sec, re.S)
        heroes, hero_icons = [], []
        for icon, name, desc in pairs:
            if not re.match(r"\d+:\d\d:\d\d", desc):
                break
            heroes.append((html.unescape(name).strip(), _hours(desc)))
            hero_icons.append(icon)
        if heroes:
            p.heroes, p.hero_icons = heroes, hero_icons
            break
    return p


def fetch_overwatch(account: str, get=_fast_get) -> OwProfile:
    name, sep, tag = account.partition("#")
    if not sep or not tag.strip().isdigit() or not name.strip():
        raise ProfileError("bad_account", account)
    url = f"https://overwatch.blizzard.com/ko-kr/career/{urllib.parse.quote(name.strip())}-{tag.strip()}/"
    pool = ThreadPoolExecutor(max_workers=1)
    card = pool.submit(_ow_namecard, name.strip(), tag.strip(), get)     # looked up beside the page, so it costs no extra waiting
    pool.shutdown(wait=False)
    try:
        page = _cache.get(url, 300, lambda: _retrying(get, url))
    except NewsError as e:
        raise _http_error(e) from e
    p = parse_overwatch(page)
    try:
        p.namecard = card.result(timeout=4)
    except Exception:
        p.namecard = ""                                                  # late or gone: the header shows the top hero instead
    return p


def _ow_namecard(name: str, tag: str, get) -> str:
    """The URL of the player's own name card (the career page does not carry it; OverFast does)."""
    url = f"https://overfast-api.tekrop.fr/players/{urllib.parse.quote(name)}-{tag}/summary"
    return _cache.get(url, 3600, lambda: json.loads(get(url)).get("namecard") or "")


def card_overwatch(p: OwProfile) -> bytes:
    rank = ", ".join(f"{_OW_ROLES.get(r, r)} {_ko_tier(_OW_TIERS, t)} {d}".strip() for r, t, d in p.ranks) or "랭크 없음"
    heroes = p.heroes[:5]
    urls = [p.avatar or None, p.namecard or None, *[u or None for u in p.rank_icons], *p.hero_icons[:len(heroes)]]
    avatar, namecard, *rest = cards.fetch_icons(urls)
    badges = [cards.Badge(_OW_ROLES.get(r, r), f"{_ko_tier(_OW_TIERS, t)} {d}".strip(), icon) for (r, t, d), icon in zip(p.ranks, rest)]
    arts = rest[len(p.rank_icons):]
    stats = [("플레이 시간", f"{p.hours:,}시간" if p.hours else "1시간 미만" if p.games else "-"), ("치른 게임", f"{p.games:,}판" if p.games else "-")]
    top = p.heroes[0][1] if p.heroes else 0
    rows = [cards.Row(n, "", h / top if top else 0, f"{h:,}시간", art=art) for (n, h), art in zip(heroes, arts)]
    return cards.render_card("overwatch", p.name, p.title or "프로필", f"경쟁전 {rank}", avatar, stats, rows,
                             f"기록은 {p.mode} 기준 · 출처: 블리자드 공식 프로필 (공개 프로필만)", "오래 한 영웅", photo=True, wide=namecard,
                             art=arts[0] if arts else None, record=(p.wins, p.losses or 0) if p.games and p.wins is not None else None,
                             record_title=p.mode, badges=badges)


# ------------------------------------------------------------------------------------------------------------- VALORANT
@dataclass
class ValProfile:
    name: str = ""
    tier: str = ""
    rr: int | None = None
    peak: str = ""
    seasons: list[tuple[str, str, int, int]] = field(default_factory=list)   # (season, end tier, wins, games)
    card: str = ""                                                           # id of the player card they wear


def parse_valorant(data) -> ValProfile:
    if not isinstance(data, dict) or not isinstance(data.get("data"), dict):
        raise ProfileError("not_found", "no data")
    d = data["data"]
    acc = d.get("account") if isinstance(d.get("account"), dict) else {}
    cur = d.get("current") if isinstance(d.get("current"), dict) else {}
    peak = d.get("peak") if isinstance(d.get("peak"), dict) else {}
    p = ValProfile(name=f"{acc.get('name', '')}#{acc.get('tag', '')}".strip("#"),
                   tier=str(((cur.get("tier") or {}) if isinstance(cur.get("tier"), dict) else {}).get("name") or ""),
                   rr=cur.get("rr") if isinstance(cur.get("rr"), int) else None,
                   peak=str(((peak.get("tier") or {}) if isinstance(peak.get("tier"), dict) else {}).get("name") or ""))
    for s in d.get("seasonal") if isinstance(d.get("seasonal"), list) else []:
        if not isinstance(s, dict) or not isinstance(s.get("games"), int) or not s["games"]:
            continue
        season = (s.get("season") or {}).get("short", "?") if isinstance(s.get("season"), dict) else "?"
        end = (s.get("end_tier") or {}).get("name", "") if isinstance(s.get("end_tier"), dict) else ""
        p.seasons.append((str(season), str(end), int(s.get("wins") or 0), s["games"]))
    if not p.tier and not p.seasons and not p.peak:
        raise ProfileError("not_found", "empty mmr")
    return p


def fetch_valorant(account: str, key: str, get=_fast_get, regions=("kr", "ap")) -> ValProfile:
    if not key:
        raise ProfileError("no_key")
    name, tag = split_riot_id(account)
    last: ProfileError | None = None
    for region in regions:
        url = f"https://api.henrikdev.xyz/valorant/v3/mmr/{region}/pc/{urllib.parse.quote(name)}/{urllib.parse.quote(tag)}"
        try:
            body = _retrying(get, url, {"Authorization": key})
            p = parse_valorant(json.loads(body))
            p.card = _val_card(name, tag, key, get)
            return p
        except NewsError as e:
            last = _http_error(e)
            if last.kind in ("denied", "unavailable"):
                raise last from e
        except ValueError as e:
            last = ProfileError("not_found", str(e))
        except ProfileError as e:
            last = e
    raise last or ProfileError("not_found")


def _val_card(name: str, tag: str, key: str, get) -> str:
    """The id of the player card on their account, "" if it can't be had (the header then does without)."""
    url = f"https://api.henrikdev.xyz/valorant/v2/account/{urllib.parse.quote(name)}/{urllib.parse.quote(tag)}"
    try:
        card = _cache.get(url, 3600, lambda: json.loads(get(url, {"Authorization": key})))["data"].get("card")
    except Exception:
        return ""
    return card if isinstance(card, str) and re.fullmatch(r"[0-9a-fA-F-]{36}", card) else ""


def _val_tiers(get=http_text) -> dict[str, str]:
    """"gold 1" -> that tier's icon URL (valorant-api.com, the newest episode's tier list)."""
    def load():
        tiers = json.loads(get("https://valorant-api.com/v1/competitivetiers"))["data"][-1]["tiers"]
        return {t["tierName"].strip().lower(): t.get("largeIcon") or t["smallIcon"] for t in tiers if t.get("tierName") and t.get("smallIcon")}
    return _cache.get("val_tiers", 6 * 3600, load)


def card_valorant(p: ValProfile, get=http_text) -> bytes:
    try:
        tiers = _val_tiers(get)
    except Exception:
        tiers = {}

    def icon_of(name):
        return tiers.get((name or "").strip().lower())

    seasons = p.seasons[-5:][::-1]
    wide = f"https://media.valorant-api.com/playercards/{p.card}/wideart.png" if p.card else None
    emblem, wide, *icons = cards.fetch_icons([icon_of(p.tier), wide, *[icon_of(end) for _, end, _, _ in seasons]])
    games = sum(s[3] for s in p.seasons)
    wins = sum(s[2] for s in p.seasons)
    stats = [("현재 RR", str(p.rr) if p.rr is not None else "-"), ("최고 티어", p.peak or "-"),
             ("기록한 판", f"{games}판" if games else "-")]
    rows = [cards.Row(f"{short} 시즌", f"{end or '-'} · {g}판 {w}승", w / g, f"{round(100 * w / g)}%", icon, record=(w, max(0, g - w)))
            for (short, end, w, g), icon in zip(seasons, icons)]
    return cards.render_card("valorant", p.name or "발로란트", "경쟁전", p.tier or "티어 정보 없음", emblem, stats, rows,
                             "출처: HenrikDev API · 그림: valorant-api.com", "시즌별 기록", wide=wide,
                             record=(wins, max(0, games - wins)) if games else None)


ERRORS = {
    "bad_account": "배틀태그는 '이름#숫자' 형식이어야 함 (예: Foo#1234)",
    "denied": "전적 사이트가 접근을 막음. 나중에 다시 해보셈",
    "no_key": "발로 전적 이미지는 아직 준비 중임",
    "not_found": "그 닉으로는 전적이 안 나옴. 닉이 틀렸거나 비공개일 수 있음",
    "unavailable": "전적 사이트가 지금 안 열림. 나중에 다시 물어보셈",
    "private": "그 스팀 프로필은 게임 세부 정보가 비공개라 못 봄. 스팀 프로필 > 프로필 수정 > 개인정보 설정에서 '게임 세부 정보'를 공개로 바꿔야 함",
    "no_steam_key": "스팀 조회는 아직 준비 중임",
}


def _error_line(e: ProfileError) -> str:
    from bot.games.wfprofile import error_line
    return ERRORS.get(e.kind) or error_line(e)


def _places(rank) -> str:
    return f"{int(rank):,}위" if str(rank).isdigit() else f"{rank}위"


def show(name: str, game: str, account: str, henrik_key: str = "", get=_fast_get, nexon_key: str = "", steam_key: str = "") -> tuple[list[str], list[tuple[str, bytes]]]:
    """What a friend sees for "종률이 롤 보여줘": a stats card (one short line with it) wherever there is data to draw, and only when
    there is none the old text with the profile link, plus one line saying why. Never raises."""
    import logging
    from bot.games.accounts import LABELS, describe, maple_data
    head = f"{name} {LABELS.get(game, game)}: {account}"
    files: list[tuple[str, bytes]] = []
    notes: list[str] = []

    def attempt(file: str, make) -> None:
        try:
            files.append((file, make()))
        except ProfileError as e:
            notes.append(_error_line(e))
        except Exception:
            logging.getLogger(__name__).exception("stats card %s crashed", file)
            notes.append(_error_line(ProfileError("unavailable")))

    if game in ("lol", "riot"):
        attempt("lol.png", lambda: card_lol(fetch_lol(account, get)))
    if game == "valorant" or (game == "riot" and henrik_key):
        attempt("valorant.png", lambda: card_valorant(fetch_valorant(account, henrik_key, get)))
    if game == "overwatch":
        attempt("overwatch.png", lambda: card_overwatch(fetch_overwatch(account, get)))
    if game == "steam":
        from bot.games import steam
        if not steam_key:
            return [_error_line(ProfileError("no_steam_key"))], []
        attempt("steam.png", lambda: steam.card_for(account, steam_key))
        return ([head, *notes], files) if files else (notes, [])
    if game == "maple" and nexon_key:   # the full character from Nexon's Open API; if it is down the ranking card below still works
        from bot.games import maplechar
        try:
            try:
                ranking = maple_data(account, get)   # a bonus line: the world rank, when the name is on the official ranking
            except Exception:
                ranking = None
            files += maplechar.cards_for(account, nexon_key, f"월드 랭킹 {_places(ranking['rank'])}" if ranking else "", get)
            return [head], files
        except ProfileError as e:
            if e.kind == "not_found":
                return [_error_line(e)], []
            logging.getLogger(__name__).warning("nexon api: %s", e)
        except Exception:
            logging.getLogger(__name__).exception("nexon api crashed")
        files.clear()
    if game == "maple":
        def maple():
            d = maple_data(account, get)
            if d is None:
                raise ProfileError("not_found", account)
            avatar = cards.fetch_icons([d.get("avatar")])[0]
            return cards.render_card("maple", d["name"], d["job"], f"Lv.{d['level']} · 월드 랭킹 {_places(d['rank'])}", avatar,
                                     [("레벨", f"Lv.{d['level']}"), ("직업", d["job"]), ("월드 랭킹", _places(d['rank']))],
                                     footer="출처: 메이플스토리 공식 랭킹 (랭킹에 오른 캐릭터만)")
        attempt("maple.png", maple)
    if files:
        return [head, *notes], files
    return [*notes, describe(name, game, account, get)], []
