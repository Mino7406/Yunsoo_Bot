from bot.ime import ImeFixer, compose_2set, qwerty_to_jamo

LINES = ["흠", "윤수", "하이 윤수", "사랑해", "점심 뭐먹냐", "뭐함", "흠 뭐함"] * 30


def fixer():
    return ImeFixer(LINES)


def test_keyboard_positions_compose_into_real_syllables():
    assert compose_2set(qwerty_to_jamo("gma")) == "흠"
    assert compose_2set(qwerty_to_jamo("dbstn")) == "윤수"
    assert compose_2set(qwerty_to_jamo("gkdl")) == "하이"
    assert compose_2set(qwerty_to_jamo("tkfkdgo")) == "사랑해"       # a final consonant moves on in front of the next vowel


def test_things_that_do_not_compose_are_not_korean():
    for word in ("ok", "lol", "hi", "think", "gg"):
        assert compose_2set(qwerty_to_jamo(word)) is None


def test_fixes_a_mistyped_word_inside_a_message():
    f = fixer()
    assert f.fix("gma") == "흠"
    assert f.fix("gma?") == "흠?"
    assert f.fix("gkdl dbstn") == "하이 윤수"
    assert f.fix("dbstn 점심 뭐먹냐") == "윤수 점심 뭐먹냐"
    assert f.fix("GMA") == "GMA" and f.fix("Gma") == "Gma"           # caps and Capitalized words are names/English


def test_leaves_real_english_links_emojis_and_mentions_alone():
    f = fixer()
    for text in ("ok", "lol go gg", "go", "nice play", "https://gma.com/dbstn", "<:gma:123456>", ":gma:", "<@123>", "wow",
                 "점심 뭐먹냐", "", "i think so"):
        assert f.fix(text) == text


def test_a_result_the_chat_never_writes_is_probably_just_english():
    assert fixer().fix("rkr") == "rkr"                       # composes to 각, which this chat never writes
    assert ImeFixer(LINES + ["각"] * 30).fix("rkr") == "각"   # ...unless it really does


def test_odd_syllable_pairs_are_rejected_even_when_each_syllable_is_common():
    corpus = ["묘 뭄 묘 뭄"] * 30                            # both syllables common, but never next to each other
    assert ImeFixer(corpus).fix("tkagk") == "tkagk"


def test_built_from_the_example_corpus():
    ex = [{"context": [{"author": "a", "text": "흠 뭐함"}], "reply": ["흠", "윤수 ㅋㅋ"]}] * 30
    f = ImeFixer.from_examples(ex)
    assert f.fix("gma") == "흠" and f.fix("dbstn") == "윤수"
