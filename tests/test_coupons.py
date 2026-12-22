import json

import pytest

from bot.er.community import DcGallery, extract_codes, parse_rows, post_text
from bot.er.coupons import Coupon, CouponWatcher, announcement, parse_coupons
from bot.er.news import NewsError, OfficialNews, parse_article, parse_posts

IMG = "https://cdn.playeternalreturn.com/2026%2F11%2F03%2Fcoupon.png"


def article_html(body: str) -> str:
    return f'<html><div class="x"><div class="er-article-detail__content er-article-content">{body}</div></div></html>'


def listing(*posts) -> str:
    return json.dumps({"total_page": 1, "articles": [
        {"id": i, "created_at": "2026-11-09T01:00:00.000000Z", "url": f"https://playeternalreturn.com/posts/news/{i}",
         "i18ns": {"ko_KR": {"title": t, "summary": s, "is_hidden": False}}} for i, t, s in posts]})


class FakeSite:
    """list payloads per category and article pages per id, both editable between rounds"""
    def __init__(self):
        self.lists = {"event": listing(), "news": listing()}
        self.pages = {}
        self.article_calls = 0

    def get(self, path: str) -> str:
        if path.startswith("/api/v1/posts/news"):
            cat = path.split("category=")[1].split("&")[0]
            return self.lists[cat]
        self.article_calls += 1
        return self.pages[int(path.split("/posts/news/")[1].split("?")[0])]


@pytest.fixture
def site():
    return FakeSite()


def watcher(site, tmp_path, gallery=None):
    t = {"now": 1793761200.0}  # 2026-11-09 03:00 UTC, two hours after the test posts were made
    w = CouponWatcher(OfficialNews(site.get, clock=lambda: t["now"]), tmp_path / "coupons.json", clock=lambda: t["now"], gallery=gallery)
    return w, t


COUPON_BODY = (f'<p>안녕하세요.</p><p>쿠폰 코드 : SEASON13GLORY</p><p>쿠폰 유효 기간 : 2026.11.10(화) 23:59 (KST)까지</p>'
               f'<p>쿠폰 리워드 : 600 이벤트 NP + 스킨 데이터 세트</p><p><img src="{IMG}"></p><h5>최근 게시글</h5><p>쿠폰 코드 : NOTTHIS1</p>')


def test_article_text_and_images():
    text, images = parse_article(article_html("<h5> 제목 </h5><p>가 <b>나</b></p><p><br></p><p><img src='//cdn.x/a.png'></p>"))
    assert text == "**제목**\n가 나"
    assert images == ["https://cdn.x/a.png"]


def test_coupon_parsing_reads_code_reward_expiry_and_image():
    text, images = parse_article(article_html(COUPON_BODY))
    post = parse_posts(json.loads(listing((7, "개발팀과의 만남 쿠폰 안내", "쿠폰"))), "event")[0]
    (c,) = parse_coupons(text, post, images)
    assert (c.code, c.reward, c.image) == ("SEASON13GLORY", "600 이벤트 NP + 스킨 데이터 세트", IMG)
    assert c.expires == "2026.11.10(화) 23:59 (KST)까지"
    assert c.name == "개발팀과의 만남 쿠폰 안내"  # the intro is a sentence, so the post title names it
    assert "NOTTHIS1" not in announcement(c)


def test_two_coupons_in_one_post_keep_their_own_rewards():
    body = ("<p>A 쿠폰</p><p>- 쿠폰 번호: AAAA1111</p><p>- 쿠폰 리워드: 첫째</p>"
            "<p>B 쿠폰</p><p>- 쿠폰 번호: BBBB2222</p><p>- 쿠폰 리워드: 둘째</p>")
    text, _ = parse_article(article_html(body))
    post = parse_posts(json.loads(listing((7, "제목", ""))), "event")[0]
    a, b = parse_coupons(text, post)
    assert (a.code, a.reward, a.name) == ("AAAA1111", "첫째", "A 쿠폰")
    assert (b.code, b.reward, b.name) == ("BBBB2222", "둘째", "B 쿠폰")


def codes_in(body: str, title: str = "제목") -> list[str]:
    text, _ = parse_article(article_html(body))
    return [c.code for c in parse_coupons(text, parse_posts(json.loads(listing((7, title, ""))), "news")[0])]


FAN_GAME_BODY = ("<p>게임 바로가기 : https://game.example.app/</p><p>디스코드 : https://discord.gg/s8abcdef</p>"
                 "<p>이터널 리턴 인게임 보상은 지급되지 않습니다.</p>")


def test_a_post_about_something_else_is_not_a_coupon():
    assert codes_in(FAN_GAME_BODY, "팬메이드 게임 '블토체스' 오픈 안내") == []   # "디스코드 : https" once went out as a coupon
    assert codes_in("<p>입장 코드 : ROOM1234</p>", "커스텀 대회 안내") == []     # a code, but nobody says coupon


def test_in_a_coupon_post_only_the_coupon_code_counts():
    body = ("<p>디스코드 : yunsoo1234</p><p>QR코드 : SCANME12</p><p>전화번호 : 02-1234-5678</p>"
            "<p>쿠폰 코드 : https://example.com/coupon</p>{}")
    assert codes_in(body.format(""), "쿠폰 안내") == []
    for line in ("쿠폰 코드 : REAL2026", "쿠폰코드: REAL2026", "- 쿠폰 번호: REAL2026", "코드 : REAL2026"):
        assert codes_in(body.format(f"<p>{line}</p>"), "쿠폰 안내") == ["REAL2026"], line


def test_a_link_recorded_as_a_coupon_is_dropped_from_the_history(site, tmp_path):
    rows = [{"code": c, "name": "x", "url": "https://x/1", "post_id": 1, "posted": "2026-11-27"} for c in ("https", "REAL2026")]
    (tmp_path / "coupons.json").write_text(json.dumps({"seeded": True, "history": rows}), encoding="utf-8")
    w, _ = watcher(site, tmp_path)
    assert [c.code for c in w.history()] == ["REAL2026"]


def test_announcement_puts_the_code_alone_in_a_copyable_block():
    msg = announcement(Coupon("ABC12345", None, None, "이름", "https://x/1", 1, IMG))
    assert msg == "🎁 **이리 쿠폰 떴음**\n```\nABC12345\n```"   # with the picture, only the copyable code is text
    plain = announcement(Coupon("ABC12345", "NP 200", "10월 19일까지", "이름", "https://x/1", 1, None))
    assert "```\nABC12345\n```" in plain and "보상: NP 200" in plain and "기간: 10월 19일까지" in plain  # no picture: facts in text
    assert "공식 확인 전" in announcement(Coupon("ABC12345", None, None, "이름", "https://x/1", 1, None, verified=False))


def test_first_round_only_remembers_then_new_coupon_is_found(site, tmp_path):
    site.lists["event"] = listing((1, "예전 쿠폰 안내", ""))
    site.pages[1] = article_html("<p>쿠폰 코드 : OLDCODE11</p>")
    w, _ = watcher(site, tmp_path)
    assert w.check() == []                      # first round: a coupon that is already out is noted, not announced
    assert w.check() == []                      # ...and stays quiet afterwards
    site.lists["event"] = listing((2, "새 쿠폰 안내", ""), (1, "예전 쿠폰 안내", ""))
    site.pages[2] = article_html(COUPON_BODY)
    (c,) = w.check()
    assert c.code == "SEASON13GLORY"
    w.confirm(c)
    assert w.check() == []                      # announced once, never again


def test_unconfirmed_coupon_is_offered_again(site, tmp_path):
    w, _ = watcher(site, tmp_path)
    w.check()
    site.lists["news"] = listing((5, "쿠폰 안내", ""))
    site.pages[5] = article_html(COUPON_BODY)
    assert len(w.check()) == 1
    assert len(w.check()) == 1                  # posting failed (never confirmed): it comes back


def test_code_added_to_an_existing_post_later(site, tmp_path):
    w, t = watcher(site, tmp_path)
    w.check()
    site.lists["news"] = listing((5, "개발팀과의 만남 쿠폰 안내", "쿠폰"))
    site.pages[5] = article_html("<p>쿠폰은 방송 중에 공개됩니다.</p>")
    assert w.check() == []                      # post is up, no code yet
    site.pages[5] = article_html(COUPON_BODY)
    (c,) = w.check()                            # code appears on the next round
    assert c.code == "SEASON13GLORY"


def test_announced_post_is_barely_refetched(site, tmp_path):
    w, _ = watcher(site, tmp_path)
    w.check()
    site.lists["news"] = listing((5, "쿠폰 안내", "쿠폰"))
    site.pages[5] = article_html(COUPON_BODY)
    w.confirm(w.check()[0])
    before = site.article_calls
    for _ in range(5):
        w.check()
    assert site.article_calls == before         # done posts are only glanced at every ~10 minutes


def test_state_survives_restart(site, tmp_path):
    w, _ = watcher(site, tmp_path)
    w.check()
    site.lists["news"] = listing((5, "쿠폰 안내", ""))
    site.pages[5] = article_html(COUPON_BODY)
    w.confirm(w.check()[0])
    w2, _ = watcher(site, tmp_path)
    assert w2.check() == []


def test_one_board_down_is_fine_both_down_raises(site, tmp_path):
    w, _ = watcher(site, tmp_path)
    w.check()
    good = site.get
    def flaky(path):
        if "category=event" in path:
            raise NewsError("down")
        return good(path)
    w._news._get = flaky
    assert w.check() == []
    w._news._get = lambda p: (_ for _ in ()).throw(NewsError("down"))
    with pytest.raises(NewsError):
        w.check()


# --- the gallery -------------------------------------------------------------

def gallery_page(*rows) -> str:
    return "".join(f'<tr class="ub-content us-post" data-no="{no}" data-type="{kind}"><td class="gall_tit ub-word"><a href="x"><b>{title}</b></a></td></tr>'
                   for no, kind, title in rows)


def post_page(body: str) -> str:
    return f'<div class="write_div" style="x"><div>{body}</div></div><div class="other">쿠폰 코드 : NOTTHIS9</div>'


class FakeGallery:
    def __init__(self):
        self.page = gallery_page()
        self.posts = {}

    def get(self, path: str) -> str:
        if "/lists/" in path:
            return self.page
        return self.posts[int(path.split("no=")[1])]


def test_gallery_row_and_code_extraction():
    rows = parse_rows(gallery_page((9, "icon_notice", "쿠폰 모음집"), (10, "icon_txt", "지금 쿠폰 떴다")))
    assert [(r.no, r.is_notice) for r in rows] == [(9, True), (10, False)]
    text = post_text(post_page("지금 쿠폰 코드 : <b>ER2026HOT</b> 입력하셈<br>https://youtube.com/watch?v=abcdef123"))
    assert extract_codes(text) == [("ER2026HOT", None, None)]
    assert "NOTTHIS9" not in text
    assert extract_codes("쿠폰 어디서 받음?\n코드 있음?") == []   # no code-like token: nothing
    assert extract_codes("쿠폰 떴음?\n디스코드 abcdef123 들어오셈") == []   # "코드" inside "디스코드"


def test_gallery_tip_is_unverified_and_first_round_is_silent(site, tmp_path):
    g = FakeGallery()
    g.page = gallery_page((9, "icon_notice", "이터널 리턴 쿠폰 모음집"), (100, "icon_txt", "점심 뭐먹음"))
    g.posts[9] = post_page("쿠폰 코드 : KNOWN111")
    w, _ = watcher(site, tmp_path, DcGallery(g.get))
    assert w.check_gallery() == []
    g.page = gallery_page((9, "icon_notice", "이터널 리턴 쿠폰 모음집"), (102, "icon_txt", "쿠폰 떴다"), (101, "icon_txt", "점심 뭐먹음 2"), (100, "icon_txt", "점심 뭐먹음"))
    g.posts[102] = post_page("코드: FRESH2026 개꿀")
    (c,) = w.check_gallery()
    assert (c.code, c.verified, c.image) == ("FRESH2026", False, None)
    assert "no=102" in c.url
    w.confirm(c)
    assert w.check_gallery() == []
