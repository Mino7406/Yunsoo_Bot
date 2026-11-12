"""Stickers: the server's own, used now and then like emojis (instead of words), more readily when a friend sent one."""
import asyncio
import json
import random
from types import SimpleNamespace

from bot.llm import CACHE_BREAK, LLMReply, parse_reply
from bot.persona import ChatLine, ExampleIndex, build_prompt
from bot.responder import Outcome, Responder, sticker_only_turn
from bot.settings import DEFAULTS, apply_changes
from tests.test_persona import data
from tests.test_responder import Fake

NAMES = ["냐아아악", "꺼져라", "엄...", "잘자"]


def make(*results, probability=1.0, reply_probability=1.0, enabled=True, names=NAMES, seed=0):
    d = data()
    d.sticker_names = list(names)
    d.settings.update(sticker_enabled=enabled, sticker_probability=probability, sticker_reply_probability=reply_probability,
                      emoji_enabled=True, reaction_enabled=False, gif_enabled=False, burst_trim=0.0)
    return Responder(d, ExampleIndex(d.examples), Fake(*results), random.Random(seed))


def say(text, kind="human"):
    return [ChatLine("철수", text, kind, new=True, msg_id=5)]


def test_the_model_can_name_a_sticker():
    r = parse_reply(json.dumps({"reply": True, "messages": [], "gif": "", "reaction": "", "learn": "", "situation": "x", "reply_to": 0, "sticker": " 냐아아악 "}))
    assert r.sticker == "냐아아악"
    assert parse_reply(json.dumps({"reply": True, "messages": ["ㅇㅇ"], "gif": ""})).sticker is None           # an older-style answer
    assert parse_reply(json.dumps({"reply": False, "messages": [], "sticker": "잘자"})).sticker == "잘자"      # even with no words
    assert parse_reply(json.dumps({"reply": True, "messages": ["ㅇㅇ"], "sticker": ""})).sticker is None
    assert parse_reply(json.dumps({"reply": True, "messages": ["ㅇㅇ"], "sticker": 5})).sticker is None


def test_a_sticker_replaces_the_words():
    out = make(LLMReply(True, ["ㅋㅋ 인정"], None, sticker="냐아아악")).respond(say("오늘 개웃겼음"))
    assert out.sticker == "냐아아악" and out.messages == [] and out.gif is None and out.reaction is None


def test_only_stickers_that_exist_are_sent():
    out = make(LLMReply(True, ["ㅋㅋ"], None, sticker="없는스티커")).respond(say("오늘 개웃겼음"))
    assert out.sticker in NAMES                                                 # an invented name is never sent; a real one is drawn instead
    off = make(LLMReply(True, ["ㅋㅋ"], None, sticker="없는스티커"), probability=0.0).respond(say("오늘 개웃겼음"))
    assert off.sticker is None and off.messages == ["ㅋㅋ"]                     # the roll missed: the words go out


def test_the_setting_is_the_real_rate_even_when_the_model_picks_nothing():
    sent = sum(bool(make(LLMReply(True, ["ㅋㅋ"], None, sticker=None), probability=0.15, seed=i).respond(say("오늘 개웃겼음")).sticker)
               for i in range(400))
    assert 30 <= sent <= 90                                                     # ~15% of 400, not ~15% of the model's rare picks


def test_it_is_now_and_then_not_every_time():
    sent = 0
    for seed in range(300):
        r = make(LLMReply(True, ["ㅋㅋ"], None, sticker="냐아아악"), probability=0.15, seed=seed)
        sent += bool(r.respond(say("오늘 개웃겼음")).sticker)
    assert 20 <= sent <= 75                                                      # around 15% of 300


def test_the_switch_turns_it_off():
    out = make(LLMReply(True, ["ㅋㅋ"], None, sticker="냐아아악"), enabled=False).respond(say("오늘 개웃겼음"))
    assert out.sticker is None and out.messages == ["ㅋㅋ"]
    assert make(LLMReply(True, ["ㅋㅋ"], None, sticker="냐아아악"), names=[]).respond(say("오늘 개웃겼음")).sticker is None   # none on the server


def test_a_friends_sticker_is_answered_with_a_sticker_much_more_readily():
    assert sticker_only_turn(say("[스티커:냐아아악]")) and sticker_only_turn(say("[스티커:a] [스티커:b]"))
    assert not sticker_only_turn(say("[스티커:냐아아악] 개웃기네")) and not sticker_only_turn(say("그냥 말"))
    sent = 0
    for seed in range(200):
        r = make(LLMReply(True, ["ㅋㅋ"], None, sticker="냐아아악"), probability=0.15, reply_probability=0.5, seed=seed)
        sent += bool(r.respond(say("[스티커:꺼져라]")).sticker)
    assert 70 <= sent <= 130                                                      # about half
    r = make(LLMReply(True, ["ㅋㅋ"], None), reply_probability=1.0)             # the model named none: any sticker answers one
    assert r.respond(say("[스티커:꺼져라]")).sticker in NAMES


def test_asking_for_a_sticker_always_gets_it_even_at_zero_probability():
    from bot.responder import sticker_request
    assert sticker_request(say("윤수봇 잘자콘 달아줘")) and not sticker_request(say("잘자콘 귀엽다")) and not sticker_request(say("[스티커:잘자]"))
    out = make(LLMReply(True, ["ㅇㅋ 잘자콘 달아줌"], None), probability=0.0).respond(say("윤수봇 잘자콘 달아줘"))
    assert out.sticker == "잘자" and out.messages == []                       # the one named in the request, not a random one
    out = make(LLMReply(True, ["ㅇㅋ"], None), probability=0.0, enabled=False).respond(say("윤수봇 잘자콘 달아줘"))
    assert out.sticker is None                                                  # the switch still wins


def test_a_sticker_request_gets_the_sticker_not_a_duck_even_when_the_model_says_no_words():
    for seed in range(40):                                                       # the model's "no words" (reply false) used to mean 🦆
        for pick in ("잘자", None):
            out = make(LLMReply(False, [], None, sticker=pick), probability=0.0, seed=seed).respond(say("윤수봇 잘자콘 달아줘"))
            assert out.messages != ["🦆"]
            assert out.sticker == "잘자" or (out.sticker is None and out.messages)   # the sticker, or (now and then) a refusal


def test_now_and_then_a_sticker_request_is_refused():
    from bot.responder import STICKER_REFUSALS
    refused = 0
    for seed in range(400):
        out = make(LLMReply(True, ["ㅇㅋ"], None), probability=0.0, seed=seed).respond(say("윤수봇 잘자콘 달아줘"))
        if out.sticker is None:
            refused += 1
            assert len(out.messages) == 1 and out.messages[0] in STICKER_REFUSALS and out.reply_to_id == 5
        else:
            assert out.sticker == "잘자" and out.messages == []
    assert 160 <= refused <= 240                                                 # about half of 400
    assert {"응 싫어 븅1신아", "니애1미요 ㅋㅋ", "조1까쇼"} <= set(STICKER_REFUSALS) and len(STICKER_REFUSALS) >= 10   # varied
    off = [make(LLMReply(True, ["ㅇㅋ"], None), probability=0.0, enabled=False, seed=s).respond(say("윤수봇 잘자콘 달아줘")) for s in range(60)]
    assert not any(o.messages and o.messages[0] in STICKER_REFUSALS for o in off)   # stickers off: nothing to refuse


def test_the_model_is_told_which_stickers_exist():
    d = data()
    d.sticker_names = list(NAMES)
    d.settings["sticker_enabled"] = True
    system, _ = build_prompt(d, ExampleIndex(d.examples), say("하이"), rng=random.Random(0))
    static, dynamic = system.split(CACHE_BREAK)
    assert "[서버 스티커" in dynamic and "냐아아악, 꺼져라, 엄..., 잘자" in dynamic and "[서버 스티커" not in static   # after the break: the list can change without losing the cache
    d.settings["sticker_enabled"] = False
    assert "[서버 스티커" not in build_prompt(d, ExampleIndex(d.examples), say("하이"), rng=random.Random(0))[0]
    d.settings["sticker_enabled"] = True
    d.sticker_names = []
    assert "[서버 스티커" not in build_prompt(d, ExampleIndex(d.examples), say("하이"), rng=random.Random(0))[0]
    assert "sticker" in json.dumps(__import__("bot.llm", fromlist=["ClaudeProvider"]).ClaudeProvider.SCHEMA["required"])


def test_unprompted_can_be_a_sticker_and_not_the_one_just_sent():
    from bot.unprompted import choose_kind
    s = {"emoji_enabled": True, "gif_enabled": False, "sticker_enabled": True}
    kinds = {choose_kind(random.Random(i), s, False, has_stickers=True) for i in range(200)}
    assert "sticker" in kinds
    assert "sticker" not in {choose_kind(random.Random(i), s, False, has_stickers=False) for i in range(200)}       # none on the server
    assert "sticker" not in {choose_kind(random.Random(i), {**s, "sticker_enabled": False}, False, has_stickers=True) for i in range(200)}
    rep = make()
    assert rep.unprompted("sticker", []).sticker in NAMES
    for _ in range(30):
        assert rep.unprompted("sticker", [], avoid_gifs={"sticker:냐아아악", "sticker:꺼져라", "sticker:엄..."}).sticker == "잘자"   # not a recent one


def test_settings_defaults_toggle_and_panel():
    from bot.settings_ui import SettingsView
    assert DEFAULTS["sticker_enabled"] is True and DEFAULTS["sticker_probability"] == 0.15
    assert apply_changes(dict(DEFAULTS), sticker=False)["sticker_enabled"] is False

    async def build(s):
        return SettingsView(s, save=None)

    def sticker_label(s):
        view = asyncio.run(build(s))
        sec = [c for c in view.children[0].children if getattr(c, "accessory", None) is not None and "스티커" in c.children[0].content][0]
        return sec.accessory.label

    assert sticker_label(dict(DEFAULTS)) == "켜짐" and sticker_label({**DEFAULTS, "sticker_enabled": False}) == "꺼짐"


# --- sending (main.py) --------------------------------------------------------------------------------------------------
def make_bot(guild_id=9):
    import bot.main as main
    from bot.session import ChannelSession
    from config import load_config
    sent = []

    class Typing:
        async def __aenter__(self): return None
        async def __aexit__(self, *a): return False

    async def send(*args, **kw):
        sent.append((args, kw))

    channel = SimpleNamespace(id=5, guild=SimpleNamespace(id=guild_id), typing=lambda: Typing(), send=send,
                              get_partial_message=lambda i: "TARGET" if i else None)
    bot = main.YunsooBot(load_config({"BOT_CHANNEL_ID": "5"}), SimpleNamespace(), lambda: ChannelSession(), data=SimpleNamespace(settings={}, sticker_names=[]), store=None)
    bot._stickers = {9: {"냐아아악": "STICKER_OBJ"}}
    return bot, channel, sent


def test_a_sticker_is_sent_in_its_own_server_and_ties_itself_to_the_message():
    bot, channel, sent = make_bot()
    asyncio.run(bot._send(channel, Outcome([], None, False, reply_to_id=77, sticker="냐아아악")))
    assert sent == [((), {"stickers": ["STICKER_OBJ"], "reference": "TARGET", "mention_author": False})]
    bot2, channel2, sent2 = make_bot()
    asyncio.run(bot2._send(channel2, Outcome([], None, False, sticker="냐아아악")))
    assert sent2 == [((), {"stickers": ["STICKER_OBJ"]})]                          # nothing to reply to: a plain sticker


def test_a_sticker_of_another_server_or_an_unknown_one_is_just_skipped():
    bot, channel, sent = make_bot(guild_id=123)                                   # a server with no stickers loaded
    asyncio.run(bot._send(channel, Outcome([], None, False, sticker="냐아아악")))
    assert sent == []
    bot2, channel2, sent2 = make_bot()
    asyncio.run(bot2._send(channel2, Outcome([], None, False, sticker="없음")))
    assert sent2 == []


def test_a_failing_send_does_not_crash_the_reply():
    bot, channel, sent = make_bot()

    async def boom(*a, **k):
        raise RuntimeError("Discord said no")

    channel.send = boom
    asyncio.run(bot._send(channel, Outcome([], None, False, sticker="냐아아악")))        # logged, not raised


def test_stickers_are_read_from_the_server_at_login():
    bot, _, _ = make_bot()
    bot._stickers = {}

    async def fetch_stickers():
        return [SimpleNamespace(name="냐아아악"), SimpleNamespace(name="꺼져라")]

    guild = SimpleNamespace(id=9, name="감비아", channels=[SimpleNamespace(id=5)], fetch_stickers=fetch_stickers)
    other = SimpleNamespace(id=1, name="다른서버", channels=[SimpleNamespace(id=999)], fetch_stickers=fetch_stickers)
    type(bot).guilds = property(lambda self: [guild, other])
    try:
        asyncio.run(bot._load_stickers())
    finally:
        del type(bot).guilds
    assert list(bot._stickers) == [9] and set(bot._stickers[9]) == {"냐아아악", "꺼져라"}      # only the server it talks in
    assert bot.data.sticker_names == ["냐아아악", "꺼져라"]
