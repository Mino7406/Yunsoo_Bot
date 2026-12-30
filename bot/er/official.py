"""Eternal Return's official Open API (open-api.bser.io): the source for player records.

Keyed (x-api-key) and limited to about one request per second, so every call goes through one lock + throttle and
responses are cached. Failures surface as ErError("notfound" | "unavailable"), like the old dak.gg client.
Names come from the game's own localisation files; the official API has no images, so portraits and item icons are
fetched from ercraft.net's asset folder (cached on disk)."""
import hashlib
import json
import re
import concurrent.futures
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from datetime import datetime

from pathlib import Path

from bot.er.client import ErError
from bot.er.stats import KST, _parse_time

BASE = "https://open-api.bser.io"
TIMEOUT_S = 15
MIN_INTERVAL_S = 0.12       # gap between request starts (~8/s); the documented 1/s is not enforced, but 429 is still retried
RETRY_AFTER_S = 1.1         # wait before retrying a 429
RETRIES = 3
WORKERS = 6                 # parallel downloads / independent lookups
USER_TTL_S = 600
PAGE_TTL_S = 300
RANK_TTL_S = 600
STATIC_TTL_S = 24 * 3600
GAME_TTL_S = 24 * 3600      # a finished game never changes
SQUAD = 3                   # teamMode for the ladder (1 solo, 2 duo, 3 squad)
MAX_PAGES = 12              # 10 games per page
MISSING_TTL_S = 3600
ASSET_BASE = "https://ercraft.net/assets"
# tier emblems: the official API has none, so dak.gg's static picture of each tier (cached on disk like the portraits)
TIER_IMAGE_IDS = {"아이언": 1, "브론즈": 2, "실버": 3, "골드": 4, "플래티넘": 5, "다이아몬드": 6, "메테오라이트": 63, "미스릴": 66,
                  "데미갓": 7, "이터니티": 8}
TIER_IMAGE_URL = "https://cdn.dak.gg/assets/er/images/rank/full/{}.png"
# the half-length pictures (336 x 266) of every skin: dak.gg's character list says where each one is
ART_LIST_URL = "https://er.dakgg.io/api/v1/data/characters?hl=ko"
SEASON_LIST_URL = "https://er.dakgg.io/api/v1/data/seasons?hl=ko"
ARMOR_GROUPS = {"Head": "head", "Chest": "chest", "Arm": "arm-accessory", "Leg": "leg"}
WEAPON_GROUPS = {"OneHandSword": "dagger", "TwoHandSword": "two-handed-sword", "DirectFire": "shuriken",   # the site names these folders
                 "HighAngleFire": "throw", "VFArm": "vf-prosthetic", "CrossBow": "crossbow"}                                       # after the in-game weapon class


def slugify(name: str) -> str:
    """"Shooting Star Jacket" -> "shooting-star-jacket"; "O.D.I" -> "o-d-i"; apostrophes just vanish."""
    return re.sub(r"[^a-z0-9]+", "-", name.lower().replace("'", "").replace("’", "")).strip("-")


def slug_variants(name: str) -> list[str]:
    """Spellings the site might use for one item: apostrophes dropped or as a dash; the plain name for -crimson/-dawn recolours."""
    out = [slugify(name), slugify(name.replace("'", " ").replace("’", " "))]
    out += [v.rsplit("-", 1)[0] for v in list(out) if v.endswith(("-crimson", "-dawn"))]
    return list(dict.fromkeys(v for v in out if v))


def weapon_group(weapon_type: str) -> str:
    return WEAPON_GROUPS.get(weapon_type) or re.sub(r"(?<!^)(?=[A-Z])", "-", weapon_type).lower()


def _quiet(job):
    try:
        return job()
    except Exception:
        return None


def _download(url: str) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=TIMEOUT_S) as r:
        return r.read()


class OfficialClient:
    def __init__(self, api_key: str, fetch: Callable[[str], dict] | None = None, clock: Callable[[], float] = time.time,
                 sleep: Callable[[float], None] = time.sleep, cache_dir: Path = Path("cache/er"),
                 text: Callable[[str], str] | None = None, download: Callable[[str], bytes] | None = None):
        self._key = api_key
        self._dir = Path(cache_dir)
        self._text = text or (lambda url: _download(url).decode("utf-8", "replace"))
        self._download = download or _download
        self._static: dict[str, dict] = {}
        self._missing: dict[str, float] = {}   # urls that 404'd, so a card isn't slowed by asking again every time
        self._clock = clock
        self._sleep = sleep
        self._lock = threading.Lock()
        self._last_call = 0.0
        self._fetch = fetch or self._http
        self._mem: dict[str, tuple[float, dict]] = {}

    # --- transport ----------------------------------------------------------------------------------------------
    def _http(self, path: str) -> dict:
        """One request. Only the *start* of each request is spaced out (under the lock), so lookups can overlap in flight."""
        body: dict = {}
        for attempt in range(RETRIES):
            with self._lock:
                wait = MIN_INTERVAL_S - (self._clock() - self._last_call)
                if wait > 0:
                    self._sleep(wait)
                self._last_call = self._clock()
            req = urllib.request.Request(BASE + path, headers={"x-api-key": self._key, "Accept": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:
                    body = json.loads(r.read())
            except urllib.error.HTTPError as e:
                try:
                    body = json.loads(e.read())
                except Exception:
                    body = {}
                body.setdefault("code", e.code)
            except (urllib.error.URLError, TimeoutError, ValueError, OSError) as e:
                raise ErError("unavailable", str(e)) from e
            if body.get("code") != 429 or attempt == RETRIES - 1:
                return body
            self._sleep(RETRY_AFTER_S * (attempt + 1))       # too many requests: back off, then try again
        return body

    def _get(self, path: str, ttl: float = PAGE_TTL_S) -> dict:
        hit = self._mem.get(path)
        if hit and self._clock() - hit[0] < ttl:
            return hit[1]
        data = self._fetch(path)
        code = data.get("code", 200)
        if code == 404:
            raise ErError("notfound", path)
        if code != 200:
            raise ErError("unavailable", f"{code} {data.get('message', '')}")
        self._mem[path] = (self._clock(), data)
        return data

    # --- player -------------------------------------------------------------------------------------------------
    def current_season(self) -> tuple[str, int]:
        seasons = self._get("/v2/data/Season", STATIC_TTL_S).get("data", [])
        cur = next((s for s in seasons if s.get("isCurrent")), None) or (seasons[-1] if seasons else None)
        if cur is None:
            raise ErError("unavailable", "no seasons")
        return self._season_names().get(cur["seasonID"]) or cur.get("seasonName", ""), cur["seasonID"]

    def _season_names(self) -> dict[int, str]:
        """{season id: "시즌 13"}: the official list only has "Season22". {} if it can't be had (asked again after a while)."""
        if "seasons" not in self._static and self._clock() - self._missing.get(SEASON_LIST_URL, -MISSING_TTL_S) >= MISSING_TTL_S:
            try:
                self._static["seasons"] = {int(x["id"]): x["name"] for x in json.loads(self._text(SEASON_LIST_URL))["seasons"]}
            except Exception:
                self._missing[SEASON_LIST_URL] = self._clock()
        return self._static.get("seasons", {})

    def season_start(self) -> datetime | None:
        """When the current season began (KST), or None if the list doesn't say."""
        seasons = self._get("/v2/data/Season", STATIC_TTL_S).get("data", [])
        cur = next((x for x in seasons if x.get("isCurrent")), None) or (seasons[-1] if seasons else {})
        try:
            return datetime.strptime(cur["seasonStart"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=KST)
        except (KeyError, ValueError, TypeError):
            return None

    def _user(self, nickname: str) -> dict:
        data = self._get(f"/v1/user/nickname?query={urllib.parse.quote(nickname)}", USER_TTL_S)
        user = data.get("user") or {}
        if not user.get("userId"):
            raise ErError("notfound", nickname)
        return user

    def player_name(self, nickname: str) -> str:
        """The nickname as the game spells it (raises notfound if there is no such player)."""
        return self._user(nickname).get("nickname") or nickname

    def rank(self, nickname: str) -> dict:
        """{"mmr", "rank"} on the current season's squad ladder; zeros when unranked."""
        uid = self._user(nickname)["userId"]
        _, sid = self.current_season()
        row = self._get(f"/v1/rank/uid/{urllib.parse.quote(uid)}/{sid}/{SQUAD}", RANK_TTL_S).get("userRank") or {}
        return {"mmr": row.get("mmr", 0) or 0, "rank": row.get("rank", 0) or 0}

    def _page(self, nickname: str, next_id: int | None, ttl: float = PAGE_TTL_S) -> dict:
        uid = urllib.parse.quote(self._user(nickname)["userId"])
        return self._get(f"/v1/user/games/uid/{uid}" + (f"?next={next_id}" if next_id else ""), ttl)

    def matches(self, nickname: str, page: int = 1, fresh: bool = False) -> dict:
        """One page (10 games, newest first). Later pages are reached by following the `next` cursor.
        `fresh` skips the short cache for the first page (the watcher wants to see a game that just ended)."""
        cur = self._page(nickname, None, 0 if fresh else PAGE_TTL_S)
        for _ in range(page - 1):
            if not cur.get("next"):
                return {"matches": []}
            cur = self._page(nickname, cur["next"])
        return {"matches": cur.get("userGames", []), "next": cur.get("next")}

    def matches_since(self, nickname: str, since_iso: str, max_pages: int = MAX_PAGES) -> list[dict]:
        """Newest-first games, following the cursor until one older than `since_iso` shows up."""
        since = _parse_time(since_iso)
        out: list[dict] = []
        cur = self._page(nickname, None)
        for _ in range(max_pages):
            rows = cur.get("userGames", [])
            out.extend(rows)
            last = _parse_time(rows[-1].get("startDtm")) if rows else None
            if not rows or not cur.get("next") or last is None or since is None or last < since:
                break
            cur = self._page(nickname, cur["next"])
        return out

    def game_players(self, game_id: int) -> list[dict]:
        """Everyone who played one game (nickname, teamNumber, gameRank, characterNum ...)."""
        return self._get(f"/v1/games/{int(game_id)}", GAME_TTL_S).get("userGames", [])

    def game_players_many(self, game_ids: list[int]) -> dict[int, list[dict]]:
        """Several games' rosters at once (independent requests, so they run side by side)."""
        def one(gid: int):
            try:
                return gid, self.game_players(gid)
            except ErError:
                return gid, []
        with concurrent.futures.ThreadPoolExecutor(WORKERS) as pool:
            return dict(pool.map(one, game_ids))

    def prefetch(self, portraits: list[tuple[int, int]] = (), items: list[int] = ()) -> None:
        """Pull character pictures (character id, skin) and item icons into the disk cache in parallel, before a card needs them."""
        jobs = [lambda c=c, k=k: self.art(c, k) or self.portrait(c, k) for c, k in set(portraits)] + [lambda i=i: self.item_icon(i) for i in set(items)]
        if len(jobs) < 2:
            for job in jobs:
                job()
            return
        with concurrent.futures.ThreadPoolExecutor(WORKERS) as pool:
            list(pool.map(lambda job: _quiet(job), jobs))

    # --- names (game localisation files) and icons (ercraft.net) ------------------------------------------------
    def _l10n(self, language: str, prefix: str) -> dict[int, str]:
        """{code: text} for the keys "<prefix>/<code>" of one language file, kept on disk for a day."""
        kind = f"l10n-{language}-{prefix.replace('/', '_')}"
        if kind in self._static:
            return self._static[kind]
        file = self._dir / f"{kind}.json"
        rows = None
        try:
            saved = json.loads(file.read_text(encoding="utf-8"))
            if self._clock() - saved["at"] < STATIC_TTL_S:
                rows = {int(k): v for k, v in saved["data"].items()}
        except (OSError, ValueError, KeyError):
            pass
        if rows is None:
            path = self._get(f"/v1/l10n/{language}", STATIC_TTL_S).get("data", {}).get("l10Path")
            if not path:
                raise ErError("unavailable", "no l10n path")
            try:
                body = self._text(path)
            except Exception as e:
                raise ErError("unavailable", str(e)) from e
            head = prefix + "/"
            rows = {}
            for line in body.splitlines():
                key, sep, value = line.partition("┃")
                if sep and key.startswith(head) and key[len(head):].isdigit():
                    rows[int(key[len(head):])] = value
            try:
                self._dir.mkdir(parents=True, exist_ok=True)
                file.write_text(json.dumps({"at": self._clock(), "data": {str(k): v for k, v in rows.items()}}, ensure_ascii=False),
                                encoding="utf-8")
            except OSError:
                pass
        self._static[kind] = rows
        return rows

    def character_names(self) -> dict[int, str]:
        return self._l10n("Korean", "Character/Name")

    def item_paths(self) -> dict[int, list[str]]:
        """{item code: ["weapons/bow/failnaught", ...]} - candidate paths under ercraft.net/assets/items (no extension)."""
        if "items" in self._static:
            return self._static["items"]
        file = self._dir / "item_paths2.json"
        try:
            saved = json.loads(file.read_text(encoding="utf-8"))
            if self._clock() - saved["at"] < STATIC_TTL_S:
                self._static["items"] = {int(k): v for k, v in saved["data"].items()}
                return self._static["items"]
        except (OSError, ValueError, KeyError):
            pass
        names = self._l10n("English", "Item/Name")
        paths: dict[int, list[str]] = {}
        for kind, group_of in (("ItemWeapon", lambda r: "weapons/" + weapon_group(r.get("weaponType", ""))),
                               ("ItemArmor", lambda r: "armor/" + ARMOR_GROUPS.get(r.get("armorType", ""), ""))):
            for row in self._get(f"/v2/data/{kind}", STATIC_TTL_S).get("data", []):
                name = names.get(row.get("code"))
                if name and not group_of(row).endswith("/"):
                    paths[row["code"]] = [f"{group_of(row)}/{v}" for v in slug_variants(name)]
        try:
            self._dir.mkdir(parents=True, exist_ok=True)
            file.write_text(json.dumps({"at": self._clock(), "data": {str(k): v for k, v in paths.items()}}), encoding="utf-8")
        except OSError:
            pass
        self._static["items"] = paths
        return paths

    def killer_names(self) -> dict[str, str]:
        """{"haze": "헤이즈"}: the English character name the game logs for a killer -> the Korean name, keyed lower-case, letters only."""
        english = self._l10n("English", "Character/Name")
        korean = self.character_names()
        return {"".join(ch for ch in en.lower() if ch.isalnum()): korean[cid] for cid, en in english.items() if cid in korean}

    def image(self, url: str) -> bytes | None:
        """Icon/portrait bytes (cached on disk by URL), or None if it can't be had - cards draw a placeholder."""
        if not url:
            return None
        file = self._dir / "img" / (hashlib.sha1(url.encode()).hexdigest() + ".bin")
        try:
            return file.read_bytes()
        except OSError:
            pass
        if self._clock() - self._missing.get(url, -MISSING_TTL_S) < MISSING_TTL_S:
            return None
        try:
            data = self._download(url)
        except Exception:
            self._missing[url] = self._clock()
            return None
        try:
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(data)
        except OSError:
            pass
        return data

    def portrait(self, character_id: int, skin_code: int = 0) -> bytes | None:
        """The skin that was played if the site has it (the default skin, code ...000, it hasn't), else the character art."""
        if skin_code and skin_code % 1000:
            data = self.image(f"{ASSET_BASE}/skins/{skin_code}.webp")
            if data:
                return data
        return self.image(f"{ASSET_BASE}/characters/{character_id}.webp")

    def _art_urls(self) -> dict[int, str]:
        """{skin code: picture URL}; a character id stands for its default skin. Kept on disk for a day; {} if the list can't be had
        (asked again after a while, so the cards make do with the small portraits meanwhile)."""
        if "arts" in self._static:
            return self._static["arts"]
        file = self._dir / "arts.json"
        try:
            saved = json.loads(file.read_text(encoding="utf-8"))
            if self._clock() - saved["at"] < STATIC_TTL_S:
                self._static["arts"] = {int(k): v for k, v in saved["data"].items()}
                return self._static["arts"]
        except (OSError, ValueError, KeyError):
            pass
        if self._clock() - self._missing.get(ART_LIST_URL, -MISSING_TTL_S) < MISSING_TTL_S:
            return {}
        urls: dict[int, str] = {}
        try:
            for ch in json.loads(self._text(ART_LIST_URL))["characters"]:
                for i, skin in enumerate(ch.get("skins") or []):
                    url = skin.get("imageUrl") or ""
                    if url:
                        urls[int(skin["id"])] = url = "https:" + url if url.startswith("//") else url
                        if i == 0:
                            urls[int(ch["id"])] = url
        except Exception:
            self._missing[ART_LIST_URL] = self._clock()
            return {}
        try:
            self._dir.mkdir(parents=True, exist_ok=True)
            file.write_text(json.dumps({"at": self._clock(), "data": {str(k): v for k, v in urls.items()}}), encoding="utf-8")
        except OSError:
            pass
        self._static["arts"] = urls
        return urls

    def art(self, character_id: int, skin_code: int = 0) -> bytes | None:
        """The half-length picture of the skin that was played, else of the default skin, else None (cards then use portrait())."""
        urls = self._art_urls()
        for key in dict.fromkeys((skin_code, character_id)):
            data = self.image(urls.get(key, ""))
            if data:
                return data
        return None

    def tier_image(self, tier: str) -> bytes | None:
        """The emblem of a tier: "플래티넘 2 · 312 RP" -> 플래티넘's. None for an unknown tier or if it can't be had."""
        tid = TIER_IMAGE_IDS.get((tier or "").split(" ")[0])
        return self.image(TIER_IMAGE_URL.format(tid)) if tid is not None else None

    def item_icon(self, item_id: int) -> bytes | None:
        for path in self.item_paths().get(item_id, []):
            data = self.image(f"{ASSET_BASE}/items/{path}.webp")
            if data:
                return data
        return None
