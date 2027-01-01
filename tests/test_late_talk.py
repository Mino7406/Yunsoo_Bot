"""What is said while an answer is being written: it is written anew only for what may concern the bot."""
from bot.responder import Outcome
from tests.stage import BOT, GARAM, JIWOO, Stage


def writing(tmp_path, monkeypatch, meanwhile):
    """One question to the bot, and meanwhile(channel, heard) happens while the first answer is being written. What came of it: (what it
    posted, how often it wrote)."""
    stage, wrote = Stage(tmp_path, monkeypatch), []
    stage.channel.say(GARAM, "가람", "저녁 뭐먹지")                                                    # message 1
    stage.channel.say(BOT, "윤수봇", "라면")                                                          # message 2

    def heard(msg_id):
        stage.session.on_human_message(msg_id, invoked=False)

    def respond(history):
        wrote.append([l.text for l in history])
        if len(wrote) == 1:
            meanwhile(stage.channel, heard)
        return Outcome([f"답 {len(wrote)}"], None, False)
    stage.bot.responder.respond = respond
    return stage.turn("윤수봇 나 뭐함", who=JIWOO), len(wrote)


def test_a_reply_to_another_friend_does_not_have_the_answer_written_twice(tmp_path, monkeypatch):
    assert writing(tmp_path, monkeypatch, lambda ch, heard: heard(ch.say(4, "손님", "ㄴㄴ 치킨", reply=1))) == (["답 1"], 1)


def test_neither_does_what_is_said_right_behind_that_reply(tmp_path, monkeypatch):
    def meanwhile(ch, heard):
        heard(ch.say(4, "손님", "ㄴㄴ 치킨", reply=1))
        heard(ch.say(4, "손님", "양념으로"))
    assert writing(tmp_path, monkeypatch, meanwhile) == (["답 1"], 1)


def test_what_may_be_said_to_the_bot_is_still_answered_with_the_rest(tmp_path, monkeypatch):
    assert writing(tmp_path, monkeypatch, lambda ch, heard: heard(ch.say(JIWOO, "지우", "빨리"))) == (["답 2"], 2)          # said to nobody in particular


def test_a_reply_to_the_bot_is_answered_with_the_rest_too(tmp_path, monkeypatch):
    assert writing(tmp_path, monkeypatch, lambda ch, heard: heard(ch.say(4, "손님", "ㅋㅋ 라면이래", reply=2))) == (["답 2"], 2)


def test_one_line_for_the_bot_among_others_is_enough(tmp_path, monkeypatch):
    def meanwhile(ch, heard):
        heard(ch.say(4, "손님", "ㄴㄴ 치킨", reply=1))
        heard(ch.say(JIWOO, "지우", "빨리"))
    assert writing(tmp_path, monkeypatch, meanwhile) == (["답 2"], 2)


def test_a_friend_who_answers_the_one_who_asked_is_taken_into_account(tmp_path, monkeypatch):
    assert writing(tmp_path, monkeypatch, lambda ch, heard: heard(ch.say(4, "손님", "넌 겜하잖음", reply=3))) == (["답 2"], 2)
