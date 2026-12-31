"""One patch note holds several games: 5v5 and 6v6, the Rift and ARAM. What changed in one is never told as if it were the other."""
import json
from datetime import date, datetime

import pytest

from bot.er.news import KST
from bot.er.patchnote import PatchRequest
from bot.gameinfo import GAMES, InfoQuestion
from bot.games import modes
from bot.games.ask import detect_changes, mode_follow_up
from bot.games.common import FeedWatcher, PatchEntry, html_lines, note_findings, pick_patch
from bot.games.others import Overwatch, parse_overwatch_patches
from bot.games.riot import LeagueOfLegends, Valorant, hero_mentions
from bot.llm import Finding, LLMReply
from bot.persona import ChatLine
from bot.responder import SOURCE_HEAD
from tests.test_responder import FakeSearch, responder

TODAY = date(2026, 12, 31)


# ------------------------------------------------------------------------------------------------ the board: a note and its appendix
def board(*posts):
    flat = []
    for no, title in posts:
        flat += [{"newsNo": len(flat) + 1, "title": len(flat) + 2}, no, title]
    return f'<script type="application/json" id="__NUXT_DATA__">{json.dumps(flat, ensure_ascii=False)}</script>'


DECEMBER = board((893, "오버워치 패치 노트 – 2026년 12월 19일"), (895, "오버워치 패치 노트 - 2026년 12월 9일 - 부록"),
                 (880, "오버워치 패치 노트 – 2026년 12월 9일"), (874, "오버워치 패치 노트 - 2026년 11월 20일"))


def test_an_appendix_does_not_hide_the_note_of_the_same_day():
    ow = Overwatch(lambda url: DECEMBER)
    assert [e.url.rsplit("/", 1)[1] for e in ow.patches()] == ["893", "880", "895", "874"]
    entry, exact = pick_patch(ow.patches(), PatchRequest(day=date(2026, 12, 9)), TODAY)
    assert exact and entry.key == "ow-2026-12-09" and entry.url.endswith("/880")       # the key it was announced under stays what it was
    assert pick_patch(ow.patches(), PatchRequest(previous=True), TODAY)[0].url.endswith("/880")


def test_the_patch_before_the_newest_is_not_the_newests_own_appendix():
    page = board((895, "오버워치 패치 노트 - 2026년 12월 9일 - 부록"), (880, "오버워치 패치 노트 – 2026년 12월 9일"), (874, "오버워치 패치 노트 - 2026년 11월 20일"))
    entries = Overwatch(lambda url: page).patches()
    assert pick_patch(entries, PatchRequest(), TODAY)[0].url.endswith("/880") and pick_patch(entries, PatchRequest(previous=True), TODAY)[0].url.endswith("/874")


def test_an_appendix_is_never_announced_as_a_new_patch(tmp_path):
    day = datetime.now(KST).date()
    title = f"{day.year}년 {day.month}월 {day.day}일"
    seen = tmp_path / "ow.json"
    seen.write_text(json.dumps({"seeded": True, "seen": [f"ow-{day.isoformat()}"]}))      # as the server remembers it now
    page = board((2, f"오버워치 패치 노트 - {title} - 부록"), (1, f"오버워치 패치 노트 – {title}"))
    assert FeedWatcher(lambda: parse_overwatch_patches(page), seen).check() == []


# --------------------------------------------------------------------------------------------------------------- parts of a note
def ow_section(title, body=""):
    return f'<div class="PatchNotes-section"><h4 class="PatchNotes-sectionTitle">{title}</h4>{body}</div>'


def ow_hero(name, *changes):
    return (f'<div><img alt="X"><h5 class="PatchNotesHeroUpdate-name">{name}</h5></div><ul>' + "".join(f"<li>{c}</li>" for c in changes) + "</ul>")


OW_NOTE = ("<title>x</title><style>.PatchNotesHeroUpdate-name{font-size:21px}@media (width>=1200px){a}</style>"
           "<p>오버워치 패치 노트 – 2026년 12월 19일</p>"
           + ow_section("6대6 영웅 업데이트") + ow_section("돌격", ow_hero("정커퀸", "재사용 대기시간이 7초에서 9초로 증가했습니다.", "산탄총 공격력이 8에서 7.5로 감소했습니다."))
           + ow_section("공격", ow_hero("위도우메이커", "기본 생명력이 200에서 175로 감소했습니다."))
           + ow_section("5대5 영웅 업데이트", "<p>참고: 5대5와 6대6에 공통으로 적용되는 변경 사항은 기울임꼴로 표시했습니다.</p>")
           + ow_section("돌격", ow_hero("정커퀸", "<em>재사용 대기시간이 7초에서 9초로 증가했습니다.</em>"))
           + ow_section("스타디움 업데이트") + ow_section("공격", ow_hero("리퍼", "공격력이 5에서 6으로 증가했습니다."))
           + ow_section("버그 수정", "<p>리플레이가 멈추던 문제를 수정했습니다.</p>") + "<p>URL 공유하기</p>")
OW_PAGES = {"https://overwatch.nexon.com/news/patchnotes": board((893, "오버워치 패치 노트 – 2026년 12월 19일")),
            "https://overwatch.nexon.com/news/patchnotes/893": OW_NOTE}


def overwatch():
    return Overwatch(OW_PAGES.__getitem__)


def parts(adapter, entry=0):
    return {mode: "\n".join(lines) for mode, lines in modes.sections(adapter.key, adapter.patch_text(adapter.patches()[entry]))}


def test_overwatch_5v5_and_6v6_come_apart():
    got = parts(overwatch())
    assert list(got) == ["6대6", "5대5", "스타디움", "5대5·6대6 공통"]
    assert "위도우메이커" in got["6대6"] and "산탄총" in got["6대6"] and "위도우메이커" not in got["5대5"] and "산탄총" not in got["5대5"]
    assert "7초에서 9초로 증가했습니다. (5대5·6대6 공통)" in got["5대5"]                       # the note says so with italics only
    assert "리퍼" in got["스타디움"] and "리플레이" in got["5대5·6대6 공통"] and "리플레이" not in got["스타디움"]


def test_overwatch_reads_no_style_sheet_as_a_hero():
    assert all(len(n) < 20 for n in overwatch().heroes()) and "위도우메이커" in overwatch().heroes()


@pytest.mark.parametrize("name", ["안란", "벤데타", "미즈키", "제트팩 캣", "D.Mon", "라마트라"])
def test_overwatch_knows_the_heroes_that_no_note_of_late_names(name):
    assert name in overwatch().heroes()


def riot_list(base, *posts):
    data = [{"title": t, "action": {"payload": {"url": f"/n/{i}"}}, "analytics": {"publishDate": f"2026-12-{20 - i:02d}T12:00:00.000Z"}} for i, t in enumerate(posts)]
    return f'<script id="__NEXT_DATA__" type="application/json">{json.dumps(data)}</script>'


LOL_NOTE = ("<h1>리그 오브 레전드 26.24 패치 노트</h1><h2></h2><h2>챔피언</h2><h3>가렌</h3><p>기본 체력: 690 ⇒ 670</p>"
            "<h2>아이템</h2><h3>몰락한 왕의 검</h3><p>가격: 3200 ⇒ 3000</p>"
            "<h2>클래식</h2><h4>챔피언</h4><h4>우르곳</h4><p>기본 공격력: 48 ⇒ 55</p><h4>버그 수정</h4><p>우르곳의 음성을 복원했습니다.</p>"
            "<h2>무작위 총력전: 아수라장</h2><h4>챔피언</h4><h4>가렌</h4><p>받는 피해량: 100% ⇒ 95%</p>"
            "<h2>무작위 총력전</h2><h4>가렌</h4><p>주는 피해량: 100% ⇒ 103%</p>"
            "<h2>버그 수정 및 편의성 개선</h2><p>상점이 닫히던 버그를 수정했습니다.</p>"
            "<h2>관련 글</h2><p>26.23 패치 노트</p><p>우르곳이 하향됐습니다.</p>")


def league(*notes):
    pages = {f"https://www.leagueoflegends.com/n/{i}": n for i, n in enumerate(notes or [LOL_NOTE])}
    pages["https://www.leagueoflegends.com/ko-kr/news/tags/patch-notes/"] = riot_list("", *(f"26.{24 - i} 패치 노트" for i in range(len(notes or [1]))))
    lol = LeagueOfLegends(pages.__getitem__)
    lol._champions = lambda: {"가렌": {}, "우르곳": {}}
    return lol


def test_league_the_rift_the_old_rift_and_aram_come_apart():
    got = parts(league())
    assert list(got) == ["소환사의 협곡", "클래식", "아수라장", "칼바람"]
    assert "690 ⇒ 670" in got["소환사의 협곡"] and "3200 ⇒ 3000" in got["소환사의 협곡"] and "상점이" in got["소환사의 협곡"]
    assert "48 ⇒ 55" in got["클래식"] and "음성" in got["클래식"] and "95%" in got["아수라장"] and "103%" in got["칼바람"]
    assert "26.23" not in "".join(got.values())                                          # what other notes are about is not in this one


def test_valorant_a_side_mode_and_the_consoles_are_not_the_game_itself():
    note = ("<h1>발로란트 13.10 패치 노트</h1><h1>전체 플랫폼</h1><h2>요원 업데이트</h2><h3>제트</h3><p>충전 2 ⇒ 3</p><h2>모드 업데이트</h2><p>건틀릿</p><p>허시 - 격류</p><p>충전 1 ⇒ 4</p>"
            "<h2>버그 수정</h2><p>벽이 뚫리던 버그</p><h1>콘솔 한정</h1><h2>버그 수정</h2><p>진동 버그</p><h2>관련 글</h2><p>13.9 패치 노트</p>")
    pages = {"https://playvalorant.com/ko-kr/news/game-updates/": riot_list("", "발로란트 13.10 패치 노트"), "https://playvalorant.com/n/0": note}
    got = parts(Valorant(pages.__getitem__))
    assert list(got) == ["일반 게임", "특수 모드", "콘솔"]
    assert "2 ⇒ 3" in got["일반 게임"] and "벽이" in got["일반 게임"] and "1 ⇒ 4" in got["특수 모드"] and "진동" in got["콘솔"] and "13.9" not in "".join(got.values())


def test_eternal_return_the_island_and_its_other_modes_come_apart():
    note = ["**이벤트 모드 - 럼블 아웃**", "운영 시간", "**시스템**", "매치메이킹", "**실험체**", "리오", "기본 체력 930 → 900", "**무기**", "활 → 5",
            "**럼블 아웃**", "**럼블 아웃 모드 보정**", "리오", "활 사용 시 입히는 피해량 96% → 93%", "**코발트 프로토콜**", "**코발트 프로토콜 모드 보정**", "나딘", "석궁 94% → 96%",
            "**버그 수정 및 개선 사항**", "멈추는 문제 수정"]
    got = {m: "\n".join(l) for m, l in modes.sections("eternal_return", note)}
    assert set(got) == {"루미아 섬", "럼블 아웃", "코발트"}
    assert "930 → 900" in got["루미아 섬"] and "멈추는" in got["루미아 섬"] and "96% → 93%" in got["럼블 아웃"] and "운영 시간" in got["럼블 아웃"] and "94% → 96%" in got["코발트"]


def test_a_game_without_modes_stays_whole():
    assert modes.sections("warframe", ["가", "**나**"]) == [("", ["가", "**나**"])] and modes.named("warframe", "5대5") == []


@pytest.mark.parametrize("game,text,labels", [
    ("overwatch", "옵치 5ㄷ5 최신 패치 누가 너프됨", ["5대5"]), ("overwatch", "6대6은 어떤데", ["6대6"]), ("overwatch", "5v5랑 6v6 뭐가 바뀜", ["5대5", "6대6"]),
    ("overwatch", "최신 패치 누가 너프됨", []), ("lol", "칼바람 이번 패치 뭐 바뀜", ["칼바람"]), ("lol", "칼바람 아수라장 뭐 바뀜", ["아수라장"]),
    ("lol", "무작위 총력전: 아수라장", ["아수라장"]), ("lol", "협곡에서 누가 너프됨", ["소환사의 협곡"]), ("eternal_return", "코발트 누가 너프됨", ["코발트"])])
def test_the_modes_a_message_names(game, text, labels):
    assert modes.named(game, text) == labels


# ------------------------------------------------------------------------------------------------------------ what an answer is given
def test_every_mode_of_a_note_is_a_finding_of_its_own():
    found = note_findings(overwatch(), PatchRequest(), TODAY)
    assert [f.mode for f in found] == ["6대6", "5대5", "스타디움", "5대5·6대6 공통"] and all(f.day == date(2026, 12, 19) for f in found)
    assert found[0].text.startswith("오버워치 패치 노트 – 2026년 12월 19일") and "위도우메이커" in found[0].text and "위도우메이커" not in found[1].text


def test_who_names_a_mode_is_given_only_that_mode():
    found = note_findings(overwatch(), PatchRequest(), TODAY, ["5대5"])
    assert [f.mode for f in found] == ["5대5", "5대5·6대6 공통"]


def test_a_mode_the_newest_note_leaves_alone_is_looked_for_in_the_ones_before():
    newest = LOL_NOTE.replace("<h2>무작위 총력전</h2><h4>가렌</h4><p>주는 피해량: 100% ⇒ 103%</p>", "")
    found = note_findings(league(newest, LOL_NOTE), PatchRequest(), TODAY, ["칼바람"])
    assert [(f.mode, f.title) for f in found] == [("칼바람", "26.24 패치 노트"), ("칼바람", "26.23 패치 노트")]
    assert "바꾼 내용이 없다" in found[0].text and "103%" in found[1].text and "690" not in found[0].text      # the Rift's changes are not ARAM's
    only, = note_findings(league(newest, LOL_NOTE), PatchRequest(dot=(26, 24)), TODAY, ["칼바람"])               # that very patch was asked about
    assert "바꾼 내용이 없다" in only.text


def test_what_holds_for_5v5_and_6v6_does_not_hold_for_the_stadium():
    common = "<p>오버워치 패치 노트 – 2026년 12월 {}일</p>" + ow_section("영웅 업데이트", ow_hero("리퍼", *["공격력이 5에서 6으로 증가했습니다."] * 100)) + "<p>URL 공유하기</p>"
    pages = {"https://overwatch.nexon.com/news/patchnotes": board(*((900 - i, f"오버워치 패치 노트 – 2026년 12월 {29 - i}일") for i in range(5))),
             **{f"https://overwatch.nexon.com/news/patchnotes/{900 - i}": common.format(29 - i) for i in range(4)},
             "https://overwatch.nexon.com/news/patchnotes/896": OW_NOTE.replace("12월 19일", "12월 25일")}
    ow = Overwatch(pages.__getitem__)
    assert [f.mode for f in note_findings(ow, PatchRequest(), TODAY, ["6대6"])] == ["5대5·6대6 공통"]
    assert [(f.mode, f.day.day) for f in note_findings(ow, PatchRequest(), TODAY, ["스타디움"])] == [("스타디움", 29), ("스타디움", 25)]


# ---------------------------------------------------------------------------------------------------------------- a take on somebody
def test_what_changed_for_a_champion_says_in_which_mode():
    garen = "\n".join(hero_mentions(league(), "가렌"))
    assert "[26.24 패치 노트 에서 가렌 / 소환사의 협곡]\n기본 체력: 690 ⇒ 670\n[" in garen          # the block ends where the next section starts
    assert "에서 가렌 / 아수라장]\n받는 피해량: 100% ⇒ 95%" in garen and "에서 가렌 / 칼바람]\n주는 피해량: 100% ⇒ 103%" in garen
    urgot = "\n".join(hero_mentions(league(), "우르곳"))
    assert "에서 우르곳 / 클래식]" in urgot and "소환사의 협곡" not in urgot and "하향" not in urgot


def test_a_hero_is_looked_for_past_the_small_fixes():
    small, old = "<h2>버그 수정</h2><p>상점 버그</p>", LOL_NOTE
    lol = league(small, small.replace("상점", "귀환"), old)
    assert "690 ⇒ 670" in "\n".join(hero_mentions(lol, "가렌"))


def test_headings_are_marked_only_when_asked_for():
    assert html_lines("<h2>가 <b>나</b></h2><p>다</p><h2> </h2>", ("h2",)) == ["**가 나**", "다"] and html_lines("<h2>가</h2><p>다</p>") == ["가", "다"]


def test_a_year_before_a_season_is_no_six_on_six():
    assert modes.named("overwatch", "2026: 6시즌 - 그림자 추적") == [] and modes.named("overwatch", "15:5 6:60") == []
    assert modes.named("overwatch", "6 대 6 이랑 5v5") == ["5대5", "6대6"] and modes.unnamed("overwatch", "2026: 6시즌") == "2026: 6시즌"
    assert modes.sections("overwatch", ["**2026: 6시즌 - 그림자 추적**", "새 전장이 추가됩니다."])[0][0] == "5대5·6대6 공통"


# ------------------------------------------------------------------------------------------------------------------- what is said
SIX = Finding("오버워치 패치 노트 – 2026년 12월 19일\n**공격**\n위도우메이커\n기본 생명력이 200에서 175로 감소했습니다.", "https://x/893", "오버워치 패치 노트", "", date(2026, 12, 19), "6대6")
FIVE = Finding("오버워치 패치 노트 – 2026년 12월 19일\n**돌격**\n정커퀸\n도륙\n재사용 대기시간이 7초에서 9초로 증가했습니다.", "https://x/893", "오버워치 패치 노트", "", date(2026, 12, 19), "5대5")
BOTH = Finding("오버워치 패치 노트 – 2026년 12월 18일\n리퍼\n공격력이 5에서 6으로 증가했습니다.", "https://x/892", "오버워치 패치 노트", "", date(2026, 12, 18), "5대5·6대6 공통")
NAMES = {n: n for n in ("위도우메이커", "정커퀸", "리퍼")} | {"위도우": "위도우메이커"}


def told(*tries, text="오버워치 최신 패치에서 제일 크게 너프된 영웅 누구임?", given=(SIX, FIVE, BOTH), asked=(), game="overwatch"):
    p = FakeSearch(*(LLMReply(True, list(t), None) for t in tries), search=AssertionError("searched"))
    q = InfoQuestion(game, GAMES[game].name, GAMES[game].domains)
    out = responder(p).answer_game([ChatLine("민호", text, "human", new=True, msg_id=1)], q, given=list(given), asked=list(asked), names=NAMES)
    return [m.split(SOURCE_HEAD)[0] for m in out.messages], p


def test_each_mode_is_told_by_itself():
    good = ("6대6은 위도우 체력 200에서 175로 깎인 게 제일 아파 보임", "5대5는 정커퀸 도륙 쿨 7초에서 9초로 늘어난 거 정도")
    said, p = told(good)
    assert said == list(good) and len(p.prompts) == 1
    assert "5대5와 6대6을 한 줄씩" in p.systems[0] and "다른 게임" in p.systems[0] and ", 6대6]" in p.prompts[0] and ", 5대5]" in p.prompts[0]


@pytest.mark.parametrize("wrong", [
    "위도우 체력 200에서 175로 깎인 게 제일 아파 보임",                     # which of the two games is that?
    "5대5는 위도우 체력 200에서 175로 깎인 게 제일 큼",                     # the other one's change
    "5대5는 위도우가 제일 크게 너프됨"])                                    # ... also without a figure
def test_a_change_told_for_the_wrong_mode_is_redone(wrong):
    right = "6대6은 위도우 체력 200에서 175로 깎인 게 제일 큼"
    said, p = told((wrong,), (right,))
    assert said == [right] and "6대6에서" in p.prompts[1] and wrong in p.prompts[1]          # it sees what it wrote and what was wrong with it


def test_what_is_still_wrong_is_left_out_and_the_rest_is_kept():
    fine = "5대5는 정커퀸 도륙 쿨 9초로 늘어남"
    said, _ = told(*[(fine, "5대5 위도우도 175로 깎임")] * 3)
    assert said == [fine]


@pytest.mark.parametrize("lines", [
    ("6대6 얘기면 위도우임", "체력 200에서 175로 깎였음"),                   # the second line goes on about the same mode
    ("리퍼 공격력 5에서 6으로 오른 게 끝임",),                               # holds for both
    ("6대6은 리퍼가 6으로 오름",), ("12월 19일 패치 기준임",)])
def test_what_is_right_is_left_alone(lines):
    said, p = told(lines)
    assert said == list(lines) and len(p.prompts) == 1


def test_who_asked_about_one_mode_need_not_hear_its_name_again():
    said, p = told(("위도우 체력 200에서 175로 깎인 거",), text="6대6 최신 패치 누가 너프됨?", given=(SIX, BOTH), asked=["6대6"])
    assert said == ["위도우 체력 200에서 175로 깎인 거"] and len(p.prompts) == 1 and "물은 건 6대6" in p.systems[0] and "한 줄씩" not in p.systems[0]


def test_league_is_told_for_the_rift_unless_it_is_asked_about_something_else():
    rift = Finding("26.24 패치 노트\n가렌\n기본 체력: 690 ⇒ 670", "https://x/lol", "26.24 패치 노트", "", None, "소환사의 협곡")
    old = Finding("26.24 패치 노트\n우르곳\n기본 공격력: 48 ⇒ 55", "https://x/lol", "26.24 패치 노트", "", None, "클래식")
    said, p = told(("우르곳 공격력 48에서 55로 오름",), ("가렌 체력 690에서 670으로 깎임", "클래식은 우르곳 공격력 55로 오름"), given=(rift, old), game="lol", text="롤 이번 패치 뭐 바뀜")
    assert said == ["가렌 체력 690에서 670으로 깎임", "클래식은 우르곳 공격력 55로 오름"] and "소환사의 협곡 기준" in p.systems[0] and "클래식에서" in p.prompts[1]


# ------------------------------------------------------------------------------------------------------- a take on somebody, checked
def take(*tries, facts, game, text="위도우 요즘 어때"):
    p = FakeSearch(*(LLMReply(True, list(t), None) for t in tries))
    return responder(p).answer_character([ChatLine("민호", text, "human", new=True, msg_id=1)], [facts], "오버워치 영웅", game=game).messages, p


WIDOW = "[위도우메이커]\n[오버워치 패치 노트 – 2026년 12월 19일 에서 위도우메이커 / 6대6]\n기본 생명력이 200에서 175로 감소했습니다."


def test_a_take_on_a_hero_says_in_which_mode_too():
    said, p = take(("체력 200에서 175로 깎여서 별로임",), ("6대6에선 체력 200에서 175로 깎여서 별로임",), facts=WIDOW, game="overwatch")
    assert said == ["6대6에선 체력 200에서 175로 깎여서 별로임"] and "6대6에서" in p.prompts[1] and "어느 모드" in p.systems[0]


def test_a_take_with_a_number_nobody_gave_is_redone():
    said, p = take(("6대6 승률 48%라 별로임",), ("6대6에선 체력 175로 깎임",), facts=WIDOW, game="overwatch")
    assert said == ["6대6에선 체력 175로 깎임"] and "48" in p.prompts[1]


# --------------------------------------------------------------------------------------------------------------------- the question
class Game:
    def __init__(self, key):
        self.key = key


ADAPTERS = [Game("overwatch"), Game("lol")]


def test_the_mode_is_read_off_the_question():
    assert detect_changes("옵치 6ㄷ6 최신 패치 누가 너프됨?", ADAPTERS, today=TODAY).asked == ["6대6"]
    assert detect_changes("옵치 최신 패치 누가 너프됨?", ADAPTERS, today=TODAY).asked == []


@pytest.mark.parametrize("text", ["5대5는?", "그럼 5ㄷ5는", "5대5는 어떤데?", "5대5도 알려줘", "5대5 기준으로는 누구임?"])
def test_the_same_question_about_the_other_mode(text):
    req = mode_follow_up(text, ["옵치 11월 20일 패치에서 누가 너프됨?", "ㅇㅎ"], ADAPTERS, today=TODAY)
    assert (req.kind, req.adapter.key, req.asked, req.patch.day) == ("changes", "overwatch", ["5대5"], date(2026, 11, 20))


@pytest.mark.parametrize("text,before", [
    ("5대5는?", ["오늘 뭐 먹음?"]), ("5대5 할 사람 구함", ["옵치 최신 패치 누가 너프됨?"]), ("ㅇㅎ 그렇구나", ["옵치 최신 패치 누가 너프됨?"]),
    ("5대5는?", ["롤 이번 패치 누가 너프됨?"])])
def test_what_is_no_such_question(text, before):
    assert mode_follow_up(text, before, ADAPTERS, today=TODAY) is None
