"""Turn raw sources into the persona data files the bot reads.

python -m persona.build --kakao <txt> --discord <jsonl ...> --out persona_data
"""
import argparse
import json
import re
import shutil
from urllib.parse import unquote
from collections import Counter
from pathlib import Path

from persona.sources import Turn, discord_turns, kakao_turns, parse_kakao

HERE = Path(__file__).parent
DEFAULT_SETTINGS = {"gif_enabled": True, "gif_probability": 0.15, "emoji_enabled": True}
FAREWELL_RE = re.compile(r"ㅂㅂ|ㅅㄱ|잘자|자러|꺼져|ㅃㅇ|간다")
_TENOR_ID_RE = re.compile(r"-?\d+$")
CUSTOM_EMOJI_RE = re.compile(r"<a?:\w+:\d+>")
UNICODE_EMOJI_RE = re.compile("[🌀-🫿☀-➿⭐⭕]")
MIN_UNICODE_USES = 15
MIN_CUSTOM_USES = 40
MAX_EMOJIS = 20


def load_blocklist(path: Path = HERE / "blocklist.txt") -> list[str]:
    words = []
    if not path.exists():  # the list is kept out of git; no file means no filter
        return words
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            words.append(line.lower())
    return words


def _blocked(turn: Turn, words: list[str]) -> bool:
    text = " ".join([l.text for l in turn.context] + turn.reply).lower()
    return any(w in text for w in words)


def _row(turn: Turn) -> dict:
    return {
        "context": [{"author": l.author, "text": l.text, "is_target": l.is_target} for l in turn.context],
        "reply": turn.reply,
        "gifs": turn.gifs,
        "source": turn.source,
    }


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    with path.open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def _slug(url: str) -> str:
    tail = unquote(url.rstrip("/").rsplit("/", 1)[-1].split("?")[0])
    return _TENOR_ID_RE.sub("", tail).replace("-", " ").strip()


def _sort_key(turn: Turn):
    t = turn.time
    return t.replace(tzinfo=None) if t is not None and t.tzinfo else t


def build(kakao: Path | None, discord: list[Path], out: Path) -> dict[str, int]:
    out.mkdir(parents=True, exist_ok=True)
    turns: list[Turn] = []
    if kakao:
        turns += kakao_turns(parse_kakao(kakao))
    for d in discord:
        turns += discord_turns(d)

    words = load_blocklist()
    turns = [t for t in turns if not _blocked(t, words)]
    turns.sort(key=_sort_key)

    n_hold = min(max(50, len(turns) * 3 // 100), len(turns) // 5)
    examples, holdout = turns[: len(turns) - n_hold], turns[len(turns) - n_hold:]
    _write_jsonl(out / "examples.jsonl", [_row(t) for t in examples])
    _write_jsonl(out / "holdout.jsonl", [_row(t) for t in holdout])

    freq = Counter(m for t in turns for m in t.reply)
    short = [m for m, c in freq.most_common() if len(m) <= 4 and c >= 10][:40]
    bye = [m for m, _ in freq.most_common() if len(m) <= 15 and FAREWELL_RE.search(m)][:40]
    (out / "short_replies.json").write_text(json.dumps(short, ensure_ascii=False), encoding="utf-8")
    (out / "farewells.json").write_text(json.dumps(bye, ensure_ascii=False), encoding="utf-8")

    gifs: dict[str, dict] = {}
    for t in turns:
        for url in t.gifs:
            g = gifs.setdefault(url, {"url": url, "slug": _slug(url), "contexts": [], "count": 0})
            g["count"] += 1
            if t.context and len(g["contexts"]) < 3:
                g["contexts"].append(t.context[-1].text)
    _write_jsonl(out / "gifs.jsonl", sorted(gifs.values(), key=lambda g: -g["count"]))

    emoji_uses: Counter[str] = Counter()
    for t in turns:
        for m in t.reply:
            emoji_uses.update(CUSTOM_EMOJI_RE.findall(m))
            emoji_uses.update(UNICODE_EMOJI_RE.findall(CUSTOM_EMOJI_RE.sub("", m)))
    emojis = [{"emoji": e, "count": c} for e, c in emoji_uses.most_common()
              if c >= (MIN_CUSTOM_USES if e.startswith("<") else MIN_UNICODE_USES)][:MAX_EMOJIS]
    (out / "emojis.json").write_text(json.dumps(emojis, ensure_ascii=False), encoding="utf-8")

    if not (out / "settings.json").exists():
        (out / "settings.json").write_text(json.dumps(DEFAULT_SETTINGS, ensure_ascii=False, indent=2), encoding="utf-8")
    if not (out / "style_guide.md").exists():
        shutil.copy(HERE / "style_guide.template.md", out / "style_guide.md")

    return {"examples": len(examples), "holdout": len(holdout), "short_replies": len(short),
            "farewells": len(bye), "gifs": len(gifs), "emojis": len(emojis)}


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--kakao", type=Path)
    p.add_argument("--discord", type=Path, nargs="*", default=[])
    p.add_argument("--out", type=Path, default=Path("persona_data"))
    a = p.parse_args()
    print(build(a.kakao, a.discord, a.out))


if __name__ == "__main__":
    main()
