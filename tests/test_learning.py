import json
from pathlib import Path

from bot.learning import LearnedStore
from bot.persona import ExampleIndex, PersonaData

CTX = [{"author": "민호", "text": "치킨 시킬까", "is_target": False}]


def test_add_writes_file_and_is_searchable(tmp_path: Path):
    idx = ExampleIndex([])
    store = LearnedStore(tmp_path / "learned.jsonl", idx, blocklist=["니그로"])
    assert store.add(CTX, "느1금마 치킨")
    rows = [json.loads(l) for l in (tmp_path / "learned.jsonl").read_text(encoding="utf-8").splitlines()]
    assert rows == [{"context": CTX, "reply": ["느1금마 치킨"], "gifs": [], "source": "live"}]
    assert idx.search("치킨 시킬까", k=1)[0]["reply"] == ["느1금마 치킨"]


def test_blocklisted_turn_not_learned(tmp_path: Path):
    store = LearnedStore(tmp_path / "learned.jsonl", ExampleIndex([]), blocklist=["니그로"])
    assert not store.add([{"author": "a", "text": "니그로", "is_target": False}], "흠.")
    assert not (tmp_path / "learned.jsonl").exists()


def test_tenor_link_becomes_gif_and_markers_dropped(tmp_path: Path):
    store = LearnedStore(tmp_path / "learned.jsonl", ExampleIndex([]), blocklist=[])
    assert store.add(CTX, "https://tenor.com/view/duck-1")
    row = json.loads((tmp_path / "learned.jsonl").read_text(encoding="utf-8"))
    assert row["reply"] == [] and row["gifs"] == ["https://tenor.com/view/duck-1"]
    assert not store.add(CTX, "[사진/파일]")  # nothing learnable


def test_persona_load_includes_learned(tmp_path: Path):
    (tmp_path / "style_guide.md").write_text("SG", encoding="utf-8")
    (tmp_path / "examples.jsonl").write_text('{"context": [], "reply": ["a"], "gifs": [], "source": "kakao"}\n', encoding="utf-8")
    (tmp_path / "learned.jsonl").write_text('{"context": [], "reply": ["b"], "gifs": [], "source": "live"}\n', encoding="utf-8")
    d = PersonaData.load(tmp_path)
    assert [e["reply"] for e in d.examples] == [["a"], ["b"]]


def test_liked_bot_reply_saved_with_source(tmp_path: Path):
    idx = ExampleIndex([])
    store = LearnedStore(tmp_path / "learned.jsonl", idx, blocklist=[])
    assert store.add(CTX, "치킨은 느1금마가 사줌", source="liked")
    row = json.loads((tmp_path / "learned.jsonl").read_text(encoding="utf-8"))
    assert row["source"] == "liked"


def test_dislike_saved_and_loaded(tmp_path: Path):
    store = LearnedStore(tmp_path / "learned.jsonl", ExampleIndex([]), blocklist=[],
                         disliked_path=tmp_path / "disliked.json")
    store.dislike("ㅇㅇ 뭐함 너는?")
    store.dislike("ㅇㅇ 뭐함 너는?")  # no duplicates
    assert json.loads((tmp_path / "disliked.json").read_text(encoding="utf-8")) == ["ㅇㅇ 뭐함 너는?"]
    assert store.disliked == ["ㅇㅇ 뭐함 너는?"]


def test_reaction_kind():
    from bot.learning import reaction_kind
    assert reaction_kind("👍") == "like" and reaction_kind("🦆") == "like" and reaction_kind("😂") == "like"
    assert reaction_kind("👎") == "dislike"
    assert reaction_kind("❤️") is None


def test_facts_saved_deduped_and_capped(tmp_path: Path):
    from bot.learning import FactStore
    fs = FactStore(tmp_path / "facts.json", max_facts=3)
    fs.add("시렌 = 이터널 리턴 실험체")
    fs.add("시렌 = 이터널 리턴 실험체")
    for i in range(4):
        fs.add(f"사실{i}")
    assert fs.facts == ["사실1", "사실2", "사실3"]
    assert json.loads((tmp_path / "facts.json").read_text(encoding="utf-8")) == fs.facts
    assert FactStore(tmp_path / "facts.json").facts == fs.facts


def test_store_accepts_several_reply_lines_at_once(tmp_path: Path):
    store = LearnedStore(tmp_path / "learned.jsonl", ExampleIndex([]), [])
    assert store.add(CTX, ["아 그거임", "ㅇㅇ 맞음"], "flowed")
    row = json.loads((tmp_path / "learned.jsonl").read_text(encoding="utf-8").splitlines()[0])
    assert row["reply"] == ["아 그거임", "ㅇㅇ 맞음"] and row["source"] == "flowed"
    assert not store.add(CTX, ["", "   "], "flowed")
