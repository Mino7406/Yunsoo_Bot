"""LLM provider behind one small interface, so Gemini can be swapped for Claude later."""
import json
import logging
import re
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Protocol

from config import Config

log = logging.getLogger("yunsoo.llm")
MAX_MESSAGES = 4          # what an answer may need at most (Warframe builds); ordinary chat is cut shorter by the responder
# Marks where the part of a system prompt that never changes between calls ends. Claude caches everything before it
# (a cache read costs a tenth of normal input), Gemini just ignores the mark.
CACHE_BREAK = "\n\n<<<CACHE_BREAK>>>\n\n"
# ...and where the part ends that is worth keeping for five minutes only: what changes now and then (a new fact, a 👎), or the voice of
# an answer that is not asked for all the time. Writing an hour's copy costs double the normal input, one for five minutes a quarter more.
WARM_BREAK = "\n\n<<<WARM_BREAK>>>\n\n"
# The kinds of job, each with a model of its own (config.py): what the friends read, what has to be looked up and got right, and the
# small jobs behind the scenes (summing up, sorting, captions). Gemini does all of them with one model.
CHAT, RESEARCH, SMALL = "chat", "research", "small"
_BLOCK_FINISH = {"SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII"}


@dataclass
class LLMReply:
    reply: bool
    messages: list[str]
    gif: str | None
    reply_to: int | None = None  # number of the ▶ message being answered
    reaction: str | None = None  # emoji to react to that message with
    learn: str | None = None     # a fact a friend just taught/corrected, to remember
    situation: str | None = None  # the model's own one-line read of who is talking about what (kept for the log)
    sticker: str | None = None    # name of a server sticker to send (like an emoji, now and then)
    to_me: bool | None = None     # the model's own call: is the new message meant for the bot (False = friends talking among themselves)
    look_up: bool | None = None   # the model's own call: a fact of the outside world was asked that it is not sure of (None = it was not asked)


@dataclass
class Finding:
    """One thing a web page was cited for."""
    text: str
    url: str
    title: str = ""
    quote: str = ""          # the words on the page it rests on
    day: date | None = None  # when the page was last changed, if the search knows
    mode: str = ""           # of a patch note: the mode of the game this part of it is about (bot/games/modes.py)


@dataclass
class Research:
    findings: list[Finding]
    unknown: list[str] = field(default_factory=list)  # what it looked for and could not confirm
    text: str = ""


UNCONFIRMED = "확인 못 함:"  # how a line starts that says what could not be confirmed
_AGO_RE = re.compile(r"(\d+)\s+(hour|day|week|month|year)s?\s+ago", re.I)
_AGO_DAYS = {"hour": 0, "day": 1, "week": 7, "month": 30, "year": 365}


def page_day(age: str | None) -> date | None:
    """The day in a search result's page_age ("April 30, 2025", "2025-04-30", "3 days ago")."""
    age = (age or "").strip()
    ago = _AGO_RE.fullmatch(age)
    if ago:
        return date.today() - timedelta(days=int(ago.group(1)) * _AGO_DAYS[ago.group(2).lower()])
    for text, form in ((age, "%B %d, %Y"), (age, "%b %d, %Y"), (age[:10], "%Y-%m-%d")):
        try:
            return datetime.strptime(text, form).date()
        except ValueError:
            pass
    return None


def read_research(blocks: list) -> Research:
    """The lines of a searched answer that cite a page, each with that page. A line without a citation is the model's own word (or a
    page that merely came up in the results), so it is no finding."""
    days: dict[str, date | None] = {}
    lines: list[tuple[str, list]] = [("", [])]
    for b in blocks:
        if getattr(b, "type", "") != "text":
            failed = getattr(getattr(b, "content", None), "error_code", None)
            if failed:
                log.warning("web search error: %s", failed)
            for r in b.content if isinstance(getattr(b, "content", None), list) else []:
                if getattr(r, "url", None):
                    days[r.url] = page_day(getattr(r, "page_age", None))
            lines.append(("", []))   # what is said after a search is a new line
            continue
        cites = [c for c in getattr(b, "citations", None) or [] if getattr(c, "url", None)]
        for i, part in enumerate(b.text.split("\n")):
            if i:
                lines.append(("", []))
            text, had = lines[-1]
            lines[-1] = (text + part, had + (cites if part.strip() else []))
    out = Research([], [], "\n".join(t.strip() for t, _ in lines if t.strip()))
    for text, cites in lines:
        text = text.strip().lstrip("-*• ").strip()
        if text.startswith(UNCONFIRMED):
            out.unknown.append(text[len(UNCONFIRMED):].strip())
        elif text and cites:
            c = cites[0]
            out.findings.append(Finding(text, c.url, getattr(c, "title", None) or "", getattr(c, "cited_text", None) or "", days.get(c.url)))
    return out


class LLMBlocked(Exception):
    """Safety block or empty output."""


class LLMRateLimited(Exception):
    """429 / quota exhausted."""


class LLMUnavailable(Exception):
    """Server-side error (5xx, e.g. 503 high demand) that persisted after retries."""


SERVER_RETRY_DELAYS = (2.0, 5.0)
MAX_SEARCHES = 4          # per question: enough to look a name up and check it on a second page
MAX_RESUMES = 2
THINKING_ROOM = 2000      # what the model thinks counts toward max_tokens: this much on top of what the answer itself may need
RESEARCH_TIMEOUT_S = 60   # several searches in one call take longer than a chat reply
CAPTION_PROMPT = ("디스코드 단톡방에 올라온 이미지(사진·짤·스티커·이모지)다. 뭐가 보이는지, 무슨 밈·분위기인지, "
                  "글자가 있으면 그 글자까지 한국어 한 줄(40자 이내)로만 설명해라. 설명만 출력.")


class Provider(Protocol):
    def generate(self, system: str, prompt: str, images: list[str] | None = None, tier: str = CHAT) -> LLMReply: ...


def parse_reply(raw: str | None) -> LLMReply:
    raw = (raw or "").strip()
    if not raw:
        raise LLMBlocked("empty output")
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        data = None
    if not isinstance(data, dict):
        lines = [l.strip() for l in raw.splitlines() if l.strip()]
        return LLMReply(True, lines[:MAX_MESSAGES], None)
    reply_to = data.get("reply_to")
    reply_to = reply_to if isinstance(reply_to, int) else None
    reaction = data.get("reaction") or None
    reaction = reaction if isinstance(reaction, str) else None
    learn = str(data.get("learn") or "").strip() or None
    situation = str(data.get("situation") or "").strip() or None
    sticker = data.get("sticker")
    sticker = sticker.strip() or None if isinstance(sticker, str) else None
    to_me = data.get("to_me") if isinstance(data.get("to_me"), bool) else None
    look_up = data.get("look_up") if isinstance(data.get("look_up"), bool) else None
    if not data.get("reply"):  # no words, but it may still react to the message or learn a correction
        return LLMReply(False, [], None, reply_to, reaction, learn, situation, sticker, to_me, look_up)
    msgs = [str(m).strip() for m in data.get("messages") or [] if str(m).strip()]
    gif = data.get("gif") or None
    return LLMReply(True, msgs[:MAX_MESSAGES], gif if isinstance(gif, str) else None, reply_to, reaction, learn, situation, sticker, to_me, look_up)


def _name(value) -> str:
    return getattr(value, "name", None) or str(value or "")


class GeminiProvider:
    def __init__(self, api_key: str, model: str, client=None):
        from google import genai
        from google.genai import types

        self._types = types
        self._model = model
        self._client = client or genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=30_000))
        cats = [types.HarmCategory.HARM_CATEGORY_HARASSMENT, types.HarmCategory.HARM_CATEGORY_HATE_SPEECH,
                types.HarmCategory.HARM_CATEGORY_SEXUALLY_EXPLICIT, types.HarmCategory.HARM_CATEGORY_DANGEROUS_CONTENT]
        self._safety = [types.SafetySetting(category=c, threshold=types.HarmBlockThreshold.OFF) for c in cats]
        self._schema = types.Schema(
            type=types.Type.OBJECT,
            properties={
                "reply": types.Schema(type=types.Type.BOOLEAN),
                "messages": types.Schema(type=types.Type.ARRAY, items=types.Schema(type=types.Type.STRING)),
                "gif": types.Schema(type=types.Type.STRING, nullable=True),
            },
            required=["reply", "messages"],
        )

    def complete(self, system: str, prompt: str, max_tokens: int = 1500, tier: str = SMALL) -> str:
        """Free-form text (no chat JSON schema): used for jobs like summing up what the galleries are saying."""
        from google.genai import errors

        config = self._types.GenerateContentConfig(system_instruction=system, max_output_tokens=max_tokens, safety_settings=self._safety)
        try:
            return (self._client.models.generate_content(model=self._model, contents=prompt, config=config).text or "").strip()
        except errors.ClientError as e:
            raise (LLMRateLimited(str(e)) if e.code == 429 else e) from e
        except errors.ServerError as e:
            raise LLMUnavailable(str(e)) from e

    def generate(self, system: str, prompt: str, images: list[str] | None = None, tier: str = CHAT) -> LLMReply:
        from google.genai import errors  # images are not sent to Gemini

        config = self._types.GenerateContentConfig(
            system_instruction=system.replace(CACHE_BREAK, "\n\n").replace(WARM_BREAK, "\n\n"),
            response_mime_type="application/json",
            response_schema=self._schema,
            safety_settings=self._safety,
        )
        for attempt in range(len(SERVER_RETRY_DELAYS) + 1):
            try:
                resp = self._client.models.generate_content(model=self._model, contents=prompt, config=config)
                break
            except errors.ClientError as e:
                if e.code == 429:
                    raise LLMRateLimited(str(e)) from e
                raise
            except errors.ServerError as e:
                if attempt == len(SERVER_RETRY_DELAYS):
                    raise LLMUnavailable(str(e)) from e
                time.sleep(SERVER_RETRY_DELAYS[attempt])
        feedback = getattr(resp, "prompt_feedback", None)
        if feedback is not None and getattr(feedback, "block_reason", None):
            raise LLMBlocked(_name(feedback.block_reason))
        cands = getattr(resp, "candidates", None) or []
        if cands and _name(getattr(cands[0], "finish_reason", None)) in _BLOCK_FINISH:
            raise LLMBlocked(_name(cands[0].finish_reason))
        return parse_reply(getattr(resp, "text", None))


class ClaudeProvider:
    """Anthropic Messages API. Structured JSON output, low effort (short chat replies). Each kind of job has its model (CHAT, RESEARCH,
    SMALL). Thinking is never switched off: Opus and Sonnet 5.6 refuse such a call."""

    SCHEMA = {
        "type": "object",
        "properties": {
            "situation": {"type": "string"},
            "reply": {"type": "boolean"},
            "reply_to": {"type": "integer"},
            "messages": {"type": "array", "items": {"type": "string"}},
            "gif": {"type": "string"},
            "reaction": {"type": "string"},
            "sticker": {"type": "string"},
            "to_me": {"type": "boolean"},
            "look_up": {"type": "boolean"},
            "learn": {"type": "string"},
        },
        "required": ["situation", "reply", "reply_to", "messages", "gif", "reaction", "learn", "sticker", "to_me", "look_up"],
        "additionalProperties": False,
    }

    def __init__(self, api_key: str, model: str, client=None, research_model: str = "", small_model: str = ""):
        import anthropic

        self._models = {CHAT: model, RESEARCH: research_model or model, SMALL: small_model or model}
        # short timeout: one hung call must not stall every channel for minutes
        self._client = client or anthropic.Anthropic(api_key=api_key, timeout=30, max_retries=1)
        self._cache_ttl: str | None = "1h"  # replies come in bursts with gaps: an hour keeps the persona cached between them

    def _system(self, system: str):
        """The part before CACHE_BREAK as a cached block, the one up to WARM_BREAK as one kept for five minutes (a prompt may have either,
        both or none), and the part that changes every call after them."""
        blocks, rest = [], system
        if CACHE_BREAK in rest:
            static, rest = rest.split(CACHE_BREAK, 1)
            blocks.append({"type": "text", "text": static, "cache_control": {"type": "ephemeral", **({"ttl": self._cache_ttl} if self._cache_ttl else {})}})
        if WARM_BREAK in rest:
            warm, rest = rest.split(WARM_BREAK, 1)
            blocks.append({"type": "text", "text": warm, "cache_control": {"type": "ephemeral"}})
        return [*blocks, {"type": "text", "text": rest}] if blocks else system

    @staticmethod
    def _log_usage(resp, model: str) -> None:
        u = getattr(resp, "usage", None)
        if u is not None:
            log.info("tokens in=%s cache_read=%s cache_write=%s out=%s model=%s", getattr(u, "input_tokens", "?"),
                     getattr(u, "cache_read_input_tokens", 0), getattr(u, "cache_creation_input_tokens", 0),
                     getattr(u, "output_tokens", "?"), model)

    def generate(self, system: str, prompt: str, images: list[str] | None = None, tier: str = CHAT) -> LLMReply:
        import anthropic

        model = self._models[tier]
        content: str | list[dict] = prompt
        if images:  # photos, stickers, server emojis, GIF previews in the new messages
            content = [{"type": "image", "source": {"type": "url", "url": u}} for u in images]
            content.append({"type": "text", "text": prompt})
        try:
            try:
                resp = self._create(model, system, content)
            except anthropic.BadRequestError as e:
                if self._cache_ttl and ("ttl" in str(e).lower() or "cache_control" in str(e).lower()):
                    log.warning("1h prompt cache refused (%s): falling back to the default 5 minutes", e)
                    self._cache_ttl = None
                    resp = self._create(model, system, content)
                else:
                    raise
        except anthropic.RateLimitError as e:
            raise LLMRateLimited(str(e)) from e
        except anthropic.BadRequestError as e:
            if "credit balance" in str(e).lower():
                raise LLMRateLimited(str(e)) from e
            raise
        except (anthropic.InternalServerError, anthropic.APIConnectionError) as e:
            raise LLMUnavailable(str(e)) from e
        self._log_usage(resp, model)
        if resp.stop_reason in ("refusal", "max_tokens", "schema_enforcement_failed"):   # half a JSON must never reach the chat
            raise LLMBlocked(resp.stop_reason)
        text = "".join(b.text for b in resp.content if getattr(b, "type", "") == "text")
        return parse_reply(text)

    def _create(self, model: str, system: str, content):
        return self._client.messages.create(
            model=model,
            max_tokens=2048 + THINKING_ROOM,
            system=self._system(system),
            messages=[{"role": "user", "content": content}],
            output_config={"effort": "low", "format": {"type": "json_schema", "schema": self.SCHEMA}},
        )

    def complete(self, system: str, prompt: str, max_tokens: int = 1500, tier: str = SMALL) -> str:
        """Free-form text (no chat JSON schema): used for jobs like summing up what the galleries are saying."""
        import anthropic

        model = self._models[tier]
        try:
            resp = self._client.messages.create(model=model, max_tokens=max_tokens + THINKING_ROOM, system=system,
                                                output_config={"effort": "low"}, messages=[{"role": "user", "content": prompt}])
        except anthropic.RateLimitError as e:
            raise LLMRateLimited(str(e)) from e
        except anthropic.BadRequestError as e:
            if "credit balance" in str(e).lower():
                raise LLMRateLimited(str(e)) from e
            raise
        except (anthropic.InternalServerError, anthropic.APIConnectionError) as e:
            raise LLMUnavailable(str(e)) from e
        self._log_usage(resp, model)
        return "".join(b.text for b in resp.content if getattr(b, "type", "") == "text").strip()

    def research(self, system: str, prompt: str, domains: tuple[str, ...] = ()) -> Research:
        """Look something up with Claude's web search (the whole web, or only the given sites) and keep what the pages are cited for."""
        import anthropic

        # basic tool: the 20260209 variant spent its first search on an invalid_tool_input error every time (tested)
        tool = {"type": "web_search_20250305", "name": "web_search", "max_uses": MAX_SEARCHES}
        if domains:
            tool["allowed_domains"] = list(domains)
        model = self._models[RESEARCH]
        messages: list[dict] = [{"role": "user", "content": prompt}]
        blocks: list = []
        try:
            for _ in range(MAX_RESUMES + 1):
                resp = self._client.messages.create(
                    model=model, max_tokens=8000, system=system, messages=messages,
                    tools=[tool], output_config={"effort": "medium"}, timeout=RESEARCH_TIMEOUT_S,
                )
                self._log_usage(resp, model)
                if resp.stop_reason == "refusal":
                    raise LLMBlocked("refusal")
                blocks += resp.content
                if resp.stop_reason != "pause_turn":
                    break
                messages = [*messages, {"role": "assistant", "content": resp.content}]   # a long search is handed back halfway
        except anthropic.RateLimitError as e:
            raise LLMRateLimited(str(e)) from e
        except anthropic.BadRequestError as e:
            if "credit balance" in str(e).lower():
                raise LLMRateLimited(str(e)) from e
            raise LLMUnavailable(str(e)) from e   # e.g. a site that does not let the search in: the caller goes on without it
        except (anthropic.InternalServerError, anthropic.APIConnectionError) as e:
            raise LLMUnavailable(str(e)) from e
        return read_research(blocks)

    def describe_image(self, url: str, prompt: str = CAPTION_PROMPT) -> str:
        """One short Korean caption for a photo/sticker/emoji/GIF preview, written into the chat history."""
        import anthropic

        model = self._models[SMALL]
        try:
            resp = self._client.messages.create(
                model=model, max_tokens=512 + THINKING_ROOM, output_config={"effort": "low"},
                messages=[{"role": "user", "content": [
                    {"type": "image", "source": {"type": "url", "url": url}},
                    {"type": "text", "text": prompt}]}],
            )
        except anthropic.APIError:
            return ""
        self._log_usage(resp, model)
        return " ".join("".join(b.text for b in resp.content if getattr(b, "type", "") == "text").split())[:80]


def make_provider(cfg: Config) -> Provider:
    if cfg.llm_provider == "gemini":
        return GeminiProvider(cfg.gemini_api_key, cfg.llm_model)
    if cfg.llm_provider == "claude":
        return ClaudeProvider(cfg.anthropic_api_key, cfg.llm_model, research_model=cfg.llm_research_model, small_model=cfg.llm_small_model)
    raise ValueError(f"unknown LLM_PROVIDER: {cfg.llm_provider}")
