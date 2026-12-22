"""Watches the official Eternal Return news/event boards for coupon posts, so the server hears about a new
coupon code before most players do. A post is read as soon as it appears (and re-read for a while when a
"쿠폰 안내" post goes up first and the code is added later). Nothing here talks to Discord."""
import json
import logging
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from dataclasses import asdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from bot.er.community import DcGallery, _STOP, _URL, extract_codes, is_coupon_title
from bot.er.intent import _GAME_RE
from bot.er.news import KST, NewsError, OfficialNews, Post
from bot.er.patchnote import _OTHER_GAME_RE, parse_day

log = logging.getLogger("yunsoo.coupons")

CATEGORIES = ("event", "news")
RECHECK_S = 12 * 3600  # a coupon post younger than this is re-read every round, in case the code is added to it later
NOTICE_RECHECK_S = 300
DONE_RECHECK_EVERY = 20  # ...but once its code has been announced, only every 20th round (~10 minutes)
_MENTION = re.compile(r"쿠폰")
# "코드" has to be its own word (or glued to "쿠폰"): "디스코드 : ..." and "전화번호 : ..." are not coupon codes
_CODE = re.compile(r"(?:쿠폰\s*|(?<![가-힣A-Za-z]))(?:코드|번호)\s*(?:는|은|:|：)\s*[`'\"“‘]?\s*([A-Za-z0-9][A-Za-z0-9\-]{3,39})(?![A-Za-z0-9\-])")
_REWARD = re.compile(r"(?:쿠폰\s*)?(?:리워드|보상)\s*(?:은|는|:|：)\s*(.+)")
_EXPIRY = re.compile(r"(?:쿠폰\s*)?(?:유효\s*기간|사용\s*기간|기간)\s*(?:은|는|:|：)\s*(.+)")


@dataclass(frozen=True)
class Coupon:
    code: str
    reward: str | None
    expires: str | None
    name: str
    url: str
    post_id: int
    image: str | None = None  # the coupon banner from the official post
    verified: bool = True     # False for a tip from the gallery
    posted: date | None = None  # the day (KST) it was posted


def parse_coupons(text: str, post: Post, images: list[str] | None = None) -> list[Coupon]:
    """Every coupon code in an article body, each with the reward and validity listed around it. A post that never
    says "쿠폰" has none, and a link is never a code."""
    if not _MENTION.search(f"{post.title}\n{post.summary}\n{text}"):
        return []
    lines = _URL.sub(" ", text).split("\n")
    hits = [(i, m.group(1)) for i, l in enumerate(lines) for m in [_CODE.search(l)] if m]
    def heading(l: str) -> bool:  # "미스틱 퓨어 바니 수아의 선물 쿠폰": names a coupon; a whole sentence does not
        return l.rstrip().endswith("쿠폰") and len(l) <= 60 and ":" not in l and "：" not in l

    # each coupon's block starts at its heading line (up to 3 lines above its code) and runs to the next coupon's block
    starts = []
    for n, (i, _) in enumerate(hits):
        floor = hits[n - 1][0] + 1 if n else 0
        starts.append(next((j for j in range(i - 1, max(floor, i - 4) - 1, -1) if heading(lines[j])), i))
    out, seen = [], set()
    for n, (i, code) in enumerate(hits):
        if code.upper() in seen:
            continue
        seen.add(code.upper())
        hi = starts[n + 1] if n + 1 < len(hits) else len(lines)
        window = lines[starts[n]:hi] + (lines[:starts[n]] if n == 0 else [])  # only the first may borrow lines from above
        reward = next((m.group(1).strip() for l in window for m in [_REWARD.search(l)] if m), None)
        expires = next((m.group(1).strip() for l in window for m in [_EXPIRY.search(l)] if m), None)
        name = lines[starts[n]].strip(" -*") if starts[n] != i and heading(lines[starts[n]]) else ""
        out.append(Coupon(code, reward, expires, name or post.title, post.url, post.id, images[0] if images else None,
                          posted=post.day))
    return out


def announcement(c: Coupon) -> str:
    """The message for a new coupon. The code sits alone in a fenced block (Discord gives it a copy button, and on a
    phone one long-press copies just the code). With the official picture attached (reward, period and how to enter
    are all in it) that is all the text there is; without one the facts are written out."""
    head = "🎁 **이리 쿠폰 떴음**" if c.verified else "👀 **갤러리에 쿠폰 제보 올라옴** (공식 확인 전)"
    if c.image:
        return f"{head}\n```\n{c.code}\n```"
    lines = [f"{head} — {c.name}", "쿠폰 코드 ↓", f"```\n{c.code}\n```"]
    if c.reward:
        lines.append(f"보상: {c.reward}")
    if c.expires:
        lines.append(f"기간: {c.expires}")
    lines.append("입력: 인게임 옵션 → 서비스 → 쿠폰")
    lines.append(f"<{c.url}>")
    return "\n".join(lines)


class CouponWatcher:
    def __init__(self, news: OfficialNews, state_path: Path, clock: Callable[[], float] = time.time,
                 gallery: DcGallery | None = None):
        self._news = news
        self._gallery = gallery
        self._path = Path(state_path)
        self._clock = clock
        self._round = 0
        self._notice_at = 0.0
        self._state = self._load()

    def _load(self) -> dict:
        try:
            s = json.loads(self._path.read_text(encoding="utf-8"))
            return {"seeded": bool(s.get("seeded")), "seen": set(s.get("seen", [])), "codes": set(s.get("codes", [])),
                    "done": set(s.get("done", [])), "dc_last": int(s.get("dc_last") or 0), "history": list(s.get("history", []))}
        except (OSError, ValueError):
            return {"seeded": False, "seen": set(), "codes": set(), "done": set(), "dc_last": 0, "history": []}

    def _save(self) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            data = {"seeded": self._state["seeded"], "seen": sorted(self._state["seen"])[-500:],
                    "codes": sorted(self._state["codes"])[-500:], "done": sorted(self._state["done"])[-100:],
                    "dc_last": self._state.get("dc_last", 0), "history": self._state["history"][-60:]}
            self._path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        except OSError:
            log.exception("could not save coupon state")

    def _posts(self) -> list[Post]:
        posts, errors = {}, 0
        for cat in CATEGORIES:
            try:
                for p in self._news.posts(cat):
                    posts[p.id] = p
            except NewsError as e:
                errors += 1
                log.warning("coupon watch: %s list failed: %s", cat, e)
        if errors == len(CATEGORIES):
            raise NewsError("no board could be read")
        return sorted(posts.values(), key=lambda p: p.created)

    def check(self) -> list[Coupon]:
        """Coupons not announced yet (call confirm() for each after it is posted). The very first round only
        remembers what is already on the boards, so a restart or a fresh install never floods the server."""
        posts = self._posts()
        st = self._state
        if not st["seeded"]:
            st["seen"] |= {p.id for p in posts}
            now = datetime.fromtimestamp(self._clock(), tz=timezone.utc)
            for p in posts:  # coupons that are already out are not news: note their codes, say nothing
                if now - p.created < timedelta(seconds=RECHECK_S) and _MENTION.search(p.title + p.summary):
                    try:
                        text, images = self._news.article(p.id, fresh=True)
                    except NewsError:
                        continue
                    codes = {c.code for c in parse_coupons(text, p, images)}
                    if codes:
                        st["codes"] |= codes
                        st["done"].add(p.id)
            st["seeded"] = True
            self._save()
            log.info("coupon watch started, %d existing posts noted", len(posts))
            return []
        now = datetime.fromtimestamp(self._clock(), tz=timezone.utc)
        self._round += 1
        found: list[Coupon] = []
        dirty = False
        for p in posts:
            fresh = p.id not in st["seen"]
            recheck = now - p.created < timedelta(seconds=RECHECK_S) and bool(_MENTION.search(p.title + p.summary))
            if recheck and p.id in st["done"]:
                recheck = self._round % DONE_RECHECK_EVERY == 0  # its coupon is out already: only glance back now and then
            if not fresh and not recheck:
                continue  # almost every round ends here, with just the two small list requests made
            try:
                text, images = self._news.article(p.id, fresh=True)
            except NewsError as e:
                log.warning("coupon watch: post %s unreadable: %s", p.id, e)
                continue
            new = [c for c in parse_coupons(text, p, images) if c.code not in st["codes"]]
            if new:
                found.extend(new)
            elif fresh:
                st["seen"].add(p.id)
                dirty = True
        if dirty:
            self._save()
        return found

    def history(self) -> list[Coupon]:
        """Coupons this bot has announced (kept across restarts), oldest first."""
        out = []
        for h in self._state["history"]:
            try:
                if h["code"].lower() in _STOP:  # a link that was once mistaken for a coupon
                    continue
                posted = date.fromisoformat(h["posted"]) if h.get("posted") else None
                out.append(Coupon(h["code"], h.get("reward"), h.get("expires"), h.get("name") or "", h.get("url") or "",
                                  int(h.get("post_id") or 0), h.get("image"), bool(h.get("verified", True)), posted))
            except (KeyError, ValueError, TypeError, AttributeError):
                continue
        return out

    def check_gallery(self) -> list[Coupon]:
        """Tips from the DCinside gallery: new coupon-titled posts, and the pinned coupon collection when it changes."""
        if self._gallery is None:
            return []
        rows = self._gallery.rows()
        st = self._state
        coupon_notices = [r for r in rows if r.is_notice and is_coupon_title(r.title)]
        newest = max((r.no for r in rows if not r.is_notice), default=0)
        if not st.get("dc_last"):
            for r in coupon_notices:  # first round: only remember what is there
                try:
                    st["codes"] |= {c for c, _, _ in extract_codes(self._gallery.text(r.no))}
                except NewsError as e:
                    log.warning("gallery notice %s unreadable: %s", r.no, e)
            st["dc_last"] = newest
            self._save()
            log.info("gallery watch started at post %d", newest)
            return []
        found: list[Coupon] = []
        todo = [r for r in rows if not r.is_notice and r.no > st["dc_last"] and is_coupon_title(r.title)]
        if self._clock() - self._notice_at >= NOTICE_RECHECK_S:  # the pinned collection is big; look at it every few minutes
            self._notice_at = self._clock()
            todo += coupon_notices
        for r in sorted(todo, key=lambda r: r.no):
            try:
                codes = extract_codes(self._gallery.text(r.no))
            except NewsError as e:
                log.warning("gallery post %s unreadable: %s", r.no, e)
                continue
            for code, reward, expires in codes:
                if code not in st["codes"] and all(c.code != code for c in found):
                    found.append(Coupon(code, reward, expires, r.title[:60], f"https://gall.dcinside.com/mgallery/board/view/?id=bser&no={r.no}",
                                        r.no, None, False, datetime.fromtimestamp(self._clock(), KST).date()))
        st["dc_last"] = max(st["dc_last"], newest)
        self._save()
        return found

    def confirm(self, coupon: Coupon) -> None:
        self._state["codes"].add(coupon.code)
        self._state["seen"].add(coupon.post_id)
        if coupon.verified:
            self._state["done"].add(coupon.post_id)
        row = asdict(coupon)
        row["posted"] = coupon.posted.isoformat() if coupon.posted else None
        self._state["history"] = [h for h in self._state["history"] if h.get("code") != coupon.code] + [row]  # what was told, for "지난 쿠폰"
        self._save()
