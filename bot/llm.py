"""LLM provider behind one small interface, so Gemini can be swapped for Claude later."""
import json
import time
from dataclasses import dataclass
from typing import Protocol

from config import Config

MAX_MESSAGES = 3
_BLOCK_FINISH = {"SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII"}


@dataclass
class LLMReply:
    reply: bool
    messages: list[str]
    gif: str | None
    reply_to: int | None = None  # number of the ▶ message being answered
    reaction: str | None = None  # emoji to react to that message with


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
    if not data.get("reply"):
        return LLMReply(False, [], None)
    msgs = [str(m).strip() for m in data.get("messages") or [] if str(m).strip()]
    gif = data.get("gif") or None
    reply_to = data.get("reply_to")
    reaction = data.get("reaction") or None
    return LLMReply(True, msgs[:MAX_MESSAGES], gif if isinstance(gif, str) else None,
                    reply_to if isinstance(reply_to, int) else None,
                    reaction if isinstance(reaction, str) else None)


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

    def generate(self, system: str, prompt: str, images: list[str] | None = None) -> LLMReply:
        from google.genai import errors  # images are not sent to Gemini

        config = self._types.GenerateContentConfig(
            system_instruction=system,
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
            "reply": {"type": "boolean"},
            "reply_to": {"type": "integer"},
            "messages": {"type": "array", "items": {"type": "string"}},
            "gif": {"type": "string"},
            "reaction": {"type": "string"},
        },
        "required": ["reply", "reply_to", "messages", "gif", "reaction"],
        "additionalProperties": False,
    }

    def __init__(self, api_key: str, model: str, client=None):
        import anthropic

        self._model = model
        # short timeout: one hung call must not stall every channel for minutes
        self._client = client or anthropic.Anthropic(api_key=api_key, timeout=30, max_retries=1)

    def generate(self, system: str, prompt: str, images: list[str] | None = None) -> LLMReply:
        import anthropic

        content: str | list[dict] = prompt
        if images:  # photos, stickers, server emojis, GIF previews in the new messages
            content = [{"type": "image", "source": {"type": "url", "url": u}} for u in images]
            content.append({"type": "text", "text": prompt})
        try:
            resp = self._client.messages.create(
                model=self._model,
                max_tokens=2048,
                system=system,
                messages=[{"role": "user", "content": content}],
                output_config={"effort": "low", "format": {"type": "json_schema", "schema": self.SCHEMA}},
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
        text = "".join(b.text for b in resp.content if getattr(b, "type", "") == "text")
        return parse_reply(text)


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
        texts, source = [], None
        for b in resp.content:
            btype = getattr(b, "type", "")
            if btype == "text":
                texts.append(b.text)
                for c in getattr(b, "citations", None) or []:
                    source = source or getattr(c, "url", None)
            elif btype == "web_search_tool_result" and source is None:
                results = b.content if isinstance(getattr(b, "content", None), list) else []
                source = next((getattr(r, "url", None) for r in results if getattr(r, "url", None)), None)
        lines = [l.strip() for l in "".join(texts).splitlines() if l.strip()]
        if not lines:
            raise LLMBlocked("empty output")
        return SearchAnswer(lines[:MAX_MESSAGES], source)


def make_provider(cfg: Config) -> Provider:
    if cfg.llm_provider == "gemini":
        return GeminiProvider(cfg.gemini_api_key, cfg.llm_model)
    if cfg.llm_provider == "claude":
        return ClaudeProvider(cfg.anthropic_api_key, cfg.llm_model)
    raise ValueError(f"unknown LLM_PROVIDER: {cfg.llm_provider}")
