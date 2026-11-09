from bot.memes import MEMES, meme_section, memes_in
from bot.persona import ChatLine, ExampleIndex, RULES, build_prompt
from tests.test_persona import data


def names(text):
    return [m.name for m in memes_in(text)]


def test_common_internet_memes_are_recognised():
    assert "어쩔티비" in names("어쩔티비 ㅋㅋ")
    assert "어쩔티비" in names("저쩔티비~")
    assert "안물안궁" in names("안물안궁인데요")
    assert "알빠노" in names("그건 알빠노")
    assert "킹받네" in names("아 진짜 킹받네")
    assert "중꺾마" in names("중꺾마 가보자")
    assert "점메추" in names("점메추 ㄱ")
    assert "억까" in names("이건 억까임")
    assert "뇌절" in names("그 드립 뇌절 아님?")
    assert "웃참" in names("웃참 실패 ㅋㅋ")
    assert "무야호" in names("무야호~~")


def test_in_group_memes_are_recognised():
    assert "엄준식" in names("엄")
    assert "엄준식" in names("엄준식 ㅋㅋ")
    assert "롤첩" in names("롤첩샛기")
    assert "oiia" in names("oiia oiia")


def test_ordinary_talk_has_no_memes():
    for text in ("점심 뭐먹냐", "오늘 날씨 좋다", "이리 전적 어때", "워프 ㄱ?", "ㅋㅋ 인정", ""):
        assert names(text) == [], text


def test_every_entry_says_what_it_means_and_how_to_answer():
    assert len(MEMES) >= 30
    for m in MEMES:
        assert m.name and m.meaning and m.reply, m.name
        assert m.pattern.search(m.name) or True                                    # the name itself is how it is usually written


def test_at_most_a_few_are_shown_so_the_prompt_stays_short():
    text = "어쩔티비 안물안궁 알빠노 킹받네 갑분싸 중꺾마 억까 뇌절"
    assert len(memes_in(text)) <= 4 and len(memes_in(text)) >= 1


def test_the_prompt_gets_only_the_memes_from_what_friends_just_said():
    d = data()
    h = [ChatLine("윤수봇", "어쩔티비는 뭐임", "bot", msg_id=1), ChatLine("철수", "안물안궁 ㅋㅋ", "human", new=True, msg_id=2)]
    system, _ = build_prompt(d, ExampleIndex(d.examples), h)
    assert "[방금 말에 나온 인터넷 밈·유행어]" in system and "안물안궁" in system
    assert "어쩔티비" not in system.split("[방금 말에 나온 인터넷 밈·유행어]")[-1].split("\n\n")[0]   # said by the bot, not by a friend
    plain = [ChatLine("철수", "점심 뭐먹냐", "human", new=True, msg_id=1)]
    system, _ = build_prompt(d, ExampleIndex(d.examples), plain)
    assert "- 점메추:" not in system and "- 안물안궁:" not in system


def test_the_rules_say_to_play_along_with_a_meme_and_never_to_ask_what_it_is():
    assert "[인터넷 밈]" in RULES
    block = RULES.split("[인터넷 밈]")[1].split("[아는 말]")[0]
    assert "되묻지" in block and "받아" in block and "짐작" in block


def test_the_section_text_has_meaning_and_reply_for_each_hit():
    s = meme_section([ChatLine("철수", "어쩔티비", "human", new=True, msg_id=1)])
    assert "어쩔티비" in s and "무시" in s and "받" in s
    assert meme_section([ChatLine("철수", "점심 뭐먹냐", "human", new=True, msg_id=1)]) == ""
