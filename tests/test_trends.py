import pytest

from bot.er.community import DcGallery, GalleryRow
from bot.er.news import NewsError
from bot.er.trends import TrendWatcher, build_trend


def row(no, title, recs=0, views=0, replies=0, kind="icon_txt"):
    return GalleryRow(no, title, kind, views, recs, replies, "2026-11-09 16:00:00")


def test_build_trend_ranks_filters_and_counts():
    concept = [row(1, "리오 너프 소식", recs=18, views=1100, replies=43), row(2, "요즘 레니 쎄냐", recs=30, views=900),
               row(3, "야짤 올림", recs=99), row(4, "공지", recs=50, kind="icon_notice")]
    recent = [row(10, "리오 지금 어때", recs=2, views=300, replies=9), row(11, "점심 뭐먹지", views=5), row(12, "리오 vs 레니 뭐가 낫냐", recs=1, views=100),
              row(13, "레니 티어 얼마나", views=60), row(14, "리오 빌드 질문", views=40), row(15, "후방주의 그림", recs=9)]
    t = build_trend(concept, recent, ["리오", "레니", "나타폰"], blocklist=["금지어"])
    assert [r.no for r in t.concept] == [2, 1]                        # most recommended first; the crude and the notice are gone
    assert t.hot_now[0].no == 10 and all(r.no != 15 for r in t.hot_now)
    assert t.characters[0][0] == "리오"                                # 리오 is named in the most titles
    assert dict(t.characters)["레니"] >= 3
    text = t.facts()
    assert "리오 너프 소식 (추천 18, 조회 1,100, 댓글 43)" in text and "야짤" not in text and "[이리갤 제목에 자주 나온 캐릭터·영웅]" in text


def test_blocklist_words_never_reach_the_facts():
    t = build_trend([row(1, "금지어 포함 글", recs=5)], [row(2, "멀쩡한 글", recs=1, views=100)], [], blocklist=["금지어"])
    assert "금지어" not in t.facts() and "멀쩡한 글" in t.facts()


class FakeGallery:
    def __init__(self, concept, recent):
        self.concept, self.recent, self.calls = concept, recent, []

    def rows(self, recommended=False, page=1):
        self.calls.append((recommended, page))
        return self.concept if recommended else self.recent


def test_snapshot_is_cached_and_costs_three_requests():
    g = FakeGallery([row(1, "리오 너프", recs=5)], [row(2, "글", recs=1, views=100)])
    t = {"now": 1000.0}
    w = TrendWatcher(g, clock=lambda: t["now"])
    first = w.snapshot()
    assert g.calls == [(True, 1), (False, 1), (False, 2)]
    assert w.snapshot() is first and len(g.calls) == 3                 # cached for a few minutes
    w.snapshot(pages=1)
    assert len(g.calls) == 5                                           # the one-page version (used for "all galleries") is its own, smaller request
    t["now"] += 200
    w.snapshot()
    assert len(g.calls) == 8                                           # then refreshed


def test_an_unreachable_or_empty_gallery_is_an_error():
    class Down(FakeGallery):
        def rows(self, recommended=False, page=1):
            raise NewsError("down")

    with pytest.raises(NewsError):
        TrendWatcher(Down([], [])).snapshot()
    with pytest.raises(NewsError):
        TrendWatcher(FakeGallery([], [])).snapshot()
