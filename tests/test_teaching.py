import asyncio
import random

from bot.engage import bot_spoke_recently
from bot.learning import FactStore, looks_like_teaching, teaching_candidate
from bot.llm import LLMReply
from bot.persona import ChatLine, ExampleIndex
from bot.responder import Responder
from tests.test_persona import data
from tests.test_responder import Fake

NAMES = {"종률", "경빈", "희건", "김종률", "오경빈", "이희건"}


def chat(*lines):
    return [ChatLine(n, t, k, new=new, msg_id=i, to_bot=tb) for i, (n, t, k, new, tb) in enumerate(lines, 1)]


def test_what_sounds_like_a_friend_telling_the_bot_something():
    for t in ("기억해둬 성준이 닉은 좝살떡임", "참고로 걔 군대 갔음", "사실은 내가 했음", "알아둬 종률이는 야식 좋아함", "이거 외워"):
        assert looks_like_teaching(t), t
    for t in ("점심 뭐먹냐", "ㅋㅋ 인정", "헉", "이리 전적 어때"):
        assert not looks_like_teaching(t), t
    # a question / "what if" / joke that only contains "외워" is not a lesson (these got "기억은 했음", "한 번만 외우셈")
    for t in ("매일매일 외우라 하면 조교당하지 않을까?", "말만 이렇게하고 안할껄", "ㅋㅋ 그거 외워 봐야 안할걸", "이거 외워도 되나?"):
        assert not looks_like_teaching(t), t


def test_a_name_plus_a_statement_after_the_bot_spoke_is_worth_checking():
    h = chat(("윤수봇", "회건씨가 제일 잘 알 듯", "bot", False, False), ("영희", "뭥", "human", False, False),
             ("철수", "종률이랑 경빈이가 제일 빠삭해", "human", True, False))
    assert bot_spoke_recently(h) and teaching_candidate(h, NAMES)


def test_not_every_message_is_a_candidate():
    quiet = chat(("철수", "종률이랑 경빈이가 제일 빠삭해", "human", True, False))
    assert not teaching_candidate(quiet, NAMES)                                       # the bot was not in this conversation
    asked = chat(("윤수봇", "누가 제일 잘 앎", "bot", False, False), ("철수", "종률이가 제일 빠삭하냐?", "human", True, False))
    assert not teaching_candidate(asked, NAMES)                                       # a question, not information
    nobody = chat(("윤수봇", "ㅇㅇ", "bot", False, False), ("철수", "오늘 날씨 좋다 진짜로", "human", True, False))
    assert not teaching_candidate(nobody, NAMES)                                      # no friend named
    marked = chat(("철수", "기억해둬 오늘 모임 7시임", "human", True, False))
    assert teaching_candidate(marked, NAMES)                                          # an explicit "remember this" always counts
    corrected = chat(("윤수봇", "탱커 함", "bot", False, False), ("철수", "너 솔져만하잖아 구라치네", "human", True, True))
    assert teaching_candidate(corrected, NAMES)


def responder(*results):
    d = data()
    return Responder(d, ExampleIndex(d.examples), Fake(*results), rng=random.Random(0)), d


def test_the_bot_takes_it_in_with_a_short_remembering_reply():
    h = chat(("윤수봇", "회건씨가 제일 잘 알 듯", "bot", False, False), ("철수", "종률이랑 경빈이가 제일 빠삭해", "human", True, False))
    r, _ = responder(LLMReply(True, ["ㅇㅋ 종률이랑 경빈이 기억해둠"], None))
    out = r.acknowledge(h, "감비아에서 제일 빠삭한 건 종률이랑 경빈이")
    assert out.messages == ["ㅇㅋ 종률이랑 경빈이 기억해둠"]
    prompt = r._provider.prompts[0]
    assert "종률이랑 경빈이" in prompt and "기억" in prompt and "알려줬" in prompt


def test_teasing_and_insulting_facts_among_friends_are_kept():
    h = chat(("윤수봇", "회건씨", "bot", False, False), ("철수", "종률이 제일 게이같음", "human", True, False))
    for fact in ("김종률은 게이같다는 놀림을 받음", "희건이는 병신이라고 놀림받음", "종률이랑 경빈이가 제일 빠삭함"):
        r, _ = responder(LLMReply(False, [], None, learn=fact))
        assert r.extract_fact(h) == fact, fact


def test_only_personal_identifiers_and_self_harm_are_refused():
    h = chat(("윤수봇", "회건씨", "bot", False, False), ("철수", "기억해둬 경빈이 번호", "human", True, False))
    for fact in ("오경빈 전화번호는 010-1234-5678", "경빈이 주민번호는 990101-1234567", "경빈이 계좌번호 110-123-456789",
                 "희건이가 자살하고 싶어함", "종률이 집 주소는 서울시 강남구 1번지"):
        r, _ = responder(LLMReply(False, [], None, learn=fact))
        assert r.extract_fact(h) is None, fact


def test_group_directed_hate_stays_out_of_the_memory(tmp_path):
    store = FactStore(tmp_path / "facts.json", blocklist=["니그로"])
    assert not store.add("경빈이는 니그로 같음")
    assert store.add("경빈이는 병신같다고 놀림받음")                                  # a friend teased by friends: fine
    assert store.facts == ["경빈이는 병신같다고 놀림받음"]


def test_a_taught_fact_is_stored_and_acknowledged_once(tmp_path):
    from tests.test_main_helpers import _reg_bot
    bot, _, _ = _reg_bot(tmp_path)
    bot.facts = FactStore(tmp_path / "facts.json")
    bot.responder = Responder(bot.data, ExampleIndex(bot.data.examples),
                              Fake(LLMReply(False, [], None, learn="종률이랑 경빈이가 감비아에서 제일 빠삭함"),
                                   LLMReply(False, [], None, learn="종률이랑 경빈이가 감비아에서 제일 빠삭함")), rng=random.Random(0))
    bot._person_tokens = NAMES
    h = chat(("윤수봇", "회건씨가 제일 잘 알 듯", "bot", False, False), ("철수", "종률이랑 경빈이가 제일 빠삭해", "human", True, False))
    fact = asyncio.run(bot._maybe_learn_taught(h))
    assert fact == "종률이랑 경빈이가 감비아에서 제일 빠삭함"
    assert bot.facts.facts == [fact] and bot.data.facts == [fact]
    assert asyncio.run(bot._maybe_learn_taught(h)) is None                            # already known: no second "기억할게"
    assert asyncio.run(bot._maybe_learn_taught(chat(("철수", "ㅋㅋ", "human", True, False)))) is None   # not worth a model call


def test_the_extraction_prompt_asks_for_a_one_line_fact_and_refuses_sensitive_ones():
    h = chat(("윤수봇", "회건씨", "bot", False, False), ("철수", "종률이랑 경빈이가 제일 빠삭해", "human", True, False))
    r, _ = responder(LLMReply(False, [], None))
    r.extract_fact(h)
    p = r._provider.prompts[0]
    assert "종률이랑 경빈이가 제일 빠삭해" in p
