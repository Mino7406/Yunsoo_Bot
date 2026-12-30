"""Is this message worth answering? In a conversation the bot should not answer everything: when friends are talking
among themselves (not to it), a real person mostly stays out and only now and then chimes in."""
import random

from bot.persona import ChatLine, line_called, recent_reply_partner_id
from bot.trigger import is_called

CHIME_IN_P = 0.04  # how often it joins in when nobody spoke to it


def addressed(history: list[ChatLine]) -> bool:
    """Someone spoke to the bot: replied to its message, mentioned it, or called it by name."""
    return any(l.to_bot or line_called(l) for l in history if l.new and l.kind != "bot")


def bot_just_spoke(history: list[ChatLine]) -> bool:
    """The bot's own line is the last thing before the new messages, so they are most likely answers to it."""
    before = [l for l in history if not l.new]
    return bool(before) and before[-1].kind == "bot"


def bot_spoke_recently(history: list[ChatLine], lines: int = 8) -> bool:
    """The bot said something in the last few lines, so what friends say about it now may be an answer / correction to it."""
    return any(l.kind == "bot" for l in history[-lines:])


def friends_talking_to_each_other(history: list[ChatLine]) -> bool:
    """Two or more different friends spoke in the new batch and none of it was aimed at the bot: a back-and-forth between them,
    even if the bot's line happens to sit right before it."""
    return len({l.author_id or l.author for l in history if l.new and l.kind != "bot"}) >= 2


def bot_talked_to(history: list[ChatLine], lines: int = 8) -> int | None:
    """Who the bot was last answering when its line has no reply link: the author of the message just before its last line,
    if that line is among the last few and nobody else spoke in between."""
    last_bot = next((i for i in range(len(history) - 1, -1, -1) if history[i].kind == "bot"), None)
    if last_bot is None or len(history) - last_bot > lines:
        return None
    before = next((l for l in reversed(history[:last_bot]) if l.kind != "bot"), None)
    return (before.author_id or None) if before is not None else None


def should_answer(history: list[ChatLine], rng: random.Random, chime_in_p: float = CHIME_IN_P) -> bool:
    said = [l for l in history if l.new and l.kind != "bot"]
    if not said:
        return True
    if addressed(history):
        return True
    if all(l.aside for l in said):
        return False  # somebody goes on talking to the friend they just replied to
    # the person the bot was talking with said something in this batch, even if another friend spoke after them: still theirs
    new_authors = {l.author_id for l in said if l.author_id and not l.aside}
    partner_id = recent_reply_partner_id(history)
    if partner_id is not None and partner_id in new_authors:
        return True
    talked_to = bot_talked_to(history)
    if talked_to is not None and talked_to in new_authors:
        return True   # the bot's line carried no Discord reply link (e.g. the canned greeting), but it answered this person
    return rng.random() < chime_in_p
