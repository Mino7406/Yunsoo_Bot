"""Answers from the web: only what a source was cited for, told in 윤수's voice, with the link it came from."""
import random
from datetime import date
from types import SimpleNamespace

import anthropic
import pytest

from bot.gameinfo import detect_info_question, source_kind
from bot.llm import Finding, LLMRateLimited, LLMReply, LLMUnavailable, Research
from bot.persona import ChatLine
from bot.responder import NOT_ASKED, SOURCE_HEAD, unbacked, _today
from tests.test_llm_claude import api_error, provider
from tests.test_responder import FakeSearch, responder

INVEN = "https://www.inven.co.kr/board/maple/5974/6326555"
NAMU = "https://namu.wiki/w/%EC%B9%A0%ED%9D%91%EC%9D%98%20%EB%B3%B4%EC%8A%A4%20%EC%84%B8%ED%8A%B8"
NEXON = "https://maplestory.nexon.com/Guide/N23GameInformation/Articles/459"
ASKED = "윤수봇 메이플 칠흑 시세 알려줘"


def cite(url, quote="q", title="t"):
    return SimpleNamespace(type="web_search_result_location", url=url, title=title, cited_text=quote)


def said(text, *cites):
    return SimpleNamespace(type="text", text=text, citations=list(cites) or None)


def searched(*pages):
    return SimpleNamespace(type="web_search_tool_result", content=[
        SimpleNamespace(type="web_search_result", url=u, title="t", page_age=age) for u, age in pages])


def resp(*blocks, stop="end_turn"):
    return SimpleNamespace(stop_reason=stop, content=list(blocks))


def asks(text=ASKED):
    return [ChatLine("레제", text, "human", new=True, msg_id=1)]


# --- the provider: what counts as found -------------------------------------------------------------------------------------
def test_only_cited_lines_are_findings_and_each_keeps_its_own_source():
    p, _ = provider(resp(
        said("찾아보겠습니다."), searched((INVEN, "March 8, 2026"), (NEXON, None)),
        said("하드 스우는 "), said("루즈 컨트롤 머신 마크를 드랍한다", cite(NEXON, "스우 주요 보상")), said(".\n칠흑은 익스트림 스우에서만 나온다.\n"),
        said("22~23성 칠흑 6줄은 많이 올랐다", cite(INVEN, "가격이 진짜 화성가버림"))))
    found = p.research("sys", "q").findings
    assert [(f.text, f.url, f.day) for f in found] == [
        ("하드 스우는 루즈 컨트롤 머신 마크를 드랍한다.", NEXON, None),
        ("22~23성 칠흑 6줄은 많이 올랐다", INVEN, date(2026, 3, 8))]
    assert found[1].quote == "가격이 진짜 화성가버림"


def test_a_page_that_was_only_in_the_results_is_no_source():
    p, _ = provider(resp(searched((INVEN, None)), said("익스트림 스우에서만 드랍된다")))
    assert p.research("sys", "q").findings == []


def test_what_could_not_be_confirmed_is_kept_apart():
    p, _ = provider(resp(searched((INVEN, None)), said("확인 못 함: 지금 부위별 가격")))
    r = p.research("sys", "q")
    assert r.findings == [] and r.unknown == ["지금 부위별 가격"]


def test_the_whole_web_is_searched_unless_sites_are_given():
    p, fm = provider(resp(said("x")))
    p.research("sys", "q")
    assert "allowed_domains" not in fm.calls[0]["tools"][0]
    p.research("sys", "q", ("namu.wiki",))
    assert fm.calls[1]["tools"][0]["allowed_domains"] == ["namu.wiki"]


def test_a_paused_search_is_carried_on():
    p, fm = provider(None)
    first = resp(said("찾는 중"), searched((NEXON, None)), stop="pause_turn")
    answers = [first, resp(said("하드 스우가 준다", cite(NEXON)))]
    fm.create = lambda **kw: (fm.calls.append(kw), answers.pop(0))[1]
    assert [f.text for f in p.research("sys", "q").findings] == ["하드 스우가 준다"]
    assert fm.calls[1]["messages"] == [{"role": "user", "content": "q"}, {"role": "assistant", "content": first.content}]


def test_a_failed_search_is_unavailable():
    p, _ = provider(api_error(anthropic.InternalServerError, 529, "overloaded"))
    with pytest.raises(LLMUnavailable):
        p.research("sys", "q")


def test_a_search_the_api_turns_down_is_unavailable_too_and_no_credit_is_the_quota():
    p, _ = provider(api_error(anthropic.BadRequestError, 400, "The following domains are not accessible to our user agent"))
    with pytest.raises(LLMUnavailable):
        p.research("sys", "q")
    p, _ = provider(api_error(anthropic.BadRequestError, 400, "Your credit balance is too low to access the Anthropic API."))
    with pytest.raises(LLMRateLimited):
        p.research("sys", "q")


def test_a_search_tool_error_finds_nothing_and_is_logged(caplog):
    error = SimpleNamespace(type="web_search_tool_result", content=SimpleNamespace(type="web_search_tool_result_error", error_code="unavailable"))
    p, _ = provider(resp(error, said("모르겠음")))
    with caplog.at_level("WARNING"):
        assert p.research("sys", "q").findings == []
    assert "unavailable" in caplog.text


# --- how much a source is worth ---------------------------------------------------------------------------------------------
@pytest.mark.parametrize("url,kind", [
    (NEXON, "공식"), ("https://maplestory.nexon.com/Community/TopicDiscussion/1/274039", "커뮤니티 글"),
    (NAMU, "위키"), (NAMU + "?uuid=7a4add4c", "위키 옛날 판"), ("https://wiki.warframe.com/w/Torid", "위키"),
    ("https://op.gg/ko/overwatch", "통계 사이트"), (INVEN, "커뮤니티 글"), ("https://m.inven.co.kr/board/maple/1", "커뮤니티 글"),
    ("https://gall.dcinside.com/board/view/?id=maplestory_new&no=1", "커뮤니티 글"), ("https://example.com/a", "웹 글"),
    ("https://notop.gg/x", "웹 글")])
def test_source_kinds(url, kind):
    assert source_kind(url) == kind


# --- nothing is said that the findings do not back --------------------------------------------------------------------------
FACTS = "하드 스우는 루즈 컨트롤 머신 마크를 드랍한다 / 22~23성 칠흑이 1,200억 / 2026-03-08"


@pytest.mark.parametrize("line", ["루컨마는 하드 스우가 줌", "22성은 1200억쯤", "3월 8일 글임", "그것도 모르냐 븅1신", "ㅇㅇ <:irem:123456>"])
def test_backed_lines_pass(line):
    assert unbacked(line, FACTS) == []


@pytest.mark.parametrize("line,what", [
    ("익스트림 스우에서만 나옴", "에서만"), ("수백 억대 가격 유지 중", "수백"), ("드랍률 0.4%임", "0.4"), ("루컨마 말고는 답이 없음 유일함", "유일")])
def test_numbers_and_only_claims_need_backing(line, what):
    assert unbacked(line, FACTS) == [what]


@pytest.mark.parametrize("line", ["이1년아 하드 스우임", "조1까 ㅋㅋ", "니애1미요", "존1나 비쌈"])
def test_a_number_inside_a_swear_is_no_number(line):
    assert unbacked(line, FACTS) == []


def test_a_date_backs_a_date_and_nothing_else():
    assert unbacked("12월 30일 기준임", FACTS, "2026-12-30") == []
    assert unbacked("30억쯤 함", FACTS, "2026-12-30") == ["30"]


def test_a_rounded_share_and_a_manner_of_speaking_are_no_made_up_figures():
    facts = "승률 52.1%, 픽률 9.7%, 시세 30.5억"
    assert unbacked("승률 52%면 쎈 거지", facts) == [] and unbacked("픽률 10퍼 정도", facts) == [] and unbacked("100% 밴감에 이건 1황임, 단점이 1도 없음", facts) == []
    assert unbacked("승률 53%임", facts) == ["53"] and unbacked("30억임", facts) == ["30"] and unbacked("1티어임", facts) == ["1"] and unbacked("승률 100%임", facts) == ["100"]


def test_a_but_in_a_source_is_no_only():
    assert unbacked("하드 스우에서만 줌", "하드 스우가 준다. 하지만 확률은 낮다. 다만 바뀔 수 있다") == ["에서만"]
    assert unbacked("하드 스우에서만 줌", "이 장신구는 하드 스우만 준다") == []


# --- the answer -------------------------------------------------------------------------------------------------------------
def found(text, url=NEXON, quote="", day=None):
    return Finding(text, url, "t", quote, day)


def answer(p, text=ASKED):
    return responder(p).answer_game(asks(text), detect_info_question(text))


def test_the_answer_is_voiced_from_the_findings_with_their_link():
    p = FakeSearch(LLMReply(True, ["루컨마는 하드 스우가 줌"], None), search=Research([found("하드 스우는 루즈 컨트롤 머신 마크를 드랍한다", quote="스우 주요 보상")]))
    out = answer(p, "메이플 루컨마 어디서 드랍함?")
    assert out.messages == [f"루컨마는 하드 스우가 줌\n-# 출처: <{NEXON}>"]
    assert "하드 스우는 루즈 컨트롤 머신 마크를 드랍한다" in p.prompts[0] and "스우 주요 보상" in p.prompts[0] and "공식" in p.prompts[0]


def test_the_claims_of_the_screenshot_never_go_out():
    wrong = "검마보다도 한참 높은 익스트림 스우에서만 낮은 확률로 드랍돼서 수백 억대 가격 유지 중임"
    p = FakeSearch(LLMReply(True, ["칠흑은 부위마다 가격이 다름", wrong], None), LLMReply(True, ["칠흑은 부위마다 가격이 다름", wrong], None),
                   search=Research([found("칠흑은 부위마다 가격이 다르다", INVEN, day=_today())]))
    out = answer(p)
    assert out.messages == [f"칠흑은 부위마다 가격이 다름\n-# 출처: <{INVEN}>"]
    assert "에서만" in p.prompts[1] and "수백" in p.prompts[1]       # it was told what to leave out, once


def test_nothing_confirmed_is_said_plainly_without_a_link_or_a_guess():
    p = FakeSearch(search=Research([]))
    out = answer(p, "메이플 루컨마 어디서 드랍함?")
    assert len(out.messages) == 1 and "출처" not in out.messages[0] and "모르" in out.messages[0]
    assert p.prompts == []                                            # nothing to voice: the model is not asked to fill the gap


def test_trusted_sites_are_tried_when_the_open_web_confirms_nothing():
    p = FakeSearch(LLMReply(True, ["하드 스우가 줌"], None), search=[Research([]), Research([found("하드 스우가 준다")])])
    assert answer(p, "메이플 루컨마 어디서 드랍함?").messages[0].startswith("하드 스우가 줌")
    first, second = (domains for _, domains in p.search_calls)
    assert first == () and "maplestory.nexon.com" in second and "namu.wiki" in second
    assert not any("dcinside" in d or "inven" in d for d in second)


def test_an_old_price_is_no_price():
    p = FakeSearch(LLMReply(True, ["22성 거공 250억임"], None), LLMReply(True, ["22성 거공 250억임", "옥션에서 시세검색 눌러보셈"], None),
                   search=Research([found("22성 거공은 250억이다", INVEN, day=date(2025, 7, 1))]))
    said = "".join(answer(p).messages)
    assert "250" not in said and "시세검색" in said and "250" not in p.prompts[0]          # not told, and not let through from memory either
    p = FakeSearch(LLMReply(True, ["거공은 고통의 근원이랑 다른 부위임"], None), search=Research([found("거공은 고통의 근원과 다른 부위다", INVEN, day=date(2025, 7, 1))]))
    assert answer(p, "메이플 거공 정보 알려줘").messages[0].startswith("거공은")     # anything else may be from an older post


def test_a_figure_from_a_post_of_unknown_age_is_no_price_but_a_live_page_is():
    p = FakeSearch(LLMReply(True, ["지금 값은 모르겠음"], None), search=Research([found("22성 거공은 250억이다", INVEN)]))
    assert answer(p).messages == ["지금 값은 모르겠음"] and "250" not in p.prompts[0]
    text = "지금 환율 얼마임"
    p = FakeSearch(LLMReply(True, ["1달러에 1450원임"], None), search=Research([found("1달러는 1450원이다", "https://example.com/usd")]))
    assert answer(p, text).messages == ["1달러에 1450원임\n-# 출처: <https://example.com/usd>"]


def test_the_link_is_the_one_the_answer_came_from():
    p = FakeSearch(LLMReply(True, ["토리드는 인카논 충전 170발임"], None), search=Research([
        found("고통의 근원은 하드 루시드가 준다", NEXON), found("토리드는 인카논 충전에 170발이 든다", NAMU)]))
    assert answer(p, "워프 토리드 인카논 정보 알려줘").messages[0].endswith(f"<{NAMU}>")


def test_talk_that_asks_nothing_is_left_to_the_chat():
    assert answer(FakeSearch(search=Research([], text=NOT_ASKED))) is None


def test_the_research_is_told_to_be_exact_and_not_to_play_the_friend():
    p = FakeSearch(LLMReply(True, ["하드 스우가 줌"], None), search=Research([found("하드 스우가 준다")]))
    r = responder(p, 0)
    r._rng = random.Random(1)
    r.answer_game(asks(), detect_info_question(ASKED))
    research = p.search_systems[0]
    assert "STYLE_GUIDE_TEXT" not in research and "메이플스토리" in research and _today().isoformat() in research
    assert "막힘없이" not in research and "STYLE_GUIDE_TEXT" in p.systems[0]


def test_a_warframe_answer_keeps_its_fourth_line_all_the_way_from_the_model():
    text = '{"reply": true, "messages": ["하나", "둘", "셋", "넷", "다섯"], "gif": ""}'
    p, _ = provider(SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text=text)]))
    assert p.generate("sys", "q").messages == ["하나", "둘", "셋", "넷"]


# --- what a patch changed: the note itself is at hand ---------------------------------------------------------------------------
NOTE = Finding("오버워치 패치 노트 - 2026년 12월 19일\n위도우메이커\n기본 생명력이 200에서 175로 감소했습니다.", "https://overwatch.nexon.com/news/patchnotes/893",
               "오버워치 패치 노트", "", date(2026, 12, 19))


def test_a_patch_note_at_hand_is_answered_from_without_a_search():
    text = "오버워치 최신 패치에서 제일 크게 너프된 영웅 누구임?"
    p = FakeSearch(LLMReply(True, ["위도우 체력 200에서 175로 깎인 게 제일 아파 보임"], None), search=AssertionError("searched"))
    out = responder(p).answer_game(asks(text), detect_info_question(text), given=[NOTE])
    assert out.messages == [f"위도우 체력 200에서 175로 깎인 게 제일 아파 보임{SOURCE_HEAD}<{NOTE.url}>"]
    assert "견줘" in p.systems[0] and "재사용 대기시간" in p.systems[0]                     # nobody writes "제일 크게" into a note: it is weighed up
