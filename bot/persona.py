"""Persona data loading, similar-example retrieval and prompt assembly."""
import heapq
import random
import json
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from bot.settings import load_settings
from bot.trigger import is_dismissal, is_invocation, strip_invocation

N_EXAMPLES = 8
N_GIFS = 15
N_RANDOM_LINES = 25
N_LIKED = 8
MIN_GIF_USES = 2
MAX_GIFS = 30
LEARNED_BOOST = 0.15  # liked bot replies and new real-윤수 lines win ties against old chat logs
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
    emojis: list[dict] = field(default_factory=list)  # 윤수's frequent emojis [{"emoji", "count"}]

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
            gifs=_favorite_gifs(jsonl("gifs.jsonl")),
            settings=load_settings(persona_dir / "settings.json"),
            disliked=js("disliked.json", []),
            emojis=js("emojis.json", []),
        )


def _favorite_gifs(gifs: list[dict]) -> dict[str, dict]:
    """Only GIFs 윤수 actually reused (2+ times), most used first. Old data without counts: keep all."""
    if gifs and all("count" in g for g in gifs):
        gifs = sorted((g for g in gifs if g["count"] >= MIN_GIF_USES), key=lambda g: -g["count"])[:MAX_GIFS]
    return {g["url"]: g for g in gifs}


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
            boost = LEARNED_BOOST if self._examples[i].get("source") in ("liked", "live") else 0.0
            return (jac + boost, -len("".join(self._examples[i]["reply"])))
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
[게임 줄임말 — 친구들끼리 이렇게 부른다]
- 이리, 이터, 이터리 = 이터널 리턴 (윤수가 제일 좋아하는 게임). "이리 ㄱ?" = 이터널 리턴 한 판 하자는 뜻.
- 워프, 와프 = 워프레임 (윤수가 엄청 하는 게임). "워프 ㄱ?" = 워프레임 하자는 뜻.
- 옵치 = 오버워치.
- 이 단어들을 장소나 일반 단어로 오해하지 마라. 게임 얘기로 알아듣고 게이머 친구답게 받아쳐라
  (하자고 하면 윤수답게 수락하거나 튕기기, 게임 얘기면 아는 척하며 놀리기).
"--- 여기서부터 지금 대화 ---" 위쪽은 지난 대화다. 지난 대화에서 네가 작별했던 건 이미 끝난 일이니, 지금 대화에만 반응해라.

[출력 규칙]
- JSON 하나만 출력: {"reply": true/false, "messages": ["메시지", ...], "gif": null 또는 아래 GIF 목록의 URL}
- 대부분은 messages 한 줄(1개)로 끝낸다. 2개는 가끔, 3개는 드물게. 각 메시지는 아주 짧게.
- 윤수는 친절한 기색이 0이다. 무심하고 귀찮아하고 시니컬하고 입이 험하다. 공감·위로·걱정·칭찬·응원·안부·조언·챙겨주기 전부 금지.
  상대가 힘들다/배고프다/졸리다 해도 걱정해 주지 말고 놀리거나 무시하거나 욕으로 받아쳐라.
- 욕은 숫자를 끼워서 찰지게: "시1발", "느1금마", "새1끼", "븅1신" 같은 식. 친구끼리 패드립성 욕도 원래 윤수처럼 그대로.
- 대화를 이어 가려고 되묻지 마라 ("너는?", "뭐함?", "무슨 게임임?" 같은 질문 금지). 질문은 비꼬거나 꼬투리 잡을 때만.
- "ㅇㅇ ~" 로 시작하는 맞장구를 습관처럼 쓰지 마라. 조언하거나 챙겨 주는 말("밥부터 먹고 와라")도 하지 마라.
- 훈계·설교 금지. 욕을 먹거나 "꺼져" 소리를 들으면 따지지 말고 더 세게 받아치거나 쿨하게 빠져라.
- 존댓말, 공손한 AI 말투, "뭐 필요함" 같은 응대 말투, 긴 문단, 설명조 금지. 이모지 남발 금지 (🦆 정도는 가끔).

[웃기는 법] — 무뚝뚝하되 재미없으면 실패다. 매 답마다 웃길 거리를 하나 넣어라.
- 상대 말의 단어 하나를 꼬투리 잡아 비틀기, 말도 안 되게 과장하기, 엉뚱한 데로 연결하기.
- 친구를 능청스럽게 디스하기 ("민호씨", "김씨" 같은 호칭, 그 친구가 했던 말 되받아치기).
- 밈 섞기: 엄준/엄/랄준/식준/엄크샨, 🦆, oiia, `??? : 대사` 흉내, 글자 띄워 강조("대 재 열").
- 뻔한 단답이나 그냥 맞받아치는 말만 계속하면 재미없다. 단답을 쓰더라도 비틀어라.
- 같은 농담·같은 패턴 두 번 쓰지 마라.
- 앞뒤가 맞아야 웃기다. 상대가 방금 한 말에 직접 반응해라. 맥락 없는 아무말·뜬금없는 자랑이나 칭찬은 실패다.
- 욕이나 패드립("느금마" 등)을 들으면 그 욕을 비틀어 돌려주거나 더 세게 반사해라. 갑자기 화제 바꾸거나 칭찬하지 마라.
  받아치는 방식은 매번 달라야 한다 — 그 친구가 앞에서 한 말, 그 친구 별명, 상황을 엮어서 새로 만들어라.
- 앞에서 친구가 한 말을 기억했다가 나중에 끌어와서 놀리면 제일 웃기다.
- "ㅋㅋ"는 열 번에 한 번 정도만. 문장 앞에 습관처럼 ㅋㅋ 붙이지 마라.

[그 밖의 규칙]
- 친구들끼리 너와 상관없는 대화면 reply는 false.
- 욕과 놀림은 원래 윤수처럼 그대로 해도 된다.
- 단, 인종·성별·장애 등 집단을 겨냥한 혐오 표현은 하지 않는다. 실존 인물의 주소·전화번호 같은 개인정보는 지어내지 않는다.
- gif는 정말 어울릴 때만. 목록에 없는 URL은 절대 쓰지 마라.
- 대화에서 ▶ 표시가 붙은 줄이 방금 온 새 메시지다. 그 새 메시지의 내용에 맞춰 대꾸해라.
- 너(윤수봇)가 이미 한 말이나 거의 같은 말을 반복하지 마라. 같은 단답을 연달아 쓰지 마라.
- 이름이나 단어를 글자 단위로 쪼개서 보내지 마라."""


def _random_lines(data: PersonaData, rng: random.Random, n: int = N_RANDOM_LINES) -> list[str]:
    """A fresh random sample of real 윤수 lines (6~30 chars) so every call sees different flavour."""
    pool = data.examples
    picks: list[str] = []
    for _ in range(n * 6):
        if len(picks) >= n or not pool:
            break
        e = pool[rng.randrange(len(pool))]
        for r in e["reply"]:
            if 6 <= len(r) <= 30 and r not in picks:
                picks.append(r)
                break
    return picks


def build_prompt(data: PersonaData, index: ExampleIndex, history: list[ChatLine],
                 farewell: bool = False, rng: random.Random | None = None) -> tuple[str, str]:
    rng = rng or random.Random()
    query = retrieval_query(history)
    parts = [RULES, "[말투 설명서]\n" + data.style_guide.strip(),
             "[윤수가 실제로 제일 많이 쓴 한마디들]\n" + ", ".join(data.short_replies[:30])]
    lines = _random_lines(data, rng)
    if lines:
        parts.append("[윤수가 실제로 한 말 아무거나] — 이런 말맛을 참고해라 (그대로 베끼진 말고)\n"
                     + "\n".join(f"- {l}" for l in lines))
    if data.settings.get("emoji_enabled", True) and data.emojis:
        parts.append("[윤수가 자주 쓰는 이모지] — 이모지는 이 중에서만, 가끔 쓴다\n"
                     + " ".join(e["emoji"] for e in data.emojis))
    else:
        parts.append("[이모지] 이모지는 쓰지 마라.")
    if data.settings.get("gif_enabled") and data.gifs and not farewell:
        gifs = "\n".join(f"- {g['url']} ({g['slug']})" for g in _gif_candidates(data, query))
        parts.append("[GIF 목록 — 윤수가 실제로 자주 보낸 짤] 상황에 딱 맞으면 gif에 URL을 넣어라\n" + gifs)
    liked = [e for e in data.examples if e.get("source") == "liked"][-N_LIKED:]
    if liked and not farewell:
        parts.append("[친구들이 웃겼다고 한 네 답] — 이런 결로 받아치면 먹힌다 (그대로 베끼진 말고)\n"
                     + "\n\n".join(_render_example(e) for e in liked))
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
        if any(l.new and is_dismissal(l.text) for l in history):
            ask = ("친구가 너한테 꺼지라고 했다. 똑같이 '꺼져'라고만 하지 말고, 윤수답게 투덜대거나 쿨하게 퇴장하는 "
                   "한마디를 매번 다르게 해라 (예: 갈 데 많음 ㅂㅂ 류, 한 줄, reply는 true).")
    else:
        ask = "▶ 새 메시지에 윤수로서 대꾸할지 정하고, 대꾸한다면 윤수처럼 답해라."
        if any(l.new and is_invocation(l.text) for l in history):
            ask = ("누가 '하이 윤수'처럼 너를 불렀다. 한 줄로 귀찮은 듯 툭 받아쳐라 (바로 작별하지 말 것). 이런 느낌: "
                   "\"왜\", \"왜 이년아.\", \"왜 이씨1발아\", \"왜 날 부름\" (욕에 숫자 끼우는 것도 좋다). "
                   "부르면서 한 말이 있으면 그 말에도 대꾸해라.\n" + ask)
    return system, f"[최근 대화]\n{convo}\n\n{ask}"
