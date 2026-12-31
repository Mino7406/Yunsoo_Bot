"""The bot does not butt in on friends talking among themselves, and does not mistake naming a friend for fixating on a topic."""
import json
import random

from bot.llm import ClaudeProvider, LLMReply, parse_reply
from bot.persona import ChatLine, ExampleIndex, PERSONA_TERMS, build_prompt, fixated_words
from bot.responder import Responder, is_empty_agreement
from tests.test_persona import data
from tests.test_responder import Fake


def make(*results, reaction=False):
    d = data()
    d.settings.update(emoji_enabled=True, reaction_enabled=reaction, reaction_probability=1.0, gif_enabled=False,
                      sticker_enabled=False)
    d.emojis = [{"emoji": "🦆", "count": 5}]
    return Responder(d, ExampleIndex(d.examples), Fake(*results), random.Random(0)), d


def chat(text, to_bot=False, author="이희건", bot_before=None):
    lines = []
    if bot_before:
        lines.append(ChatLine("윤수봇", bot_before, "bot"))
    return lines + [ChatLine(author, text, "human", new=True, msg_id=9, to_bot=to_bot)]


# --- the model's own read of who the message was for ----------------------------------------------------------------------
def test_to_me_is_read_from_the_answer_and_asked_for():
    assert parse_reply(json.dumps({"reply": False, "messages": [], "to_me": False})).to_me is False
    assert parse_reply(json.dumps({"reply": True, "messages": ["ㅇㅇ"], "to_me": True})).to_me is True
    assert parse_reply(json.dumps({"reply": True, "messages": ["ㅇㅇ"]})).to_me is None                 # an answer without it: no gate
    assert parse_reply(json.dumps({"reply": True, "messages": ["ㅇㅇ"], "to_me": "no"})).to_me is None
    assert "to_me" in ClaudeProvider.SCHEMA["required"] and "to_me" in ClaudeProvider.SCHEMA["properties"]


def test_the_prompt_tells_it_to_stay_out_of_talk_that_is_not_for_it():
    rep, d = make()
    system, _ = build_prompt(d, ExampleIndex(d.examples), chat("근데 사실 난 안 했음"), rng=random.Random(0))
    assert "to_me" in system and "끼어들지 마라" in system and "맞장구로 끼어드는 게 제일 어색하다" in system


def test_when_the_model_reads_it_as_friends_talking_the_bot_stays_quiet():
    rep, _ = make(LLMReply(True, ["ㅇㅇ 그건 맞음"], None, to_me=False, situation="제3자끼리의 대화, 나를 향한 것 아님"))
    out = rep.respond(chat("애초에 밑에 자기꺼라고 말했네", author="김민호"))
    assert out.messages == [] and out.gif is None and out.sticker is None          # not even the words it had written
    assert rep.stats["stayed_out"] == 1


def test_but_when_someone_talks_to_it_it_answers_whatever_the_model_thinks():
    rep, _ = make(LLMReply(True, ["왜"], None, to_me=False))
    assert rep.respond(chat("야 윤수봇 뭐함", to_bot=True)).messages == ["왜"]               # an answer to the bot's own line, or a mention
    rep2, _ = make(LLMReply(True, ["왜"], None, to_me=False))
    assert rep2.respond(chat("하이 윤수야", to_bot=False)).messages == ["왜"]                # called by name
    rep3, _ = make(LLMReply(True, ["그건 니가 알아서 해라"], None, to_me=True))
    assert rep3.respond(chat("민호 오늘 뭐함")).messages == ["그건 니가 알아서 해라"]         # the model says it is for it
    rep4, _ = make(LLMReply(True, ["그건 니가 알아서 해라"], None))
    assert rep4.respond(chat("민호 오늘 뭐함")).messages == ["그건 니가 알아서 해라"]         # an answer without to_me behaves as before


def test_staying_quiet_may_still_be_an_emoji_reaction():
    rep, _ = make(LLMReply(False, [], None, reaction="🦆", to_me=False), reaction=True)
    out = rep.respond(chat("ㅋㅋㅋ 개웃기네"))
    assert out.messages == [] and out.reaction == "🦆" and out.reply_to_id == 9


# --- empty agreement ------------------------------------------------------------------------------------------------------------------
def test_empty_agreement_is_recognised_but_real_lines_are_not():
    for filler in ("ㅇㅇ 그건 맞음", "ㅇㅇ 연속으로 안 한 거면 그건 인정", "인정", "ㅇㅇ 맞네", "ㅋㅋ 인정", "맞음"):
        assert is_empty_agreement([filler]), filler
    for real in ("그건 맞는 말임", "ㅇㅇ 알겠음", "인정 근데 오늘 뭐함", "ㅋㅋ 맞네 근데 니가 더 이상함", "ㅇㅇ 그건 맞는데 틀린 건 따로 있음", "그건 아님", "배고프면 한솥"):
        assert not is_empty_agreement([real]), real
    assert not is_empty_agreement([]) and not is_empty_agreement(["ㅇㅇ 맞음", "근데 왜 물음"])


def test_filler_aimed_at_nobody_is_dropped_but_kept_when_the_bot_was_asked():
    rep, _ = make(LLMReply(True, ["ㅇㅇ 그건 맞음"], None))
    assert rep.respond(chat("애초에 밑에 자기꺼라고 말했네", author="김민호")).messages == []           # said to nobody: nothing to add
    rep2, _ = make(LLMReply(True, ["ㅇㅇ 그건 맞음"], None))
    assert rep2.respond(chat("윤수야 내 말 맞지?", to_bot=True)).messages == ["ㅇㅇ 그건 맞음"]       # asked of the bot: a plain yes is an answer


# --- the fixation check ---------------------------------------------------------------------------------------------------------------
def talk(bot_lines, friend_lines, author="이희건"):
    out = [ChatLine("윤수봇", t, "bot") for t in bot_lines]
    return out + [ChatLine(author, t, "human", new=True) for t in friend_lines]


def test_naming_a_friend_or_the_character_is_not_circling_a_made_up_topic():
    history = talk(["ㅋㅋ 희건이 또 장난이네", "본체가 짤로 깔 때가 제일 무서움"], ["라노벨 보고 와", "ㅋㅋㅋㅋ"], author="이희건")
    assert fixated_words(["ㅋㅋ 희건이 너는 라노벨이나 보셈", "본체한테 가서 말해라"], history) == []   # the friend's name, and 본체
    assert {"본체", "워프레임", "윤수봇"} <= PERSONA_TERMS


def test_the_roster_names_are_allowed_even_when_that_friend_is_not_in_the_recent_chat():
    history = talk(["종률이 또 게임하네", "종률이는 맨날 그럼"], ["점심 뭐먹지"], author="김민호")
    assert fixated_words(["종률이 걔는 한솥 먹음"], history) == ["종률"]                    # not allowed: looks like a topic from nowhere
    assert fixated_words(["종률이 걔는 한솥 먹음"], history, allowed=frozenset({"종률", "이종률"})) == []
    rep, d = make()
    d.people = type("P", (), {"names": lambda self: ["이종률", "김민호"]})()
    assert {"이종률", "종률", "김민호", "민호"} <= rep._friend_words()


def test_a_real_fixation_is_still_caught():
    history = talk(["롤첩 소리 제일 많이 하는 놈이 누군데", "롤첩이 뭐 어때서"], ["점심 뭐먹지", "한솥 ㄱ"], author="김민호")
    assert fixated_words(["그래서 롤첩은 어쩔건데"], history) == ["롤첩"]


def test_the_redo_asks_for_something_real_not_for_a_bare_agreement():
    rep, _ = make(LLMReply(True, ["ㅋㅋ 그건 한솥이 낫지"], None))
    prompts = []
    original = rep._provider.generate

    def spy(system, prompt):
        prompts.append(prompt)
        return original(system, prompt)

    rep._provider.generate = spy
    rep._try_again(chat("점심 뭐먹지", author="김민호"), ["그래서 롤첩은 어쩔건데"], stuck=["롤첩"])
    assert "롤첩" in prompts[0] and "내용 없는 맞장구만 하지 마라" in prompts[0] and "구체적으로 반응" in prompts[0]


def test_a_short_ack_back_to_a_friends_own_agreement_is_still_fine():
    h = [ChatLine("윤수봇", "방금 왔는데 바로 튀는 건 좀 아니지", "bot", msg_id=1), ChatLine("철수", "ㄹㅇ", "human", new=True, msg_id=2)]
    rep, _ = make(LLMReply(True, ["인정"], None))
    assert rep.respond(h).messages == ["인정"]                                    # they agreed with the bot: a word back is natural
    rep2, _ = make(LLMReply(True, ["인정"], None))
    assert rep2.respond(chat("점심 뭐먹냐", author="철수")).messages == []         # agreeing with a question nobody asked it is not


def test_a_sticker_is_not_lost_to_the_filler_check():
    d = data()
    d.sticker_names = ["냐아아악"]
    d.settings.update(sticker_enabled=True, sticker_probability=1.0, reaction_enabled=False, gif_enabled=False)
    rep = Responder(d, ExampleIndex(d.examples), Fake(LLMReply(True, ["ㅋㅋ 인정"], None, sticker="냐아아악")), random.Random(0))
    assert rep.respond(chat("오늘 개웃겼음")).sticker == "냐아아악"


def test_empty_rewrite_preserves_the_answer_to_what_are_you_doing():
    h = [ChatLine("윤수봇", "밥 먹었냐", "bot"),
         ChatLine("민호", "뭐해", "human", new=True, msg_id=9, to_bot=True)]
    rep, _ = make(LLMReply(True, ["그냥 앉아있음", "밥 먹었냐"], None),
                  LLMReply(True, [], None))
    assert rep.respond(h).messages == ["그냥 앉아있음"]


def test_refused_rewrite_preserves_a_real_answer():
    h = [ChatLine("윤수봇", "밥 먹었냐", "bot"),
         ChatLine("민호", "뭐해", "human", new=True, msg_id=9, to_bot=True)]
    rep, _ = make(LLMReply(True, ["그냥 앉아있음", "밥 먹었냐"], None),
                  LLMReply(False, [], None))
    assert rep.respond(h).messages == ["그냥 앉아있음"]
