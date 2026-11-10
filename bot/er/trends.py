"""What the game galleries on DCinside are talking about (recommended and fresh posts, cached a few minutes). Only the meme learner
reads it; the bot no longer tells people about gallery posts in chat."""
import re
import time
from collections import Counter
from dataclasses import dataclass

from bot.er.community import DcGallery, GalleryRow
from bot.er.news import NewsError
from bot.gameinfo import GAMES, _mentions

TTL_S = 180
RECENT_PAGES = 2          # 50 posts a page: a few minutes of one gallery
MAX_TITLE = 44
GALLERIES = {             # game key -> (DCinside gallery id, how people call it)
    "eternal_return": ("bser", "이리갤"), "lol": ("leagueoflegends6", "롤갤"), "valorant": ("valorant", "발로갤"),
    "overwatch": ("overwatch2", "옵치갤"), "warframe": ("warframe", "워프갤"), "maple": ("maplestory_new", "메갤"),
    # the internet as a whole: DCinside's real-time best (the best posts of every gallery, tagged "[에갤]" etc.), plus Google's searches
    "internet": ("dcbest", "디시 실시간 베스트"),
}
# titles that should never be repeated in chat: explicit or crude
_CRUDE = re.compile(r"후방|19금|야짤|ㅇㅎ|떡감|섹[스시]|좆|자지|보지|씹[년놈]|ㅅㅅ|딸[딸감]|노모|성인\s?(?:물|짤)")
_STOP = {"이거", "저거", "그거", "이게", "그게", "근데", "진짜", "너무", "그냥", "아니", "오늘", "내일", "이번", "지금", "질문", "후기", "추천", "공유", "사람",
         "생각", "이리", "이터", "이터널", "리턴", "게임", "캐릭", "해서", "하는", "하면", "있는", "없는", "같은", "이런", "저런", "그런", "어떻게", "왜냐", "때문",
         "아직", "다시", "먼저", "그리고", "하지만", "정말", "이제", "다들", "혹시", "그럼", "일단", "역시", "솔직히", "약간", "계속", "갑자기", "처음", "메이플", "발로란트",
         "워프레임", "오버워치", "롤", "발로", "옵치", "워프", "스토리", "리그", "레전드"}
_JOSA = re.compile(r"(?:이랑|에서|으로|한테|까지|부터|이다|이야|입니다|이네|인데|이나|에게|보다|처럼|만큼|이고|이면|이라|라서|라고)$|(?:이|가|은|는|을|를|의|도|만|에|로|랑|과|와|야|임|음|함|냐|죠|요|네)$")


@dataclass(frozen=True)
class Trend:
    concept: list[GalleryRow]      # recommended posts (개념글), most recommended first
    hot_now: list[GalleryRow]      # fresh posts that drew the most reaction
    words: list[tuple[str, int]]   # words that keep coming up in titles
    characters: list[tuple[str, int]]  # characters / heroes named in titles

    def facts(self, label: str = "이리갤") -> str:
        def row(i: int, r: GalleryRow) -> str:
            return f"{i}. {r.title[:MAX_TITLE]} (추천 {r.recs}, 조회 {r.views:,}, 댓글 {r.replies})"
        lines = [f"[{label} 개념글 (추천 많이 받은 글)]", *(row(i, r) for i, r in enumerate(self.concept, 1))]
        if self.hot_now:
            lines += [f"[{label} 방금 올라온 글 중 반응 좋은 것]", *(row(i, r) for i, r in enumerate(self.hot_now, 1))]
        if self.characters:
            lines.append(f"[{label} 제목에 자주 나온 캐릭터·영웅] " + ", ".join(f"{n}({c})" for n, c in self.characters))
        if self.words:
            lines.append(f"[{label} 자주 나오는 말] " + ", ".join(f"{w}({c})" for w, c in self.words))
        return "\n".join(lines)


def _tokens(title: str) -> set[str]:
    out = set()
    for t in re.findall(r"[가-힣A-Za-z0-9]{2,}", title):
        base = _JOSA.sub("", t) if len(t) >= 3 else t
        if len(base) >= 2 and base not in _STOP and not base.isdigit():
            out.add(base)
    return out


def build_trend(concept: list[GalleryRow], recent: list[GalleryRow], names: list[str], blocklist=()) -> Trend:
    def ok(r: GalleryRow) -> bool:
        t = r.title.lower()
        return not r.is_notice and not _CRUDE.search(r.title) and not any(w in t for w in blocklist)

    concept = sorted((r for r in concept if ok(r)), key=lambda r: (-r.recs, -r.views))[:6]
    cand = [r for r in recent if ok(r)]
    hot = sorted((r for r in cand if r.recs + r.replies + r.views // 50 > 0), key=lambda r: (-(r.recs * 8 + r.replies * 3 + r.views // 25)))[:5]
    pool = {r.no: r for r in [*cand, *concept]}
    counts: Counter[str] = Counter()
    chars: Counter[str] = Counter()
    name_set = {n for n in names if len(n) >= 2}
    for r in pool.values():
        for t in _tokens(r.title):
            counts[t] += 1
        for n in name_set:
            if n in r.title and re.search(rf"(?<![가-힣]){re.escape(n)}", r.title):  # the cheap substring test first: few names match
                chars[n] += 1
    words = [(w, c) for w, c in counts.most_common(40) if c >= 3 and w not in chars][:8]
    return Trend(concept, hot, words, chars.most_common(5) if chars else [])


class TrendWatcher:
    def __init__(self, gallery: DcGallery, names=lambda: [], blocklist=(), clock=time.time):
        self._gallery = gallery
        self._names = names
        self._blocklist = list(blocklist)
        self._clock = clock
        self._cached: dict[int, tuple[float, Trend]] = {}

    def snapshot(self, pages: int = RECENT_PAGES) -> Trend:
        hit = self._cached.get(pages)
        if hit and self._clock() - hit[0] < TTL_S:
            return hit[1]
        concept = self._gallery.rows(recommended=True)
        recent: list[GalleryRow] = []
        for page in range(1, pages + 1):
            try:
                recent += self._gallery.rows(page=page)
            except NewsError:
                if page == 1:
                    raise
                break
        trend = build_trend(concept, recent, list(self._names()), self._blocklist)
        if not trend.concept and not trend.hot_now:
            raise NewsError("nothing to report from the gallery")
        self._cached[pages] = (self._clock(), trend)
        return trend
