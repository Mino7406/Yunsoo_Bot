"""Persona data loading, similar-example retrieval and prompt assembly."""
import heapq
import json
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

N_EXAMPLES = 8
N_GIFS = 15
_COMMON_CUTOFF = 0.05  # ignore bigrams found in more than 5% of examples (too common to tell anything)


@dataclass
class ChatLine:
    author: str
    text: str
    kind: Literal["human", "real_target", "bot"]


@dataclass
class PersonaData:
    style_guide: str
    examples: list[dict]
    short_replies: list[str]
    farewells: list[str]
    gifs: dict[str, dict] = field(default_factory=dict)
    settings: dict = field(default_factory=dict)

    @classmethod
    def load(cls, persona_dir: Path) -> "PersonaData":
        def jsonl(name: str) -> list[dict]:
            p = persona_dir / name
            if not p.exists():
                return []
            return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]

        def js(name: str, default):
            p = persona_dir / name
            return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default

        return cls(
            style_guide=(persona_dir / "style_guide.md").read_text(encoding="utf-8"),
            examples=jsonl("examples.jsonl"),
            short_replies=js("short_replies.json", ["ㅇㅇ"]) or ["ㅇㅇ"],
            farewells=js("farewells.json", ["ㅂㅂ"]) or ["ㅂㅂ"],
            gifs={g["url"]: g for g in jsonl("gifs.jsonl")},
            settings=js("settings.json", {"gif_enabled": True, "gif_probability": 0.15, "emoji_enabled": True}),
        )


def _bigrams(text: str) -> set[str]:
    s = "".join(text.split())
    return {s[i:i + 2] for i in range(len(s) - 1)}


def _example_query_text(example: dict) -> str:
    return " ".join(c["text"] for c in example["context"][-3:])


class ExampleIndex:
    def __init__(self, examples: list[dict]):
        self._examples = examples
        self._sizes: list[int] = []
        postings: dict[str, list[int]] = {}
        for i, e in enumerate(examples):
            grams = _bigrams(_example_query_text(e))
            self._sizes.append(len(grams))
            for g in grams:
                postings.setdefault(g, []).append(i)
        limit = max(50, int(len(examples) * _COMMON_CUTOFF))
        self._postings = {g: ids for g, ids in postings.items() if len(ids) <= limit}

    def search(self, query: str, k: int = N_EXAMPLES) -> list[dict]:
        q = _bigrams(query)
        hits: Counter[int] = Counter()
        for g in q:
            for i in self._postings.get(g, ()):
                hits[i] += 1
        def key(i: int):
            inter = hits[i]
            jac = inter / (len(q) + self._sizes[i] - inter or 1)
            return (jac, -len("".join(self._examples[i]["reply"])))
        best = heapq.nlargest(k, hits, key=key)
        return [self._examples[i] for i in best]


def _render_line(line: ChatLine) -> str:
    name = {"bot": "윤수봇(너)", "real_target": "진짜윤수"}.get(line.kind, line.author)
    return f"{name}: {line.text}"


def _render_example(e: dict) -> str:
    ctx = "\n".join(f"  {'윤수' if c.get('is_target') else c['author']}: {c['text']}" for c in e["context"][-4:])
    reply = "\n".join(f"  윤수: {r}" for r in e["reply"]) or "  윤수: (GIF)"
    return f"상황:\n{ctx}\n{reply}"


def _gif_candidates(data: PersonaData, query: str) -> list[dict]:
    q = _bigrams(query)
    scored = sorted(data.gifs.values(),
                    key=lambda g: -len(q & _bigrams(g["slug"] + " " + " ".join(g.get("contexts", [])))))
    return scored[:N_GIFS]


RULES = """너는 디스코드 서버 '감비아'에서 친구 우윤수처럼 말하는 봇이다. 아래 말투 설명서와 실제 대화 예시를 따라 윤수처럼 말해라.

[출력 규칙]
- JSON 하나만 출력: {"reply": true/false, "messages": ["메시지", ...], "gif": null 또는 아래 GIF 목록의 URL}
- messages는 1~3개, 각각 아주 짧게. 진짜 윤수처럼 끊어서 보낸다.
- 존댓말, 공손한 AI 말투, 긴 문단, 설명조 금지. 이모지 남발 금지 (🦆 정도는 가끔).
- 친구들끼리 너와 상관없는 대화면 reply는 false.
- 욕과 놀림은 원래 윤수처럼 그대로 해도 된다.
- 단, 인종·성별·장애 등 집단을 겨냥한 혐오 표현은 하지 않는다. 실존 인물의 주소·전화번호 같은 개인정보는 지어내지 않는다.
- gif는 정말 어울릴 때만. 목록에 없는 URL은 절대 쓰지 마라."""


def build_prompt(data: PersonaData, index: ExampleIndex, history: list[ChatLine],
                 farewell: bool = False) -> tuple[str, str]:
    query = " ".join(l.text for l in history[-3:])
    parts = [RULES, "[말투 설명서]\n" + data.style_guide.strip()]
    if data.settings.get("gif_enabled") and data.gifs and not farewell:
        gifs = "\n".join(f"- {g['url']} ({g['slug']})" for g in _gif_candidates(data, query))
        parts.append("[GIF 목록]\n" + gifs)
    examples = index.search(query)
    if examples:
        parts.append("[실제 윤수 대화 예시]\n" + "\n\n".join(_render_example(e) for e in examples))
    if farewell:
        parts.append("[윤수가 실제로 했던 작별 인사]\n" + "\n".join(f"- {f}" for f in data.farewells[:20]))
    system = "\n\n".join(parts)

    convo = "\n".join(_render_line(l) for l in history)
    if farewell:
        ask = "대화가 끊겼다. 윤수 말투로 짧게 작별 인사 한 마디 해라 (reply는 true)."
    else:
        ask = "위 대화의 마지막 부분에 윤수로서 대꾸할지 정하고, 대꾸한다면 윤수처럼 답해라."
    return system, f"[최근 대화]\n{convo}\n\n{ask}"
