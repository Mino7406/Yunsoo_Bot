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
