"""LLM provider behind one small interface, so Gemini can be swapped for Claude later."""
import json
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


class LLMBlocked(Exception):
    """Safety block or empty output."""


class LLMRateLimited(Exception):
    """429 / quota exhausted."""


class Provider(Protocol):
    def generate(self, system: str, prompt: str) -> LLMReply: ...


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
    return LLMReply(True, msgs[:MAX_MESSAGES], gif if isinstance(gif, str) else None)


def _name(value) -> str:
    return getattr(value, "name", None) or str(value or "")


class GeminiProvider:
    def __init__(self, api_key: str, model: str, client=None):
        from google import genai
        from google.genai import types

        self._types = types
        self._model = model
        self._client = client or genai.Client(api_key=api_key)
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

    def generate(self, system: str, prompt: str) -> LLMReply:
        from google.genai import errors

        config = self._types.GenerateContentConfig(
            system_instruction=system,
            response_mime_type="application/json",
            response_schema=self._schema,
            safety_settings=self._safety,
        )
        try:
            resp = self._client.models.generate_content(model=self._model, contents=prompt, config=config)
        except errors.ClientError as e:
            if e.code == 429:
                raise LLMRateLimited(str(e)) from e
            raise
        feedback = getattr(resp, "prompt_feedback", None)
        if feedback is not None and getattr(feedback, "block_reason", None):
            raise LLMBlocked(_name(feedback.block_reason))
        cands = getattr(resp, "candidates", None) or []
        if cands and _name(getattr(cands[0], "finish_reason", None)) in _BLOCK_FINISH:
            raise LLMBlocked(_name(cands[0].finish_reason))
        return parse_reply(getattr(resp, "text", None))


def make_provider(cfg: Config) -> Provider:
    if cfg.llm_provider == "gemini":
        return GeminiProvider(cfg.gemini_api_key, cfg.llm_model)
    raise ValueError(f"unknown LLM_PROVIDER: {cfg.llm_provider}")
