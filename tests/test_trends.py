import pytest

from bot.er.community import DcGallery, GalleryRow
from bot.er.news import NewsError
from bot.er.trends import TrendWatcher, build_trend, detect_trend_request


def row(no, title, recs=0, views=0, replies=0, kind="icon_txt"):
    return GalleryRow(no, title, kind, views, recs, replies, "2026-11-09 16:00:00")


def test_detecting_a_trend_question():
    from bot.er.trends import GALLERIES
    d = detect_trend_request
    assert d("요즘 이리갤 뭐 얘기함") == ["eternal_return"]
    assert d("이리갤 분위기 어때") == ["eternal_return"]
    assert d("이리 요즘 핫한 글 알려줘") == ["eternal_return"]
    assert d("롤갤 요즘 뭐 얘기함") == ["lol"]
    assert d("발로란트 요즘 핫한 거 뭐임") == ["valorant"]
    assert d("옵치랑 워프 갤러리 분위기 어때") == ["overwatch", "warframe"]       # several named
    assert d("요즘 게임 갤러리들 뭐가 핫함") == list(GALLERIES)                    # "all of them"
    assert d("요즘 핫이슈 뭐임", context_key="lol") == ["lol"]                       # the chat was about LoL
    assert d("갤러리 분위기 어때") == list(GALLERIES)                               # a gallery, no game, no context: all
    assert d("요즘 핫이슈 뭐임") is None                                             # no gallery, no game, no context
    assert d("이리 전적 보여줘") is None                                             # no trend word
    assert d("메이플 갤 근황") == ["maple"] and d("워프갤 난리남") == ["warframe"]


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


def test_the_internet_as_a_whole_and_google_searches():
    from bot.er.trends import GALLERIES, google_trends
    d = detect_trend_request
    assert d("요즘 인터넷 뭐가 유행임") == ["internet"]
    assert d("디시 개념글 뭐 올라옴 요즘 핫한거") == ["internet"]
    assert d("요즘 밈 뭐가 핫함") == ["internet"]
    assert d("롤갤이랑 인터넷 분위기") == ["lol", "internet"]            # a game's gallery plus the whole internet
    assert d("요즘 게임 갤러리들 뭐가 핫함") == list(GALLERIES) and "internet" in GALLERIES
    feed = ("<rss><channel><title>Daily Search Trends</title><item><title>정지선</title><ht:approx_traffic>2000+</ht:approx_traffic></item>"
            "<item><title>lg전자</title><ht:approx_traffic>500+</ht:approx_traffic></item></channel></rss>")
    assert google_trends(lambda url: feed) == [("정지선", "2000+"), ("lg전자", "500+")]   # the feed's own title is not a search


def test_a_search_result_showing_up_is_no_trend_question():
    # real chat: "환산 주스탯에 내가 검색해도 진작에 뜨고 …" in a maple chat got the 메갤 gallery's posts as an answer
    assert detect_trend_request("환산 주스탯에 내가 검색해도 진작에 뜨고 분석도 다했겠다 느려터진 구세대 ai같으니라고", "maple") is None
    assert detect_trend_request("요즘 뜨고 있는 거 뭐임", "maple") == ["maple"]
