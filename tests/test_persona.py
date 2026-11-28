import json
from pathlib import Path

from bot.persona import ChatLine, ExampleIndex, PersonaData, build_prompt


def ex(ctx: str, reply: str, gifs=None) -> dict:
    return {"context": [{"author": "철수", "text": ctx, "is_target": False}], "reply": [reply], "gifs": gifs or [], "source": "kakao"}


def data(gif_enabled=True) -> PersonaData:
    return PersonaData(
        style_guide="STYLE_GUIDE_TEXT",
        examples=[ex("게임 ㄱ?", "ㄴ"), ex("점심 뭐먹냐", "라면")],
        short_replies=["ㅇㅇ", "흠."],
        farewells=["자러감 ㅂㅂ"],
        gifs={"https://tenor.com/view/duck-1": {"url": "https://tenor.com/view/duck-1", "slug": "duck", "contexts": ["점심 뭐먹냐"]}},
        settings={"gif_enabled": gif_enabled, "gif_probability": 0.15, "emoji_enabled": True},
    )


def test_search_prefers_overlap():
    idx = ExampleIndex(data().examples)
    assert idx.search("점심 뭐 먹지", k=1)[0]["reply"] == ["라면"]


def test_search_empty_query_returns_list():
    assert isinstance(ExampleIndex(data().examples).search("", k=3), list)


def test_prompt_marks_bot_and_real_target():
    d = data()
    hist = [ChatLine("철수", "하이 윤수", "human"), ChatLine("윤수봇", "왜 날 부름", "bot"), ChatLine("우윤수", "가짜 꺼져", "real_target")]
    system, prompt = build_prompt(d, ExampleIndex(d.examples), hist)
    assert "STYLE_GUIDE_TEXT" in system
    assert "윤수봇(너): 왜 날 부름" in prompt
    assert "진짜윤수: 가짜 꺼져" in prompt
    assert "철수: 하이 윤수" in prompt


def test_prompt_includes_examples():
    d = data()
    system, _ = build_prompt(d, ExampleIndex(d.examples), [ChatLine("철수", "점심 뭐먹냐", "human")])
    assert "윤수: 라면" in system


def test_prompt_omits_gifs_when_disabled():
    d = data(gif_enabled=False)
    system, _ = build_prompt(d, ExampleIndex(d.examples), [ChatLine("철수", "점심", "human")])
    assert "tenor.com" not in system


def test_prompt_lists_gifs_when_enabled():
    d = data()
    system, _ = build_prompt(d, ExampleIndex(d.examples), [ChatLine("철수", "점심", "human")])
    assert "https://tenor.com/view/duck-1" in system


def test_farewell_prompt_uses_farewells():
    d = data()
    system, _ = build_prompt(d, ExampleIndex(d.examples), [ChatLine("철수", "ㅋㅋ", "human")], farewell=True)
    assert "자러감 ㅂㅂ" in system


def test_load_reads_files(tmp_path: Path):
    (tmp_path / "style_guide.md").write_text("SG", encoding="utf-8")
    (tmp_path / "examples.jsonl").write_text(json.dumps(ex("a", "b"), ensure_ascii=False) + "\n", encoding="utf-8")
    (tmp_path / "short_replies.json").write_text('["ㅇㅇ"]', encoding="utf-8")
    (tmp_path / "farewells.json").write_text('["ㅂㅂ"]', encoding="utf-8")
    (tmp_path / "gifs.jsonl").write_text('{"url": "u", "slug": "s", "contexts": []}\n', encoding="utf-8")
    (tmp_path / "settings.json").write_text('{"gif_enabled": false, "gif_probability": 0.1, "emoji_enabled": true}', encoding="utf-8")
    d = PersonaData.load(tmp_path)
    assert d.style_guide == "SG" and len(d.examples) == 1 and d.gifs["u"]["slug"] == "s" and d.settings["gif_enabled"] is False


def test_prompt_marks_new_messages():
    d = data()
    hist = [ChatLine("철수", "옛날 말", "human"), ChatLine("민호", "뭐함", "human", new=True)]
    _, prompt = build_prompt(d, ExampleIndex(d.examples), hist)
    assert "▶ 민호: 뭐함" in prompt
    assert "▶ 철수" not in prompt


def test_prompt_explains_invocation():
    d = data()
    hist = [ChatLine("민호", "하이 엄윤수", "human", new=True)]
    _, prompt = build_prompt(d, ExampleIndex(d.examples), hist)
    assert "너를 불렀다" in prompt


def test_prompt_forbids_repeating_itself():
    d = data()
    hist = [ChatLine("윤수봇", "ㅇㅇ 뭐함?", "bot"), ChatLine("민호", "뭐함", "human", new=True)]
    system, prompt = build_prompt(d, ExampleIndex(d.examples), hist)
    assert "반복" in system


def test_retrieval_ignores_invocation_prefix():
    from bot.persona import retrieval_query
    hist = [ChatLine("민호", "하이 엄윤수 점심 뭐먹냐", "human", new=True)]
    assert retrieval_query(hist) == "점심 뭐먹냐"


def test_system_anchors_terse_style():
    d = data()
    system, _ = build_prompt(d, ExampleIndex(d.examples), [ChatLine("민호", "뭐함", "human", new=True)])
    assert "[대화 잇기]" in system and "영혼 없는 질문" in system  # carry the thread, no hollow questions
    assert "한 줄" in system             # mostly a single message
    assert "흠." in system and "ㅇㅇ" in system  # real short replies listed as an anchor


def test_prompt_says_nicknames_are_its_own_name():
    d = data()
    system, _ = build_prompt(d, ExampleIndex(d.examples), [ChatLine("민호", "하이 엄윤수", "human", new=True)])
    assert "엄윤수" in system and "네 이름" in system


def test_prompt_separates_current_conversation():
    d = data()
    hist = [ChatLine("윤수봇", "자러감 ㅃㅃ", "bot"),
            ChatLine("민호", "하이 엄윤수", "human", new=True, session_start=True)]
    _, prompt = build_prompt(d, ExampleIndex(d.examples), hist)
    before, after = prompt.split("--- 여기서부터 지금 대화 ---")
    assert "자러감 ㅃㅃ" in before and "하이 엄윤수" in after


def test_prompt_lists_disliked_replies():
    d = data()
    d.disliked = ["ㅇㅇ 뭐함 너는?"]
    system, _ = build_prompt(d, ExampleIndex(d.examples), [ChatLine("민호", "뭐함", "human", new=True)])
    assert "ㅇㅇ 뭐함 너는?" in system and "하지 마" in system


def test_prompt_has_humor_rules_and_no_copyable_stock_lines():
    d = data()
    system, _ = build_prompt(d, ExampleIndex(d.examples), [ChatLine("민호", "뭐해", "human", new=True)])
    assert "[드립을 받으면]" in system
    for stock in ("숨쉼", "또 짐?", "니가 꺼져"):
        assert stock not in system   # the bot copied these verbatim every time


def test_prompt_samples_varied_real_lines():
    import random as _r
    d = data()
    d.examples = [{"context": [], "reply": [f"진짜윤수대사{i}번"], "gifs": [], "source": "kakao"} for i in range(200)]
    s1, _ = build_prompt(d, ExampleIndex(d.examples), [ChatLine("민호", "뭐해", "human", new=True)], rng=_r.Random(1))
    s2, _ = build_prompt(d, ExampleIndex(d.examples), [ChatLine("민호", "뭐해", "human", new=True)], rng=_r.Random(2))
    assert "[윤수가 실제로 한 말 아무거나]" in s1
    assert s1 != s2   # different random sample each call -> variety


def test_prompt_knows_game_slang():
    d = data()
    system, _ = build_prompt(d, ExampleIndex(d.examples), [ChatLine("민호", "이리 ㄱ?", "human", new=True)])
    assert "이리" in system and "이터널 리턴" in system
    assert "워프" in system and "워프레임" in system
    assert "옵치" in system and "오버워치" in system


def test_farewell_prompt_when_dismissed():
    d = data()
    _, prompt = build_prompt(d, ExampleIndex(d.examples), [ChatLine("민호", "이제 꺼져", "human", new=True)], farewell=True)
    assert "나가라고" in prompt and "꺼져" in prompt


def test_farewell_prompt_for_a_polite_order_to_leave():
    d = data()
    _, prompt = build_prompt(d, ExampleIndex(d.examples), [ChatLine("민호", "윤수씨 잠깐 나가있어", "human", new=True)], farewell=True)
    assert "나가라고" in prompt                                  # recognised as being sent away
    _, prompt = build_prompt(d, ExampleIndex(d.examples), [ChatLine("민호", "잠깐 나가있어", "human", new=True, to_bot=True)], farewell=True)
    assert "나가라고" in prompt                                  # a reply to the bot counts as said to it
    _, prompt = build_prompt(d, ExampleIndex(d.examples), [ChatLine("민호", "잠깐 나가있어", "human", new=True)], farewell=True)
    assert "나가라고" not in prompt                              # between friends it does not


def test_rules_require_coherent_comebacks():
    d = data()
    system, _ = build_prompt(d, ExampleIndex(d.examples), [ChatLine("민호", "느금마", "human", new=True)])
    assert "직접 반응" in system and "패드립" in system


def test_no_concrete_comeback_line_to_copy():
    d = data()
    system, _ = build_prompt(d, ExampleIndex(d.examples), [ChatLine("민호", "느금마", "human", new=True)])
    assert "거울" not in system


def test_learned_examples_rank_above_equal_old_ones():
    old = {"context": [{"author": "a", "text": "치킨 시킬까", "is_target": False}], "reply": ["옛날답"], "gifs": [], "source": "kakao"}
    new = {"context": [{"author": "a", "text": "치킨 시킬까", "is_target": False}], "reply": ["좋아요받은답"], "gifs": [], "source": "liked"}
    idx = ExampleIndex([old, new])
    assert idx.search("치킨 시킬까", k=1)[0]["reply"] == ["좋아요받은답"]


def test_prompt_shows_recent_liked_replies():
    d = data()
    d.examples = d.examples + [
        {"context": [{"author": "민호", "text": "느금마", "is_target": False}], "reply": ["반응좋았던답"], "gifs": [], "source": "liked"}]
    system, _ = build_prompt(d, ExampleIndex(d.examples), [ChatLine("민호", "뭐해", "human", new=True)])
    assert "[친구들이 웃겼다고 한 네 답]" in system and "반응좋았던답" in system


def test_load_keeps_only_his_frequent_gifs(tmp_path):
    import json as _j
    (tmp_path / "style_guide.md").write_text("SG", encoding="utf-8")
    (tmp_path / "examples.jsonl").write_text("", encoding="utf-8")
    gifs = [{"url": f"u{i}", "slug": "s", "contexts": [], "count": c} for i, c in enumerate([151, 15, 2, 1, 1])]
    (tmp_path / "gifs.jsonl").write_text("\n".join(_j.dumps(g) for g in gifs), encoding="utf-8")
    (tmp_path / "emojis.json").write_text('[{"emoji": "🦆", "count": 742}]', encoding="utf-8")
    d = PersonaData.load(tmp_path)
    assert set(d.gifs) - {g for g in d.gifs if "klipy" in g} == {"u0", "u1", "u2"}   # + hand-picked ones
    assert d.emojis == [{"emoji": "🦆", "count": 742}]
    assert d.settings["reaction_enabled"] is True   # defaults merged


def test_prompt_lists_only_his_emojis_or_forbids_them():
    d = data()
    d.emojis = [{"emoji": "🦆", "count": 742}, {"emoji": "💀", "count": 87}]
    system, _ = build_prompt(d, ExampleIndex(d.examples), [ChatLine("민호", "뭐해", "human", new=True)])
    assert "[윤수가 자주 쓰는 이모지]" in system and "💀" in system
    d.settings["emoji_enabled"] = False
    system, _ = build_prompt(d, ExampleIndex(d.examples), [ChatLine("민호", "뭐해", "human", new=True)])
    assert "이모지는 쓰지 마라" in system


def test_render_numbers_addressing_and_images():
    d = data()
    hist = [ChatLine("최욱진", "이터리 ㄱㄱ", "human", new=True, msg_id=11, to_bot=True, images=["https://x/a.png"])]
    _, prompt = build_prompt(d, ExampleIndex(d.examples), hist)
    assert "▶ 최욱진 →너: 이터리 ㄱㄱ [이미지 1장] (#1)" in prompt


def test_prompt_includes_people_roster():
    from bot.people import People, Person
    d = data()
    d.people = People([Person(1, "최욱진", "미친련", "욕 많음")])
    system, _ = build_prompt(d, ExampleIndex(d.examples), [ChatLine("최욱진", "ㅎㅇ", "human", new=True)])
    assert "[사람들]" in system and "최욱진: 미친련 / 욕 많음" in system


def test_prompt_lists_facts_friends_taught():
    d = data()
    d.facts = ["시렌 = 이터널 리턴 실험체"]
    system, _ = build_prompt(d, ExampleIndex(d.examples), [ChatLine("민호", "뭐해", "human", new=True)])
    assert "[친구들이 알려준 사실]" in system and "시렌 = 이터널 리턴 실험체" in system


def test_overused_words_from_recent_bot_lines():
    from bot.persona import overused_words
    hist = [ChatLine("윤수봇", t, "bot") for t in [
        "숫자 세는 것도 못하냐", "병신 열 번 치고 숫자 못 세는 놈", "숫자부터 다시 세셈", "니 손가락 펴셈",
    ]] + [ChatLine("최욱진", "숫자 숫자 숫자", "human", new=True)]
    words = overused_words(hist)
    assert "숫자" in words          # 3 of the bot's recent lines
    assert "손가락" not in words    # only once


def test_prompt_warns_about_overused_words():
    d = data()
    hist = [ChatLine("윤수봇", t, "bot") for t in ["숫자 세봐", "숫자 못 셈", "숫자 또"]] + [ChatLine("최욱진", "ㅗ", "human", new=True)]
    _, prompt = build_prompt(d, ExampleIndex(d.examples), hist)
    assert "이미 우려먹은 말" in prompt and "숫자" in prompt


def _load_dir(tmp_path):
    (tmp_path / "style_guide.md").write_text("SG", encoding="utf-8")
    (tmp_path / "examples.jsonl").write_text("", encoding="utf-8")
    (tmp_path / "gifs.jsonl").write_text("", encoding="utf-8")
    return PersonaData.load(tmp_path)


def test_curated_klipy_gif_is_always_available(tmp_path):
    d = _load_dir(tmp_path)
    g = d.gifs["https://klipy.com/gifs/emoji-emoji-disintegrating"]
    assert g["when"] and "disintegrating" in g["slug"]


def test_gif_list_in_prompt_tells_when_to_use_each():
    d = data()
    d.gifs["g2"] = {"url": "g2", "slug": "emoji disintegrating", "contexts": [], "when": "사라지고 싶을 때"}
    system, _ = build_prompt(d, ExampleIndex(d.examples), [ChatLine("철수", "아 사라지고 싶다", "human", new=True)])
    assert "g2 (emoji disintegrating) — 쓰는 상황: 사라지고 싶을 때" in system
    assert "duck) — 쓰는 상황: 점심 뭐먹냐" in system      # old data: what was being said when he sent it


def test_emoji_list_has_meaning_hints():
    d = data()
    d.emojis = [{"emoji": "💀", "count": 10}, {"emoji": "🦆", "count": 50}, {"emoji": "🥴", "count": 3}]
    system, _ = build_prompt(d, ExampleIndex(d.examples), [ChatLine("철수", "ㅋㅋ", "human", new=True)])
    assert "💀(" in system and "🥴" in system


def test_prompt_nudges_to_keep_going_when_conversation_is_flowing():
    d = data()
    hist = [ChatLine("철수", "하이 윤수", "human", author_id=1),
            ChatLine("윤수봇", "왜", "bot", reply_to_author_id=1),
            ChatLine("철수", "심심해서", "human", new=True, author_id=1)]
    _, prompt = build_prompt(d, ExampleIndex(d.examples), hist)
    assert "이어지는 대화" in prompt
    cold = [ChatLine("철수", "점심 뭐 먹냐", "human", new=True)]
    _, prompt = build_prompt(d, ExampleIndex(d.examples), cold)
    assert "이어지는 대화" not in prompt


def test_reply_context_identifies_the_webhook_message():
    d = data()
    history = [ChatLine("민호", "저건 뭐야?", "human", new=True, quoted_context="고양이 알림: 웨에에옹")]
    _, prompt = build_prompt(d, ExampleIndex(d.examples), history)
    assert "답글 원본: 고양이 알림: 웨에에옹" in prompt


def test_flowed_replies_get_a_smaller_boost_and_show_up_in_the_prompt():
    d = data()
    d.examples += [dict(ex("이거 어케함", "잘 이어진 답"), source="flowed")]
    system, _ = build_prompt(d, ExampleIndex(d.examples), [ChatLine("철수", "점심 뭐먹냐", "human", new=True)])
    assert "[대화가 잘 이어졌던 네 답]" in system and "잘 이어진 답" in system
    idx = ExampleIndex([ex("점심 뭐먹냐", "일반"), dict(ex("점심 뭐먹냐", "이어진"), source="flowed"),
                        dict(ex("점심 뭐먹냐", "좋아요받음"), source="liked")])
    assert [e["reply"][0] for e in idx.search("점심 뭐먹냐", k=3)] == ["좋아요받음", "이어진", "일반"]


def test_friend_conversations_are_shown_as_reference_not_as_yunsoo_examples():
    d = data()
    d.friend_chats = [[{"author": "철수", "text": "오늘 이리 ㄱ?"}, {"author": "영희", "text": "ㄱㄱ 몇시"}],
                      [{"author": "철수", "text": "점심 뭐먹냐"}, {"author": "영희", "text": "라면 먹자 ㅋㅋ"}]]
    system, _ = build_prompt(d, ExampleIndex(d.examples), [ChatLine("철수", "점심 뭐먹냐", "human", new=True)])
    assert "[친구들끼리 실제로 주고받는 대화]" in system and "영희: 라면 먹자 ㅋㅋ" in system
    assert "윤수로서만" in system                       # the model is told these are not 윤수's lines
    assert system.index("라면 먹자") < system.index("ㄱㄱ 몇시") if "ㄱㄱ 몇시" in system else True   # the similar one first


def test_curated_good_examples_are_in_the_cached_part_and_unprompted_may_ambush():
    import random
    from bot.llm import CACHE_BREAK
    from bot.persona import ChatLine, ExampleIndex, build_prompt, curated_examples_section
    sec = curated_examples_section()
    assert "내가 너면 넌 이렇게 말 안 함" in sec and "구글에 치면 1초임" in sec
    d = data()
    system, ask = build_prompt(d, ExampleIndex(d.examples), [ChatLine("철수", "ㅋㅋ", "human")],
                               rng=random.Random(1), unprompted=True)
    static = system.split(CACHE_BREAK)[0]
    assert "[잘 받아친 예시" in static
    assert "기습" in ask


def test_prompt_says_stats_lookup_is_off_only_when_it_is():
    hist = [ChatLine("철수", "롤 전적 보여줘", "human")]
    off = data()
    off.settings["stats_enabled"] = False
    assert "전적 검색 꺼짐" in build_prompt(off, ExampleIndex(off.examples), hist)[0]
    on = data()
    assert "전적 검색 꺼짐" not in build_prompt(on, ExampleIndex(on.examples), hist)[0]
