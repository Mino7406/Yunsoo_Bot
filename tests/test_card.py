from datetime import date

from bot.games import card
from bot.games.card import notice_card
from bot.games.notices import EVENT, MAINTENANCE, PATCH


def _texts(view):
    out = []

    def walk(item):
        if hasattr(item, "content"):
            out.append(item.content)
        for child in getattr(item, "children", []):
            walk(child)
        if getattr(item, "accessory", None) is not None:
            walk(item.accessory)
    for item in view.children:
        walk(item)
    return out


def _button(view):
    container = view.children[0]
    return container.children[-1].children[0]


def test_patch_card_has_header_title_day_and_link_button():
    v = notice_card("롤", PATCH, "26.21 패치 노트", "https://x/p", date(2026, 10, 29))
    assert _texts(v) == ["-# 📢 **롤** · 새 패치노트", "### 26.21 패치 노트", "-# 10월 29일 게시"]
    b = _button(v)
    assert b.label == "내용 보기" and b.url == "https://x/p"
    assert v.children[0].accent_colour.value == 0xC89B3C


def test_maintenance_and_event_cards_and_missing_day():
    m = notice_card("명조", MAINTENANCE, "서버 점검", "https://x/m")
    assert _texts(m)[0] == "-# 🛠️ **명조** · 점검 공지" and len(_texts(m)) == 2 and _button(m).label == "내용 보기"
    assert _texts(notice_card("명조", EVENT, "이벤트", "https://x/e"))[0] == "-# 🎁 **명조** · 새 이벤트"


def test_unknown_game_gets_default_color_and_long_title_is_cut():
    v = notice_card("모르는게임", PATCH, "가" * 300, "https://x")
    assert v.children[0].accent_colour.value == card.DEFAULT_COLOR and len(_texts(v)[1]) <= 204


def test_thumbnail_appears_when_configured(monkeypatch):
    monkeypatch.setitem(card.THUMBNAILS, "롤", "https://img/x.png")
    v = notice_card("롤", PATCH, "t", "https://x")
    section = v.children[0].children[0]
    assert section.accessory.media.url == "https://img/x.png"


def test_coupon_card_code_alone_in_a_block_with_picture_and_button():
    from bot.er.coupons import Coupon
    c = Coupon("ABC12345", "NP 200", "10월 19일까지", "가을 쿠폰", "https://x/1", 1, "https://img/c.png", posted=date(2026, 10, 12))
    v = card.coupon_card(c)
    t = _texts(v)
    assert t[0] == "-# 🎁 **이터널 리턴** · 새 쿠폰" and t[2] == "```\nABC12345\n```"
    assert not any("보상" in x or "기간" in x for x in t) and t[-1] == "-# 10월 12일 게시"  # the picture says it all
    assert v.children[0].children[-2].items[0].media.url == "https://img/c.png"
    assert _button(v).label == "내용 보기"
    bare = _texts(card.coupon_card(Coupon("ABC12345", "NP 200", "10월 19일까지", "가을 쿠폰", "https://x/1", 1, None)))
    assert "**보상** NP 200\n**기간** 10월 19일까지" in bare  # no picture: the facts are written out
    tip = card.coupon_card(Coupon("ZZZ", None, None, "n", "https://x/2", 2, None, verified=False))
    assert "공식 확인 전" in _texts(tip)[0]


def test_thumbnails_come_from_bot_emojis_by_name():
    from types import SimpleNamespace as E
    emojis = [E(name="er", url="u1"), E(name="LoL", url="u2"), E(name="valorant", url="u3"), E(name="overwatch", url="u4"),
              E(name="warframe", url="u5"), E(name="maple", url="u6"), E(name="other", url="u7")]
    got = card.thumbnails_from_emojis(emojis)
    assert got == {"이터널 리턴": "u1", "롤": "u2", "발로란트": "u3", "오버워치": "u4", "워프레임": "u5", "메이플스토리": "u6"}
    assert card.thumbnails_from_emojis([E(name="이리", url="x"), E(name="발로", url="y")]) == {"이터널 리턴": "x", "발로란트": "y"}


def test_zzz_and_wuwa_emojis_are_matched_too():
    from types import SimpleNamespace as E
    assert card.thumbnails_from_emojis([E(name="wuwa", url="a"), E(name="zzz", url="b")]) == {"명조": "a", "젠레스 존 제로": "b"}


def _posted(view):
    """What Discord hands back for a posted card: the components, not the view."""
    from discord import components as c
    return [c._component_factory(d) for d in view.to_components()]


def test_a_posted_card_reads_back_as_words_and_parses_again():
    v = notice_card("오버워치", PATCH, "오버워치 패치 노트 - 2026년 11월 6일", "https://x/ow", date(2026, 11, 6))
    marker = card.card_marker(_posted(v))
    assert marker == "[카드: 오버워치 · 새 패치노트 | 오버워치 패치 노트 - 2026년 11월 6일 | 11월 6일 게시 | https://x/ow]"
    assert card.parse_marker(marker, date(2026, 11, 11)) == ("오버워치", PATCH, "오버워치 패치 노트 - 2026년 11월 6일", "https://x/ow", date(2026, 11, 6))
    m = card.card_marker(_posted(notice_card("명조", MAINTENANCE, "서버 점검", "https://x/m")))
    assert card.parse_marker(m) == ("명조", MAINTENANCE, "서버 점검", "https://x/m", None)
    from bot.er.coupons import Coupon
    coupon = card.card_marker(_posted(card.coupon_card(Coupon("ABC", None, None, "n", "https://x/c", 1, None))))
    assert coupon.startswith("[카드:") and card.parse_marker(coupon) is None      # coupons are shown in the history but not re-sent


def test_reshow_wording():
    for yes in ("다시 보여줘", "다시 보여줘.", "한번 더 보여줘", "그거 다시 줘", "윤수야 다시 보내줘", "다시 좀 보여줘ㅋㅋ", "또 보여줘"):
        assert card.is_reshow(yes), yes
    for no in ("다시 보여줘 롤 패치 내용이랑 챔피언 변경점 전부 알려주고 정리해서", "다시는 안 볼 거야", "롤 하고 싶다", "보여줘", "패치노트 다시 정리해서 요약해줘 길게"):
        assert not card.is_reshow(no), no


def test_old_plain_link_posts_can_be_shown_again_as_cards():
    old = "**오버워치 패치 노트 - 2026년 11월 6일** https://overwatch.blizzard.com/ko-kr/news/patch-notes/live/2026/11/"
    assert card.parse_legacy(old) == ("오버워치", PATCH, "오버워치 패치 노트 - 2026년 11월 6일", "https://overwatch.blizzard.com/ko-kr/news/patch-notes/live/2026/11/", date(2026, 11, 6))
    assert card.parse_legacy("**11월 12일 정기 점검 안내**\nhttps://playeternalreturn.com/posts/news/1")[:2] == ("이터널 리턴", MAINTENANCE)
    assert card.parse_legacy("**제목** https://example.com/x") is None and card.parse_legacy("그냥 말") is None
    assert card.parse_legacy("**2026.10.29 - 12.7 패치노트** https://playeternalreturn.com/posts/patchnote/1")[4] == date(2026, 10, 29)
    assert card.parse_legacy("**11월 12일 정기 점검 안내** https://playeternalreturn.com/posts/news/1")[4] is None


def test_coupon_card_shown_on_request_says_whether_it_still_works():
    from bot.er.coupons import Coupon
    c = Coupon("ABC12345", None, "10월 19일까지", "가을 쿠폰", "https://x/1", 1, "https://img/c.png", posted=date(2026, 10, 12))
    live, over = card.coupon_card(c, False, asked=True), card.coupon_card(c, True, asked=True)
    assert _texts(live)[0] == "-# 🎁 **이터널 리턴** · 쿠폰" and _texts(live)[-1] == "-# ✅ 아직 사용 가능 · 10월 12일 게시"
    assert _texts(over)[-1] == "-# ⏰ 기간 끝남 · 10월 12일 게시" and over.children[0].accent_colour.value == 0x868E96
    assert live.children[0].accent_colour.value == card.COLORS["이터널 리턴"]
    no_link = Coupon("ABC", None, None, "n", "", 0, None)
    assert card.coupon_card(no_link, None, asked=True).children[0].children[-1].__class__.__name__ == "TextDisplay"   # no button without a link


def test_eternal_return_links_open_in_korean():
    from bot.games.card import ko_link
    assert ko_link("https://playeternalreturn.com/posts/news/3959") == "https://playeternalreturn.com/posts/news/3959?hl=ko-KR"
    assert ko_link("https://playeternalreturn.com/posts/news/3959?hl=ko-KR") == "https://playeternalreturn.com/posts/news/3959?hl=ko-KR"
    assert ko_link("https://df.nexon.com/community/news/update/1") == "https://df.nexon.com/community/news/update/1"
