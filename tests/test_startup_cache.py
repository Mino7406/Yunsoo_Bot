import json
import pickle
from collections import Counter

from bot.ime import ImeFixer
from bot.persona import ChatLine, ExampleIndex, PersonaData, build_prompt, interjection_turn, is_interjection


def ex(ctx, reply):
    return {"context": [{"author": "철수", "text": ctx, "is_target": False}], "reply": [reply], "gifs": [], "source": "kakao"}


BASE = [ex("점심 뭐먹냐", "라면"), ex("게임 ㄱ?", "ㄴ"), ex("오늘 날씨 좋네", "ㅇㅇ")]


def test_the_index_is_built_once_then_loaded_from_disk(tmp_path):
    cache = tmp_path / "idx.pkl"
    first = ExampleIndex.cached(list(BASE), len(BASE), cache, "sig1")
    assert cache.exists() and first.search("점심 뭐먹냐", k=1)[0]["reply"] == ["라면"]
    second = ExampleIndex.cached(list(BASE), len(BASE), cache, "sig1")
    assert second.search("점심 뭐먹냐", k=1)[0]["reply"] == ["라면"]
    assert second._postings == first._postings and second._sizes == first._sizes


def test_a_changed_signature_or_a_damaged_cache_rebuilds(tmp_path):
    cache = tmp_path / "idx.pkl"
    ExampleIndex.cached(list(BASE), len(BASE), cache, "old")
    bigger = BASE + [ex("치킨 시킬까", "ㄱㄱ")]
    idx = ExampleIndex.cached(list(bigger), len(bigger), cache, "new")
    assert idx.search("치킨 시킬까", k=1)[0]["reply"] == ["ㄱㄱ"]
    cache.write_bytes(b"not a pickle")
    again = ExampleIndex.cached(list(bigger), len(bigger), cache, "new")
    assert again.search("치킨 시킬까", k=1)[0]["reply"] == ["ㄱㄱ"]


def test_learned_examples_are_added_on_top_of_the_cached_base(tmp_path):
    cache = tmp_path / "idx.pkl"
    ExampleIndex.cached(list(BASE), len(BASE), cache, "s")                       # cache holds the base only
    learned = ex("치킨 시킬까", "학습된 답")
    idx = ExampleIndex.cached(BASE + [learned], len(BASE), cache, "s")
    assert idx.search("치킨 시킬까", k=1)[0]["reply"] == ["학습된 답"]
    assert len(idx._examples) == len(BASE) + 1


def test_the_typo_fixer_is_cached_too(tmp_path):
    cache = tmp_path / "ime.pkl"
    corpus = [ex("흠 뭐함", "흠"), ex("윤수 하이", "윤수")] * 30
    a = ImeFixer.cached(corpus, cache, "s")
    b = ImeFixer.cached([], cache, "s")                                           # nothing to rebuild from: it must come from disk
    assert a.fix("gma") == b.fix("gma") == "흠"
    cache.write_bytes(b"junk")
    assert ImeFixer.cached(corpus, cache, "s").fix("dbstn") == "윤수"


def test_persona_data_knows_how_many_examples_are_the_base_ones(tmp_path):
    (tmp_path / "style_guide.md").write_text("SG", encoding="utf-8")
    (tmp_path / "examples.jsonl").write_text("\n".join(json.dumps(e, ensure_ascii=False) for e in BASE), encoding="utf-8")
    (tmp_path / "learned.jsonl").write_text(json.dumps(ex("치킨", "ㄱㄱ"), ensure_ascii=False), encoding="utf-8")
    d = PersonaData.load(tmp_path)
    assert d.n_base_examples == 3 and len(d.examples) == 4


# --- interjections and "what is that picture" -----------------------------------------------------------------------
def test_interjections():
    for t in ("아.", "헉", "오", "와", "헐", "엥", "대박", "ㄷㄷ", "우와!", "아오", "흠"):
        assert is_interjection(t), t
    for t in ("아 맞다", "오늘 뭐함", "ㅇㅇ", "ㅋㅋ", "헉 진짜?", ""):
        assert not is_interjection(t), t


def hist(text):
    return [ChatLine("철수", "하이 윤수", "human", msg_id=1), ChatLine("윤수봇", "왜", "bot", msg_id=2),
            ChatLine("철수", text, "human", new=True, msg_id=3)]


def test_an_interjection_turn_tells_the_model_not_to_ask_what_it_means():
    from tests.test_persona import data
    d = data()
    assert interjection_turn(hist("헉"))
    _, prompt = build_prompt(d, ExampleIndex(d.examples), hist("헉"))
    assert "뜻을 되묻지" in prompt and "ㅋㅋ" in prompt
    assert not interjection_turn(hist("헉 그거 진짜임?"))
