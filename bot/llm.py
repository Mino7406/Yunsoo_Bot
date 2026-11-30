"""LLM provider behind one small interface, so Gemini can be swapped for Claude later."""
import json
import logging
import time
from dataclasses import dataclass
from typing import Protocol

from config import Config

log = logging.getLogger("yunsoo.llm")
MAX_MESSAGES = 3
# Marks where the part of a system prompt that never changes between calls ends. Claude caches everything before it
# (a cache read costs a tenth of normal input), Gemini just ignores the mark.
CACHE_BREAK = "\n\n<<<CACHE_BREAK>>>\n\n"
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


@dataclass
class SearchAnswer:
    messages: list[str]
    source: str | None  # first cited/visited URL, shown so friends can check


class LLMBlocked(Exception):
    """Safety block or empty output."""


class LLMRateLimited(Exception):
    """429 / quota exhausted."""


class LLMUnavailable(Exception):
    """Server-side error (5xx, e.g. 503 high demand) that persisted after retries."""


SERVER_RETRY_DELAYS = (2.0, 5.0)
CAPTION_PROMPT = ("디스코드 단톡방에 올라온 이미지(사진·짤·스티커·이모지)다. 뭐가 보이는지, 무슨 밈·분위기인지, "
                  "글자가 있으면 그 글자까지 한국어 한 줄(40자 이내)로만 설명해라. 설명만 출력.")


class Provider(Protocol):
    def generate(self, system: str, prompt: str, images: list[str] | None = None) -> LLMReply: ...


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
    if not data.get("reply"):  # no words, but it may still react to the message or learn a correction
        return LLMReply(False, [], None, reply_to, reaction, learn, situation, sticker, to_me)
    msgs = [str(m).strip() for m in data.get("messages") or [] if str(m).strip()]
    gif = data.get("gif") or None
    return LLMReply(True, msgs[:MAX_MESSAGES], gif if isinstance(gif, str) else None, reply_to, reaction, learn, situation, sticker, to_me)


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

    def complete(self, system: str, prompt: str, max_tokens: int = 1500) -> str:
        """Free-form text (no chat JSON schema): used for jobs like summing up what the galleries are saying."""
        from google.genai import errors

        config = self._types.GenerateContentConfig(system_instruction=system, max_output_tokens=max_tokens, safety_settings=self._safety)
        try:
            return (self._client.models.generate_content(model=self._model, contents=prompt, config=config).text or "").strip()
        except errors.ClientError as e:
            raise (LLMRateLimited(str(e)) if e.code == 429 else e) from e
        except errors.ServerError as e:
            raise LLMUnavailable(str(e)) from e

    def generate(self, system: str, prompt: str, images: list[str] | None = None) -> LLMReply:
        from google.genai import errors  # images are not sent to Gemini

        config = self._types.GenerateContentConfig(
            system_instruction=system.replace(CACHE_BREAK, "\n\n"),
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
    """Anthropic Messages API. Structured JSON output, low effort (short chat replies)."""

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
            "learn": {"type": "string"},
        },
        "required": ["situation", "reply", "reply_to", "messages", "gif", "reaction", "learn", "sticker", "to_me"],
        "additionalProperties": False,
    }

    def __init__(self, api_key: str, model: str, client=None, strong_model: str = ""):
        import anthropic

        self._model = model
        self.strong_model = strong_model  # used only for calls that pass strong=True (answers aimed at the bot); "" = always `model`
        # short timeout: one hung call must not stall every channel for minutes
        self._client = client or anthropic.Anthropic(api_key=api_key, timeout=30, max_retries=1)
        self._cache_ttl: str | None = "1h"  # replies come in bursts with gaps: an hour keeps the persona cached between them

    def _system(self, system: str):
        """The persona part before CACHE_BREAK as a cached block, the part that changes every call after it."""
        if CACHE_BREAK not in system:
            return system
        static, dynamic = system.split(CACHE_BREAK, 1)
        control = {"type": "ephemeral", **({"ttl": self._cache_ttl} if self._cache_ttl else {})}
        return [{"type": "text", "text": static, "cache_control": control}, {"type": "text", "text": dynamic}]

    @staticmethod
    def _log_usage(resp) -> None:
        u = getattr(resp, "usage", None)
        if u is not None:
            log.info("tokens in=%s cache_read=%s cache_write=%s out=%s", getattr(u, "input_tokens", "?"),
                     getattr(u, "cache_read_input_tokens", 0), getattr(u, "cache_creation_input_tokens", 0),
                     getattr(u, "output_tokens", "?"))

    def generate(self, system: str, prompt: str, images: list[str] | None = None, strong: bool = False) -> LLMReply:
        import anthropic

        model = (self.strong_model if strong else "") or self._model
        content: str | list[dict] = prompt
        if images:  # photos, stickers, server emojis, GIF previews in the new messages
            content = [{"type": "image", "source": {"type": "url", "url": u}} for u in images]
            content.append({"type": "text", "text": prompt})
        try:
            try:
                resp = self._create(system, content, model)
            except anthropic.BadRequestError as e:
                if self._cache_ttl and ("ttl" in str(e).lower() or "cache_control" in str(e).lower()):
                    log.warning("1h prompt cache refused (%s): falling back to the default 5 minutes", e)
                    self._cache_ttl = None
                    resp = self._create(system, content, model)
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
        if resp.stop_reason == "refusal":
            raise LLMBlocked("refusal")
        self._log_usage(resp)
        text = "".join(b.text for b in resp.content if getattr(b, "type", "") == "text")
        return parse_reply(text)

    def _create(self, system: str, content, model: str | None = None):
        return self._client.messages.create(
            model=model or self._model,
            max_tokens=2048,
            system=self._system(system),
            messages=[{"role": "user", "content": content}],
            output_config={"effort": "low", "format": {"type": "json_schema", "schema": self.SCHEMA}},
        )

    def complete(self, system: str, prompt: str, max_tokens: int = 1500) -> str:
        """Free-form text (no chat JSON schema): used for jobs like summing up what the galleries are saying."""
        import anthropic

        try:
            # thinking off: with it on, a small token budget can all go to thinking and leave no answer text at all
            resp = self._client.messages.create(model=self._model, max_tokens=max_tokens, system=system, thinking={"type": "disabled"},
                                                messages=[{"role": "user", "content": prompt}])
        except anthropic.RateLimitError as e:
            raise LLMRateLimited(str(e)) from e
        except anthropic.BadRequestError as e:
            if "credit balance" in str(e).lower():
                raise LLMRateLimited(str(e)) from e
            raise
        except (anthropic.InternalServerError, anthropic.APIConnectionError) as e:
            raise LLMUnavailable(str(e)) from e
        self._log_usage(resp)
        return "".join(b.text for b in resp.content if getattr(b, "type", "") == "text").strip()

    def search_answer(self, system: str, prompt: str, domains: tuple[str, ...]) -> SearchAnswer:
        """Answer a factual question with Claude's web search (trusted domains first when given)."""
        import anthropic

        # basic tool: the 20260209 variant spent its first search on an invalid_tool_input error every time (tested)
        tool = {"type": "web_search_20250305", "name": "web_search", "max_uses": 3}
        if domains:
            tool["allowed_domains"] = list(domains)
        try:
            resp = self._client.messages.create(
                model=self._model, max_tokens=2048, system=system,
                messages=[{"role": "user", "content": prompt}],
                tools=[tool], output_config={"effort": "low"},
            )
        except anthropic.RateLimitError as e:
            raise LLMRateLimited(str(e)) from e
        except anthropic.BadRequestError as e:
            if "credit balance" in str(e).lower():
                raise LLMRateLimited(str(e)) from e
            raise
        except (anthropic.InternalServerError, anthropic.APIConnectionError) as e:
            raise LLMUnavailable(str(e)) from e
        if resp.stop_reason == "refusal":
            raise LLMBlocked("refusal")
        texts, final, source = [], [], None
        for b in resp.content:
            btype = getattr(b, "type", "")
            if btype == "text":
                texts.append(b.text)
                final.append(b.text)
                for c in getattr(b, "citations", None) or []:
                    source = source or getattr(c, "url", None)
            elif btype == "web_search_tool_result":
                final = []  # whatever was said before/between searches ("검색해볼게") is not part of the answer
                if source is None:
                    results = b.content if isinstance(getattr(b, "content", None), list) else []
                    source = next((getattr(r, "url", None) for r in results if getattr(r, "url", None)), None)
        lines = [l.strip() for l in "".join(final or texts).splitlines() if l.strip()]
        if not lines:
            raise LLMBlocked("empty output")
        return SearchAnswer(lines[:MAX_MESSAGES], source)


    def describe_image(self, url: str) -> str:
        """One short Korean caption for a photo/sticker/emoji/GIF preview, written into the chat history."""
        import anthropic

        try:
            resp = self._client.messages.create(
                model=self._model, max_tokens=512, output_config={"effort": "low"},
                messages=[{"role": "user", "content": [
                    {"type": "image", "source": {"type": "url", "url": url}},
                    {"type": "text", "text": CAPTION_PROMPT}]}],
            )
        except anthropic.APIError:
            return ""
        return " ".join("".join(b.text for b in resp.content if getattr(b, "type", "") == "text").split())[:80]


def make_provider(cfg: Config) -> Provider:
    if cfg.llm_provider == "gemini":
        return GeminiProvider(cfg.gemini_api_key, cfg.llm_model)
    if cfg.llm_provider == "claude":
        return ClaudeProvider(cfg.anthropic_api_key, cfg.llm_model, strong_model=cfg.llm_strong_model)
    raise ValueError(f"unknown LLM_PROVIDER: {cfg.llm_provider}")
