import json

from bot.friendchat import FriendChatStore, FriendChatTracker


def feed(t, rows, channel=1, start=0.0):
    out = None
    for i, (author, text) in enumerate(rows):
        out = t.observe(channel, author, f"친구{author}", text, start + i * 10.0) or out
    return out


def test_a_real_exchange_between_friends_becomes_a_snippet():
    t = FriendChatTracker()
    snip = feed(t, [(1, "오늘 이리 ㄱ?"), (2, "ㄱㄱ 몇시"), (1, "9시에 하자")])
    assert snip == [{"author": "친구1", "text": "오늘 이리 ㄱ?"}, {"author": "친구2", "text": "ㄱㄱ 몇시"},
                    {"author": "친구1", "text": "9시에 하자"}]


def test_one_person_talking_to_himself_is_not_a_conversation():
    t = FriendChatTracker()
    assert feed(t, [(1, "아"), (1, "배고픔"), (1, "뭐먹지")]) is None


def test_too_slow_or_too_short_is_not_a_conversation():
    t = FriendChatTracker()
    assert feed(t, [(1, "ㅇㅇ"), (2, "ㅇㅋ")]) is None
    t = FriendChatTracker(window_s=30)
    out = None
    for i, (a, x) in enumerate([(1, "첫말"), (2, "답말"), (1, "셋째")]):
        out = t.observe(1, a, f"친구{a}", x, i * 100.0) or out      # 100 s apart
    assert out is None


def test_bot_messages_and_calls_to_the_bot_break_the_chat():
    t = FriendChatTracker()
    t.observe(1, 1, "친구1", "점심 뭐먹냐", 0.0)
    t.observe(1, 2, "친구2", "라면", 5.0)
    t.observe(1, 0, "윤수봇", "왜", 8.0, is_bot=True)
    assert t.observe(1, 1, "친구1", "아 놀람", 12.0) is None              # buffer was reset by the bot's line
    t2 = FriendChatTracker()
    t2.observe(2, 1, "친구1", "점심 뭐먹냐", 0.0)
    t2.observe(2, 2, "친구2", "윤수야 뭐해", 5.0, direct=True)             # said to the bot: not friend-to-friend
    assert t2.observe(2, 1, "친구1", "ㅋㅋ", 8.0) is None


def test_cooldown_keeps_the_amount_modest():
    t = FriendChatTracker(cooldown_s=120)
    assert feed(t, [(1, "가나다라"), (2, "마바사아"), (1, "자차카타")]) is not None
    assert feed(t, [(2, "파하갸냐"), (1, "댜랴먀뱌"), (2, "샤야쟈챠")], start=40.0) is None    # within the cooldown
    assert feed(t, [(2, "캬탸퍄햐"), (1, "겨녀뎌려"), (2, "며벼셔여")], start=500.0) is not None


def test_store_filters_and_caps(tmp_path):
    path = tmp_path / "friends_chat.jsonl"
    s = FriendChatStore(path, blocklist=["나쁜말"], cap=3)
    snip = [{"author": "a", "text": "안녕 하세요"}, {"author": "b", "text": "[사진/파일]"}, {"author": "b", "text": "반가워요"}]
    assert s.add(snip) and [l["text"] for l in s.snippets[0]] == ["안녕 하세요", "반가워요"]   # media markers are dropped
    assert not s.add([{"author": "a", "text": "나쁜말 함"}, {"author": "b", "text": "ㅇㅇ"}])
    assert not s.add([{"author": "a", "text": "[사진/파일]"}])
    for i in range(5):
        s.add([{"author": "a", "text": f"말{i}번째 이야기"}, {"author": "b", "text": "ㅇㅇ그래"}])
    assert len(s.snippets) == 3 and "말4번째" in s.snippets[-1][0]["text"]
    again = FriendChatStore(path, blocklist=[], cap=3)
    assert len(again.snippets) == 3
    assert len(path.read_text(encoding="utf-8").splitlines()) >= 3
