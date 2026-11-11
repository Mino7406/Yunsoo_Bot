import json
import random
from datetime import date, datetime

from bot.er.coupons import Coupon
from bot.er.couponquery import CouponArchive, CouponRequest, answer, describe, detect_coupon_request, expiry, is_over
from bot.er.news import KST, OfficialNews

TODAY = date(2026, 11, 9)
NOW = datetime(2026, 11, 9, 12, 0, tzinfo=KST)


def ask(text, context=False):
    return detect_coupon_request(text, context_game=context, today=TODAY)


def coupon(code, expires, posted, **kw):
    return Coupon(code, kw.get("reward"), expires, kw.get("name", code + " 쿠폰"), f"https://site/{code}", kw.get("post_id", 1),
                  kw.get("image"), True, posted)


def test_detecting_a_coupon_question():
    assert ask("이리 쿠폰 뭐 있음") == CouponRequest()
    assert ask("이리 지난 쿠폰 다시 알려줘").past
    assert ask("이리 어제 올라왔던 쿠폰 다시").day == date(2026, 11, 8)
    assert ask("이리 10월 19일 쿠폰 코드 뭐였지").day == date(2026, 10, 19)
    assert ask("쿠폰 코드 뭐야", context=True) == CouponRequest()   # a game chat needs no game name
    assert ask("이리 쿠폰 전부 보여줘").everything
    assert ask("쿠폰 코드 뭐야") == CouponRequest()                  # "쿠폰 코드" is the game's own wording: no game name needed
    assert ask("점심 쿠폰 뭐 있음") is None                          # a coupon with no game and no coupon wording
    assert ask("이리 쿠폰 받았다 ㅋㅋ") is None                       # not a question
    assert ask("워프레임 쿠폰 뭐 있음", context=True) is None        # another game


def test_expiry_reading():
    assert expiry(coupon("A", "2026.11.10(화) 23:59 (KST)까지", TODAY))[0] == datetime(2026, 11, 10, 23, 59, tzinfo=KST)
    assert expiry(coupon("B", "10월 19일 05:00 (KST)까지", date(2026, 10, 14)))[0] == datetime(2026, 10, 19, 5, 0, tzinfo=KST)
    assert expiry(coupon("C", "10월 15일(목) 점검 후 ~ 10월 29일(목) 점검 전까지", date(2026, 10, 14)))[0].day == 29   # the last date counts
    assert expiry(coupon("D", "영구", TODAY)) == (None, True)
    assert expiry(coupon("E", None, TODAY)) == (None, False)
    assert expiry(coupon("F", "12월 30일까지", date(2026, 12, 20)))[0].year == 2026
    assert expiry(coupon("G", "1월 5일까지", date(2026, 12, 20)))[0].year == 2027   # posted in December, ends in January


def test_is_over():
    assert is_over(coupon("A", "2026.11.10(화) 23:59 (KST)까지", TODAY), NOW) is False
    assert is_over(coupon("B", "10월 19일 05:00 (KST)까지", date(2026, 10, 14)), NOW) is True
    assert is_over(coupon("C", None, TODAY), NOW) is None
    assert is_over(coupon("D", "영구", TODAY), NOW) is False


def test_describe_has_state_copyable_code_and_picture():
    live, pic = describe(coupon("LIVE1", "2026.11.10(화) 23:59 (KST)까지", TODAY, image="https://img/1.png"), NOW)
    assert live == "✅ 아직 사용 가능\n```\nLIVE1\n```"   # the picture carries reward, period and how to enter: no more text
    assert pic == "https://img/1.png"
    over, _ = describe(coupon("OVER1", "10월 19일 05:00 (KST)까지", date(2026, 10, 14), image="https://img/2.png"), NOW)
    assert over.startswith("⏰ 기간 끝남")
    old, = describe(coupon("OLD1", "10월 19일 05:00 (KST)까지", date(2026, 10, 14), reward="NP 200"), NOW)  # no picture: facts in text
    assert "⏰ 기간 끝남" in old and "보상: NP 200" in old and "기간: 10월 19일" in old


def archive(coupons):
    return CouponArchive(OfficialNews(lambda p: json.dumps({"articles": []})), history=lambda: coupons)


COUPONS = [
    coupon("NEW", "2026.11.10(화) 23:59 (KST)까지", date(2026, 11, 3), post_id=3939, image="https://img/new.png"),
    coupon("MID", "10월 19일 05:00 (KST)까지", date(2026, 10, 14), post_id=3897, image="https://img/mid.png"),
    coupon("OLD", "9월 30일 23:59 (KST)까지", date(2026, 9, 24), post_id=3800),
]


def test_default_shows_what_still_works_then_falls_back_to_recent():
    got, mode = archive(COUPONS).find(CouponRequest(), NOW)
    assert (mode, [c.code for c in got]) == ("valid", ["NEW"])
    over = [c for c in COUPONS if c.code != "NEW"]
    got, mode = archive(over).find(CouponRequest(), NOW)
    assert (mode, [c.code for c in got]) == ("recent", ["MID", "OLD"])


def test_past_shows_finished_coupons():
    got, mode = archive(COUPONS).find(CouponRequest(past=True), NOW)
    assert (mode, [c.code for c in got]) == ("past", ["MID", "OLD"])


def test_a_day_finds_that_days_coupon_or_the_closest():
    got, mode = archive(COUPONS).find(CouponRequest(day=date(2026, 10, 14)), NOW)
    assert (mode, [c.code for c in got]) == ("day", ["MID"])
    got, mode = archive(COUPONS).find(CouponRequest(day=date(2026, 10, 20)), NOW)   # 6 days from 10/14, 14 from 11/3
    assert (mode, [c.code for c in got]) == ("near", ["MID"])


def test_answer_is_intro_then_each_coupon_with_its_picture():
    msgs = answer(archive(COUPONS), CouponRequest(past=True), random.Random(1), NOW)
    assert len(msgs) == 1 + 2 + 1       # intro, MID text + picture, OLD text (no picture)
    assert msgs[2] == "https://img/mid.png"
    assert answer(archive([]), CouponRequest(), random.Random(1), NOW)[0] in ("쿠폰 못 찾겠음", "올라온 쿠폰이 안 보임")


def test_latest_coupon_question_needs_no_game_name_and_shows_only_the_newest():
    req = ask("가장 최근 이벤트쿠폰 보여줘")
    assert req is not None and req.latest
    got, mode = archive(COUPONS).find(req, NOW)
    assert (mode, [c.code for c in got]) == ("latest", ["NEW"])
    assert ask("최신 쿠폰 코드 알려줘").latest
    assert ask("쿠폰 있음?") is None                 # casual talk about some other coupon: no game, no coupon wording
    assert ask("워프레임 이벤트쿠폰 뭐임") is None    # another game is named


def test_answer_cards_gives_one_line_and_a_card_per_coupon_with_its_state():
    from bot.er.couponquery import answer_cards
    intro, cards = answer_cards(archive(COUPONS), CouponRequest(past=True), random.Random(1), NOW)
    assert intro in ("지난 거 이거임", "끝난 쿠폰 이거였음")
    assert [(c[0], c[1].code, c[2]) for c in cards] == [("coupon", "MID", True), ("coupon", "OLD", True)]
    intro, cards = answer_cards(archive(COUPONS), CouponRequest(), random.Random(1), NOW)
    assert [(c[1].code, c[2]) for c in cards] == [("NEW", False)]
    assert answer_cards(archive([]), CouponRequest(), random.Random(1), NOW)[1] == []
