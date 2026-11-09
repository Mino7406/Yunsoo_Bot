"""dak.gg's own JSON API (er.dakgg.io). Unofficial and keyless, so every failure is expected to happen sometimes:
callers get ErError("notfound" | "unavailable") and decide what to say. Responses are cached to stay polite."""
import hashlib
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from pathlib import Path

from bot.er.stats import _parse_time

BASE = "https://er.dakgg.io/api/v1"
HEADERS = {"User-Agent": "Mozilla/5.0", "Referer": "https://dak.gg/", "Accept": "application/json"}
TIMEOUT_S = 15
PROFILE_TTL_S = 300
STATIC_TTL_S = 24 * 3600
CHARACTER_STATS_TTL_S = 3600  # dak.gg refreshes these a few times a day; one 75 KB download an hour is plenty
MAX_PAGES = 15  # 20 games per page


class ErError(Exception):
    def __init__(self, kind: str, detail: str = ""):
        super().__init__(f"{kind}: {detail}")
        self.kind = kind  # "notfound" (no such player) or "unavailable" (site down / changed / blocked)


def _abs(url: str) -> str:
    return "https:" + url if url.startswith("//") else url


def _http_fetch(path: str) -> dict:
    req = urllib.request.Request(BASE + path, headers=HEADERS)
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read()).get("error", {}).get("message", "")
        except Exception:
            msg = ""
        raise ErError("notfound" if e.code == 404 and msg == "player" else "unavailable", f"{e.code} {msg}") from e
    except (urllib.error.URLError, TimeoutError, ValueError, OSError) as e:
        raise ErError("unavailable", str(e)) from e


def _http_download(url: str) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=TIMEOUT_S) as r:
        return r.read()


class DakClient:
    def __init__(self, fetch: Callable[[str], dict] | None = None, cache_dir: Path = Path("cache/er"),
                 clock: Callable[[], float] = time.time, download: Callable[[str], bytes] | None = None):
        self._fetch = fetch or _http_fetch
        self._dir = Path(cache_dir)
        self._clock = clock
        self._download = download or _http_download
        self._mem: dict[str, tuple[float, dict]] = {}
        self._static: dict[str, dict] = {}

    def _get(self, path: str, ttl: float = PROFILE_TTL_S) -> dict:
        hit = self._mem.get(path)
        if hit and self._clock() - hit[0] < ttl:
            return hit[1]
        data = self._fetch(path)
        self._mem[path] = (self._clock(), data)
        return data

    def current_season(self) -> tuple[str, int]:
        seasons = self._get("/data/seasons", STATIC_TTL_S).get("seasons", [])
        cur = next((s for s in seasons if s.get("isCurrent")), None) or (seasons[-1] if seasons else None)
        if cur is None:
            raise ErError("unavailable", "no seasons")
        return cur["key"], cur["id"]

    def profile(self, nickname: str) -> dict:
        key, _ = self.current_season()
        return self._get(f"/players/{urllib.parse.quote(nickname)}/profile?season={key}")

    def matches(self, nickname: str, page: int = 1) -> dict:
        return self._get(f"/players/{urllib.parse.quote(nickname)}/matches?page={page}")

    def matches_since(self, nickname: str, since_iso: str, max_pages: int = MAX_PAGES) -> list[dict]:
        """Newest-first games, paging until one older than `since_iso` shows up (so the window is covered)."""
        since = _parse_time(since_iso)
        out: list[dict] = []
        for page in range(1, max_pages + 1):
            rows = self.matches(nickname, page).get("matches", [])
            out.extend(rows)
            last = _parse_time(rows[-1].get("startDtm")) if rows else None
            if not rows or last is None or since is None or last < since:
                break
        return out

    # --- static names and icons: loaded once a day, kept on disk so a restart needs no network -----------------------
    def _static_map(self, kind: str, path: str, root: str, icon_key: str) -> dict[int, tuple[str, str]]:
        if kind in self._static:
            return self._static[kind]
        file = self._dir / f"{kind}.json"
        rows = None
        try:
            saved = json.loads(file.read_text(encoding="utf-8"))
            if self._clock() - saved["at"] < STATIC_TTL_S:
                rows = {int(k): (v[0], v[1]) for k, v in saved["data"].items()}
        except (OSError, ValueError, KeyError):
            pass
        if rows is None:
            items = self._fetch(path).get(root, [])
            rows = {int(i["id"]): (i.get("name", ""), _abs(i.get(icon_key, ""))) for i in items if "id" in i}
            try:
                self._dir.mkdir(parents=True, exist_ok=True)
                file.write_text(json.dumps({"at": self._clock(), "data": {str(k): list(v) for k, v in rows.items()}},
                                           ensure_ascii=False), encoding="utf-8")
            except OSError:
                pass
        self._static[kind] = rows
        return rows

    def character_stats(self) -> dict:
        """Per-character (and weapon) win/top-3/pick numbers and S–D tiers for the current patch, Diamond+, last 3 days."""
        return self._get("/character-stats", CHARACTER_STATS_TTL_S)

    def characters(self) -> dict[int, tuple[str, str]]:
        return self._static_map("characters", "/data/characters", "characters", "imageUrl")

    def items(self) -> dict[int, tuple[str, str]]:
        return self._static_map("items", "/data/items", "items", "imageUrl")

    def tiers(self) -> dict[int, tuple[str, str]]:
        return self._static_map("tiers", "/data/tiers", "tiers", "iconUrl")

    def image(self, url: str) -> bytes | None:
        """Icon/portrait bytes (cached on disk by URL), or None if it can't be had — cards draw a placeholder."""
        if not url:
            return None
        url = _abs(url)
        file = self._dir / "img" / (hashlib.sha1(url.encode()).hexdigest() + ".bin")
        try:
            return file.read_bytes()
        except OSError:
            pass
        try:
            data = self._download(url)
        except Exception:
            return None
        try:
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(data)
        except OSError:
            pass
        return data
