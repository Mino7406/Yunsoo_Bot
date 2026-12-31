"""What the official update notes say about the thing a question names: MapleStory's note is read by its own table of contents."""
import random
from datetime import date

import pytest

from bot.games.common import PatchEntry, note_findings
from bot.games.noteparts import note_parts
from bot.games.others import MapleStory
from bot.er.patchnote import PatchRequest
from bot.gameinfo import detect_info_question, game_named
from bot.llm import Finding, LLMReply, Research
from bot.persona import ChatLine
from bot.responder import AUCTION, SOURCE_HEAD
from tests.test_responder import FakeSearch, responder, told

BASE = "https://maplestory.nexon.com/news/update/"
LIST = "".join(f'<a href="/news/update/{n}"><span>{title}</span></a> <dl><dd>{day}</dd></dl>' for n, title, day in (
    (818, "1.2.422 업데이트 안내 (컨텐츠)", "2026.12.17"), (817, "1.2.422 업데이트 안내 (메카닉 리마스터)", "2026.12.17"), (816, "1.2.421 업데이트 안내", "2026.11.19")))


def page(*sections, comment="울티마 폴리스 레벨 250이면 들어가짐"):
    """A page as Nexon writes it: the contents with numbers, every heading twice, the text, and what players wrote under it."""
    contents = "".join(f"<p>{i}.{title}</p>" for i, (title, _) in enumerate(sections, 1))
    body = "".join(f"<div><p>{title}</p><h2>{title}</h2>" + "".join(f"<p>{l}</p>" for l in lines) + "</div>" for title, lines in sections)
    return f'<div class="menu"><p>프리미엄PC방</p></div><div class="new_board_con">{contents}<p>안녕하세요 용사님</p>{body}</div><div id="ajaxRefresh"><p>{comment}</p></div>'


CONTENT = page(
    ("캐릭터 최고 레벨 확장", ["■ 캐릭터의 최고 레벨이 350으로 확장됩니다."]),
    ("신규 지역 &lt;울티마 폴리스&gt;", ["■ 참여 대상", "- 5차 전직 및 ‘[기어드락] 후일담’ 퀘스트를 완료한 300레벨 이상 캐릭터", "■ 참여 방법",
                              "- 좌측의 전구 알림이를 통해 ‘[울티마 폴리스] 프리머시의 전언’ 퀘스트 수락"]),
    ("프라임 어센틱심볼", ["■ 신규 심볼이 추가됩니다.", *(f"- 심볼 {i}레벨 성장 비용이 안내됩니다. 자세한 비용은 게임 안에서 볼 수 있습니다." for i in range(200)), "개발자 의견 :",
                    "2월 업데이트에는 신규 보스 '하보크'와 신규 305레벨 지역 '안타카'가 함께 추가됩니다."]),
    ("캐시", ["■ 원더베리의 구성품이 변경됩니다."]))
MECHANIC = page(("메카닉 리마스터", ["■ 메카닉의 스킬 연출이 변경됩니다."]))
OLDER = page(("손자국 메달", ["■ 메달이 추가됩니다."]), ("개선 사항", ["■ 보스 대기실 UI가 개선됩니다."]))


@pytest.fixture
def maple():
    asked = []

    def get(url):
        asked.append(url)
        return {"818": CONTENT, "817": MECHANIC, "816": OLDER}.get(url.rsplit("/", 1)[1], LIST)
    m = MapleStory(get)
    m.asked = asked
    return m


def test_the_note_is_read_by_its_contents_without_what_players_wrote_under_it(maple):
    lines = maple.patch_text(maple.patches()[0])
    assert [l for l in lines if l.startswith("**")] == ["**캐릭터 최고 레벨 확장**", "**신규 지역 <울티마 폴리스>**", "**프라임 어센틱심볼**", "**캐시**"]
    text = "\n".join(lines)
    assert "300레벨 이상" in text and "250" not in text and "프리미엄PC방" not in text and lines.count("신규 지역 <울티마 폴리스>") == 0
    maple.patch_text(maple.patches()[0])
    assert len(maple.asked) == 2                                                         # the list and the note, each once


def test_a_question_gets_the_part_about_what_it_names(maple):
    first, *rest = note_parts(maple, "메이플 울티마 폴리스 들어가려면 뭐 해야됨?")
    assert "300레벨 이상" in first.text and first.url == BASE + "818" and first.day == date(2026, 12, 17)
    assert note_parts(maple, "메이플 울티마폴리스 입장 조건 알려줘")[0].text == first.text
    assert not any("최고 레벨" in f.text or "원더베리" in f.text for f in [first, *rest])


def test_what_stands_deep_in_a_long_part_is_found_and_the_rest_left_out(maple):
    only, = note_parts(maple, "메이플 하보크 언제 나옴?")
    assert "2월 업데이트에는 신규 보스 '하보크'" in only.text and len(only.text) < 5000


@pytest.mark.parametrize("text", ["메이플 루컨마 어디서 드랍함?", "메이플 울티마 폴리스 심볼 시세 알려줘", "메이플 메카닉 스킬 세팅 추천좀", "메이플 뭐임", "메이플 이벤트 뭐 있음?"])
def test_a_note_is_not_asked_what_it_cannot_know(maple, text):
    assert note_parts(maple, text) == []


def test_a_note_that_does_not_open_costs_only_itself(maple):
    get = maple._get

    def broken(url):
        if url.endswith("817"):
            raise OSError("down")
        return get(url)
    maple._get = broken
    assert "300레벨" in note_parts(maple, "메이플 울티마 폴리스 입장 조건 뭐임")[0].text


def test_what_an_update_brought_is_told_from_an_outline_of_it(maple):
    found = note_findings(maple, PatchRequest(), date(2026, 12, 20))
    text = "\n".join(f.text for f in found)
    assert [f.url for f in found][:2] == [BASE + "818", BASE + "817"] and "울티마 폴리스" in text and "메카닉 리마스터" in text
    assert "심볼 150레벨" not in text and len(text) < 3000


# ------------------------------------------------------------------------------------------------------ and the answer from it
GATE = Finding("신규 지역 <울티마 폴리스>\n- 5차 전직 및 ‘[기어드락] 후일담’ 퀘스트를 완료한 300레벨 이상 캐릭터", BASE + "818", "업데이트 안내", "", date(2026, 12, 17))
ASKED = "메이플 울티마 폴리스 들어가려면 뭐 해야됨?"


def ask(text=ASKED):
    return [ChatLine("레제", text, "human", new=True, msg_id=1)]


def bot(p, parts=(GATE,)):
    r = responder(p, 0)
    r._rng = random.Random(1)
    r.notes = lambda game, question: list(parts) if game == "maple" else []
    return r


def test_the_official_note_answers_without_a_search():
    p = FakeSearch(told("300렙 찍고 5차 한 다음 기어드락 후일담 퀘까지 깨야 열림"), search=AssertionError("searched"))
    out = bot(p).answer_game(ask(), detect_info_question(ASKED))
    assert out.messages == [f"300렙 찍고 5차 한 다음 기어드락 후일담 퀘까지 깨야 열림{SOURCE_HEAD}<{GATE.url}>"]


def test_what_the_note_leaves_open_is_searched_and_both_are_told_from():
    p = FakeSearch(told("그건 모르겠음"), told("선행 퀘 다 하면 2시간쯤 걸린다던데"),
                   search=Research([Finding("선행 퀘스트는 2시간쯤 걸린다", "https://www.inven.co.kr/board/maple/1", "", "", None)]))
    out = bot(p).answer_game(ask("메이플 울티마 폴리스 선행퀘 얼마나 걸림?"), detect_info_question("메이플 울티마 폴리스 선행퀘 얼마나 걸림?"))
    assert out.messages[0].startswith("선행 퀘 다 하면") and len(p.search_calls) == 1
    assert "기어드락" in p.prompts[1] and "2시간쯤" in p.prompts[1]


def test_a_note_that_cannot_be_read_leaves_the_search_as_it_was():
    p = FakeSearch(told("300렙부터임"), search=Research([Finding("300레벨부터 입장한다", "https://namu.wiki/w/x", "", "", None)]))
    r = bot(p)

    def down(game, question):
        raise OSError("down")
    r.notes = down
    assert r.answer_game(ask(), detect_info_question(ASKED)).messages[0].startswith("300렙부터임")


@pytest.mark.parametrize("text", [ASKED, "메이플 안타카 입장 조건", "메이플 하보크 잡으려면 몇렙임", "메이플 심볼 어케 얻음?"])
def test_how_to_get_somewhere_is_a_question_about_the_game(text):
    assert detect_info_question(text).game == "maple"


@pytest.mark.parametrize("text", ["메이플 하러 가려면 씻어야됨", "밥 먹으려면 뭐 해야됨?", "메이플 들어가려는데 렉걸림"])
def test_other_talk_is_none(text):
    assert detect_info_question(text) is None


def test_a_search_the_chat_starts_knows_which_game_was_named():
    assert game_named("윤수봇 메이플 솔 헤카테가 뭔데").game == "maple" and game_named("발로란트 챔피언스 우승 누구임").game == "valorant"
    assert game_named("내일 뭐하냐") is None
    p = FakeSearch(told("300렙 찍고 5차 해야 열림"), search=AssertionError("searched"))
    assert bot(p).search_instead(ask()).messages[0].startswith("300렙 찍고")


# ------------------------------------------------------------------------------------------------------ what things cost right now
PRICE = "메이플 칠흑 시세 알려줘"
WIKI = "https://namu.wiki/w/x"


def test_a_wiki_knows_no_market_price():
    p = FakeSearch(told("부위마다 값이 다 다름", "옥션에서 시세검색 눌러보셈"), search=Research([
        Finding("컴플리트 언더컨트롤은 익스트림 스우가 드랍하며 수백억 메소를 호가한다", WIKI), Finding("칠흑의 보스 세트는 부위마다 가격이 다르다", WIKI)]))
    out = bot(p, ()).answer_game(ask(PRICE), detect_info_question(PRICE))
    assert "수백억" not in p.prompts[0] and "부위마다 가격이 다르다" in p.prompts[0] and "시세검색" in p.prompts[0]
    assert out.messages[0] == "부위마다 값이 다 다름"


def test_where_to_see_the_price_is_told_when_nobody_knows_it():
    p = FakeSearch(told("지금 값은 모르겠고 옥션에서 시세검색 누르면 최근 3개월 거래가 나옴"), search=Research([]))
    out = bot(p, ()).answer_game(ask(PRICE), detect_info_question(PRICE))
    assert out.messages == ["지금 값은 모르겠고 옥션에서 시세검색 누르면 최근 3개월 거래가 나옴"] and AUCTION.text in p.prompts[0]
    assert "짐작하지" in p.systems[0]


def test_a_price_somebody_dated_still_counts():
    from bot.responder import _today
    p = FakeSearch(told("거공 22성이 250억쯤이라던데"), search=Research([Finding("22성 거대한 공포가 250억이다", "https://www.inven.co.kr/board/maple/1", "", "", _today())]))
    assert "250억" in bot(p, ()).answer_game(ask(PRICE), detect_info_question(PRICE)).messages[0]


def test_what_a_shop_asks_is_no_market_price():
    text = "워프레임 포르마 설계도 가격 알려줘"
    p = FakeSearch(told("35000 크레딧임"), search=Research([Finding("포르마 설계도는 35000 크레딧이다", WIKI)]))
    bot(p, ()).answer_game(ask(text), detect_info_question(text))
    assert "35000" in p.prompts[0]


class Shelf:
    """A game with these notes: [(heading, lines), ...] each."""
    key, wordy = "maple", True

    def __init__(self, *notes):
        self.notes = notes

    def patches(self):
        return [PatchEntry(f"u{i}", f"업데이트 {i}", f"u{i}", date(2026, 12, 20 - i)) for i in range(len(self.notes))]

    def patch_text(self, entry):
        return [l for head, lines in self.notes[int(entry.key[1:])] for l in (f"**{head}**", *lines)]


def test_a_name_that_is_all_over_the_notes_means_the_part_it_heads():
    everywhere = [(f"이벤트 {i}", ["- 벨로나 격파 시 보상을 받습니다."]) for i in range(9)]
    shelf = Shelf(everywhere, [("신규 보스 : 벨로나", ["- 295레벨 이상 입장할 수 있습니다."])])
    only, = note_parts(shelf, "메이플 벨로나 입장 조건 뭐임")
    assert "295레벨" in only.text
    assert note_parts(Shelf(everywhere), "메이플 벨로나 입장 조건 뭐임") == []             # everywhere and nowhere in particular


def test_the_words_of_a_question_are_taken_without_their_endings():
    shelf = Shelf([("한계 수련", ["- 290레벨 이상"]), ("몬스터 컬렉션", ["- 수련이끼 등록"])])
    assert [f.text.split("**")[1] for f in note_parts(shelf, "메이플 한계 수련이 뭐임?")] == ["한계 수련"]


@pytest.mark.parametrize("text", ["메이플 벨로나 어떰?", "메이플 벨로나 어때"])
def test_what_somebody_thinks_of_it_is_in_no_note(text):
    assert note_parts(Shelf([("신규 보스 : 벨로나", ["- 295레벨"])]), text) == []


def test_what_changed_for_one_thing_is_read_whole_from_its_part(tmp_path, monkeypatch):
    from tests.stage import Stage
    stage, asked = Stage(tmp_path, monkeypatch), []
    shelf = Shelf([("캐시", ["- 원더베리"]), ("메카닉 리마스터", [f"- 메카닉 스킬 {i} 변경" for i in range(40)])])
    shelf.subject, shelf.aliases, shelf.heroes = "메이플스토리", {}, lambda: []
    monkeypatch.undo()
    from bot.games.ask import detect_changes
    from bot.responder import Outcome
    req = detect_changes("메이플 이번 업뎃에서 메카닉 뭐 바뀜?", [shelf])
    stage.bot.responder.answer_game = lambda history, q, given=None, **kw: asked.append(given) or Outcome(["ㅇㅇ"], None, False)
    import asyncio
    asyncio.run(stage.bot._what_changed(ask("메이플 이번 업뎃에서 메카닉 뭐 바뀜?"), req))
    (only,), = asked
    assert "메카닉 스킬 39 변경" in only.text and "원더베리" not in only.text


def test_the_entries_of_other_games_are_left_alone():
    class Pictures:
        key = "zzz"

        def patches(self):
            return [PatchEntry("u", "2.5 업데이트", "u", date(2026, 12, 1))]

        def patch_text(self, entry):
            return []
    assert note_parts(Pictures(), "젠존제 울티마 폴리스 입장 조건") == []
