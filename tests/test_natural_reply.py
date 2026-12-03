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


def test_rewrite_drops_unprompted_greeting_correction():
    h = [_CL("윤수봇", "왜 이년아.", "bot"), _CL("민호", "이제 대화가 더 자연스러워졌어", "human", new=True)]
    r, _ = responder(LLMReply(True, ["업데이트 했네", "이년아는 취소 안 함"], None),
                     LLMReply(True, ["한번 얘기해보셈", "그 '이년아'는 내가 잘못 찍은 거 같음"], None))
    assert r.respond(h).messages == ["한번 얘기해보셈"]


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


def test_the_rules_say_warframe_is_his_life_and_defending_it_is_not_optional():
    assert "워프레임은 윤수의 인생" in RULES and "발끈" in RULES and "가끔 함" in RULES
    assert "이터널 리턴" in RULES.split("[윤수가 좋아하는 것]")[1].split("[아는 말]")[0]       # second place


from bot.responder import denies_warframe
from bot.llm import parse_reply, ClaudeProvider


def test_saying_he_does_not_play_warframe_is_recognised_as_wrong():
    for text in ("부정할 게 없음 ㅇㅇ 나 워프 안 함", "워프는 요즘 안 해", "워프레임 접음", "나 워프 안해", "와프 그만 함", "난 워프레임 못 해",
                 "워프레임 질림"):
        assert denies_warframe([text]), text
    for text in ("워프 하러 감", "워프는 매일 함", "워프레임 안 하는 놈들이 문제임", "이터리는 안 함", "워프레임 욕하지 마라", "오버워치는 가끔 함"):
        assert not denies_warframe([text]), text


def test_a_reply_denying_warframe_is_redone_with_the_fact_stated():
    r, _ = responder(LLMReply(True, ["부정할 게 없음 ㅇㅇ 나 워프 안 함"], None), LLMReply(True, ["ㅇㅇ 워프는 매일 함"], None))
    out = r.respond(hist(("철수", "크아악 윤수봇 왜 부정안해", "human", True)))
    assert out.messages == ["ㅇㅇ 워프는 매일 함"]
    assert "워프레임" in r._provider.prompts[1] and "거의 매일" in r._provider.prompts[1]


def test_if_it_still_denies_the_denying_line_is_dropped():
    r, _ = responder(LLMReply(True, ["워프 안 함"], None), LLMReply(True, ["ㅇㅇ 워프 접음", "근데 이리는 함"], None))
    out = r.respond(hist(("철수", "워프 하냐", "human", True)))
    assert out.messages == ["근데 이리는 함"]
    r, _ = responder(LLMReply(True, ["워프 안 함"], None), LLMReply(True, ["워프레임 접었음"], None))
    out = r.respond(hist(("철수", "워프 하냐", "human", True)))
    assert out.messages and not denies_warframe(out.messages)                    # never goes out, even when it keeps insisting


def test_the_model_first_writes_down_what_is_going_on():
    reply = parse_reply('{"situation": "민호가 올린 워프 프로필을 가리키며 이거 너야 라고 함", "reply": true, "reply_to": 3, '
                        '"messages": ["ㅇㅇ 내 계정임"], "gif": "", "reaction": "", "learn": ""}')
    assert reply.situation.startswith("민호가") and reply.messages == ["ㅇㅇ 내 계정임"]
    quiet = parse_reply('{"situation": "자기들끼리 얘기", "reply": false, "reply_to": 0, "messages": [], "gif": "", "reaction": "", "learn": ""}')
    assert quiet.situation == "자기들끼리 얘기" and not quiet.reply
    assert parse_reply('{"reply": true, "messages": ["ㅇㅇ"]}').situation is None             # older / other models without it still work
    props = list(ClaudeProvider.SCHEMA["properties"])
    assert props[0] == "situation" and "situation" in ClaudeProvider.SCHEMA["required"]       # written first, so it is thought through first


def test_the_rules_ask_for_the_situation_and_say_what_this_and_that_point_to():
    assert '"situation"' in RULES and "지시어" in RULES and "6,076" in RULES
    assert "네가 보낸 짤" in RULES


def test_a_longer_word_the_friends_used_is_not_a_fixation():
    # "워프" in the reply, "워프레임" in the friends' (captioned) message: the same topic, not something the bot made up
    h = [ChatLine("철수", "[이미지: 워프레임 프로필 카드 6,076시간]", "human", msg_id=1),
         ChatLine("윤수봇", "6076시간이면 워프가 집임", "bot", msg_id=2),
         ChatLine("철수", "이거 너야", "human", new=True, msg_id=3)]
    assert fixated_words(["ㅇㅇ 내 계정임", "워프는 거의 매일 함"], h) == []
    h2 = [ChatLine("윤수봇", "오리가 돈 들고 뭐 하자는 거임", "bot", msg_id=1), ChatLine("철수", "돈까스 먹고 싶다", "human", new=True, msg_id=2)]
    assert fixated_words(["니가 돈 던지셈"], h2) == []                       # "돈까스" starts with "돈": the friend is on that word too


def test_an_interjection_gets_only_a_very_short_answer():
    h = [ChatLine("윤수봇", "왜", "bot", msg_id=1), ChatLine("철수", "뭣", "human", new=True, msg_id=2, to_bot=True)]
    r, _ = responder(LLMReply(True, ["뭣", "먼저 시비 건 건 너임"], None))
    out = r.respond(h)
    assert len("".join(out.messages)) <= 8 or out.reaction


def test_the_second_line_of_a_reply_can_be_trimmed_by_a_setting():
    h = hist(("철수", "이거 너야", "human", True))
    r, d = responder(LLMReply(True, ["ㅇㅇ 내 계정임", "근데 그거 프로필 공개로 해놨었네"], None))
    assert r.respond(h).messages == ["ㅇㅇ 내 계정임", "근데 그거 프로필 공개로 해놨었네"]           # off unless the setting says so
    r, d = responder(LLMReply(True, ["ㅇㅇ 내 계정임", "근데 그거 프로필 공개로 해놨었네"], None))
    d.settings["burst_trim"] = 1.0
    assert r.respond(h).messages == ["ㅇㅇ 내 계정임"]
    r, d = responder(LLMReply(True, ["ㅇㅇ 내 계정임", "근데 그거 프로필 공개로 해놨었네"], None))
    d.settings["burst_trim"] = 0.0
    assert len(r.respond(h).messages) == 2
    from bot.settings import DEFAULTS
    assert 0 < DEFAULTS["burst_trim"] < 1                                  # on by default for the real bot


def test_the_rules_describe_how_he_really_answers_being_sworn_at():
    assert "[욕을 먹으면]" in RULES
    block = RULES.split("[욕을 먹으면]")[1].split("[꼬리물기 금지]")[0]
    assert "해명" in block and "ㅂㅅ" in block


def test_defending_oneself_when_sworn_at_is_picking_a_fight_too():
    for text in ("나 건드린 적 없음 ㅇㅇ", "내가 뭘 했다고 욕함", "나 아무 짓도 안 했음", "욕 나오는 거 보니 건드린 거 맞네"):
        assert is_deflecting([text]), text
    for text in ("ㅂㅅ ㅋㅋ", "입 곱게 써라", "븅신", "ㅋㅋ 알겠음", "기다려라"):
        assert not is_deflecting([text]), text


from bot.responder import thin_out_names


def test_the_same_name_is_not_stuck_on_every_reply():
    recent = [ChatLine("윤수봇", "ㅋㅋ 민호씨 뭐 또 건드렸냐", "bot", msg_id=1)]
    assert thin_out_names(["ㅋㅋ 민호씨 또 욕 나오는 거 보니", "나 건드린 적 없음"], recent) == ["ㅋㅋ 또 욕 나오는 거 보니", "나 건드린 적 없음"]
    assert thin_out_names(["민호씨 그건 아님"], recent) == ["그건 아님"]
    assert thin_out_names(["욱진씨 왔네"], recent) == ["욱진씨 왔네"]                   # a name not used lately is fine
    assert thin_out_names(["민호씨"], recent) == ["민호씨"]                               # never leaves a reply empty
    assert thin_out_names(["민호씨 안녕"], []) == ["민호씨 안녕"]                         # nothing to compare with


def test_he_also_calls_warframe_lehu_frame():
    from bot.gameinfo import detect_info_question
    from bot.responder import denies_warframe
    assert detect_info_question("레후레임 이번 업뎃 뭐임") is not None
    assert denies_warframe(["나 레후레임 안 함"]) and denies_warframe(["레후레임 접음"])
    assert not denies_warframe(["레후레임 매일 함"])
    assert "레후레임" in RULES


from bot.persona import repeats_with_laugh


def test_laughing_at_what_the_bot_just_said_is_a_reaction_not_a_topic():
    assert repeats_with_laugh("다음에 ㅋㅋㅋㅋ", "다음에")
    assert repeats_with_laugh("ㅋㅋ 닥치라는 놈이 말은 많네", "닥치라는 놈이 말은 많네")
    assert not repeats_with_laugh("다음에?", "다음에")                         # no laughter: could be a real question
    assert not repeats_with_laugh("다음에 ㅋㅋ 근데 언제 해줄거임", "다음에")      # says much more than the bot did
    assert not repeats_with_laugh("ㅋㅋ", "다음에")                             # nothing repeated
    assert not repeats_with_laugh("점심 ㅋㅋ", "다음에")


def test_a_friend_laughing_at_the_refusal_gets_no_commentary():
    h = [ChatLine("윤수봇", "다음에", "bot", msg_id=1), ChatLine("루마", "다음에 ㅋㅋㅋㅋ", "human", new=True, msg_id=2, to_bot=True)]
    assert ack_turn(h)
    r, _ = responder(LLMReply(True, ["ㅋㅋ 그거 다음에 또 나옴"], None))
    assert r.respond(h).messages == []
    r, _ = responder(LLMReply(True, ["ㅋㅋ"], None))
    assert r.respond(h).messages == ["ㅋㅋ"]
    q = [ChatLine("윤수봇", "너 밥 먹음?", "bot", msg_id=1), ChatLine("루마", "너 밥 먹음? ㅋㅋ", "human", new=True, msg_id=2)]
    assert not ack_turn(q)                                                   # after a question it is an answer / a question back


# --- a GIF is answered with a GIF now and then, not always ---------------------------------------------------------------
import random as _rnd

from bot.persona import ChatLine as _CL, ExampleIndex as _EI, is_gif_only


def test_what_counts_as_a_gif_only_message():
    assert is_gif_only("https://tenor.com/view/furret-pokemon-cute-gif-17963577")
    assert is_gif_only("https://klipy.com/gifs/bangboo-zenless")
    assert is_gif_only("[GIF] [이미지: 사라지는 검은 덩어리]")
    assert not is_gif_only("<:cat:123> [이미지: 고양이]")                     # an emoji / sticker: answered with an emoji only
    assert not is_gif_only("[스티커:웃는고양이]")
    assert not is_gif_only("이거 봐 https://tenor.com/view/furret-pokemon-cute-gif-17963577")
    assert not is_gif_only("")


def gif_responder(p, seed=0, gif_enabled=True):
    from bot.llm import LLMReply as _R
    from tests.test_persona import data as _data
    from tests.test_responder import Fake as _Fake
    from bot.responder import Responder as _Resp
    d = _data(gif_enabled)
    d.emojis = [{"emoji": "💀", "count": 87}, {"emoji": "🦆", "count": 700}]
    d.settings.update(emoji_enabled=True, gif_enabled=gif_enabled, gif_reply_probability=p)
    return _Resp(d, _EI(d.examples), _Fake(_R(True, ["귀여운 고양이네"], next(iter(d.gifs), None), reaction="💀")), rng=_rnd.Random(seed)), d


def gif_chat(*earlier_bot):
    h = [_CL("철수", "점심 뭐먹냐", "human", msg_id=1)] + [_CL("윤수봇", t, "bot", msg_id=2 + i) for i, t in enumerate(earlier_bot)]
    return h + [_CL("철수", "https://tenor.com/view/furret-pokemon-cute-gif-17963577", "human", new=True, msg_id=9)]


def test_a_gif_is_sometimes_answered_with_a_gif_and_sometimes_with_an_emoji():
    outs = [gif_responder(0.5, seed=s)[0].respond(gif_chat()) for s in range(200)]
    gifs = [o for o in outs if o.gif]
    emojis = [o for o in outs if o.messages]
    assert 60 < len(gifs) < 140 and len(gifs) + len(emojis) == 200                   # about half: never every time
    assert all(o.messages == [] and o.reply_to_id is None or o.messages == [] for o in gifs)
    d = gif_responder(0.5)[1]
    assert all(o.gif in d.gifs for o in gifs)                                          # always one of his own favourites


def test_the_probability_is_the_settings_knob():
    assert all(gif_responder(1.0, seed=s)[0].respond(gif_chat()).gif for s in range(30))
    assert not any(gif_responder(0.0, seed=s)[0].respond(gif_chat()).gif for s in range(30))


def test_no_gif_right_after_the_bot_sent_one_or_when_gifs_are_off():
    recent = gif_chat("[네가 보낸 짤: duck]")
    assert all(not gif_responder(1.0, seed=s)[0].respond(recent).gif for s in range(30))       # no GIF spam: an emoji instead
    assert gif_responder(1.0)[0].respond(recent).messages
    assert all(not gif_responder(1.0, seed=s, gif_enabled=False)[0].respond(gif_chat()).gif for s in range(30))


def test_a_sticker_or_emoji_respects_ordinary_gif_probability():
    h = [_CL("윤수봇", "왜", "bot", msg_id=1), _CL("철수", "<:cat:1> [이미지: 고양이]", "human", new=True, msg_id=2)]
    r, d = gif_responder(1.0)
    d.settings["gif_probability"] = 0
    assert not r.respond(h).gif
    r, d = gif_responder(1.0)
    d.settings["gif_probability"] = 1
    assert r.respond(h).gif in d.gifs


def test_the_default_for_the_real_bot_is_sometimes():
    from bot.settings import DEFAULTS
    assert 0 < DEFAULTS["gif_reply_probability"] < 1


def test_the_rules_say_who_an_insult_is_aimed_at_by_the_flow_not_by_a_pronoun():
    assert "흐름으로" in RULES and "'지는'도 너를 가리킬 수 있다" in RULES
    assert "같이 놀리면" in RULES and "ㄹㅇ ㅋㅋ" in RULES
    assert "욕·놀림의 대상" in RULES                                                   # the situation line must name the target
    assert "제3자 얘기이지 네게 한 게 아니다" not in RULES                              # the pronoun shortcut that was wrong


def test_a_pronoun_alone_does_not_make_an_insult_about_someone_else():
    from bot.persona import insult_is_third_person, FRIEND_NAMES
    FRIEND_NAMES.update({"희건", "이희건", "성준"})
    try:
        for t in ("희건이 병신이네 ㅋㅋ", "성준이 진짜 븅신임", "이희건 또 접속했네 새끼"):
            assert insult_is_third_person(t), t                                       # a friend is named
        for t in ("병1신련 ㅋㅋ 지는 뭐 잘하는줄아네 리오원딜 원툴이 ㅋㅋ", "쟤는 진짜 병신인듯", "저 새끼 또 접속했네", "병신아 ㅋㅋ", "지는 뭐 잘하는 줄 아네"):
            assert not insult_is_third_person(t), t                                   # nobody named: decided by the flow
    finally:
        FRIEND_NAMES.difference_update({"희건", "이희건", "성준"})


def test_the_screenshot_scene_is_an_insult_at_the_bot():
    from bot.persona import build_prompt
    from tests.test_persona import data
    d = data()
    h = [ChatLine("윤수봇", "희건이 승률 20%", "bot", msg_id=1), ChatLine("윤수봇", "4승 하고 뭘 자랑함", "bot", msg_id=2),
         ChatLine("민호", "병1신련 ㅋㅋ 지는 뭐 잘하는줄아네 리오원딜 원툴이 ㅋㅋ", "human", new=True, msg_id=3)]
    assert demeans_bot(h)
    _, prompt = build_prompt(d, ExampleIndex(d.examples), h)
    assert "공격적으로 반박" in prompt and "너한테 한 욕이 아니다" not in prompt


def test_an_insult_that_names_another_friend_gets_agreement_not_a_fight():
    from bot.persona import build_prompt, FRIEND_NAMES
    from tests.test_persona import data
    FRIEND_NAMES.update({"희건", "이희건"})
    try:
        d = data()
        h = [ChatLine("윤수봇", "희건이 승률 20%", "bot", msg_id=1), ChatLine("민호", "희건이 병신이네 ㅋㅋ", "human", new=True, msg_id=2)]
        assert not demeans_bot(h)
        _, prompt = build_prompt(d, ExampleIndex(d.examples), h)
        assert "너한테 한 욕이 아니다" in prompt and "맞장구" in prompt
    finally:
        FRIEND_NAMES.difference_update({"희건", "이희건"})


def test_more_ways_of_blaming_who_started_it_are_caught():
    for text in ("ㅋㅋ 병신은 니가 먼저 시작함", "ㅋㅋ 승률 얘기 꺼낸 게 누군데", "먼저 깠으면서 ㅇㅇ", "누가 먼저 깠는데", "니가 먼저 건드렸잖음"):
        assert is_deflecting([text]), text
    for text in ("ㅋㅋ 그 욕 입 곱게 써야 하는데", "ㅋㅋ 인정", "먼저 갈게", "먼저 먹어라", "누가 먼저 왔음"):
        assert not is_deflecting([text]), text


# --- being insulted: hit back --------------------------------------------------------------------------------------------
from bot.persona import demeans_bot


def talk(text, to_bot=False, bot_last=None):
    h = [ChatLine("철수", "점심 뭐먹냐", "human", msg_id=1)]
    if bot_last:
        h.append(ChatLine("윤수봇", bot_last, "bot", msg_id=2))
    return h + [ChatLine("민호", text, "human", new=True, msg_id=9, to_bot=to_bot)]


def test_what_counts_as_running_the_bot_down():
    for text in ("병신 같은 봇", "윤수야 너 진짜 한심함", "ㅅㅂ 이 봇 개못함", "윤수봇 쓰레기네", "병신아 ㅋㅋ", "봇 주제에 말이 많네", "느금마"):
        assert demeans_bot(talk(text, to_bot=True)), text
    assert demeans_bot(talk("병신 ㅋㅋ", bot_last="ㅇㅇ"))                         # right after the bot spoke: it is for the bot
    for text in ("점심 뭐먹냐", "ㅋㅋ 인정", "오 잘한다", "미친 ㅋㅋ 개웃기네"):
        assert not demeans_bot(talk(text, to_bot=True)), text
    assert not demeans_bot(talk("병신 ㅋㅋ"))                                      # nobody spoke to the bot: not about it
    assert demeans_bot(talk("병1신련 ㅋㅋ 지는 뭐 잘하는줄아네", to_bot=True))          # "지는" can be the bot: judged by the flow
    assert demeans_bot(talk("쟤는 진짜 한심함", bot_last="ㅇㅇ"))                    # right after the bot spoke
    assert not demeans_bot(talk("쟤는 진짜 한심함"))                                  # nobody spoke to the bot, it did not just speak


def test_the_prompt_tells_it_to_hit_back_hard_but_keeps_the_limits():
    from bot.persona import build_prompt
    from tests.test_persona import data
    d = data()
    _, prompt = build_prompt(d, ExampleIndex(d.examples), talk("병신 같은 봇 ㅋㅋ 말이나 해봐", to_bot=True))
    assert "공격적으로 반박" in prompt and "인신공격" in prompt and "욕" in prompt
    assert "사과" in prompt and "집단" in prompt and "신상" in prompt                  # no apology; no group hate, no personal data
    _, plain = build_prompt(d, ExampleIndex(d.examples), talk("오늘 날씨 좋다", to_bot=True))
    assert "공격적으로 반박" not in plain


def test_a_bare_insult_at_the_bot_is_not_shrunk_to_a_short_reaction():
    h = talk("병신", to_bot=True, bot_last="왜")
    r, _ = responder(LLMReply(True, ["ㅋㅋ 병1신은 거울 보고 말해라 니 실력이나 늘려라 새1끼야"], None))
    out = r.respond(h)
    assert out.messages and "병1신" in out.messages[0]                             # the retort goes out as written
    h2 = talk("엄", to_bot=True, bot_last="왜")
    r, _ = responder(LLMReply(True, ["엄이 뭔 소리임 설명해봐"], None))
    assert r.respond(h2).messages[0] in ("ㅋㅋ", "?", "엄", "엄준", "흠.", "ㅇㅇ", "뭣", "🦆")      # ordinary slang still is


def test_the_rules_let_it_fight_back_within_limits():
    block = RULES.split("[욕을 먹으면]")[1].split("[꼬리물기 금지]")[0]
    assert "공격적으로 반박" in block and "인신공격" in block and "패드립" in block or "가족 드립" in block
    assert "변명" in block and "사과" in block
    assert "집단" in block and "신상정보" in block
    assert "이름이 분명한 다른 친구" in block and "직후" in block                          # who it is aimed at is judged by the flow


def test_family_jokes_are_allowed_strongly_but_not_sexual_violent_or_real_tragedy():
    block = RULES.split("[욕을 먹으면]")[1].split("[꼬리물기 금지]")[0]
    assert "가족 드립" in block and "세게" in block
    assert "성적" in block and "폭력" in block and "사망" in block                      # the lines that stay


def test_the_hit_back_picks_its_weak_spot_from_the_chat_not_from_a_default_topic():
    from bot.persona import build_prompt
    from tests.test_persona import data
    d = data()
    _, prompt = build_prompt(d, ExampleIndex(d.examples), talk("병신1새끼", to_bot=True, bot_last="왜"))
    for text in (prompt, RULES.split("[욕을 먹으면]")[1].split("[꼬리물기 금지]")[0]):
        assert "대화에 안 나온" in text and "끌어오지" in text                          # no new topics dragged in
        assert "약점(실력·전적" not in text                                            # "전적" is no longer offered as the default weak spot
        assert "방금 상대가 한 말" in text                                             # the weak spot comes from what they just said / did


def test_who_cursed_first_is_blaming_too():
    for text in ("ㅋㅋ 니가 먼저 욕 시작했잖음", "니가 먼저 욕했으면서", "니 쪽이 먼저 건드렸는데"):
        assert is_deflecting([text]), text
    for text in ("니가 병신1새끼지 ㅋㅋ", "니 욕 실력도 병1신급이네", "먼저 갈게"):
        assert not is_deflecting([text]), text


def test_the_bot_knows_what_friends_mean_when_they_talk_about_it_as_a_bot():
    # "윤수봇 시팔 돈 좀 더 먹어야겠는데" was read as the friend wanting money, "중학교 시절 우윤수 반영" as a jab at the real 윤수:
    # both were about the bot itself (it costs 민호 money to run; its edge copies 윤수 back in middle school)
    block = RULES.split("[너 자신]")[1].split("\n\n")[0]
    assert "김민호" in block and "AI" in block and "돈" in block                              # who made it and that it costs money to run
    assert "업그레이드" in block and "멍청" in block                                           # "spend more money on it" = it is dumb
    assert "먹이는" in block                                                                   # the bot eats the money, the friend feeds it
    assert "반영" in block and "본떴" in block                                                 # "○○ 시절 윤수 반영" = what its voice copies
    assert "얘" in block and "쟤" in block                                                     # friends talk about it in the third person


def test_the_situation_note_first_works_out_which_line_the_new_message_answers():
    situation = RULES.split('"situation": "')[1].split('"')[0]
    assert "누구의 어떤 말" in situation                                                       # B answering A's question is not B talking to the bot


# --- naturalness audit fixes (12-03) -----------------------------------------------------------------------------------
def test_insults_are_answered_in_proportion_like_the_real_yunsoo():
    block = RULES.split("[욕을 먹으면]")[1].split("[고정 설정]")[0]
    assert "스무 번에 한 번" in block and "욕 없이 상대 말의 허점을 한 줄로" in block and "공격적으로 반박" in block
    assert '"직접 시키면" 규칙대로' in block                                                   # a swear a friend asked for is still given
    assert "자주 먹히지만" not in RULES and "버릇처럼" in block


def test_a_swear_is_no_made_up_topic_but_a_repeated_tail_swear_is_cut():
    from bot.persona import drop_repeated_swear_tail, fixated_words
    h = [ChatLine("철수", "ㅋㅋ 뭐함", "human"), ChatLine("윤수봇", "왜 또 부름 븅1신아", "bot"),
         ChatLine("철수", "ㅋㅋㅋ 꺼져", "human", new=True)]
    assert fixated_words(["니나 꺼져 븅1신아"], h) == []
    assert drop_repeated_swear_tail(["니나 꺼져 븅1신아"], h) == ["니나 꺼져"]
    assert drop_repeated_swear_tail(["븅1신아"], h) == ["븅1신아"]                        # a lone word is the whole answer
    calm = [ChatLine("윤수봇", "ㅇㅇ", "bot"), ChatLine("철수", "병신 ㅋㅋ", "human", new=True)]
    assert drop_repeated_swear_tail(["니가 더 병1신이지 시1발"], calm) == ["니가 더 병1신이지 시1발"]   # the first one stays


def test_a_bot_line_a_friend_replied_to_is_their_topic_too():
    from bot.persona import fixated_words
    h = [ChatLine("윤수봇", "욱진 3판 연속 노예 확정", "bot"),
         ChatLine("철수", "ㅋㅋ", "human", new=True, quoted_context="윤수봇: 욱진 3판 연속 노예 확정")]
    assert "노예" not in fixated_words(["노예는 맞지"], h)


def test_a_fight_is_not_learned_as_a_conversation_that_flowed():
    from bot.flow import Exchange, Follow, FlowTracker
    t = FlowTracker()
    fight = Exchange(1, 10, ["깡통은 니 머리 소리겠지 븅1신아"], 0.0, to_author=7,
                     follows=[Follow(11, 7, True, "닥쳐", 1.0), Follow(12, 7, True, "씨발아 대답.", 2.0)])
    assert t._verdict(fight) is None
    fine = Exchange(1, 10, ["한솥 ㄱ"], 0.0, to_author=7, follows=[Follow(11, 7, True, "ㅇㅋ 뭐먹지", 1.0), Follow(12, 7, True, "치킨마요", 2.0)])
    assert t._verdict(fine) == "flowed"


def test_calls_by_the_bots_name_and_the_real_one_being_around():
    from bot.persona import line_called
    from bot.trigger import is_called
    assert is_called("윤수봇 너가 최고야") and is_called("근데 윤수봇 이거 앎") and is_called("윤수봇 잘자콘 달라고")
    assert not is_called("코드주면 그냥 윤수봇 통합해줄게") and not is_called("윤수봇이 그러는데 내일 비옴")
    assert line_called(ChatLine("철수", "윤수씨", "human"))
    assert not line_called(ChatLine("철수", "윤수씨", "human", real_active=True))           # the real 윤수 just spoke: for him
    assert line_called(ChatLine("철수", "윤수봇 뭐함", "human", real_active=True))


def test_the_partner_is_answered_even_if_another_friend_spoke_after_them():
    import random as _r
    from bot.engage import should_answer
    h = [ChatLine("민호", "윤수봇 뭐함", "human", author_id=1, msg_id=1),
         ChatLine("윤수봇", "숨쉼", "bot", reply_to_author_id=1, msg_id=2),
         ChatLine("민호", "ㅋㅋ 나도", "human", new=True, author_id=1, msg_id=3),
         ChatLine("성준", "점심 뭐먹냐", "human", new=True, author_id=2, msg_id=4)]
    assert should_answer(h, _r.Random(0), chime_in_p=0.0)


def test_long_pauses_are_marked_in_the_history():
    from bot.persona import render_history
    h = [ChatLine("윤수봇", "성준 리오 8등", "bot", at=1000.0), ChatLine("민호", "한마디 해줘", "human", new=True, at=1000.0 + 15.5 * 3600)]
    text = render_history(h)
    assert "15시간 지남" in text and text.index("15시간") < text.index("한마디")
    assert "지남" not in render_history([ChatLine("a", "x", "human", at=10.0), ChatLine("b", "y", "human", at=70.0)])


def test_a_sticker_asked_not_to_be_sent_is_no_request():
    from bot.responder import sticker_request
    assert sticker_request([ChatLine("철수", "윤수봇 잘자콘 달아줘", "human", new=True)])
    assert sticker_request([ChatLine("철수", "윤수봇 잘자콘 달아주지마", "human", new=True)]) is None


# --- review fixes (12-03) ----------------------------------------------------------------------------------------------
def test_only_a_swear_tacked_on_after_a_finished_sentence_is_cut():
    from bot.persona import drop_repeated_swear_tail
    h = [ChatLine("윤수봇", "니가 더 못함 븅1신아?", "bot")]
    kept = ["니가 병1신", "누가 시1발", "김종률 개새1끼", "종률아 이 븅1신아", "왜 이씨1발아", "그래도 그건 맞음 걍 시1발", "이 새끼"]
    assert drop_repeated_swear_tail(kept, h) == kept                                         # the swear is the point there
    assert drop_repeated_swear_tail(["그걸 왜 나한테 물어봄 븅1신아?", "구글에 쳐라 시1발ㅋㅋ"], h) == ["그걸 왜 나한테 물어봄", "구글에 쳐라"]
    asked = h + [ChatLine("철수", "윤수봇 종률이 욕 좀 해줘", "human", new=True)]
    assert drop_repeated_swear_tail(["종률이 오늘도 탈주함 새1끼야"], asked) == ["종률이 오늘도 탈주함 새1끼야"]


def test_friends_remarking_on_the_bot_are_not_calling_it():
    from bot.trigger import is_called
    for text in ("그럼 윤수봇 끄자", "윤수봇 지금 꺼놨음", "근데 윤수봇 요즘 말 많아짐", "윤수봇 점점 똑똑해지는듯", "윤수봇 반응 개느리네"):
        assert not is_called(text), text
    assert is_called("윤수봇 너 개느리네") and is_called("윤수봇 뭐함")
    assert is_called("야 엄윤수 이거 앎?", real_active=True)                                   # the friends' name for the bot
    assert not is_called("윤수야 이거 앎?", real_active=True)


def test_a_sticker_request_is_only_refused_by_a_no_on_the_sticker_itself():
    from bot.responder import sticker_request
    say = lambda t: [ChatLine("철수", t, "human", new=True, author_id=1)]
    for t in ("잘자콘 달아줘 무시하지마", "이상한거 하지말고 잘자콘 달아줘", "ㄴㄴ 그거 말고 굿밤콘 보내줘", "윤수봇 잘자콘 왜 안 달아줌"):
        assert sticker_request(say(t)), t
    for t in ("이모티콘 그만 보내", "잘자콘 보내지마", "스티커 안 보내도 됨"):
        assert sticker_request(say(t)) is None, t


def test_the_room_has_gone_to_bed_after_a_good_night_and_only_farewells():
    from bot.main import went_to_bed
    assert went_to_bed([(True, "ㅇㅇ 잘자"), (False, "다들 잘자")])                         # newest first; the bot said it back
    assert went_to_bed([(False, "ㅂㅂ"), (False, "나 잔다")])
    assert not went_to_bed([(False, "근데 내일 뭐함"), (False, "잘자")])                    # the talk went on
    assert not went_to_bed([(False, "머리 잘 자르네")]) and not went_to_bed([(False, "잘 자고 일어남")])


def test_a_swear_that_landed_is_learned_but_a_fight_is_not():
    from bot.flow import Exchange, Follow, FlowTracker
    t = FlowTracker()
    asked = Exchange(1, 10, ["종률이 새1끼 오늘도 탈주함"], 0.0, to_author=7,
                     follows=[Follow(11, 7, True, "ㅋㅋㅋㅋ 찰지네", 1.0), Follow(12, 7, True, "한번 더", 2.0)])
    assert t._verdict(asked) == "flowed"
    surprised = Exchange(1, 10, ["그거 내일 패치됨"], 0.0, to_author=7,
                         follows=[Follow(11, 7, True, "ㅅㅂ 진짜임?", 1.0), Follow(12, 7, True, "시발 개웃기네", 2.0)])
    assert t._verdict(surprised) == "flowed"
    fight = Exchange(1, 10, ["니가 더 못함"], 0.0, to_author=7, fight=True,
                     follows=[Follow(11, 7, True, "아 예", 1.0), Follow(12, 7, True, "그래서", 2.0)])
    assert t._verdict(fight) is None


def test_ordinary_words_are_no_insult():
    from bot.persona import demeaning
    assert not demeaning("서랍 뒤져봐") and not demeaning("그 주제에 대해선 나도 모름")
    assert demeaning("봇 주제에 말이 많네") and demeaning("뒤져라")


def test_the_real_one_is_called_the_server_word_for_him():
    r, _ = responder()
    messages, _ = r._clean_messages(["그건 진짜윤수한테 물어봐"])
    assert messages == ["그건 본체한테 물어봐"]


def test_the_question_mark_is_always_the_irem_and_mmr_is_called_points():
    from bot.persona import QUESTION_EMOJI, allowed_emojis, house_style
    assert house_style("❓") == QUESTION_EMOJI and house_style("뭔 소리임 ❔") == f"뭔 소리임 {QUESTION_EMOJI}"
    assert house_style("성준이 이리 최근 4판 MMR 182점 먹음") == "성준이 이리 최근 4판 점수 182점 먹음"
    assert house_style("mmr 날림") == "점수 날림"
    d = data()
    d.emojis = [{"emoji": "❓", "count": 68}, {"emoji": "🦆", "count": 740}]
    assert QUESTION_EMOJI in allowed_emojis(d) and "❓" not in allowed_emojis(d)
