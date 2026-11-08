import json
from pathlib import Path

from persona.build import build


def write_kakao(path: Path, pairs: list[tuple[str, str]]) -> Path:
    out = ["방 님과 카카오톡 대화", ""]
    for i, (ctx, reply) in enumerate(pairs):
        day = 1 + i // 20
        out.append(f"--------------- 2021년 1월 {day}일 금요일 ---------------")
        out.append(f"[철수] [10:{i % 60:02d}] {ctx}")
        out.append(f"[우윤수] [10:{i % 60:02d}] {reply}")
    path.write_text("\n".join(out) + "\n", encoding="utf-8")
    return path


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l]


def test_holdout_disjoint_and_newest(tmp_path):
    kakao = write_kakao(tmp_path / "k.txt", [(f"q{i}", f"r{i}") for i in range(100)])
    counts = build(kakao, [], tmp_path / "out")
    ex = read_jsonl(tmp_path / "out" / "examples.jsonl")
    ho = read_jsonl(tmp_path / "out" / "holdout.jsonl")
    assert counts["holdout"] == len(ho) == 20
    assert {h["reply"][0] for h in ho} == {f"r{i}" for i in range(80, 100)}
    assert not {e["reply"][0] for e in ex} & {h["reply"][0] for h in ho}


def test_blocklist_drops_turn(tmp_path):
    kakao = write_kakao(tmp_path / "k.txt", [("니그로 ㅋㅋ", "흠.")] + [("f", "g")] * 4 + [("밥", "ㅇㅇ")])
    build(kakao, [], tmp_path / "out")
    all_rows = read_jsonl(tmp_path / "out" / "examples.jsonl") + read_jsonl(tmp_path / "out" / "holdout.jsonl")
    assert all("니그로" not in c["text"] for r in all_rows for c in r["context"])
    assert any(r["reply"] == ["ㅇㅇ"] for r in all_rows)


def test_profanity_kept(tmp_path):
    kakao = write_kakao(tmp_path / "k.txt", [("야", "꺼져 시발")] * 3)
    build(kakao, [], tmp_path / "out")
    rows = read_jsonl(tmp_path / "out" / "examples.jsonl") + read_jsonl(tmp_path / "out" / "holdout.jsonl")
    assert len(rows) == 3


def test_settings_not_overwritten(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    (out / "settings.json").write_text('{"gif_enabled": true, "gif_probability": 0.5, "emoji_enabled": true}', encoding="utf-8")
    kakao = write_kakao(tmp_path / "k.txt", [("a", "b")])
    build(kakao, [], out)
    assert json.loads((out / "settings.json").read_text(encoding="utf-8"))["gif_probability"] == 0.5
    assert (out / "style_guide.md").exists()


def test_default_settings(tmp_path):
    build(write_kakao(tmp_path / "k.txt", [("a", "b")]), [], tmp_path / "out")
    s = json.loads((tmp_path / "out" / "settings.json").read_text(encoding="utf-8"))
    assert s == {"gif_enabled": True, "gif_probability": 0.15, "emoji_enabled": True}


def test_gifs_slug(tmp_path):
    d = tmp_path / "d.jsonl"
    d.write_text(json.dumps({"time": "2021-01-01T10:00:00+00:00", "context": [{"author": "철수", "is_target": False, "text": "화났냐"}],
                             "text": "https://tenor.com/view/angry-duck-quack-12345"}, ensure_ascii=False) + "\n", encoding="utf-8")
    build(None, [d], tmp_path / "out")
    gifs = read_jsonl(tmp_path / "out" / "gifs.jsonl")
    assert gifs == [{"url": "https://tenor.com/view/angry-duck-quack-12345", "slug": "angry duck quack", "contexts": ["화났냐"], "count": 1}]


def test_short_replies_and_farewells(tmp_path):
    pairs = [("q", "ㅇㅇ")] * 12 + [("q", "엄준")] * 10 + [("q", "드문말")] * 2 + [("q", "자러감 ㅂㅂ")]
    build(write_kakao(tmp_path / "k.txt", pairs), [], tmp_path / "out")
    short = json.loads((tmp_path / "out" / "short_replies.json").read_text(encoding="utf-8"))
    bye = json.loads((tmp_path / "out" / "farewells.json").read_text(encoding="utf-8"))
    assert short[:2] == ["ㅇㅇ", "엄준"] and "드문말" not in short
    assert "자러감 ㅂㅂ" in bye


def test_gifs_slug_url_decoded():
    from persona.build import _slug
    assert _slug("https://tenor.com/view/%EC%97%84%EC%A4%80%EC%8B%9D-umjunsik-gif-2575") == "엄준식 umjunsik gif"


def _discord(path, texts):
    rows = [{"time": f"2021-01-{1 + i // 24:02d}T{i % 24:02d}:00:00+00:00", "context": [{"author": "a", "is_target": False, "text": "q"}], "text": t}
            for i, t in enumerate(texts)]
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
    return path


def test_gifs_have_use_counts(tmp_path):
    d = _discord(tmp_path / "d.jsonl", ["https://tenor.com/view/oiia-cat-1"] * 3 + ["https://tenor.com/view/once-2"])
    build(None, [d], tmp_path / "out")
    gifs = {g["url"]: g["count"] for g in read_jsonl(tmp_path / "out" / "gifs.jsonl")}
    assert gifs == {"https://tenor.com/view/oiia-cat-1": 3, "https://tenor.com/view/once-2": 1}


def test_emojis_json_lists_his_frequent_emojis(tmp_path):
    texts = ["🦆"] * 20 + ["ㅋㅋ 💀"] * 16 + ["😊"] * 2 + ["<:stopass:862308255850168340>"] * 45 + ["<:rare:1>"] * 3
    build(None, [_discord(tmp_path / "d.jsonl", texts)], tmp_path / "out")
    emojis = json.loads((tmp_path / "out" / "emojis.json").read_text(encoding="utf-8"))
    names = [e["emoji"] for e in emojis]
    assert names[:3] == ["<:stopass:862308255850168340>", "🦆", "💀"]
    assert "😊" not in names and "<:rare:1>" not in names
