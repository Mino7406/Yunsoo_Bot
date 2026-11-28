# 대화 자연스러움 개선 Implementation Plan

> **For agentic workers:** inline execution in this session; follow the approved design and this plan.

**Goal:** Keep 윤수봇 on Claude by default, prevent replies to another person's conversation, and preserve natural follow-ups with the same person.

**Architecture:** Resolve the human author targeted by a bot reply from Discord message references and carry that relationship into conversation history. Use the relationship in both the answer gate and the prompt's flowing-conversation check; make Claude the default provider when configuration omits `LLM_PROVIDER`.

**Tech Stack:** Python, discord.py, Anthropic API.

**Spec:** `docs/superpowers/specs/2026-11-28-conversation-quality-design.md`

## Global Constraints

- Keep the current Claude model and API integration.
- Keep direct calls, mentions, and replies to bot messages answerable.
- A bot's last message alone must not make another friend its conversation partner.
- Preserve unprompted participation settings and existing provider overrides.

## Review Focus

- A different friend speaks after the bot replied to someone: the bot stays out.
- The same friend continues after the bot replied to them: the exchange can continue.
- A direct mention or reply to the bot remains answerable regardless of the prior speaker.
- Bot replies without a Discord reference do not acquire an invented conversation partner.
- Missing provider configuration selects Claude while explicit supported provider configuration still works.

---

### Task 1: Track the conversation partner and gate continuation

**Files:**
- Modify: `bot/persona.py` (`ChatLine`, `is_flowing`)
- Modify: `bot/main.py` (`_history`)
- Modify: `bot/engage.py` (`should_answer`)
- Modify: `tests/test_main_helpers.py` (keep the bare-greeting assertion aligned with its reply reference)

**Interfaces:**
- Add `ChatLine.reply_to_author_id: int | None = None`, populated on bot lines when their Discord reply reference resolves to a human history line.
- Add a small shared helper in `bot/persona.py` to resolve the most recent bot reply's target author from recent bot lines; use it in `engage.py` and `is_flowing`.

- [x] Resolve each bot reply's referenced human author in `_history` after all history lines and message IDs are available. If the latest bot answer was not quoted, carry its partner forward only when the latest human message is from that same person.
- [x] Change `should_answer` so explicit calls/replies still answer, and an undirected continuation after a bot reply is eligible only when its target author sent the latest message; keep the existing low-probability chime-in behavior when no active exchange applies.
- [x] Change `is_flowing` to attach its continuation prompt only when a new message comes from the human targeted by the recent bot reply.
- [x] Make the bare-invocation greeting a non-pinging Discord reply to the invoking message so the first conversation turn also retains its partner.
- [x] Review the five cases above against the resulting code paths; do not add or run automated tests unless separately requested.

### Task 2: Make Claude the missing-config default

**Files:**
- Modify: `config.py` (`load_config` default provider)
- Modify: `tests/test_config.py` (update the existing default expectation only)

**Interfaces:**
- `load_config` continues to honor an explicit `LLM_PROVIDER` and `LLM_MODEL`.
- With no `LLM_PROVIDER`, select `claude` and its existing default model.

- [x] Change the implicit provider default from `gemini` to `claude`.
- [x] Update the existing config default assertions to expect Claude; do not run the test suite.
- [x] Inspect the final diff and `git -c core.whitespace=cr-at-eol diff --check`, excluding the pre-existing untracked `image.png`.

## Execution Ledger

- Ruling: Carry an unquoted bot reply's partner forward only when the most recent human author matches the previous bot reply's partner — the existing quote policy intentionally omits quotes for clear same-person replies, and this preserves that flow without treating a different speaker as the recipient — cost if wrong: a same-person continuation without a retained reference may stay unanswered.
- Ruling: Make the canned greeting reply to the invocation with mention suppression — this gives the existing reply-reference mechanism a partner from the first turn without adding session state — cost if wrong: Discord displays the greeting as a quoted reply where it used to be a plain message.
- Task 1: Implemented; static case review completed, automated tests not run.
- Task 2: Implemented; existing config expectation updated, automated tests not run.
