import json
from datetime import date, datetime, timedelta

from bot.er.news import KST, NewsError
from bot.games.common import FeedWatcher
from bot.games.notices import (EVENT, MAINTENANCE, PATCH, CyphersFeed, DnfFeed, EndfieldFeed, MapleFeed, MonsterHunterWildsFeed, SteamFeed, UmamusumeFeed, Notice, WutheringFeed, ZenlessFeed, announcement,
                               classify)


def test_classify_titles():
    assert classify("11/12(목) 넥슨 정기점검 안내") == MAINTENANCE
    assert classify("3.3 버전 업데이트 점검 안내") == MAINTENANCE  # an update that is also a maintenance is a maintenance
    assert classify("3.3 버전 「상점」 업데이트 안내") == PATCH
    assert classify("롤 14.5 패치 노트") == PATCH
    assert classify("추석 이벤트 안내") == EVENT
    assert classify("변조 확률 일람") is None
    assert classify("변조 확률 일람", event_board=True) == EVENT  # a post on the event board is an event


def test_announcement_text():
    n = Notice("u", "서버 점검 안내", "https://x/1", None, MAINTENANCE)
    assert announcement("명조", n) == "🛠️ **명조 점검 공지 올라옴**\n**서버 점검 안내**\nhttps://x/1"
    assert announcement("명조", Notice("u", "t", "https://x/2", None, PATCH)).startswith("📢 **명조 새 패치노트 올라옴**")
    assert announcement("명조", Notice("u", "t", "https://x/3", None, EVENT)).startswith("🎁 **명조 새 이벤트 올라옴**")


def _zzz(rows):
    return json.dumps({"retcode": 0, "data": {"list": rows}})


def test_zenless_feed_sorts_kinds_and_skips_unannounced_and_future():
    past = (datetime.now(KST) - timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S")
    future = (datetime.now(KST) + timedelta(days=3)).strftime("%Y-%m-%d %H:%M:%S")
    rows = [
        {"sTitle": "3.3 버전 업데이트 안내", "iInfoId": 1, "sChanId": ["296"], "dtStartTime": past},
        {"sTitle": "서버 점검 안내", "iInfoId": 2, "sChanId": ["296"], "dtStartTime": past},
        {"sTitle": "신규 스토리 소개", "iInfoId": 3, "sChanId": ["297"], "dtStartTime": past},
        {"sTitle": "변조 확률 일람", "iInfoId": 4, "sChanId": ["296"], "dtStartTime": past},
        {"sTitle": "아직 공개 전 이벤트", "iInfoId": 5, "sChanId": ["297"], "dtStartTime": future},
        {"sTitle": "", "iInfoId": 6, "sChanId": ["297"], "dtStartTime": past},
    ]
    got = {n.url.rsplit("/", 1)[1]: n.kind for n in ZenlessFeed(lambda url: _zzz(rows)).notices()}
    assert got == {"1": PATCH, "2": MAINTENANCE, "3": EVENT}


def test_zenless_feed_bad_payload_is_a_news_error():
    for bad in ("not json", json.dumps({"retcode": -1, "data": None})):
        try:
            ZenlessFeed(lambda url: bad).notices()
        except NewsError:
            continue
        raise AssertionError("expected NewsError")


def test_wuthering_feed_dedupes_articles_listed_twice():
    art = [
        {"articleId": "10", "articleTitle": "3.7 버전 업데이트 내용 안내", "articleType": "0", "startTime": "2026-09-30 10:15:22"},
        {"articleId": "10", "articleTitle": "3.7 버전 업데이트 내용 안내", "articleType": "65", "startTime": "2026-09-30 10:15:22"},
        {"articleId": "11", "articleTitle": "긴급 서버 점검 안내", "articleType": "65", "startTime": "2026-10-01 09:00:00"},
        {"articleId": "12", "articleTitle": "봄맞이 행사", "articleType": "64", "startTime": "2026-10-02 09:00:00"},
        {"articleId": "13", "articleTitle": "개인정보 처리방침", "articleType": "65", "startTime": "2026-10-03 09:00:00"},
    ]
    got = WutheringFeed(lambda url: json.dumps({"article": art})).notices()
    assert [(n.url.rsplit("/", 1)[1], n.kind) for n in got] == [("12", EVENT), ("11", MAINTENANCE), ("10", PATCH)]
    assert got[0].day == date(2026, 10, 2)


MAPLE_INSPECTION = """
<li><p><a href="/News/Notice/Inspection/150389"><em><img alt="[점검]"/></em>
<span>[점검완료] 11/2(월) 전체 서버 채널 점검</span></a></p><dl><dd>2026.11.02</dd></dl></li>
"""
MAPLE_EVENT = """
<dl><dt><a href="/News/Event/1404">메이플 이스케이프: 사라진 네미</a></dt>
<dd><a href="/News/Event/1404">2026.10.22 (목) ~ 2026.11.18 (수)</a></dd></dl>
"""


def test_maple_feed_reads_inspection_and_event_pages():
    def get(url):
        return MAPLE_INSPECTION if url.endswith("/Inspection") else MAPLE_EVENT
    got = MapleFeed(get).notices()
    assert [(n.kind, n.title) for n in got] == [(MAINTENANCE, "[점검완료] 11/2(월) 전체 서버 채널 점검"),
                                              (EVENT, "메이플 이스케이프: 사라진 네미")]
    assert got[0].day == date(2026, 11, 2)
    assert got[0].url == "https://maplestory.nexon.com/News/Notice/Inspection/150389"


def test_watcher_per_kind_announces_only_new_notices(tmp_path):
    listed = [Notice("a", "점검 1", "a", None, MAINTENANCE), Notice("b", "이벤트 1", "b", None, EVENT)]
    w = FeedWatcher(lambda: [n for n in listed if n.kind == MAINTENANCE], tmp_path / "m.json")
    assert w.check() == []                         # first round only remembers
    listed.append(Notice("c", "점검 2", "c", None, MAINTENANCE))
    new = w.check()
    assert [n.key for n in new] == ["c"]
    w.confirm(new[0])
    assert w.check() == []


def test_game_feeds_are_adapters_whose_patches_are_update_notices():
    from bot.games.ask import detect_game_request
    rows = [{"sTitle": "3.3 버전 업데이트 안내", "iInfoId": 1, "sChanId": ["296"], "dtStartTime": "2026-11-10 10:00:00"},
            {"sTitle": "서버 점검 안내", "iInfoId": 2, "sChanId": ["296"], "dtStartTime": "2026-11-10 11:00:00"}]
    zzz = ZenlessFeed(lambda url: _zzz(rows))
    assert [p.title for p in zzz.patches()] == ["3.3 버전 업데이트 안내"]  # a maintenance is not a patch note
    assert zzz.heroes() == [] and zzz.kinds == (MAINTENANCE,)
    req = detect_game_request("가장 최근 젠존제 패치노트 보여줘", [zzz])
    assert req is not None and req.kind == "patch" and req.adapter is zzz
    wuwa = WutheringFeed(lambda url: json.dumps({"article": []}))
    assert detect_game_request("명조 패치노트 뭐임", [zzz, wuwa]).adapter is wuwa
    assert detect_game_request("명조체 패치노트", [zzz, wuwa]) is None  # a typeface, not the game


def test_er_patch_request_leaves_other_games_alone_even_in_an_er_chat():
    from bot.er.patchnote import detect_patch_request
    zzz = ZenlessFeed(lambda url: _zzz([]))
    text = "가장 최근 젠존제 패치노트 보여줘"
    assert detect_patch_request(text, context_game=True) is not None            # without knowing the game, an ER chat claims it
    assert detect_patch_request(text, context_game=True, other_game=True) is None
    assert detect_patch_request("이리 패치노트 보여줘", context_game=True, other_game=True) is not None  # naming ER wins


def test_er_requests_typed_without_spaces():
    from bot.er.couponquery import detect_coupon_request
    from bot.er.patchnote import detect_patch_request
    assert detect_coupon_request("하이엄윤수 이리쿠폰알려줘") is not None
    assert detect_coupon_request("이터쿠폰 뭐있음") is not None
    assert detect_patch_request("이리패치노트 보여줘") is not None
    assert detect_coupon_request("리쿠폰 알려줘") is None


DNF_UPDATE = """
<ul style=""><li class="category">일반</li><li class="title"  data-no="2928962">
 11/12(목) 정기점검 업데이트 안내
 <div class="iconset"></div></li><li class="date">2026.11.11</li><li class="hits">1</li></ul>
"""
DNF_NOTICE = """
<ul><li class="title" data-no="2928985"><a href="    /community/news/notice/2928985
">
 (14:30 추가) 11/12(목) 확인된 오류 안내
 </a><div class="iconset"></div></li><li class="date">14:05</li></ul>
<ul><li class="title" data-no="2928900"><a href="/community/news/notice/2928900">
 11/12(목) 임시 점검 안내
 </a><div class="iconset"></div></li><li class="date">2026.11.10</li></ul>
"""


def test_dnf_feed_update_board_is_patch_and_notice_board_keeps_only_maintenance():
    got = DnfFeed(lambda url: DNF_UPDATE if "/update/" in url else DNF_NOTICE).notices()
    assert [(n.kind, n.title) for n in got] == [(PATCH, "11/12(목) 정기점검 업데이트 안내"), (MAINTENANCE, "11/12(목) 임시 점검 안내")]
    assert got[0].url == "https://df.nexon.com/community/news/update/2928962" and got[0].day == date(2026, 11, 11)


UMA_BOARD_HTML = """
<a href="/umamusume-kor/ZBhu/229?" class="link_cafe"><span class="txt_detail">11월 10일(화) 업데이트 안내</span>
<span class="created_at">26.11.06</span></a>
<a href="/umamusume-kor/Z4os/799?" class="link_cafe"><span class="txt_detail">(수정) 우마무스메 프리티 더비 11월 스케줄</span>
<span class="created_at">26.10.29</span></a>
<a href="/umamusume-kor/Z4os/810?" class="link_cafe"><span class="txt_detail">11월 12일(목) 긴급 점검 안내</span>
<span class="created_at">26.11.12</span></a>
"""


def test_umamusume_feed_keeps_updates_and_maintenance_only():
    got = UmamusumeFeed(lambda url: UMA_BOARD_HTML).notices()
    assert [(n.kind, n.url.rsplit("/", 2)[1:]) for n in got] == [(PATCH, ["ZBhu", "229"]), (MAINTENANCE, ["Z4os", "810"])]
    assert got[0].day == date(2026, 11, 6)


def test_steam_feed_keeps_update_and_maintenance_posts_only():
    import json as _json
    items = [{"gid": "1", "event_name": "2026, Nov. 12th Scheduled Update Notice", "rtime32_start_time": 1794220755},
             {"gid": "2", "event_name": "Update Ver. 1.042 — Maintenance Notice", "rtime32_start_time": 1785793837},
             {"gid": "3", "event_name": "The 10th Walpurgis Night - PV", "rtime32_start_time": 1793956010}]
    got = SteamFeed("limbus", "림버스 컴퍼니", 1973530, lambda url: _json.dumps({"events": items})).notices()
    assert [(n.kind, n.url.rsplit("/", 1)[1].split("?")[0]) for n in got] == [(PATCH, "1"), (MAINTENANCE, "2")]
    assert got[0].url == "https://store.steampowered.com/news/app/1973530/view/1?l=koreana"


def test_endfield_feed_reads_embedded_json_and_keeps_update_and_maintenance_notices():
    row = lambda cid, tab, title, t: ('\\"cid\\":\\"%s\\",\\"tab\\":\\"%s\\",\\"sticky\\":true,\\"title\\":\\"%s\\",'
                                     '\\"author\\":\\"\\",\\"displayTime\\":%d,' % (cid, tab, title, t))
    page = row("9560", "notices", "「단청도」 버전 업데이트 설명", 1792026000) + row("7012", "notices", "특별 허가 헤드헌팅", 1793786400)         + row("1", "notices", "11/12 긴급 점검 안내", 1793786400) + row("2", "events", "업데이트 기념 이벤트", 1793786400)
    got = EndfieldFeed(lambda url: page).notices()
    assert [(n.kind, n.url.rsplit("/", 1)[1]) for n in got] == [(PATCH, "9560"), (MAINTENANCE, "1")]
    assert got[0].day == date(2026, 10, 15)


def test_steam_feed_classic_mode_keeps_the_original_links():
    import json as _json
    items = [{"gid": "7", "title": "Update Summary (Ver.1.042.00.03)", "date": 1793184879}]
    got = SteamFeed("mhwilds", "몬스터 헌터 와일즈", 2246340, lambda url: _json.dumps({"appnews": {"newsitems": items}}), classic=True).notices()
    assert [(n.kind, n.url) for n in got] == [(PATCH, "https://store.steampowered.com/news/app/2246340/view/7")]


def test_monster_hunter_wilds_feed_reads_korean_update_list():
    page = ('<ul class="latest_update"><li class="latest_update_list Ver-1-042-00-03"><a href="./Ver.1.042.00.03.html"><p>Ver.1.042.00.03</p>'
            '<dl class="latest_update_list_date"><dt>배포일</dt><dd>2026년 10월 27일(화)</dd></dl><dl class="latest_update_list_detail">'
            '<dt>【주요 업데이트 내용】</dt><dd><ul><li>오류 수정</li></ul></dd></dl></a></li></ul>')
    got = MonsterHunterWildsFeed(lambda url: page).notices()
    assert [(n.kind, n.title, n.day) for n in got] == [(PATCH, "Ver.1.042.00.03 업데이트 (오류 수정)", date(2026, 10, 27))]
    assert got[0].url == "https://info.monsterhunter.com/wilds/update/ko-kr/Ver.1.042.00.03.html"


CYPHERS_NOTICE = """
<dl><a href="/article/notice/topic/28619564" title="11월 12일 정기점검 보상지급"><dd class="cont"><p class="lst_cate">공지</p></dd><dd class="date">
 2026-11-10 </dd></a></dl>
<dl><a href="/article/notice/topic/28619563" title="[완료] 11월 12일 정기점검 안내(06:00~10:00)"><dd class="cont"></dd><dd class="date">
 2026-11-10 </dd></a></dl>
"""
CYPHERS_UPDATE = """
<dl><a href="/article/update/topic/28619672" title="11월 12일 정기점검 업데이트"><dd class="cont"></dd><dd class="date">
 2026-11-11 </dd></a></dl>
"""


def test_cyphers_feed_update_board_is_patch_and_notice_board_keeps_maintenance_only():
    got = CyphersFeed(lambda url: CYPHERS_UPDATE if url.endswith("/update") else CYPHERS_NOTICE).notices()
    assert [(n.kind, n.url.rsplit("/", 1)[1]) for n in got] == [(PATCH, "28619672"), (MAINTENANCE, "28619563")]
    assert got[0].day == date(2026, 11, 11)
