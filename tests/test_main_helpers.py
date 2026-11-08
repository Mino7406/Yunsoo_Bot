from bot.main import parse_timeout_range, split_delays, to_chat_line


def test_to_chat_line_kinds():
    assert to_chat_line(1, "봇", "a", bot_id=1, target_id=2).kind == "bot"
    assert to_chat_line(2, "윤수", "b", bot_id=1, target_id=2).kind == "real_target"
    h = to_chat_line(3, "민호", "c", bot_id=1, target_id=2)
    assert h.kind == "human" and h.author == "민호" and h.text == "c"


def test_split_delays_caps_at_4():
    d = split_delays(["ㅇㅇ", "가" * 200])
    assert d[0] == 0.6 + 0.08 * 2
    assert d[1] == 4.0


def test_parse_timeout_range():
    assert parse_timeout_range("") == (300.0, 600.0)
    assert parse_timeout_range("20,30") == (20.0, 30.0)
