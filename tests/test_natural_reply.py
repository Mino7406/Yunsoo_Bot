import random

from bot.llm import LLMReply
from bot.persona import ChatLine, ExampleIndex, RULES
from bot.responder import Responder, is_deflecting
from tests.test_persona import data
from tests.test_responder import Fake


def test_what_counts_as_challenging_instead_of_answering():
    for text in ("어제자는 왜 찾음", "민호씨 전적 먼저 까고 얘기하셈", "니 주민번호 궁금하냐 ㅋㅋ 그걸 왜 여기서 묻냐", "삼계탕 사진 던지고 뭘 하자는 거임 ㅋㅋ",
                 "광물의 왕은 또 어디서 주워들음", "니가 먼저 꺼낸 거잖음", "뭔 소리냐 그게 뭔데"):
        assert is_deflecting([text]), text
    for text in ("배고프면 한솥 아니면 종이밥", "잘 모름", "그럼 상태점검부터 해야겠는데", "ㅇㅇ 인정", "대구가 일자리만 구하면 살기는 좋지",
                 "점심 뭐 먹었음", "원딜이 제일 재밌음"):
        assert not is_deflecting([text]), text
    assert not is_deflecting([])


def hist(*lines):
    out = []
    for i, (name, text, kind, new) in enumerate(lines, 1):
        out.append(ChatLine(name, text, kind, new=new, msg_id=i))
    return out


def responder(*results):
    d = data()
    return Responder(d, ExampleIndex(d.examples), Fake(*results), rng=random.Random(0)), d


def test_a_challenging_reply_is_redone_once_with_an_instruction_to_answer_instead():
    r, _ = responder(LLMReply(True, ["어제자는 왜 찾음"], None), LLMReply(True, ["어제 건 아직 안 봤음"], None))
    out = r.respond(hist(("철수", "어제자 니 전적도 보여줘", "human", True)))
    assert out.messages == ["어제 건 아직 안 봤음"]
    assert len(r._provider.prompts) == 2 and "되묻지 말고" in r._provider.prompts[1]


def test_a_normal_reply_is_not_redone():
    r, _ = responder(LLMReply(True, ["배고프면 한솥"], None))
    assert r.respond(hist(("철수", "종이밥 vs 한솥", "human", True))).messages == ["배고프면 한솥"]
    assert len(r._provider.prompts) == 1


def test_if_the_retry_is_also_challenging_it_still_goes_out_only_once_more():
    r, _ = responder(LLMReply(True, ["왜 물음"], None), LLMReply(True, ["그걸 왜 찾음"], None))
    out = r.respond(hist(("철수", "ㅇㅇ", "human", True)))
    assert out.messages and len(r._provider.prompts) == 2             # no endless loop


def test_a_question_right_after_the_bots_own_question_is_redone():
    r, _ = responder(LLMReply(True, ["그래서 뭐 먹을건데?"], None), LLMReply(True, ["난 라면 먹을듯"], None))
    h = hist(("철수", "점심", "human", False), ("윤수봇", "뭐 먹을건지 정함?", "bot", False), ("철수", "아직", "human", True))
    assert r.respond(h).messages == ["난 라면 먹을듯"]


def test_a_single_question_after_a_statement_is_fine():
    r, _ = responder(LLMReply(True, ["점심 뭐 먹을거임?"], None))
    h = hist(("철수", "배고프다", "human", True))
    assert r.respond(h).messages == ["점심 뭐 먹을거임?"] and len(r._provider.prompts) == 1


def test_the_rules_describe_the_real_yunsoo_not_a_hostile_one():
    assert "담담하" in RULES and "잘 모름" in RULES and "드립" in RULES
    assert "친절한 기색이 0" not in RULES and "놀리거나 무시하거나 욕으로 받아쳐라" not in RULES
    assert "꼬투리" not in RULES.split("[드립을 받으면]")[1] if "[드립을 받으면]" in RULES else False


def test_photos_are_reacted_to_not_questioned():
    assert "사진만 올라오면" in RULES and "뭘 하자는 거임" in RULES      # the rule names the exact thing not to say
    for ok in ("맛있겠다", "복날도 아닌데 삼계탕이네", "이 캐릭 왜 이렇게 약해졌냐", "너는 뭐 좋아함", "어디서 샀음", "왜 이렇게 늦었음"):
        assert not is_deflecting([ok]), ok


from bot.persona import fixated_words


def money_chat(human_mentions_money=False):
    h = [ChatLine("철수", "https://tenor.com/view/duck-gif-1 [이미지: 흰 오리가 뒤돌아 앉아 있는 GIF]", "human", msg_id=1),
         ChatLine("윤수봇", "오리가 돈 들고 뭐 하자는 거임", "bot", msg_id=2),
         ChatLine("윤수봇", "부자 컨셉이면 나한테 그 돈 좀 던져봐라", "bot", msg_id=3),
         ChatLine("철수", "우윤수 그 자체인데?" + (" 돈 많아서" if human_mentions_money else ""), "human", new=True, msg_id=4)]
    return h


def test_a_word_only_the_bot_has_been_using_is_a_fixation():
    assert fixated_words(["우윤수 그 자체면 니가 나한테 그 돈 던지셈"], money_chat()) == ["돈"]


def test_a_word_the_friends_also_said_is_fine():
    assert fixated_words(["돈 많으면 좋지"], money_chat(human_mentions_money=True)) == []


def test_new_words_and_common_words_are_not_fixations():
    assert fixated_words(["오리 귀엽네"], money_chat()) == []
    assert fixated_words(["그냥 진짜 그거임"], money_chat()) == []
    assert fixated_words([], money_chat()) == []


def test_a_fixated_reply_is_redone_and_told_what_it_got_stuck_on():
    r, _ = responder(LLMReply(True, ["우윤수 그 자체면 니가 나한테 돈 던지셈"], None), LLMReply(True, ["ㅋㅋ 오리 닮았나"], None))
    out = r.respond(money_chat())
    assert out.messages == ["ㅋㅋ 오리 닮았나"]
    assert len(r._provider.prompts) == 2 and "돈" in r._provider.prompts[1] and "꽂혀" in r._provider.prompts[1]


def test_no_retry_when_the_friends_brought_the_word_up_themselves():
    r, _ = responder(LLMReply(True, ["돈 많으면 좋지"], None))
    assert r.respond(money_chat(human_mentions_money=True)).messages == ["돈 많으면 좋지"]
    assert len(r._provider.prompts) == 1


def test_one_syllable_topics_are_caught_too():
    h = [ChatLine("윤수봇", "밥 먹으러 가자는 거임", "bot", msg_id=1), ChatLine("철수", "ㅋㅋ", "human", new=True, msg_id=2)]
    assert fixated_words(["밥은 니가 사셈"], h) == ["밥"]
    assert fixated_words(["그건 좀 그래"], h) == []                          # one-syllable function words never count


def test_chasing_the_tail_of_the_friends_last_line_is_redone():
    for text in ("그럼 얼마면 거지 탈출임", "그럼 몇억이면 됨", "그러면 월급이 얼마면 만족함"):
        assert is_deflecting([text]), text
    for text in ("그럼 상태점검부터 해야겠는데", "그럼 나 먼저 감", "ㅇㅇ 그럴만함"):
        assert not is_deflecting([text]), text


def test_the_rules_forbid_chasing_the_tail():
    assert "꼬리" in RULES and "마지막 말" in RULES


def test_asking_what_a_picture_or_gif_is_counts_as_not_reacting():
    for text in ("뭐임 그 짤", "뭐임 이 사진", "뭔 짤임 그게", "무슨 짤이냐 이거"):
        assert is_deflecting([text]), text
    for text in ("ㅋㅋ 귀엽네", "맛있겠다", "이 짤 어디서 구함", "그 짤 좋다"):
        assert not is_deflecting([text]), text


def test_the_rules_say_to_react_to_pictures_and_gifs_not_ask_about_them():
    assert "뭐임 그 짤" in RULES


def test_the_rules_keep_the_speaker_and_the_names_in_a_message_apart():
    assert "제3자" in RULES and "이름표" in RULES


def test_an_interjection_is_answered_with_a_short_reaction_not_a_question():
    h = [ChatLine("윤수봇", "왜", "bot", msg_id=1), ChatLine("철수", "아.", "human", new=True, msg_id=2)]
    r, _ = responder(LLMReply(True, ["뭐가 아님"], None))
    out = r.respond(h)
    assert out.messages and out.messages[0] in ("ㅋㅋ", "?", "엄", "엄준", "흠.", "ㅇㅇ", "뭣", "🦆")


def test_a_fitting_reply_to_an_interjection_is_kept():
    h = [ChatLine("윤수봇", "왜", "bot", msg_id=1), ChatLine("철수", "헉", "human", new=True, msg_id=2)]
    r, _ = responder(LLMReply(True, ["ㅋㅋ"], None))
    assert r.respond(h).messages == ["ㅋㅋ"]
    r, _ = responder(LLMReply(True, ["그거 방금 터진 거임"], None))
    assert r.respond(h).messages == ["그거 방금 터진 거임"]            # a real, relevant comment is not thrown away


def test_gif_attachments_are_told_apart_from_photos():
    from types import SimpleNamespace as NS
    import bot.main as m
    gif = NS(content="", attachments=[NS(content_type="image/gif", filename="x.gif")], stickers=[])
    photo = NS(content="", attachments=[NS(content_type="image/png", filename="x.png")], stickers=[])
    assert m._message_text(gif) == "[GIF]" and m._message_text(photo) == "[사진/파일]"
    from bot.persona import is_emoji_only
    assert is_emoji_only("[GIF] [이미지: 사라지는 검은 덩어리]") and not is_emoji_only("[사진/파일] [이미지: 삼계탕]")


from bot.persona import ack_turn, is_ack


def test_agreement_tokens():
    for t in ("ㄹㅇ", "ㄹㅇㅋㅋ", "인정", "ㅇㅈ", "ㅇㅋ", "맞음", "그치", "ㅋㅋ", "ㅋㅋㅋㅋ", "ㄱㅇㄷ", "그러게"):
        assert is_ack(t), t
    for t in ("ㄹㅇ 그거 아님", "인정할 수 없음", "맞음 근데 비쌈", "점심 뭐먹음", ""):
        assert not is_ack(t), t


def ack_hist(bot_line, friend_line):
    return [ChatLine("윤수봇", bot_line, "bot", msg_id=1), ChatLine("철수", friend_line, "human", new=True, msg_id=2)]


def test_it_is_an_agreement_turn_only_after_a_statement_not_after_a_question():
    assert ack_turn(ack_hist("방금 왔는데 바로 튀는 건 좀 아니지", "ㄹㅇ"))
    assert not ack_turn(ack_hist("너 밥 먹음?", "ㅇㅇ"))                    # "ㅇㅇ" answers a question: context decides
    assert not ack_turn([ChatLine("철수", "ㄹㅇ", "human", new=True, msg_id=1)])    # nothing of the bot's to agree with


def test_an_agreement_is_not_picked_apart():
    from bot.persona import build_prompt
    from tests.test_persona import data
    d = data()
    _, prompt = build_prompt(d, ExampleIndex(d.examples), ack_hist("방금 왔는데 바로 튀는 건 좀 아니지", "ㄹㅇ"))
    assert "맞장구" in prompt and "ㄹㅇ이면" in prompt


def test_a_long_or_questioning_reply_to_an_agreement_becomes_silence_but_a_short_one_stays():
    r, _ = responder(LLMReply(True, ["ㄹㅇ이면 왔다갔다 하지 말고 앉아 있으셈"], None))
    out = r.respond(ack_hist("방금 왔는데 바로 튀는 건 좀 아니지", "ㄹㅇ"))
    assert out.messages == []
    r, _ = responder(LLMReply(True, ["ㅇㅇ"], None))
    assert r.respond(ack_hist("방금 왔는데 바로 튀는 건 좀 아니지", "ㄹㅇ")).messages == ["ㅇㅇ"]


def test_talk_about_the_real_yunsoo_is_not_for_the_bot():
    h = [ChatLine("윤수봇", "왜", "bot", msg_id=1), ChatLine("철수", "진짜 윤수씨 말로 직접 전하래", "human", new=True, msg_id=2)]
    r, _ = responder()
    assert r.respond(h).messages == [] and r._provider.prompts == []        # no reply and no LLM call
    h[1].to_bot = True
    r, _ = responder(LLMReply(True, ["ㅇㅇ"], None))
    assert r.respond(h).messages == ["ㅇㅇ"]                                  # unless it really was said to the bot


def test_blaming_them_for_what_was_said_earlier_is_picking_a_fight():
    for text in ("이해는 무슨 ㅋㅋ 니가 먼저 옵치 얘기 꺼냈잖음", "니가 먼저 옵치 꺼냈으니까 책임지셈", "말 걸었으면 똑바로 해라",
                 "예는 뭐임 ㅋㅋ 말 걸었으면 똑바로 해라", "그건 니가 꺼낸 얘기잖아"):
        assert is_deflecting([text]), text
    for text in ("ㅇㅇ 이해함", "옵치 요즘 안 함", "그건 내가 먼저 말했지", "책임감 있네"):
        assert not is_deflecting([text]), text


from bot.persona import clarify_turn, is_clarification_request


def test_asking_back_what_was_said():
    for t in ("예?", "네?", "응?", "뭐?", "엥?", "뭐라고?", "다시 말해봐", "무슨 말이야?", "예??"):
        assert is_clarification_request(t), t
    for t in ("예 맞아요", "뭐 먹음?", "응 그래", "뭐라고 했는데 그거 진짜임?", ""):
        assert not is_clarification_request(t), t


def test_a_clarification_turn_asks_for_a_plain_restatement_not_an_argument():
    from bot.persona import build_prompt
    from tests.test_persona import data
    d = data()
    h = [ChatLine("윤수봇", "원딜이 제일 재밌음", "bot", msg_id=1), ChatLine("철수", "예?", "human", new=True, msg_id=2)]
    assert clarify_turn(h)
    _, prompt = build_prompt(d, ExampleIndex(d.examples), h)
    assert "다시 말해" in prompt and "따지거나" in prompt
    assert not clarify_turn([ChatLine("철수", "예?", "human", new=True, msg_id=1)])     # nothing of the bot's to restate


def test_the_rules_know_the_chatbot_app_called_simsimi_and_forbid_blaming_the_past():
    assert "심심이" in RULES and "챗봇" in RULES and "심심하다는 뜻이 아님" in RULES
    assert "책임" in RULES and "탓" in RULES


def test_asking_what_it_means_or_what_to_do_is_not_an_answer():
    for text in ("ㅋㅋ 그게 무슨 뜻임", "무슨 뜻이냐 그게", "뭘 이해함", "뭘 이해해줘야 하는데", "뭘 어쩌라는 거임"):
        assert is_deflecting([text]), text
    for text in ("ㅇㅇ 이해함", "알겠음", "뜻은 대충 알겠음", "이해는 되는데 좀 그럼"):
        assert not is_deflecting([text]), text


def test_the_rules_say_to_grant_a_request_to_understand_instead_of_asking_what():
    assert "이해해줘" in RULES and "뭘 이해함" in RULES


def test_to_an_agreement_only_a_couple_of_characters_are_allowed():
    h = [ChatLine("윤수봇", "방금 왔는데 바로 튀는 건 좀 아니지", "bot", msg_id=1), ChatLine("철수", "ㄹㅇ", "human", new=True, msg_id=2)]
    for made_up in ("ㅇㅇ 나도 막 도착함", "ㅇㅇ 그럼 들어와", "그건 인정함 근데"):
        r, _ = responder(LLMReply(True, [made_up], None))
        assert r.respond(h).messages == [], made_up
    for fine in ("ㅇㅇ", "ㅋㅋ", "ㅇㅈ", "인정"):
        r, _ = responder(LLMReply(True, [fine], None))
        assert r.respond(h).messages == [fine], fine
