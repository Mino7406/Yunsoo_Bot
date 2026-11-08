import random

from bot.llm import LLMBlocked, LLMRateLimited, LLMReply
from bot.persona import ChatLine, ExampleIndex
from bot.responder import QUOTA_MESSAGE, Responder
from tests.test_persona import data

HIST = [ChatLine("철수", "하이 윤수", "human")]


class Fake:
    def __init__(self, *results):
        self.results = list(results)
        self.prompts = []

    def generate(self, system, prompt):
        self.prompts.append(prompt)
        r = self.results.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def responder(provider, gif_probability=0.15, gif_enabled=True):
    d = data(gif_enabled)
    d.settings["gif_probability"] = gif_probability
    return Responder(d, ExampleIndex(d.examples), provider, rng=random.Random(0))


def test_reply_messages_passed_through():
    out = responder(Fake(LLMReply(True, ["왜 날 부름"], None))).respond(HIST)
    assert out.messages == ["왜 날 부름"] and out.gif is None and not out.end_session


def test_blocked_once_retries():
    p = Fake(LLMBlocked("x"), LLMReply(True, ["엄준"], None))
    out = responder(p).respond(HIST)
    assert out.messages == ["엄준"] and len(p.prompts) == 2


def test_blocked_twice_uses_short_reply():
    out = responder(Fake(LLMBlocked("x"), LLMBlocked("y"))).respond(HIST)
    assert len(out.messages) == 1 and out.messages[0] in ["ㅇㅇ", "흠."] and not out.end_session


def test_rate_limited_ends_session_with_quota_message():
    out = responder(Fake(LLMRateLimited("q"))).respond(HIST)
    assert out.messages == ["아. 씨12발 한도 끝남;; ㅂㅂ."] and out.end_session
    assert QUOTA_MESSAGE == "아. 씨12발 한도 끝남;; ㅂㅂ."


def test_unknown_gif_dropped():
    out = responder(Fake(LLMReply(True, ["ㅋㅋ"], "https://tenor.com/view/made-up-9")), gif_probability=1.0).respond(HIST)
    assert out.gif is None


def test_known_gif_kept_when_probability_1():
    out = responder(Fake(LLMReply(True, ["ㅋㅋ"], "https://tenor.com/view/duck-1")), gif_probability=1.0).respond(HIST)
    assert out.gif == "https://tenor.com/view/duck-1"


def test_gif_dropped_when_disabled():
    out = responder(Fake(LLMReply(True, ["ㅋㅋ"], "https://tenor.com/view/duck-1")), gif_probability=1.0, gif_enabled=False).respond(HIST)
    assert out.gif is None


def test_reply_false_sends_nothing():
    out = responder(Fake(LLMReply(False, [], None))).respond(HIST)
    assert out.messages == [] and out.gif is None and not out.end_session


def test_farewell_ends_session():
    out = responder(Fake(LLMReply(True, ["자러감 ㅂㅂ"], None))).farewell(HIST)
    assert out.messages == ["자러감 ㅂㅂ"] and out.end_session


def test_farewell_blocked_falls_back_to_farewells():
    out = responder(Fake(LLMBlocked("x"), LLMBlocked("y"))).farewell(HIST)
    assert out.messages == ["자러감 ㅂㅂ"] and out.end_session


def test_farewell_reply_false_still_says_bye():
    out = responder(Fake(LLMReply(False, [], None))).farewell(HIST)
    assert out.messages == ["자러감 ㅂㅂ"] and out.end_session


def test_unavailable_uses_short_reply():
    from bot.llm import LLMUnavailable
    out = responder(Fake(LLMUnavailable("503"))).respond(HIST)
    assert len(out.messages) == 1 and out.messages[0] in ["ㅇㅇ", "흠."] and not out.end_session


def test_farewell_unavailable_uses_farewells():
    from bot.llm import LLMUnavailable
    out = responder(Fake(LLMUnavailable("503"))).farewell(HIST)
    assert out.messages == ["자러감 ㅂㅂ"] and out.end_session


def test_greet_picks_from_user_given_reactions():
    from bot.responder import GREETINGS
    r = responder(Fake())  # no LLM call allowed
    seen = {r.greet().messages[0] for _ in range(50)}
    assert seen <= set(GREETINGS) and len(seen) > 2
    assert {"왜", "왜 이년아.", "왜 이씨1발아"} <= set(GREETINGS)


def test_is_bare_invocation():
    from bot.responder import is_bare_invocation
    assert is_bare_invocation(["하이 엄윤수"])
    assert is_bare_invocation(["하이윤수!"])
    assert not is_bare_invocation(["하이 윤수 점심 뭐먹냐"])
    assert not is_bare_invocation(["하이 윤수", "점심 뭐먹냐"])


def test_urls_inside_messages_are_checked_against_catalog():
    out = responder(Fake(LLMReply(True, ["ㅋㅋ", "https://tenor.com/view/fake-1", "봐라 https://evil.example/x"], None)),
                    gif_probability=1.0).respond(HIST)
    assert out.messages == ["ㅋㅋ", "봐라"] and out.gif is None


def test_catalog_url_inside_messages_becomes_the_gif():
    out = responder(Fake(LLMReply(True, ["https://tenor.com/view/duck-1"], None)), gif_probability=1.0).respond(HIST)
    assert out.messages == [] and out.gif == "https://tenor.com/view/duck-1"
