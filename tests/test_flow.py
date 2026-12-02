from bot.flow import FlowTracker


def tracker():
    return FlowTracker(window_s=150, min_followups=2)


def reply(t, channel=1, msg_id=100, texts=("ㅇㅇ 그거 맞음",)):
    t.bot_replied(channel, msg_id, list(texts), now=0.0)


def test_conversation_that_continues_is_a_flowed_exchange():
    t = tracker()
    reply(t)
    t.human_message(1, 101, author_id=7, direct=True, text="아 그거 진짜임?", now=10.0)
    t.human_message(1, 102, author_id=7, direct=False, text="ㄹㅇ 대박", now=30.0)
    assert t.harvest(now=100.0) == []                 # the window is still open
    done = t.harvest(now=151.0)
    assert [(k, e.channel_id, e.first_msg_id, e.texts) for k, e in done] == [("flowed", 1, 100, ["ㅇㅇ 그거 맞음"])]
    assert t.harvest(now=999.0) == []                  # reported once


def test_silence_or_one_answer_or_nobody_talking_to_the_bot_is_not_flow():
    t = tracker()
    reply(t)
    assert t.harvest(now=151.0) == []                  # nobody answered
    reply(t)
    t.human_message(1, 101, 7, True, "ㅇㅇ", now=10.0)
    assert t.harvest(now=151.0) == []                  # only one follow-up
    reply(t)
    t.human_message(1, 101, 7, False, "점심 뭐 먹지", now=10.0)
    t.human_message(1, 102, 8, False, "라면", now=20.0)
    assert t.harvest(now=151.0) == []                  # friends chatting among themselves, not with the bot


def test_unrelated_speaker_does_not_reward_a_reply():
    t = tracker()
    reply(t)
    t.human_message(1, 101, 7, True, "그건 어디서 봄?", now=10)
    t.human_message(1, 102, 8, False, "밥먹으러감", now=12)
    assert t.harvest(now=151) == []


def test_late_messages_do_not_count():
    t = tracker()
    reply(t)
    t.human_message(1, 101, 7, True, "응", now=10.0)
    t.human_message(1, 102, 7, False, "그래서?", now=200.0)    # after the window
    assert t.harvest(now=300.0) == []


def test_confusion_marks_the_reply_as_bad_instead_of_flowed():
    t = tracker()
    reply(t)
    t.human_message(1, 101, 7, True, "뭔소리임", now=10.0)
    t.human_message(1, 102, 7, False, "ㅋㅋ 이상하네", now=20.0)
    assert [k for k, _ in t.harvest(now=151.0)] == ["confused"]


def test_joking_confusion_with_laughter_is_not_a_complaint():
    t = tracker()
    reply(t)
    t.human_message(1, 101, 7, True, "뭔소리냐 ㅋㅋㅋ", now=10.0)
    t.human_message(1, 102, 7, False, "ㅋㅋ 인정", now=20.0)
    assert [k for k, _ in t.harvest(now=151.0)] == ["flowed"]


def test_being_sent_away_is_not_flow():
    t = tracker()
    reply(t)
    t.human_message(1, 101, 7, True, "이제 꺼져", now=10.0)
    t.human_message(1, 102, 7, False, "ㅂㅂ", now=20.0)
    assert t.harvest(now=151.0) == []


def test_next_bot_reply_closes_the_previous_exchange_right_away():
    t = tracker()
    reply(t, msg_id=100, texts=("첫말",))
    t.human_message(1, 101, 7, True, "ㅇㅇ", now=10.0)
    t.human_message(1, 102, 7, False, "그래서", now=20.0)
    t.bot_replied(1, 103, ["둘째말"], now=25.0)
    done = t.harvest(now=26.0)
    assert [(k, e.texts) for k, e in done] == [("flowed", ["첫말"])]


def test_channels_are_independent():
    t = tracker()
    reply(t, channel=1)
    reply(t, channel=2, msg_id=200)
    t.human_message(2, 201, 7, True, "응", now=5.0)
    t.human_message(2, 202, 7, False, "ㅇㅋ", now=6.0)
    assert [(e.channel_id) for _, e in t.harvest(now=151.0)] == [2]


JY, UJ = 289957450897948682, 387978564026368008   # 최재열, 최욱진 (the 2026-12-02 chat)


def test_someone_else_opening_a_new_call_does_not_reward_the_answer_to_another_person():
    # the bot answered 재열 with a misread line; 욱진 then called it about something else, and that was learned as "flowed"
    t = tracker()
    t.bot_replied(1, 100, ["니가 중학교 시절 반영이라며 ㅋㅋ 그럼 지금이 더 심하단 소리잖음"], now=0.0, to_author=JY)
    t.human_message(1, 101, UJ, True, "하이 윤수봇 윤수는 중학교때 애들 패고 다녔어", now=10.0)
    t.human_message(1, 102, UJ, False, "욕으로 사람을 죽였어", now=15.0)
    assert t.harvest(now=151.0) == []


def test_the_person_it_answered_talking_on_is_still_flow():
    t = tracker()
    t.bot_replied(1, 100, ["리오 하는 사람 다 여고생이면 니 주변에 여고생 엄청 많겠네"], now=0.0, to_author=JY)
    t.human_message(1, 101, JY, True, "ㅋㅋ 그건 맞네", now=10.0)
    t.human_message(1, 102, JY, False, "근데 리오충은 맞잖아", now=20.0)
    assert [k for k, _ in t.harvest(now=151.0)] == ["flowed"]


def test_someone_else_replying_to_the_bot_line_itself_counts():
    t = tracker()
    t.bot_replied(1, 100, ["돈 더 먹이면 뭐 달라지냐"], now=0.0, to_author=JY)
    t.human_message(1, 101, UJ, True, "ㅋㅋㅋ 이건 맞말", now=10.0, reply_to_bot=True)
    t.human_message(1, 102, UJ, False, "민호 지갑 터지겠네", now=20.0)
    assert [k for k, _ in t.harvest(now=151.0)] == ["flowed"]


def test_a_bare_question_mark_from_the_person_it_answered_is_confusion():
    # "중학교 때면 지금보다 덜 심했겠네" -> 재열 "?" (no reply link): they did not get it
    t = tracker()
    t.bot_replied(1, 100, ["중학교 때면 지금보다 덜 심했겠네"], now=0.0, to_author=JY)
    t.human_message(1, 101, JY, False, "?", now=5.0)
    assert [k for k, _ in t.harvest(now=151.0)] == ["confused"]


def test_a_question_mark_from_a_bystander_is_not_about_the_bot():
    t = tracker()
    t.bot_replied(1, 100, ["중학교 때면 지금보다 덜 심했겠네"], now=0.0, to_author=JY)
    t.human_message(1, 101, UJ, False, "?", now=5.0)
    assert t.harvest(now=151.0) == []
