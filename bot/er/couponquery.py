"""Asking the bot about coupons after the fact: "이리 쿠폰 뭐 있음", "어제 올라온 쿠폰 다시", "지난 쿠폰".
It answers with the code, the reward, whether the period is over, and the coupon picture, for old coupons too."""
import re
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from bot.er.coupons import CATEGORIES, Coupon, parse_coupons, _MENTION
from bot.er.intent import _GAME_RE
from bot.er.news import KST, NewsError, OfficialNews, Post
from bot.er.patchnote import _OTHER_GAME_RE, parse_day

MAX_SHOWN = 3        # coupons per answer (each comes with its picture)
SCAN_PAGES = 3       # list pages per board scanned for old coupon posts (15 posts each)
SCAN_TTL_S = 300
_COUPON_WORD = re.compile(r"쿠폰|쿠번|쿠뽕")
_GLUED_GAME = re.compile(r"(?:이리|이터)(?=쿠폰|쿠번|쿠뽕)")  # "이리쿠폰알려줘": typed without spaces
_ASKING = re.compile(r"뭐|뭔|뭘|알려|보여|가르쳐|코드|번호|있[음나어냐을]|없[음나어냐]|다시|또|떴|뜸|어디|몇|언제|줘|줄래|공유|풀[렸리]|뿌[렸리]|올라|확인|궁금|모음|목록|리스트|끝")
_PAST = re.compile(r"지난|이전|예전|저번|끝난|만료|지나간|옛날|놓친|아까|전에")
_LATEST = re.compile(r"가장\s?최근|제일\s?최근|최신|방금\s?(?:뜬|올라온|나온)|마지막|젤\s?최근")
_OWN_WORDING = re.compile(r"이벤트\s?쿠폰|쿠폰\s?(?:코드|번호)|쿠번")
_ALL = re.compile(r"전부|전체|다\s?(?:알려|보여)|모든|모음|목록|리스트")
_DATE_IN_TEXT = re.compile(r"(?:(20\d{2})\s*[.\-/년]\s*)?(\d{1,2})\s*[.\-/월]\s*(\d{1,2})")
_TIME_IN_TEXT = re.compile(r"(\d{1,2}):(\d{2})")


@dataclass(frozen=True)
class CouponRequest:
    day: date | None = None   # "어제 올라온 쿠폰": the coupons posted that day (or the closest day)
    past: bool = False        # "지난 쿠폰", "끝난 쿠폰": the ones already over
    everything: bool = False  # "쿠폰 전부"
    latest: bool = False      # "가장 최근 쿠폰": just the newest one


def detect_coupon_request(text: str, context_game: bool = False, today: date | None = None) -> CouponRequest | None:
    if not _COUPON_WORD.search(text) or not _ASKING.search(text):
        return None
    named = bool(_GAME_RE.search(text) or _GLUED_GAME.search(text))
    if _OTHER_GAME_RE.search(text) and not named:
        return None
    # "이벤트 쿠폰" / "쿠폰 코드" are Eternal Return's own wording here, so they need no game name
    if not (named or context_game or _OWN_WORDING.search(text)):
        return None
    today = today or datetime.now(KST).date()
    return CouponRequest(day=parse_day(text, today), past=bool(_PAST.search(text)), everything=bool(_ALL.search(text)),
                         latest=bool(_LATEST.search(text)))


def expiry(c: Coupon) -> tuple[datetime | None, bool]:
    """(when the coupon stops working, whether it never does). The last date in the period text counts, a bare date
    runs to 23:59, and a year-less date takes the year of the post. (None, False) = can't tell."""
    text = c.expires or ""
    if "영구" in text or "상시" in text:
        return None, True
    found = list(_DATE_IN_TEXT.finditer(text))
    if not found:
        return None, False
    m = found[-1]
    posted = c.posted or datetime.now(KST).date()
    year = int(m.group(1)) if m.group(1) else posted.year
    try:
        day = date(year, int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None, False
    if not m.group(1) and day < posted - timedelta(days=30):
        day = date(year + 1, day.month, day.day)  # posted in December for a January end
    t = _TIME_IN_TEXT.search(text[m.end():])
    hour, minute = (int(t.group(1)), int(t.group(2))) if t else (23, 59)
    if hour == 24:
        hour, minute = 23, 59
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=KST), False


def is_over(c: Coupon, now: datetime) -> bool | None:
    end, forever = expiry(c)
    if forever:
        return False
    return None if end is None else now > end


def describe(c: Coupon, now: datetime) -> list[str]:
    """The messages for one coupon. With its picture (which shows reward, period and how to enter) the text is just
    whether it still works plus the copyable code, and the picture follows on its own so Discord shows it."""
    over = is_over(c, now)
    state = {True: "⏰ 기간 끝남", False: "✅ 아직 사용 가능", None: "🎁"}[over]
    if c.image:
        return [f"{state}\n```\n{c.code}\n```", c.image]
    lines = [f"🎁 **{c.name}** {'' if over is None else state}".rstrip(), "쿠폰 코드 ↓", f"```\n{c.code}\n```"]
    if c.reward:
        lines.append(f"보상: {c.reward}")
    if c.expires:
        lines.append(f"기간: {c.expires}")
    if not c.verified:
        lines.append("(갤러리 제보, 공식 확인 전)")
    if c.url:
        lines.append(f"<{c.url}>")
    return ["\n".join(lines)]


class CouponArchive:
    """Every coupon we can still find: the official boards (scanned on demand, cached a few minutes) plus the ones
    this bot announced itself (which also covers gallery tips)."""

    def __init__(self, news: OfficialNews, history=lambda: [], clock=time.time):
        self._news = news
        self._history = history
        self._clock = clock
        self._scan: tuple[float, list[Coupon]] | None = None

    def _site_coupons(self) -> list[Coupon]:
        if self._scan and self._clock() - self._scan[0] < SCAN_TTL_S:
            return self._scan[1]
        posts: dict[int, Post] = {}
        errors = 0
        for cat in CATEGORIES:
            for n in range(1, SCAN_PAGES + 1):
                try:
                    for p in self._news.posts(cat, n):
                        if _MENTION.search(p.title + p.summary):
                            posts[p.id] = p
                except NewsError:
                    errors += 1
                    break
        if errors >= len(CATEGORIES) * SCAN_PAGES and not posts:
            raise NewsError("coupon boards unreachable")
        out: list[Coupon] = []
        for p in sorted(posts.values(), key=lambda p: p.created, reverse=True)[:12]:
            try:
                text, images = self._news.article(p.id)
            except NewsError:
                continue
            out += parse_coupons(text, p, images)
        self._scan = (self._clock(), out)
        return out

    def all(self) -> list[Coupon]:
        """Newest first, one entry per code (the official post's details win over our own record)."""
        by_code: dict[str, Coupon] = {}
        for c in self._history():
            by_code[c.code] = c
        try:
            for c in self._site_coupons():
                by_code[c.code] = c
        except NewsError:
            if not by_code:
                raise
        return sorted(by_code.values(), key=lambda c: (c.posted or date.min, c.post_id), reverse=True)

    def find(self, req: CouponRequest, now: datetime | None = None) -> tuple[list[Coupon], str]:
        """(coupons to show, how they matched): "valid" / "recent" (nothing valid, the latest ones) / "past" /
        "day" (posted that day) / "near" (closest day, nothing on that one) / "none"."""
        now = now or datetime.now(KST)
        coupons = self.all()
        if not coupons:
            return [], "none"
        if req.day is not None:
            best = min(coupons, key=lambda c: abs(((c.posted or date.min) - req.day).days))
            gap = abs(((best.posted or date.min) - req.day).days)
            same = [c for c in coupons if c.posted == best.posted]
            return same[:MAX_SHOWN], "day" if gap == 0 else "near"
        if req.latest:
            return coupons[:1], "latest"
        if req.past:
            over = [c for c in coupons if is_over(c, now) is True]
            return (over or coupons)[:MAX_SHOWN], "past"
        valid = [c for c in coupons if is_over(c, now) is not True]
        if req.everything:
            return coupons[:MAX_SHOWN + 2], "recent"
        if valid:
            return valid[:MAX_SHOWN], "valid"
        return coupons[:MAX_SHOWN], "recent"


_INTRO = {
    "valid": ("지금 쓸 수 있는 거 이거임", "이거 아직 됨", "지금 되는 쿠폰 이거임"),
    "recent": ("지금 쓸 수 있는 건 없음. 최근 거 가져옴", "되는 쿠폰은 없고 최근 거 이거임"),
    "past": ("지난 거 이거임", "끝난 쿠폰 이거였음"),
    "latest": ("제일 최근 거 이거임", "가장 최근 쿠폰 이거임"),
    "day": ("그때 거 이거임", "그날 올라온 거 이거임"),
    "near": ("그날 쿠폰은 없고 제일 가까운 거 가져옴",),
    "none": ("쿠폰 못 찾겠음", "올라온 쿠폰이 안 보임"),
}


def answer_cards(archive: CouponArchive, req: CouponRequest, rng, now: datetime | None = None) -> tuple[str, list[tuple]]:
    """The reply to a coupon question as (one short line, cards): each card is ("coupon", coupon, over) for the card builder."""
    now = now or datetime.now(KST)
    coupons, mode = archive.find(req, now)
    return rng.choice(_INTRO[mode]), [("coupon", c, is_over(c, now)) for c in coupons]


def answer(archive: CouponArchive, req: CouponRequest, rng, now: datetime | None = None) -> list[str]:
    """The reply messages for a coupon question: one short line, then each coupon (facts, copyable code, picture)."""
    now = now or datetime.now(KST)
    coupons, mode = archive.find(req, now)
    out = [rng.choice(_INTRO[mode])]
    for c in coupons:
        out += describe(c, now)
    return out
