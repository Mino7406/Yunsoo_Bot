import asyncio
import random

from bot.engage import addressed, bot_just_spoke, should_answer
from bot.learning import FactStore, looks_like_correction
from bot.llm import SMALL, LLMReply
from bot.persona import ChatLine, ExampleIndex, interjection_turn, is_interjection
from bot.responder import Responder, is_echo_question
from tests.test_persona import data
from tests.test_responder import Fake


def chat(*lines):
    return [ChatLine(name, text, kind, new=new, msg_id=i, to_bot=to_bot)
            for i, (name, text, kind, new, to_bot) in enumerate(lines, 1)]


FRIENDS_ONLY = chat(("윤수봇", "원딜이 제일 재밌음", "bot", False, False), ("철수", "ㅋㅋ", "human", False, False),
                    ("영희", "저런", "human", True, False))


def test_friends_talking_among_themselves_are_mostly_left_alone():
    answered = sum(should_answer(FRIENDS_ONLY, random.Random(s)) for s in range(500))
    assert 5 < answered < 50                 # about 4%: it chimes in only rarely


def test_a_back_and_forth_between_friends_right_after_the_bot_is_not_taken_as_an_answer():
    h = chat(("윤수봇", "원딜이 제일 재밌음", "bot", False, False), ("철수", "야 너 어제 뭐함", "human", True, False),
             ("영희", "나 걍 잤음", "human", True, False))
    assert not should_answer(h, random.Random(1), chime_in_p=0.0)


def test_anything_said_to_the_bot_is_answered():
    h = chat(("철수", "ㅋㅋ", "human", False, False), ("영희", "그거 맞음?", "human", True, True))
    assert addressed(h) and should_answer(h, random.Random(1), chime_in_p=0.0)
    h = chat(("철수", "ㅋㅋ", "human", False, False), ("영희", "윤수야 뭐해", "human", True, False))
    assert addressed(h) and should_answer(h, random.Random(1), chime_in_p=0.0)


def test_after_a_bot_reply_only_its_conversation_partner_gets_an_undirected_followup():
    h = [ChatLine("윤수봇", "원딜이 제일 재밌음", "bot", reply_to_author_id=7),
         ChatLine("영희", "ㅇㅇ 나도", "human", new=True, author_id=8)]
    assert bot_just_spoke(h) and not should_answer(h, random.Random(1), chime_in_p=0.0)
    same_partner = [ChatLine("윤수봇", "원딜이 제일 재밌음", "bot", reply_to_author_id=7),
                    ChatLine("철수", "ㅇㅇ 나도", "human", new=True, author_id=7)]
    assert should_answer(same_partner, random.Random(1), chime_in_p=0.0)
    assert not bot_just_spoke(FRIENDS_ONLY[1:])


def test_a_batch_without_new_messages_is_never_blocked():
    assert should_answer(chat(("철수", "하이", "human", False, False)), random.Random(1), chime_in_p=0.0)


# --- corrections go into memory -------------------------------------------------------------------------------------
def test_what_looks_like_a_correction():
    for t in ("너 솔져만하잖아 구라치네", "그거 아니고 탱커 안 함", "틀렸음 사실은 딜러임", "거짓말 하지마", "그게 아니라 솔져임", "아닌데 나 솔져만 함"):
        assert looks_like_correction(t), t
    for t in ("점심 뭐먹냐", "ㅋㅋ 인정", "오버워치에서 무슨 영웅해", "헉"):
        assert not looks_like_correction(t), t


def test_the_fact_is_pulled_out_of_the_chat_and_kept(tmp_path):
    d = data()
    r = Responder(d, ExampleIndex(d.examples), Fake(LLMReply(False, [], None, learn="우윤수는 오버워치에서 솔져만 함")), rng=random.Random(0))
    h = chat(("윤수봇", "오버워치에선 보통 탱커 함", "bot", False, False), ("민호", "너 솔져만하잖아 구라치네", "human", True, True))
    fact = r.extract_fact(h)
    assert fact == "우윤수는 오버워치에서 솔져만 함"
    assert "정정" in r._provider.prompts[0] and "솔져만하잖아" in r._provider.prompts[0]
    assert r._provider.tiers == [SMALL]
    store = FactStore(tmp_path / "facts.json")
    assert store.add(fact) and store.facts == [fact]
    again = FactStore(tmp_path / "facts.json")
    assert again.facts == [fact]                                      # still there after a restart


def test_nothing_is_kept_when_there_was_no_real_correction():
    d = data()
    r = Responder(d, ExampleIndex(d.examples), Fake(LLMReply(False, [], None)), rng=random.Random(0))
    assert r.extract_fact(chat(("민호", "구라치네 ㅋㅋ 농담임", "human", True, True))) is None


def test_the_kept_fact_reaches_the_next_prompt():
    from bot.persona import build_prompt
    d = data()
    d.facts = ["우윤수는 오버워치에서 솔져만 함"]
    system, _ = build_prompt(d, ExampleIndex(d.examples), chat(("민호", "오버워치 뭐함", "human", True, True)))
    assert "[친구들이 알려준 사실]" in system and "솔져만 함" in system


# --- slang and echo-questions ---------------------------------------------------------------------------------------
def test_slang_reactions_are_reactions_not_questions():
    for t in ("뭣", "뭥", "엄", "엄준", "병1신", "병신", "시발", "ㅅㅂ", "에휴", "어휴", "아이고", "븅신", "ㅂㅅ"):
        assert is_interjection(t), t
    for t in ("뭣 때문에 그럼", "병신같은 소리", "시발 뭐함"):
        assert not is_interjection(t), t


def test_repeating_their_word_back_as_a_question_is_detected():
    h = chat(("윤수봇", "왜", "bot", False, False), ("영희", "뭣", "human", True, True))
    for text in ("뭣은 왜 치냐", "뭣이 뭐임", "뭣? 무슨 뜻임"):
        assert is_echo_question([text], h), text
    for text in ("ㅋㅋ", "이거아님?", "엄", "그건 인정"):
        assert not is_echo_question([text], h), text


def test_a_reply_that_echoes_what_the_friend_said_is_redone_then_replaced_by_a_short_reaction():
    h = chat(("윤수봇", "왜", "bot", False, False), ("영희", "심심이 앱 같네", "human", True, True))
    d = data()
    r = Responder(d, ExampleIndex(d.examples), Fake(LLMReply(True, ["심심이는 무슨 뜻임"], None), LLMReply(True, ["ㅋㅋ 챗봇 같긴 함"], None)),
                  rng=random.Random(0))
    assert r.respond(h).messages == ["ㅋㅋ 챗봇 같긴 함"]
    assert "따라 하며" in r._provider.prompts[1]
    stubborn = Responder(d, ExampleIndex(d.examples), Fake(LLMReply(True, ["심심이는 무슨 뜻임"], None), LLMReply(True, ["심심이가 뭔데"], None)),
                         rng=random.Random(0))
    out = stubborn.respond(h)
    assert out.messages and out.messages[0] in ("ㅋㅋ", "?", "엄", "엄준", "흠.", "ㅇㅇ", "뭣", "🦆")    # real 윤수 almost never echoes (0.0% of 33k)


def test_the_rules_say_not_to_ask_what_a_word_means():
    from bot.persona import RULES
    assert "모르는 말" in RULES and "신조어" in RULES


# --- the real 윤수's own reactions, per interjection ------------------------------------------------------------------
from bot.persona import build_reaction_book


def reaction_examples():
    def ex(ctx, reply, target=False):
        return {"context": [{"author": "철수", "text": ctx, "is_target": target}], "reply": [reply]}
    rows = [ex("헉", "ㅋㅋ")] * 6 + [ex("헉", "엄")] * 3 + [ex("헉", "🦆")] * 2 + [ex("헉.", "이거아님?")] * 2
    rows += [ex("헉", "그건 진짜 너무한 일이라고 생각함 이건 긴 답"), ex("헉", "<@123> 안녕"), ex("점심 뭐먹냐", "라면"), ex("헉", "ㅋㅋ", target=True)]
    rows += [ex("뭣", "이거아님?")] * 3
    return rows


def test_the_reaction_book_counts_what_he_actually_sent_back():
    book = build_reaction_book(reaction_examples())
    assert dict(book["헉"]) == {"ㅋㅋ": 6, "엄": 3, "🦆": 2, "이거아님?": 2}        # short replies only; the long one and mentions are out
    assert dict(book["뭣"]) == {"이거아님?": 3}
    assert "점심 뭐먹냐" not in book                                              # only interjections


def responder_with_book(llm, emoji_enabled=True, seed=0):
    d = data()
    d.settings.update(emoji_enabled=emoji_enabled)
    r = Responder(d, ExampleIndex(d.examples), Fake(llm), rng=random.Random(seed))
    r.reaction_book = build_reaction_book(reaction_examples())
    return r


def test_an_interjection_is_answered_from_his_own_reactions_to_that_exact_word():
    h = chat(("윤수봇", "왜", "bot", False, False), ("영희", "헉", "human", True, True))
    seen = set()
    for seed in range(60):
        out = responder_with_book(LLMReply(True, ["헉은 무슨 뜻임"], None), seed=seed).respond(h)
        seen.add(out.messages[0] if out.messages else out.reaction)
    assert seen <= {"ㅋㅋ", "엄", "🦆", "이거아님?"} and len(seen) >= 3


def test_an_emoji_reaction_may_be_put_on_the_message_instead_of_sent():
    h = chat(("윤수봇", "왜", "bot", False, False), ("영희", "헉", "human", True, True))
    outs = [responder_with_book(LLMReply(True, ["뭐임"], None), seed=s).respond(h) for s in range(120)]
    reacted = [o for o in outs if o.reaction == "🦆"]
    sent = [o for o in outs if o.messages == ["🦆"]]
    assert reacted and sent                                                     # both ways are used
    assert all(o.messages == [] and o.reply_to_id for o in reacted)


def test_emoji_off_means_no_emoji_reactions():
    h = chat(("윤수봇", "왜", "bot", False, False), ("영희", "헉", "human", True, True))
    for s in range(60):
        out = responder_with_book(LLMReply(True, ["뭐임"], None), emoji_enabled=False, seed=s).respond(h)
        assert out.reaction is None and out.messages and "🦆" not in out.messages[0]


def test_a_word_without_enough_examples_falls_back_to_the_general_reactions():
    h = chat(("윤수봇", "왜", "bot", False, False), ("영희", "와우", "human", True, True))
    out = responder_with_book(LLMReply(True, ["와우는 뭐임"], None)).respond(h)
    assert out.messages and out.messages[0] in ("ㅋㅋ", "?", "엄", "엄준", "흠.", "ㅇㅇ", "뭣", "🦆")


def test_answers_person_the_bot_just_greeted_even_without_reply_link():
    import random
    from bot.engage import should_answer
    from bot.persona import ChatLine
    hist = [ChatLine("mind", "하이윤수봇", "human", author_id=7), ChatLine("윤수봇", "왜 날 부름", "bot"),
            ChatLine("mind", "자폭해", "human", new=True, author_id=7)]
    assert should_answer(hist, random.Random(1), chime_in_p=0.0)
    hist[2].author_id = 8   # someone else butting in is still just chatter
    assert not should_answer(hist, random.Random(1), chime_in_p=0.0)
