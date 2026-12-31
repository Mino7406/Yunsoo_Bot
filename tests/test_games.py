import json
from datetime import date, datetime, timezone

import pytest

from bot.er.news import NewsError
from bot.er.patchnote import PatchRequest
from bot.games.ask import context_adapter, detect_changes, detect_game_request
from bot.games.common import FeedWatcher, PatchEntry, html_lines, pick_patch, riot_patch_entries, until_text
from bot.games.others import MapleStory, Overwatch, Warframe
from bot.games.riot import LeagueOfLegends, Valorant, hero_mentions

TODAY = date(2026, 11, 9)


class Stub:
    def __init__(self, key, heroes, aliases=None):
        self.key, self._heroes, self.aliases = key, heroes, aliases or {}

    def heroes(self):
        return self._heroes


LOL = Stub("lol", ["케일", "럭스", "아트록스"])
VALO = Stub("valorant", ["브림스톤", "제트"])
OW = Stub("overwatch", ["라인하르트", "솔저: 76", "에코"], {"솔져": "솔저: 76"})
WF = Stub("warframe", ["라이노", "액셀트라"])
MAPLE = Stub("maple", [])
ADAPTERS = [LOL, VALO, OW, WF, MAPLE]


def ask(text, context=None):
    return detect_game_request(text, ADAPTERS, context=context, today=TODAY)


# --- what a message asks ---------------------------------------------------------------------------------------------
def test_patch_note_requests_for_every_game():
    for text, key in (("롤 패치노트 보여줘", "lol"), ("발로란트 패치노트", "valorant"), ("옵치 패치노트 알려줘", "overwatch"),
                      ("워프레임 패치노트", "warframe"), ("메이플 패치노트 보여줘", "maple"), ("메이플 업데이트 내용 알려줘", "maple")):
        r = ask(text)
        assert (r.kind, r.adapter.key) == ("patch", key), text
    assert ask("롤 10월 15일 패치노트").patch.day == date(2026, 10, 15)
    assert ask("발로란트 13.08 패치노트").patch.dot == (13, 8)
    assert ask("옵치 지난 패치노트").patch.previous


def test_hero_questions_need_the_game_or_the_chat_being_about_it():
    r = ask("롤 케일 요즘 어때")
    assert (r.kind, r.names) == ("hero", ["케일"])
    assert ask("케일 요즘 어때") is None                          # no game named, no context
    assert ask("케일 요즘 어때", context=LOL).names == ["케일"]    # the chat was about LoL
    assert ask("옵치 솔져 어때").names == ["솔저: 76"]             # an alias maps to the real name
    assert ask("발로란트 브림스톤이랑 제트 뭐가 더 셈").names == ["브림스톤", "제트"]
    assert ask("옵치 전적 어때") is None                          # nobody named
    assert ask("에코 어때", context=OW) is None                    # an ordinary word needs the game said...
    assert ask("옵치 에코 어때").names == ["에코"]                 # ...and then it is fine


def test_warframe_live_questions():
    assert ask("워프 바로 언제 와").topics == ["baro"]
    assert ask("워프레임 균열 뭐 있음").topics == ["fissures"]
    assert ask("워프레임 바로랑 소티 알려줘").topics == ["baro", "sortie"]
    assert ask("바로 언제와", context=WF).topics == ["baro"]
    assert ask("롤 바로 언제 와") is None                         # not Warframe
    assert ask("워프 균열 ㅅㅂ") is None                           # no question


def changes(text, context=None):
    r = detect_changes(text, ADAPTERS, context=context, today=TODAY)
    return r and (r.kind, r.adapter.key)


@pytest.mark.parametrize("text,key", [
    ("오버워치 최신 패치에서 제일 크게 너프된 영웅 누구임?", "overwatch"),          # the one that was answered "그건 확실하게 모르겠음"
    ("롤 이번 패치 뭐 바뀜", "lol"), ("발로 이번에 누가 상향됨?", "valorant"), ("옵치 지난 패치 때 버프된 애 알려줘", "overwatch"),
    ("워프레임 최근 업데이트에서 추가된 거 뭐임", "warframe"), ("롤 26.21 패치에서 뭐가 하향됐어?", "lol")])
def test_what_a_patch_changed_is_asked_of_the_patch_note(text, key):
    assert ask(text) is None and changes(text) == ("changes", key)


@pytest.mark.parametrize("text", [
    "롤 다음 패치에서 누가 너프될까?", "오버워치 패치 언제 나옴?", "롤 패치 예정된 거 뭐 바뀜?",      # not in any note yet
    "오버워치 업데이트 받는 중", "롤 이번 패치 너프 개에바네", "롤 패치하고 겜하자", "옵치 누구 너프해야됨?",   # nothing is asked of a note
    "포켓몬 이번 패치 뭐 바뀜?", "이번 패치 뭐 바뀜?"])                                          # another game, or none
def test_what_is_no_question_about_a_past_patch(text):
    assert changes(text) is None


def test_the_game_of_a_patch_question_may_come_from_the_chat():
    assert changes("이번 패치 누가 너프됨?", context=OW) == ("changes", "overwatch")
    assert changes("포켓몬 이번 패치 뭐 바뀜?", context=OW) is None                             # the chat's game, but another one is named
    assert detect_changes("롤 지난 패치 뭐 바뀜?", ADAPTERS, today=TODAY).patch.previous


def test_context_comes_from_the_latest_mention():
    assert context_adapter(["롤 하자", "오늘 날씨", "워프 ㄱ?"], ADAPTERS).key == "warframe"
    assert context_adapter(["점심 뭐먹지"], ADAPTERS) is None


# --- choosing a patch note ----------------------------------------------------------------------------------------------
ENTRIES = [PatchEntry("u3", "26.22 패치 노트", "https://x/3", date(2026, 11, 4)),
           PatchEntry("u2", "26.21 패치 노트", "https://x/2", date(2026, 10, 21)),
           PatchEntry("u1", "26.20 패치 노트", "https://x/1", date(2026, 10, 7))]


def test_pick_patch():
    assert pick_patch(ENTRIES, PatchRequest(), TODAY) == (ENTRIES[0], True)
    assert pick_patch(ENTRIES, PatchRequest(previous=True), TODAY)[0].key == "u2"
    assert pick_patch(ENTRIES, PatchRequest(dot=(26, 21)), TODAY) == (ENTRIES[1], True)
    assert pick_patch(ENTRIES, PatchRequest(day=date(2026, 10, 21)), TODAY) == (ENTRIES[1], True)
    entry, exact = pick_patch(ENTRIES, PatchRequest(day=date(2026, 10, 25)), TODAY)
    assert (entry.key, exact) == ("u2", False)                      # the nearest one
    assert pick_patch(ENTRIES, PatchRequest(month=10), TODAY)[0].key == "u2"
    with pytest.raises(NewsError):
        pick_patch(ENTRIES, PatchRequest(month=3), TODAY)
    with pytest.raises(NewsError):
        pick_patch([], PatchRequest(), TODAY)


def test_watcher_announces_new_entries_once(tmp_path):
    shown = list(ENTRIES)
    w = FeedWatcher(lambda: shown, tmp_path / "w.json")
    assert w.check() == []                                          # first round: remembered, not announced
    shown.insert(0, PatchEntry("u4", "26.23 패치 노트", "https://x/4", date(2026, 11, 18)))
    (new,) = w.check()
    assert new.key == "u4"
    assert [e.key for e in w.check()] == ["u4"]                     # not confirmed: offered again
    w.confirm(new)
    assert w.check() == []
    assert FeedWatcher(lambda: shown, tmp_path / "w.json").check() == []   # a restart stays quiet


# --- the adapters, on tiny fake data ---------------------------------------------------------------------------------------
def riot_page(*items):
    posts = [{"title": t, "action": {"type": "weblink", "payload": {"url": u}}, "analytics": {"publishDate": d}} for t, u, d in items]
    return '<script id="__NEXT_DATA__" type="application/json">' + json.dumps({"props": {"cards": posts, "other": {"title": "공지"}}}) + "</script>"


def test_riot_patch_entries():
    page = riot_page(("롤 26.21 패치 노트", "/ko-kr/news/game-updates/p-26-21", "2026-10-21T19:00:00.000Z"),
                     ("롤 26.22 패치 노트", "/ko-kr/news/game-updates/p-26-22", "2026-11-03T19:00:00.000Z"),
                     ("이벤트 안내", "/x", "2026-11-03T19:00:00.000Z"))
    entries = riot_patch_entries(page, "https://site")
    assert [e.title for e in entries] == ["롤 26.22 패치 노트", "롤 26.21 패치 노트"]            # newest first, no non-patch posts
    assert entries[0].url == "https://site/ko-kr/news/game-updates/p-26-22" and entries[0].day == date(2026, 11, 4)   # the KST day
    with pytest.raises(NewsError):
        riot_patch_entries("<html></html>", "https://site")


def test_lol_champion_facts_and_patch_mentions():
    champs = {"data": {"Kayle": {"name": "케일", "title": "정의로운 자", "tags": ["Fighter", "Marksman"],
                                 "info": {"attack": 6, "defense": 6, "magic": 7, "difficulty": 7},
                                 "stats": {"hp": 670, "armor": 26, "spellblock": 22, "attackdamage": 50, "attackrange": 175, "movespeed": 335}},
                       "Lux": {"name": "럭스", "title": "광명의 소녀", "tags": ["Mage"], "info": {}, "stats": {}}}}
    notes = "<p>챔피언</p><p>케일</p><p>소폭 상향합니다.</p><p>Q - 광휘의 일격</p><p>재사용 대기시간: 12초 ⇒ 10초</p><p>럭스</p><p>다른 변경</p>"
    listing = riot_page(("롤 26.22 패치 노트", "/ko-kr/news/game-updates/p-26-22", "2026-11-03T19:00:00.000Z"))

    def get(url):
        if "versions" in url:
            return json.dumps(["16.22.1"])
        if "champion.json" in url:
            return json.dumps(champs)
        if "tags/patch-notes" in url:
            return listing
        return notes

    lol = LeagueOfLegends(get)
    assert lol.heroes() == ["케일", "럭스"]
    facts = lol.facts("케일")
    assert "정의로운 자" in facts and "전사·원거리 딜러" in facts and "체력 670" in facts and "16.22.1" in facts
    mentioned = "\n".join(hero_mentions(lol, "케일"))
    assert "재사용 대기시간: 12초 ⇒ 10초" in mentioned and "다른 변경" not in mentioned


def test_valorant_agent_facts():
    agents = {"data": [{"displayName": "브림스톤", "description": "전략가 설명", "role": {"displayName": "전략가"},
                        "abilities": [{"slot": "Ability1", "displayName": "자극제 신호기", "description": "d"}]}]}
    v = Valorant(lambda url: json.dumps(agents))
    assert v.heroes() == ["브림스톤"] and "역할 전략가" in v.facts("브림스톤") and "자극제 신호기" in v.facts("브림스톤")


def test_overwatch_nexon_list_and_post():
    # Nuxt's flat array: a post's fields hold positions in the array; the event post is not a patch note
    listing = ('<script type="application/json" data-nuxt-data="nuxt-app" id="__NUXT_DATA__">'
               '[{"newsNo":1,"title":2},880,"오버워치 패치 노트 – 2026년 10월 21일",{"newsNo":4,"title":5},875,"겨울 이벤트",'
               '{"newsNo":7,"title":8},874,"오버워치 패치 노트 - 2026년 10월 14일"]</script>')
    post = ('<title>오버워치 패치 노트 – 2026년 10월 21일 | 오버워치(Overwatch)</title><p>PATCHNOTE</p>'
            '<p>오버워치 패치 노트 – 2026년 10월 21일</p><span>9시간 전</span><h3>버그 수정</h3>'
            '<h5 class="PatchNotesHeroUpdate-name">키리코</h5><p>기본 생명력이 225에서 250으로 증가했습니다.</p>'
            '<p>URL 공유하기목록 이동</p><p>(주)넥슨코리아</p>')
    pages = {"https://overwatch.nexon.com/news/patchnotes": listing, "https://overwatch.nexon.com/news/patchnotes/880": post}
    ow = Overwatch(lambda url: pages[url], today=lambda: date(2026, 11, 9))
    first, second = ow.patches()
    assert first.day == date(2026, 10, 21) and first.key == "ow-2026-10-21" and first.url.endswith("/news/patchnotes/880") and first.title == "오버워치 패치 노트 – 2026년 10월 21일"
    assert second.day == date(2026, 10, 14)
    text = ow.patch_text(first)
    assert text[0] == "버그 수정" and any("225에서 250" in l for l in text) and "넥슨코리아" not in "\n".join(text)
    pages["https://overwatch.nexon.com/news/patchnotes/874"] = "<p>없음</p>"
    assert "키리코" in ow.heroes() and "라인하르트" in ow.heroes()


def test_warframe_world_state():
    now = datetime(2026, 11, 9, 7, 0, tzinfo=timezone.utc)
    world = {"voidTrader": {"activation": "2026-11-13T14:00:00.000Z", "expiry": "2026-11-15T14:00:00.000Z",
                            "location": "Orcus Relay (Pluto)", "inventory": []},
             "fissures": [{"tier": "Lith", "tierNum": 1, "missionType": "Spy", "node": "Unda (Venus)", "expiry": "2026-11-09T07:50:00.000Z"}]}
    wf = Warframe(lambda url: json.dumps(world))
    text = wf.world(["baro", "fissures"], now)
    assert "지금 없음. 다음 도착 11월 13일 23:00(4일 7시간 후)" in text and "Orcus Relay" in text
    assert "Lith Spy Unda (Venus) (50분 후 종료)" in text
    here = dict(world, voidTrader={**world["voidTrader"], "activation": "2026-11-08T14:00:00.000Z",
                                   "inventory": [{"item": "프라임 파츠", "ducats": 100, "credits": 50000}]})
    out = Warframe(lambda url: json.dumps(here)).world(["baro"], now)
    assert "지금 Orcus Relay (Pluto)에 있음" in out and "프라임 파츠(100두캇" in out


def test_maple_update_list():
    page = ('<a href="/news/update/815"><span><em class="modify_common">수정2</em> 클라이언트 1.2.420 업데이트 안내 </span></a> <dl><dd>2026.10.22</dd></dl>'
            '<a href="/news/update/814"><span>1.2.419 업데이트 안내</span></a> <dl><dd>2026.09.22</dd></dl>')
    entries = MapleStory(lambda url: page).patches()
    assert [(e.title, e.day) for e in entries] == [("클라이언트 1.2.420 업데이트 안내", date(2026, 10, 22)), ("1.2.419 업데이트 안내", date(2026, 9, 22))]
    assert entries[0].url == "https://maplestory.nexon.com/news/update/815"


def test_time_helpers():
    now = datetime(2026, 11, 9, 7, 0, tzinfo=timezone.utc)
    assert until_text("2026-11-09T07:35:00.000Z", now) == "35분 후"
    assert until_text("2026-11-09T09:10:00.000Z", now) == "2시간 10분 후"
    assert until_text("2026-11-13T14:00:00.000Z", now) == "4일 7시간 후"
    assert until_text("2026-11-09T06:00:00.000Z", now) == "지남"
    assert html_lines("<p>가</p><script>x</script><div>나 <b>다</b></div>") == ["가", "나 다"]


def test_watcher_never_announces_old_posts_even_if_forgotten(tmp_path):
    old = PatchEntry("https://x/9-23-notes", "[#6] 9.23 패치 노트(수정)", "https://x/old", date(2019, 11, 20))
    many = [PatchEntry(f"https://x/league-{i:03d}", f"{i} 패치", f"https://x/{i}", date(2026, 11, 1)) for i in range(150)]
    w = FeedWatcher(lambda: [old] + many, tmp_path / "w.json")
    w.check()                                                       # seeding
    assert FeedWatcher(lambda: [old] + many, tmp_path / "w.json").check() == []
    import json
    (tmp_path / "w.json").write_text(json.dumps({"seeded": True, "seen": []}), encoding="utf-8")   # memory lost the old key
    got = FeedWatcher(lambda: [old], tmp_path / "w.json").check()
    assert got == []                                                # a 2019 note is not new


def test_watcher_memory_keeps_newest_not_alphabetical_last(tmp_path):
    items = [PatchEntry(f"k{i}", "t", "u", date(2026, 11, 1)) for i in (900, 5)]   # "k5" sorts after "k900"? no: key order must not matter
    w = FeedWatcher(lambda: items, tmp_path / "w.json")
    w.check()
    for i in range(400):
        w.confirm(PatchEntry(f"z{i:03d}", "t", "u", None))
    saved = __import__("json").loads((tmp_path / "w.json").read_text(encoding="utf-8"))["seen"]
    assert saved[-1] == "z399" and "z100" in saved and "k900" not in saved
