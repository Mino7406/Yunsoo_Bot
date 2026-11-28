"""Is this message worth answering? In a conversation the bot should not answer everything: when friends are talking
among themselves (not to it), a real person mostly stays out and only now and then chimes in."""
import random

from bot.persona import ChatLine, recent_reply_partner_id
from bot.trigger import is_called

CHIME_IN_P = 0.04  # how often it joins in when nobody spoke to it


def addressed(history: list[ChatLine]) -> bool:
    """Someone spoke to the bot: replied to its message, mentioned it, or called it by name."""
    return any(l.to_bot or is_called(l.text) for l in history if l.new and l.kind != "bot")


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


def should_answer(history: list[ChatLine], rng: random.Random, chime_in_p: float = CHIME_IN_P) -> bool:
    if not any(l.new and l.kind != "bot" for l in history):
        return True
    if addressed(history):
        return True
    partner_id = recent_reply_partner_id(history)
    latest_human = next((l for l in reversed(history) if l.new and l.kind != "bot"), None)
    if partner_id is not None and latest_human is not None and latest_human.author_id == partner_id:
        return True
    return rng.random() < chime_in_p
