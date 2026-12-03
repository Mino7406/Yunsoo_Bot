import random

from bot.session import ChannelSession


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def make():
    c = Clock()
    return c, ChannelSession(clock=c, rng=random.Random(0), debounce_s=4.0)


def test_inactive_ignores_plain_messages():
    c, s = make()
    s.on_human_message(1, invoked=False)
    c.t = 10
    assert not s.active
    assert s.take_batch() is None


def test_invocation_then_debounce():
    c, s = make()
    s.on_human_message(1, invoked=True)
    c.t = 2
    s.on_human_message(2, invoked=False)
    c.t = 5
    assert s.take_batch() is None
    c.t = 6.1
    assert s.take_batch() == [1, 2]
    assert s.take_batch() is None


def test_burst_one_batch():
    c = Clock()
    s = ChannelSession(clock=c, rng=random.Random(0), debounce_s=4.0, max_wait_s=1000.0)  # debounce alone
    s.on_human_message(0, invoked=True)
    batches = []
    for i in range(1, 30):
        c.t = float(i)
        s.on_human_message(i, invoked=False)
        if (b := s.take_batch()) is not None:
            batches.append(b)
    assert batches == []
    c.t = 29 + 4
    assert s.take_batch() == list(range(30))


def test_timeout_range():
    c, s = make()
    s.on_human_message(1, invoked=True)
    c.t = 479
    assert not s.is_expired()
    c.t = 900
    assert s.is_expired()


def test_message_extends_timeout():
    c, s = make()
    s.on_human_message(1, invoked=True)
    c.t = 290
    s.on_human_message(2, invoked=False)
    c.t = 590
    assert not s.is_expired()


def test_end_resets():
    c, s = make()
    s.on_human_message(1, invoked=True)
    s.end()
    assert not s.active
    s.on_human_message(2, invoked=False)
    c.t = 10
    assert s.take_batch() is None
    assert not s.is_expired()


def test_default_debounce_is_2s():
    c = Clock()
    s = ChannelSession(clock=c, rng=random.Random(0))
    s.on_human_message(1, invoked=True)
    assert s.take_batch() == [1]  # opening call: immediate
    c.t = 10
    s.on_human_message(2, invoked=False)
    c.t = 11.9
    assert s.take_batch() is None
    c.t = 12.0
    assert s.take_batch() == [2]


def test_first_invocation_is_answered_immediately():
    c, s = make()
    s.on_human_message(1, invoked=True)
    assert s.take_batch() == [1]          # no debounce for the call that opens the session


def test_message_after_invocation_restores_debounce():
    c, s = make()
    s.on_human_message(1, invoked=True)
    c.t = 0.5
    s.on_human_message(2, invoked=False)
    assert s.take_batch() is None
    c.t = 4.5
    assert s.take_batch() == [1, 2]


def test_invocation_while_active_still_debounced():
    c, s = make()
    s.on_human_message(1, invoked=True)
    s.take_batch()
    c.t = 10
    s.on_human_message(2, invoked=True)
    assert s.take_batch() is None


def test_session_remembers_start_message():
    c, s = make()
    s.on_human_message(7, invoked=True)
    s.on_human_message(8, invoked=False)
    assert s.start_id == 7
    s.end()
    s.on_human_message(9, invoked=True)
    assert s.start_id == 9


def test_nonstop_stream_still_answered_after_max_wait():
    c, s = make()
    s.on_human_message(0, invoked=True)
    s.take_batch()
    got = None
    for i in range(1, 40):
        c.t = 10 + i * 1.0          # a message every second, never a 4s gap
        s.on_human_message(i, invoked=False)
        if (b := s.take_batch()) is not None:
            got = (c.t, b)
            break
    assert got is not None and got[0] <= 10 + 1 + 8   # answered within ~8s of the first pending message


def test_waits_a_few_seconds_after_its_own_reply():
    c = Clock()
    s = ChannelSession(clock=c, rng=random.Random(0), debounce_s=4.0, reply_gap_s=6.0)
    s.on_human_message(1, invoked=True)
    s.take_batch()
    s.mark_replied()
    c.t = 1
    s.on_human_message(2, invoked=False)
    c.t = 5.5                      # debounce (4s) passed but reply gap (6s) not
    assert s.take_batch() is None
    c.t = 6.1
    assert s.take_batch() == [2]


def test_resume_after_restart_answers_what_came_in():
    c, s = make()
    s.resume(start_id=100, pending=[105, 106])
    assert s.active and s.start_id == 100
    c.t = 4.0
    assert s.take_batch() == [105, 106]
    assert not s.is_expired()


def test_resume_without_pending_just_listens():
    c, s = make()
    s.resume(start_id=100, pending=[])
    assert s.active and s.take_batch() is None


def test_take_pending_and_requeue():
    clock, s = make()
    s.on_human_message(1, invoked=True)
    assert s.take_batch() == [1]
    s.on_human_message(2, invoked=False)
    s.on_human_message(3, invoked=False)
    assert s.take_pending() == [2, 3] and s.take_pending() == []
    s.requeue([2, 3])
    clock.t += 30
    assert s.take_batch() == [2, 3]


def test_direct_reply_to_bot_skips_reply_gap():
    c = Clock()
    s = ChannelSession(clock=c, rng=random.Random(0), debounce_s=2.0, reply_gap_s=6.0)
    s.on_human_message(1, invoked=True)
    assert s.take_batch() == [1]
    s.mark_replied()
    c.t = 0.5
    s.on_human_message(2, invoked=False, direct=True)
    c.t = 2.6                                  # debounce passed, gap (6s) has not
    assert s.take_batch() == [2]


def test_plain_chatter_still_waits_out_the_gap():
    c = Clock()
    s = ChannelSession(clock=c, rng=random.Random(0), debounce_s=2.0, reply_gap_s=6.0)
    s.on_human_message(1, invoked=True)
    s.take_batch()
    s.mark_replied()
    c.t = 0.5
    s.on_human_message(2, invoked=False)
    c.t = 2.6
    assert s.take_batch() is None
    c.t = 6.1
    assert s.take_batch() == [2]


def test_default_gap_is_short():
    assert ChannelSession()._reply_gap <= 4.0
