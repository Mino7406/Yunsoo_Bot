# 윤수봇 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 우윤수의 카톡·디스코드 기록으로 말투를 재현하는 디스코드 봇을 만들어, 지정 채널에서 "하이 윤수"로 불리면 대화하고 5~10분 조용하면 작별 인사 후 빠지게 한다.

**Architecture:** 오프라인 단계(`persona/`)가 원천 데이터를 예시 쌍·단답·GIF 목록으로 가공해 `persona_data/`(깃 밖)에 둔다. 온라인 봇(`bot/`)은 순수 로직(호출 감지, 세션 타이머, 예시 검색, 응답 조립)과 디스코드 연결부를 분리하고, LLM은 교체 가능한 공급자 인터페이스 뒤에 둔다. 봇 본체를 만들기 전에 `eval/compare.py`로 말투를 사용자에게 검증받는다.

**Tech Stack:** Python 3.11+ (서버 3.11.2, 로컬 3.12), discord.py ≥2.4, google-genai, python-dotenv, pytest.

**Spec:** `docs/superpowers/specs/2026-11-08-yunsoo-persona-bot-design.md`

## Global Constraints

- 동작 채널: `512513778663817253` 하나. DM·다른 채널 무시. 봇/다른 봇 메시지 무시.
- 대상 유저 ID: `339993938679169024`. 카톡 대상 이름: `우윤수`.
- 호출: "하이"로 시작 + 호칭(`엄윤수`, `우윤수`, `윤수봇`, `윤수`), 띄어쓰기 무관. "하이" 없으면 호출 아님. @멘션은 호출 아님.
- 대화 모드 타임아웃: 사람 메시지가 없을 때 300~600초 사이 무작위. 끝나면 윤수 말투 작별 인사.
- 디바운스: 마지막 사람 메시지 후 4초 조용하면 쌓인 메시지를 묶어 LLM 1회 호출.
- 답 형식: 메시지 1~3개 + 선택적 GIF(Tenor 링크만). 맥락은 최근 메시지 20개.
- LLM: `LLM_PROVIDER=gemini`, `LLM_MODEL=gemini-3.5-flash`. 조정 가능한 안전 카테고리 4개(괴롭힘·혐오·성적·위험)는 차단 끔.
- LLM 한도 소진(429) 시 보낼 말(정확히): `아. 씨12발 한도 끝남;; ㅂㅂ.` 보내고 대화 모드 종료.
- 욕은 그대로. 집단 겨냥 혐오 표현과 실존 인물 개인정보는 만들지 않도록 시스템 프롬프트에 명시, 예시 선별 때 혐오 표현 포함 예시 제거.
- 개인 데이터(`data/`, `persona_data/`, `eval/out/`, `*.txt`, `.env`, `*.log`)는 절대 커밋 금지.
- 서버 RAM 384MB: 무거운 라이브러리(numpy/sklearn/torch) 금지. 순수 파이썬으로.
- 설정 값(.env): `DISCORD_TOKEN`, `GEMINI_API_KEY`, `LLM_PROVIDER`, `LLM_MODEL`, `BOT_CHANNEL_ID`, (수집용) `TARGET_USER_ID`, `GUILD_ID`, `CHANNEL_IDS`.

## Review Focus

1. **"하이"가 다른 말 속에 있는 경우** — "하이윤수"는 호출이지만 "오하이오 윤수"·"윤수 하이"는 호출이 아니어야 한다. → Task 4 테스트.
2. **대화 모드 중 사람이 1분에 수십 개를 연달아 보냄** — LLM은 디바운스 덕에 묶음당 1번만 불려야 하고, 응답 생성 중 들어온 메시지는 다음 묶음으로 넘어가야 한다. → Task 5 테스트.
3. **LLM이 JSON이 아닌 텍스트·빈 응답·4개 이상 메시지를 돌려줌** — 깨지지 말고 앞 3개만 쓰거나 폴백. → Task 6 테스트.
4. **카톡 원본의 여러 줄 메시지와 미디어 자리표시** (`사진`, `이모티콘`, `사진 3장`, `삭제된 메시지입니다.`) — 예시의 답 쪽에 들어가면 안 된다. → Task 2 테스트.
5. **LLM이 쓴 GIF가 목록에 없는 링크** — 지어낸 링크는 보내지 않는다. → Task 7 테스트.

---

## File Structure

```
config.py                 .env 읽어 Config 반환 (봇·빌드·평가 공용)
persona/sources.py        카톡 txt / 디스코드 jsonl → Turn 목록
persona/build.py          Turn → examples.jsonl, holdout.jsonl, short_replies.json, gifs.jsonl, settings.json
persona/blocklist.txt     혐오 표현 필터 단어 (커밋함: 데이터 아님, 단어 목록)
persona/style_guide.template.md  말투 설명서 템플릿 (커밋함: 스펙 4장 내용) → persona_data/style_guide.md 로 복사
bot/trigger.py            is_invocation()
bot/session.py            ChannelSession (모드, 디바운스, 타임아웃; 시계 주입)
bot/persona.py            ExampleIndex, build_prompt()
bot/llm.py                LLMReply, Provider, GeminiProvider, make_provider()
bot/responder.py          Responder (재시도·폴백·GIF 검증·작별)
bot/main.py               디스코드 연결부
eval/compare.py           holdout으로 진짜 답 vs 봇 답 비교 → eval/out/compare.md
deploy/yunsoo-bot.service, deploy/install.sh
tests/...                 각 모듈 테스트, tests/fixtures/ 에 가짜 데이터만
```

---

### Task 1: Config and test scaffolding

**Files:**
- Create: `config.py`, `tests/__init__.py`, `tests/test_config.py`, `pytest.ini`
- Modify: `requirements.txt` (add `google-genai>=1.0`, `pytest>=8`), `.gitignore` (add `persona_data/`, `eval/out/`), `.env.example` (add `GEMINI_API_KEY=`, `LLM_PROVIDER=gemini`, `LLM_MODEL=gemini-3.5-flash`, `BOT_CHANNEL_ID=512513778663817253`)

**Interfaces:**
- Produces: `@dataclass(frozen=True) class Config: discord_token: str; gemini_api_key: str; llm_provider: str; llm_model: str; bot_channel_id: int; target_user_id: int; persona_dir: Path` and `load_config(env: Mapping[str, str] | None = None) -> Config` (None → `load_dotenv(".env")` then `os.environ`). Defaults: provider `gemini`, model `gemini-3.5-flash`, channel `512513778663817253`, target `339993938679169024`, persona_dir `persona_data`.

- [ ] **Step 1: Write the failing test** — `test_defaults` (env with only `DISCORD_TOKEN`, `GEMINI_API_KEY` → defaults above, `bot_channel_id == 512513778663817253`) and `test_overrides` (`LLM_MODEL=x`, `BOT_CHANNEL_ID=5` → applied).
- [ ] **Step 2: Run** `.venv/Scripts/python -m pytest tests/test_config.py -v` → FAIL (no module `config`).
- [ ] **Step 3: Implement `load_config`** in `config.py`. `pytest.ini`: `testpaths = tests`, `pythonpath = .`.
- [ ] **Step 4: Run** same command → PASS. Run `pip install -r requirements.txt`.
- [ ] **Step 5: Commit** — `git add config.py tests/ pytest.ini requirements.txt .gitignore .env.example collect_discord.py docs/` then `git commit -m "feat: config loader and project scaffolding"`. Check `git status` shows no `data/`, `.env`, `*.txt`, `persona_data/`.

---

### Task 2: Source parsers (Kakao + Discord → turns)

**Files:**
- Create: `persona/__init__.py`, `persona/sources.py`, `tests/test_sources.py`, `tests/fixtures/kakao_sample.txt`, `tests/fixtures/discord_sample.jsonl` (made-up names/lines only)

**Interfaces:**
- Produces:
  - `@dataclass class Line: author: str; text: str; is_target: bool; time: datetime`
  - `@dataclass class Turn: context: list[Line]; reply: list[str]; gifs: list[str]; time: datetime; source: str` — `reply` is one burst of consecutive target messages (1~3 kept), `context` up to 6 preceding non-target-burst lines, `gifs` Tenor URLs inside the burst, `source` is `"kakao"` or `"discord"`.
  - `parse_kakao(path: Path, target_name: str = "우윤수") -> list[Line]`
  - `kakao_turns(lines: list[Line]) -> list[Turn]`
  - `discord_turns(path: Path) -> list[Turn]` (each jsonl record already has `context`; consecutive target records within 60s with no other author between merge into one burst)
  - `MEDIA_PLACEHOLDERS: frozenset[str]` = `{"사진", "이모티콘", "동영상", "파일", "삭제된 메시지입니다.", "메시지가 삭제되었습니다."}` plus regex `^사진 \d+장$`.
  - `TENOR_RE = re.compile(r"https?://(?:www\.)?tenor\.com/\S+")`

- [ ] **Step 1: Write failing tests**
  - `test_parse_kakao_multiline`: fixture line `[우윤수] [13:58] 첫줄` followed by `둘째줄` → one Line text `"첫줄\n둘째줄"`, `is_target=True`, date from preceding `--------------- 2020년 10월 3일 토요일 ---------------`.
  - `test_kakao_turns_skip_media`: burst `사진`, `ㅇㅇ` → reply `["ㅇㅇ"]`; burst of only `이모티콘` → no Turn.
  - `test_kakao_turns_context`: 8 other lines then target burst → context has last 6, reply keeps at most 3 messages.
  - `test_discord_turns_gif`: record text `https://tenor.com/view/duck-123` → Turn.gifs == that URL, reply text with the URL removed is dropped if empty (reply may be `[]` only when gifs non-empty).
- [ ] **Step 2: Run** `pytest tests/test_sources.py -v` → FAIL.
- [ ] **Step 3: Implement** in `persona/sources.py` (regexes from the spec's format section: date line `^-+ (\d{4})년 (\d+)월 (\d+)일 .+ -+$`, message `^\[(.+?)\] \[(\d\d):(\d\d)\] (.*)$`).
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `git commit -m "feat: parse kakao and discord sources into turns"`.

---

### Task 3: Persona data builder

**Files:**
- Create: `persona/build.py`, `persona/blocklist.txt`, `persona/style_guide.template.md`, `tests/test_build.py`

**Interfaces:**
- Consumes: Task 2 `parse_kakao`, `kakao_turns`, `discord_turns`, `Turn`.
- Produces (all under `persona_dir`):
  - `examples.jsonl`: `{"context": [{"author","text","is_target"}], "reply": [str], "gifs": [str], "source": str}`
  - `holdout.jsonl`: same shape — the newest `max(50, 3%)` turns by time, capped at 20% of total; never in examples.
  - `short_replies.json`: `list[str]` — target messages ≤4 chars occurring ≥10 times, most frequent first, max 40.
  - `farewells.json`: `list[str]` — target messages matching `ㅂㅂ|ㅅㄱ|잘자|자러|꺼져|ㅃㅇ|간다` and ≤15 chars, max 40.
  - `gifs.jsonl`: `{"url": str, "slug": str, "contexts": [str]}` per distinct Tenor URL; slug = URL path tail with `-`→space and trailing id removed; contexts = up to 3 last-context texts.
  - `settings.json`: `{"gif_enabled": true, "gif_probability": 0.15, "emoji_enabled": true}` — written only if absent (never overwrite user edits).
  - `style_guide.md`: copied from template only if absent.
  - CLI: `python -m persona.build --kakao <txt> --discord <jsonl ...> --out persona_data`
  - `build(kakao: Path | None, discord: list[Path], out: Path) -> dict[str, int]` returns counts per file.
- Blocklist: one term per line; a turn is dropped if any term appears in reply or context. Seed with ethnic/disability/gender slurs (Korean and English) — e.g. the slur that appears in the Kakao sample (`니그로`); ordinary profanity (`시발`, `븅신`, `꺼져`) must NOT be on it.
- Style guide template: the spec's section 4 "카톡 분석으로 확인한 말투" bullets, plus a "넘지 않는 선" paragraph (spec section 6).

- [ ] **Step 1: Write failing tests** (use tmp_path + fixtures from Task 2)
  - `test_holdout_disjoint_and_newest`: 100 synthetic turns → holdout is exactly the 20 newest (rule: `max(50, 3% of total)` capped at 20% of total), no overlap with examples.
  - `test_blocklist_drops_turn`: turn whose context contains a blocklist term → absent from examples and holdout.
  - `test_settings_not_overwritten`: existing `settings.json` with `gif_probability: 0.5` survives a rebuild.
  - `test_gifs_slug`: `https://tenor.com/view/angry-duck-quack-12345` → slug `"angry duck quack"`.
- [ ] **Step 2: Run** `pytest tests/test_build.py -v` → FAIL.
- [ ] **Step 3: Implement** `build()` and CLI.
- [ ] **Step 4: Run** → PASS. Then run for real once Discord collection has finished:
  `.venv/Scripts/python -m persona.build --kakao "C:/Users/minho/Desktop/KakaoTalk_20261108_1649_00_673_group.txt" --discord data/discord_339993938679169024_*.jsonl --out persona_data` → prints counts; examples ≥ 20,000, gifs ≥ 1. If Discord collection is still running, run with `--discord` omitted and re-run later.
- [ ] **Step 5: Commit** code only: `git add persona/ tests/test_build.py && git commit -m "feat: build persona data from sources"`. Confirm `persona_data/` untracked-ignored.

---

### Task 4: Invocation trigger

**Files:**
- Create: `bot/__init__.py`, `bot/trigger.py`, `tests/test_trigger.py`

**Interfaces:**
- Produces: `is_invocation(text: str) -> bool`, `NICKNAMES: tuple[str, ...] = ("엄윤수", "우윤수", "윤수봇", "윤수")`.

- [ ] **Step 1: Write failing tests** — parametrized:
  True: `"하이 윤수"`, `"하이윤수"`, `"하이 엄윤수"`, `"하이 우윤수 밥먹냐"`, `"  하이   윤수봇"`, `"하이 윤수야"`, `"하이~ 윤수"`.
  False: `"윤수"`, `"윤수 하이"`, `"오하이오 윤수"`, `"하이"`, `"하이 민호"`, `"<@833362212914987028> 윤수"`, `""`.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** — regex anchored at start: optional whitespace, `하이`, optional `[\s~!.,]*`, then one of NICKNAMES.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `git commit -m "feat: detect 하이 윤수 invocation"`.

---

### Task 5: Channel session (mode, debounce, timeout)

**Files:**
- Create: `bot/session.py`, `tests/test_session.py`

**Interfaces:**
- Produces:
  ```python
  class ChannelSession:
      def __init__(self, clock: Callable[[], float] = time.monotonic,
                   rng: random.Random | None = None,
                   debounce_s: float = 4.0, timeout_range: tuple[float, float] = (300.0, 600.0)): ...
      active: bool
      def on_human_message(self, msg_id: int, invoked: bool) -> None
          # invoked=True activates; when inactive and not invoked, ignored.
          # each human message (while active) resets the timeout deadline to now + rng.uniform(*timeout_range)
      def take_batch(self) -> list[int] | None
          # returns pending msg ids if active, pending non-empty, and now - last_msg >= debounce_s; clears pending
      def is_expired(self) -> bool    # active and now >= deadline
      def end(self) -> None           # active=False, pending cleared
  ```
  Messages arriving between `take_batch()` and the reply being sent simply accumulate as the next batch.

- [ ] **Step 1: Write failing tests** with a fake clock (list-backed) and `random.Random(0)`:
  - `test_inactive_ignores_plain_messages`: plain message → `take_batch()` None after 10s.
  - `test_invocation_then_debounce`: invoke at t=0, message at t=2 → None at t=5, `[id1, id2]` at t=6.1, then None.
  - `test_burst_one_batch`: 30 messages 1s apart → only after the last + 4s is a batch returned, containing all 30.
  - `test_timeout_range`: after last message, `is_expired()` False at +299s, True at +600s.
  - `test_end_resets`: `end()` → inactive, next plain message ignored.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `git commit -m "feat: channel session with debounce and random timeout"`.

---

### Task 6: LLM provider (Gemini) and reply parsing

**Files:**
- Create: `bot/llm.py`, `tests/test_llm.py`

**Interfaces:**
- Produces:
  ```python
  @dataclass class LLMReply: reply: bool; messages: list[str]; gif: str | None
  class LLMBlocked(Exception): ...      # safety block or empty output
  class LLMRateLimited(Exception): ...  # 429 / quota
  class Provider(Protocol):
      def generate(self, system: str, prompt: str) -> LLMReply: ...
  class GeminiProvider:
      def __init__(self, api_key: str, model: str, client=None): ...   # client injectable for tests
  def parse_reply(raw: str) -> LLMReply
  def make_provider(cfg: Config) -> Provider    # "gemini" → GeminiProvider; else ValueError naming the provider
  ```
- Gemini call: `client.models.generate_content(model=..., contents=prompt, config=types.GenerateContentConfig(system_instruction=system, response_mime_type="application/json", response_schema=<reply bool, messages array of string, gif nullable string>, safety_settings=[SafetySetting(category=c, threshold=HarmBlockThreshold.OFF) for c in HARASSMENT, HATE_SPEECH, SEXUALLY_EXPLICIT, DANGEROUS_CONTENT]))`. If the SDK rejects `OFF` for a category, use `BLOCK_NONE`.
- Blocked = `response.prompt_feedback.block_reason` set, or first candidate `finish_reason` in {SAFETY, PROHIBITED_CONTENT, BLOCKLIST, SPII}, or empty text → `LLMBlocked`. `google.genai.errors.ClientError` with code 429 → `LLMRateLimited`.
- `parse_reply`: JSON → strip each message, drop empties, keep first 3; non-JSON text → `LLMReply(True, [first 3 non-empty lines], None)`; empty → `LLMBlocked`; `reply` false → messages `[]`.

- [ ] **Step 1: Write failing tests** (fake client objects, no network)
  - `test_parse_reply_json`, `test_parse_reply_truncates_to_3`, `test_parse_reply_plain_text_fallback`, `test_parse_reply_empty_raises_blocked`.
  - `test_gemini_safety_block_raises`: fake response with `finish_reason="SAFETY"` → `LLMBlocked`.
  - `test_gemini_429_raises_rate_limited`.
  - `test_gemini_sends_safety_off`: fake client records config; all four categories present with OFF/BLOCK_NONE.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** → PASS. Live smoke test: `.venv/Scripts/python -c "from config import load_config; from bot.llm import make_provider; print(make_provider(load_config()).generate('반말로 짧게 답해. JSON {reply,messages,gif}', '점심 뭐먹지'))"` → prints an `LLMReply`.
- [ ] **Step 5: Commit** `git commit -m "feat: gemini provider with relaxed safety and reply parsing"`.

---

### Task 7: Example retrieval, prompt builder, responder

**Files:**
- Create: `bot/persona.py`, `bot/responder.py`, `tests/test_persona.py`, `tests/test_responder.py`

**Interfaces:**
- Consumes: Task 6 `Provider`, `LLMReply`, `LLMBlocked`, `LLMRateLimited`; Task 3 files in `persona_dir`.
- Produces:
  ```python
  # bot/persona.py
  @dataclass class ChatLine: author: str; text: str; kind: Literal["human", "real_target", "bot"]
  class PersonaData:  # loaded once
      style_guide: str; examples: list[dict]; short_replies: list[str]; farewells: list[str]
      gifs: dict[str, dict]  # url -> record
      settings: dict
      @classmethod
      def load(cls, persona_dir: Path) -> "PersonaData"
  class ExampleIndex:
      def __init__(self, examples: list[dict]): ...
      def search(self, query: str, k: int = 8) -> list[dict]
  def build_prompt(data: PersonaData, index: ExampleIndex, history: list[ChatLine],
                   farewell: bool = False) -> tuple[str, str]   # (system, prompt)

  # bot/responder.py
  @dataclass class Outcome: messages: list[str]; gif: str | None; end_session: bool
  class Responder:
      def __init__(self, data: PersonaData, index: ExampleIndex, provider: Provider,
                   rng: random.Random | None = None): ...
      def respond(self, history: list[ChatLine]) -> Outcome
      def farewell(self, history: list[ChatLine]) -> Outcome   # always end_session=True
  ```
- Retrieval: character-bigram sets of the example's context text (last 3 lines) vs query (last 3 history lines); score = Jaccard; ties broken by shorter reply. Must index ~30k examples in < 2s and < 100MB on the VPS — store bigram sets as frozensets of ints via `hash` or an inverted index dict[bigram] → list[example idx].
- System prompt contains, in order: role ("너는 디스코드 서버에서 우윤수처럼 말하는 봇"), `style_guide.md`, the 넘지 않는 선 rule, output rules (JSON `{reply, messages(1~3, 짧게), gif(null 또는 아래 목록의 URL)}`; 공손체·긴 문단 금지; 친구들끼리 상관없는 대화면 `reply:false`), GIF list (up to 15 GIF records most similar to the query: url + slug) only when `settings.gif_enabled`, and the retrieved examples rendered as `상황:` lines then `윤수:` lines. History lines render as `이름: 텍스트`, with bot lines as `윤수봇(너): ...` and real target lines as `진짜윤수: ...`. Farewell mode adds "대화가 끊겼다. 윤수 말투로 짧게 작별 인사 한 마디" and the `farewells.json` lines as examples.
- Responder rules:
  - `LLMBlocked` → retry once with the same prompt plus "짧게"; blocked again → `Outcome([rng.choice(short_replies)], None, False)`.
  - `LLMRateLimited` → `Outcome([QUOTA_MESSAGE], None, True)` where `QUOTA_MESSAGE = "아. 씨12발 한도 끝남;; ㅂㅂ."` (exact copy, user-specified). The next invocation tries the LLM again; if still limited, the same line again.
  - GIF kept only if `settings.gif_enabled`, URL is in `data.gifs`, and `rng.random() < settings.gif_probability`; otherwise dropped.
  - `reply=False` → `Outcome([], None, False)`.

- [ ] **Step 1: Write failing tests** (tiny synthetic PersonaData; fake providers)
  - `test_search_prefers_overlap`: example with context "점심 뭐먹냐" ranks above "게임 ㄱ?" for query "점심 뭐 먹지".
  - `test_prompt_marks_bot_and_real_target`: history with bot + real_target lines → prompt contains `윤수봇(너):` and `진짜윤수:`.
  - `test_prompt_omits_gifs_when_disabled`.
  - `test_blocked_twice_uses_short_reply`.
  - `test_rate_limited_ends_session_with_quota_message`: outcome messages == `["아. 씨12발 한도 끝남;; ㅂㅂ."]`, `end_session` True.
  - `test_unknown_gif_dropped` (provider returns a URL not in gifs) and `test_known_gif_kept_when_probability_1`.
  - `test_reply_false_sends_nothing`.
- [ ] **Step 2: Run** `pytest tests/test_persona.py tests/test_responder.py -v` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `git commit -m "feat: example retrieval, prompt builder and responder fallbacks"`.

---

### Task 8: Style check against held-out conversations (user gate)

**Files:**
- Create: `eval/__init__.py`, `eval/compare.py`
- Modify: `.gitignore` already covers `eval/out/`

**Interfaces:**
- Consumes: Task 7 `PersonaData`, `ExampleIndex`, `Responder`, `ChatLine`; `holdout.jsonl`.
- Produces: CLI `python -m eval.compare --n 15 --seed 1` → writes `eval/out/compare.md`: for each sampled holdout turn, the context lines, `진짜 윤수:` reply, `봇:` reply (or `(답 안 함)`), GIF if any. Holdout context `is_target` lines render as `진짜윤수`; the bot sees the context only, never the real reply.

- [ ] **Step 1: Implement** `eval/compare.py` (no unit test: it is a thin script over tested parts). Sleep 4s between calls to respect free-tier per-minute limits.
- [ ] **Step 2: Run** `.venv/Scripts/python -m eval.compare --n 15 --seed 1` → `eval/out/compare.md` with 15 entries; count of blocked/fallback replies printed at the end.
- [ ] **Step 3: Show the user `eval/out/compare.md` and stop.** Ask whether it sounds like 윤수. If not: tune `persona_data/style_guide.md` / example count / prompt and re-run, or switch provider (Claude) per spec — that is a new decision for the user. Continue to Task 9 only after the user says it's good enough.
- [ ] **Step 4: Commit** `git add eval/__init__.py eval/compare.py && git commit -m "feat: held-out style comparison script"`.

---

### Task 9: Discord bot wiring

**Files:**
- Create: `bot/main.py`, `tests/test_main_helpers.py`

**Interfaces:**
- Consumes: Tasks 1, 4, 5, 7.
- Produces: `python -m bot.main` runs the bot. Helper (pure, tested): `to_chat_line(author_id: int, author_name: str, text: str, bot_id: int, target_id: int) -> ChatLine` and `split_delays(messages: list[str]) -> list[float]` (per message typing delay = `min(4.0, 0.6 + 0.08 * len(msg))` seconds).
- Behavior:
  - `discord.Client` with `message_content` intent. `on_message`: ignore if `message.author.bot` or `message.channel.id != cfg.bot_channel_id`; `session.on_human_message(message.id, is_invocation(message.content))`.
  - One background task loop every 1s: if `session.is_expired()` → run `responder.farewell` and send, `session.end()`. Else if `batch := session.take_batch()` → fetch last 20 messages from the channel (`channel.history(limit=20)`, oldest first) → `to_chat_line` each → `responder.respond` in `asyncio.to_thread` (LLM call is blocking) → for each message: `async with channel.typing()`, sleep its delay, `channel.send(text)`; then GIF URL as its own message if present; if `outcome.end_session` → `session.end()`.
  - Only one respond in flight at a time (the loop awaits it), so messages arriving meanwhile become the next batch.
  - Log (stdout) each LLM call count per day, blocks and fallbacks.

- [ ] **Step 1: Write failing tests** — `test_to_chat_line_kinds` (bot id → `bot`, target id → `real_target`, else `human`), `test_split_delays_caps_at_4`.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** `bot/main.py`.
- [ ] **Step 4: Run** full suite `pytest -v` → all PASS. Then live test locally: `.venv/Scripts/python -m bot.main`; in channel `512513778663817253`: say `하이 윤수` → bot answers in 1~3 short messages; say something without 하이 → it continues; plain `윤수` in a fresh session → no reply; wait 5~10 min → farewell. (For a quick check, temporarily run with `timeout_range=(20, 30)` via env `SESSION_TIMEOUT_RANGE=20,30`, read in `main.py` only; default 300,600.)
- [ ] **Step 5: Commit** `git commit -m "feat: discord bot wiring"`.

---

### Task 10: Deploy to VPS

**Files:**
- Create: `deploy/yunsoo-bot.service`, `deploy/install.sh`, `README.md`

**Interfaces:**
- Consumes: whole repo; SSH alias `yunsoo-vps` (root, Debian 12, Python 3.11.2).
- Produces: systemd unit `yunsoo-bot` running `/opt/yunsoo-bot/.venv/bin/python -m bot.main` with `WorkingDirectory=/opt/yunsoo-bot`, `Restart=always`, `RestartSec=10`, `EnvironmentFile` not used (bot reads `/opt/yunsoo-bot/.env`).
- `install.sh` (run on server, idempotent): `apt-get install -y git python3-venv`; clone `https://github.com/Mino7406/Yunsoo_Bot.git` to `/opt/yunsoo-bot` or `git pull`; create venv; `pip install --no-cache-dir -r requirements.txt` (no-cache: 3GB disk); install + enable + restart the unit.
- `README.md`: what the bot does, local setup (`.env` keys), build persona data, run tests, deploy steps (push, then `ssh yunsoo-vps 'bash /opt/yunsoo-bot/deploy/install.sh'`, `scp` of `.env` and `persona_data/`). No private data or real chat lines in README.

- [ ] **Step 1: Push** — `git push -u origin main` (first push to the empty GitHub repo; ask the user before pushing).
- [ ] **Step 2: Copy secrets and persona data** — `ssh yunsoo-vps 'mkdir -p /opt/yunsoo-bot'`; `scp .env yunsoo-vps:/opt/yunsoo-bot/.env`; `scp -r persona_data yunsoo-vps:/opt/yunsoo-bot/` (install.sh must not delete them: clone into an empty dir only if `.git` absent, using `git init` + `git remote add` + `git pull` when the dir already has files).
- [ ] **Step 3: Install** — `ssh yunsoo-vps 'bash -s' < deploy/install.sh` → ends with `systemctl status yunsoo-bot` showing `active (running)`.
- [ ] **Step 4: Verify** — `ssh yunsoo-vps 'journalctl -u yunsoo-bot -n 30 --no-pager; free -m'` → login line present, RSS of the process < 200MB (`ps -o rss= -C python`); bot shows online in Discord and answers `하이 윤수`. Stop the local bot first so only one instance runs.
- [ ] **Step 5: Commit** `git add deploy/ README.md && git commit -m "feat: VPS deployment scripts" && git push`.
