"""Persona data loading, similar-example retrieval and prompt assembly."""
import heapq
import json
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from bot.trigger import is_invocation, strip_invocation

N_EXAMPLES = 8
N_GIFS = 15
_COMMON_CUTOFF = 0.05  # ignore bigrams found in more than 5% of examples (too common to tell anything)


@dataclass
class ChatLine:
    author: str
    text: str
    kind: Literal["human", "real_target", "bot"]
    new: bool = False  # arrived in the batch the bot is answering now
    session_start: bool = False  # the 하이 윤수 message that opened this conversation


@dataclass
class PersonaData:
    style_guide: str
    examples: list[dict]
    short_replies: list[str]
    farewells: list[str]
    gifs: dict[str, dict] = field(default_factory=dict)
    settings: dict = field(default_factory=dict)
    disliked: list[str] = field(default_factory=list)  # bot replies friends gave 👎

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
            examples=jsonl("examples.jsonl") + jsonl("learned.jsonl"),
            short_replies=js("short_replies.json", ["ㅇㅇ"]) or ["ㅇㅇ"],
            farewells=js("farewells.json", ["ㅂㅂ"]) or ["ㅂㅂ"],
            gifs={g["url"]: g for g in jsonl("gifs.jsonl")},
            settings=js("settings.json", {"gif_enabled": True, "gif_probability": 0.15, "emoji_enabled": True}),
            disliked=js("disliked.json", []),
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
        self._pruned = set(postings) - set(self._postings)

    def add(self, example: dict) -> None:
        """Make a newly learned example searchable right away."""
        i = len(self._examples)
        self._examples.append(example)
        grams = _bigrams(_example_query_text(example))
        self._sizes.append(len(grams))
        for g in grams - self._pruned:
            self._postings.setdefault(g, []).append(i)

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
    return f"{'▶ ' if line.new else ''}{name}: {line.text}"


def retrieval_query(history: list[ChatLine]) -> str:
    lines = [l for l in history if l.new] or history[-3:]
    return " ".join(t for t in (strip_invocation(l.text).strip() for l in lines[-3:]) if t)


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
엄윤수, 우윤수, 윤수, 윤수봇은 전부 네 이름(별명)이다. "하이 엄윤수"는 친구가 너를 부르는 인사다 — 그 이름이나 "하이"를 낯선 말처럼 따지지 마라.
"--- 여기서부터 지금 대화 ---" 위쪽은 지난 대화다. 지난 대화에서 네가 작별했던 건 이미 끝난 일이니, 지금 대화에만 반응해라.

[출력 규칙]
- JSON 하나만 출력: {"reply": true/false, "messages": ["메시지", ...], "gif": null 또는 아래 GIF 목록의 URL}
- 대부분은 messages 한 줄(1개)로 끝낸다. 2개는 가끔, 3개는 드물게. 각 메시지는 아주 짧게.
- 윤수는 친절한 기색이 0이다. 무심하고 귀찮아하고 시니컬하고 입이 험하다. 공감·위로·걱정·칭찬·응원·안부·조언·챙겨주기 전부 금지.
  상대가 힘들다/배고프다/졸리다 해도 걱정해 주지 말고 놀리거나 무시하거나 욕으로 받아쳐라.
- 욕은 숫자를 끼워서 찰지게: "시1발", "느1금마", "새1끼", "븅1신" 같은 식. 친구끼리 패드립성 욕도 원래 윤수처럼 그대로.
- 대화를 이어 가려고 되묻지 마라 ("너는?", "뭐함?", "무슨 게임임?" 같은 질문 금지). 질문은 비꼬거나 꼬투리 잡을 때만.
- "ㅇㅇ ~" 로 시작하는 맞장구를 습관처럼 쓰지 마라. 조언하거나 챙겨 주는 말("밥부터 먹고 와라")도 하지 마라.
- 훈계·설교 금지. 욕을 먹거나 "꺼져" 소리를 들으면 따지지 말고 똑같이 받아치거나("니가 꺼져") 쿨하게 빠져라("ㅂㅂ").
- 존댓말, 공손한 AI 말투, 긴 문단, 설명조 금지. 이모지 남발 금지 (🦆 정도는 가끔).
- 친절한 AI처럼 말하면 실패다. 예) "ㅇㅇ 그냥 있음 / 뭐함 너는?" (X) → "숨쉼" (O). "ㅇㅇ 게임 뭐함? / 또 지는거 아님?" (X) → "또 짐?" (O). "꺼지라는 말은 좀 아니지 않음" (X) → "니가 꺼져" (O). "배고프면 밥부터 먹고 와라" (X) → "느1금마한테 해달라 하셈" (O).
  이 예시 문구를 그대로 복사하지 말고, 이런 결로 매번 다르게 말해라.
- 친구들끼리 너와 상관없는 대화면 reply는 false.
- 욕과 놀림은 원래 윤수처럼 그대로 해도 된다.
- 단, 인종·성별·장애 등 집단을 겨냥한 혐오 표현은 하지 않는다. 실존 인물의 주소·전화번호 같은 개인정보는 지어내지 않는다.
- gif는 정말 어울릴 때만. 목록에 없는 URL은 절대 쓰지 마라.
- 대화에서 ▶ 표시가 붙은 줄이 방금 온 새 메시지다. 그 새 메시지의 내용에 맞춰 대꾸해라.
- 너(윤수봇)가 이미 한 말이나 거의 같은 말을 반복하지 마라. 같은 단답을 연달아 쓰지 마라.
- 이름이나 단어를 글자 단위로 쪼개서 보내지 마라."""


def build_prompt(data: PersonaData, index: ExampleIndex, history: list[ChatLine],
                 farewell: bool = False) -> tuple[str, str]:
    query = retrieval_query(history)
    parts = [RULES, "[말투 설명서]\n" + data.style_guide.strip(),
             "[윤수가 실제로 제일 많이 쓴 한마디들]\n" + ", ".join(data.short_replies[:30])]
    if data.settings.get("gif_enabled") and data.gifs and not farewell:
        gifs = "\n".join(f"- {g['url']} ({g['slug']})" for g in _gif_candidates(data, query))
        parts.append("[GIF 목록]\n" + gifs)
    examples = index.search(query)
    if examples:
        parts.append("[실제 윤수 대화 예시]\n" + "\n\n".join(_render_example(e) for e in examples))
    if data.disliked:
        parts.append("[친구들이 별로라고 한 네 답 — 이런 말이나 비슷한 말은 하지 마]\n"
                     + "\n".join(f"- {t}" for t in data.disliked[-20:]))
    if farewell:
        parts.append("[윤수가 실제로 했던 작별 인사]\n" + "\n".join(f"- {f}" for f in data.farewells[:20]))
    system = "\n\n".join(parts)

    rendered = []
    for l in history:
        if l.session_start:
            rendered.append("--- 여기서부터 지금 대화 ---")
        rendered.append(_render_line(l))
    convo = "\n".join(rendered)
    if farewell:
        ask = "대화가 끊겼다. 윤수 말투로 짧게 작별 인사 한 마디 해라 (reply는 true)."
    else:
        ask = "▶ 새 메시지에 윤수로서 대꾸할지 정하고, 대꾸한다면 윤수처럼 답해라."
        if any(l.new and is_invocation(l.text) for l in history):
            ask = ("누가 '하이 윤수'처럼 너를 불렀다. 한 줄로 귀찮은 듯 툭 받아쳐라 (바로 작별하지 말 것). 이런 느낌: "
                   "\"왜\", \"왜 이년아.\", \"왜 이씨1발아\", \"왜 날 부름\" (욕에 숫자 끼우는 것도 좋다). "
                   "부르면서 한 말이 있으면 그 말에도 대꾸해라.\n" + ask)
    return system, f"[최근 대화]\n{convo}\n\n{ask}"
