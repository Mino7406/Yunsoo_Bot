from bot.main import is_allowed, parse_timeout_range, split_delays, to_chat_line


def test_to_chat_line_kinds():
    assert to_chat_line(1, "봇", "a", bot_id=1, target_id=2).kind == "bot"
    assert to_chat_line(2, "윤수", "b", bot_id=1, target_id=2).kind == "real_target"
    h = to_chat_line(3, "민호", "c", bot_id=1, target_id=2)
    assert h.kind == "human" and h.author == "민호" and h.text == "c"


def test_split_delays_first_immediate_rest_capped():
    # typing is already shown while the LLM thinks, so the first message goes out at once
    d = split_delays(["ㅇㅇ", "가나다", "가" * 200])
    assert d[0] == 0.0
    assert abs(d[1] - (0.3 + 0.04 * 3)) < 1e-9
    assert d[2] == 1.5


def test_parse_timeout_range():
    assert parse_timeout_range("") == (480.0, 900.0)
    assert parse_timeout_range("20,30") == (20.0, 30.0)


def test_is_allowed_by_channel_or_guild():
    allowed = frozenset({10, 99})
    assert is_allowed(10, 1, allowed)        # channel id listed
    assert is_allowed(5, 99, allowed)        # whole server listed
    assert not is_allowed(5, 1, allowed)
    assert not is_allowed(5, None, allowed)  # DM


def test_context_rows_marks_target_and_bot():
    from bot.main import context_rows
    rows = context_rows([(1, "민호", "뭐함"), (2, "윤수", "숨쉼"), (9, "봇", "ㅇㅇ")], target_id=2, bot_id=9)
    assert rows == [{"author": "민호", "text": "뭐함", "is_target": False},
                    {"author": "윤수", "text": "숨쉼", "is_target": True},
                    {"author": "윤수봇", "text": "ㅇㅇ", "is_target": False}]   # the bot's own line is not the real 윤수's


def test_bot_never_pings_everyone_or_roles():
    import random
    from bot.main import YunsooBot
    from config import load_config
    bot = YunsooBot(load_config({}), responder=None, make_session=lambda: None, data=None, store=None)
    am = bot.allowed_mentions
    assert am is not None and am.everyone is False and am.roles is False


def test_bare_invocation_is_greeted_right_away_with_typing():
    import asyncio
    import random
    from types import SimpleNamespace
    from bot.main import YunsooBot
    from bot.responder import GREETINGS, Responder
    from bot.session import ChannelSession
    from config import load_config

    events = []

    class Typing:
        async def __aenter__(self):
            events.append("typing")
        async def __aexit__(self, *a):
            return False

    async def send(text, **kwargs):
        events.append(("send", text, kwargs))

    channel = SimpleNamespace(id=5, typing=lambda: Typing(), send=send)
    responder = Responder.__new__(Responder)
    responder._rng = random.Random(0)
    bot = YunsooBot(load_config({"BOT_CHANNEL_ID": "5"}), responder, lambda: ChannelSession(), data=None, store=None)
    msg = SimpleNamespace(id=1, content="하이 엄윤수", channel=channel, guild=SimpleNamespace(id=9),
                          author=SimpleNamespace(id=2, bot=False))

    async def run():
        await bot.on_message(msg)
        await asyncio.sleep(1.5)

    asyncio.run(run())
    assert events[0] == "typing"
    assert events[1][0] == "send" and events[1][1] in GREETINGS
    assert events[1][2] == {"reference": msg, "mention_author": False}
    assert bot.sessions[5].active and bot.sessions[5].take_batch() is None  # tick won't answer it twice


def test_strip_unusable_custom_emojis():
    from bot.main import strip_unusable_emojis
    assert strip_unusable_emojis("ㅋㅋ <:stopass:862308255850168340> 🦆", set()) == "ㅋㅋ 🦆"
    assert strip_unusable_emojis("<:stopass:862308255850168340>", {862308255850168340}) == "<:stopass:862308255850168340>"


def test_image_urls_from_attachments_stickers_emojis_and_gif_embeds():
    from types import SimpleNamespace as NS
    from bot.main import image_urls
    m = NS(
        content="ㅋㅋ <:cat:837222607224963073> <a:Irem_GIF:1561614806392508496>",
        attachments=[NS(content_type="image/png", url="https://cdn/a.png"), NS(content_type="video/mp4", url="https://cdn/v.mp4")],
        stickers=[NS(url="https://media/s.png", format=NS(name="png")), NS(url="https://media/l.json", format=NS(name="lottie"))],
        embeds=[NS(type="gifv", thumbnail=NS(url="https://tenor/thumb.png"), image=None)],
    )
    assert image_urls(m) == [
        "https://cdn/a.png",
        "https://media/s.png",
        "https://cdn.discordapp.com/emojis/837222607224963073.png",
        "https://cdn.discordapp.com/emojis/1561614806392508496.png",
        "https://tenor/thumb.png",
    ]


def test_reply_quote_only_when_needed():
    from bot.main import needs_reply_quote
    from bot.persona import ChatLine as L
    # back-and-forth with the same person: bot, then their message -> plain message, no quote
    h = [L("최욱진", "윤수 하이", "human", msg_id=1), L("윤수봇", "ㅎㅇ", "bot", msg_id=2), L("최욱진", "나 쌀숭이야?", "human", msg_id=3)]
    assert not needs_reply_quote(h, 3)
    # first time talking to this person -> quote
    h = [L("최욱진", "윤수 하이", "human", msg_id=1)]
    assert needs_reply_quote(h, 1)
    # someone else spoke after the target -> quote so it's clear who it is for
    h = [L("윤수봇", "ㅎㅇ", "bot", msg_id=2), L("최욱진", "뭐함", "human", msg_id=3), L("김성준", "ㅋㅋ", "human", msg_id=4)]
    assert needs_reply_quote(h, 3)
    # bot was last talking to someone else -> quote
    h = [L("김성준", "야", "human", msg_id=1), L("윤수봇", "왜", "bot", msg_id=2), L("최욱진", "뭐함", "human", msg_id=3)]
    assert needs_reply_quote(h, 3)


def test_bot_gif_lines_render_as_what_it_sent():
    from bot.main import describe_bot_gif
    gifs = {"https://tenor.com/view/monkey-1": {"url": "https://tenor.com/view/monkey-1", "slug": "monkey 아아 그건 맞지", "contexts": [], "count": 3}}
    assert describe_bot_gif("https://tenor.com/view/monkey-1", gifs) == "[네가 보낸 짤: monkey 아아 그건 맞지]"
    assert describe_bot_gif("그냥 말", gifs) == "그냥 말"


def test_with_captions():
    from bot.main import with_captions
    assert with_captions("이거 봐", ["핑크 머리 캐릭터 춤추는 짤"]) == "이거 봐 [이미지: 핑크 머리 캐릭터 춤추는 짤]"
    assert with_captions("", ["원숭이", ""]) == "[이미지: 원숭이] [이미지]"
    assert with_captions("ㅋㅋ", []) == "ㅋㅋ"


def test_bot_gif_not_in_catalog_still_described_from_link():
    from bot.main import describe_bot_gif
    assert describe_bot_gif("https://tenor.com/view/viggle-monkey-%EA%B7%B8%EA%B1%B4-%EB%A7%9E%EC%A7%80-gif-123", {}) == "[네가 보낸 짤: viggle monkey 그건 맞지 gif]"


def test_resume_plan_after_restart():
    from bot.main import resume_plan
    B = 9
    msgs = [(1, 2, "하이 윤수", 0.0), (2, B, "왜", 10.0), (3, 2, "뭐함", 20.0), (4, B, "숨쉼", 30.0),
            (5, 2, "야 어디감", 200.0), (6, 3, "봇 죽었냐", 210.0)]
    assert resume_plan(msgs, B, now=300.0, window_s=600) == (1, [5, 6])
    # bot spoke too long ago -> no resume
    assert resume_plan(msgs, B, now=2000.0, window_s=600) is None
    # bot had said goodbye -> no resume
    bye = msgs[:4] + [(7, B, "자러감 ㅂㅂ", 40.0)]
    assert resume_plan(bye, B, now=100.0, window_s=600) is None
    # nobody talked after the bot -> resume and just listen
    assert resume_plan(msgs[:4], B, now=100.0, window_s=600) == (1, [])


def test_is_direct_to_bot():
    from types import SimpleNamespace as NS
    from bot.main import is_direct_to_bot
    bot = NS(id=7)
    reply = NS(reference=NS(resolved=NS(author=NS(id=7))), mentions=[], content="ㅇㅇ")
    other = NS(reference=NS(resolved=NS(author=NS(id=8))), mentions=[], content="ㅇㅇ")
    mention = NS(reference=None, mentions=[bot], content="야")
    plain = NS(reference=None, mentions=[], content="점심 뭐 먹냐")
    assert is_direct_to_bot(reply, bot) and is_direct_to_bot(mention, bot)
    assert not is_direct_to_bot(other, bot) and not is_direct_to_bot(plain, bot)
    assert not is_direct_to_bot(NS(content="그냥"), bot)   # nothing attached at all


def _unprompted_bot(last_author_id, humans=10, age_s=300):
    import asyncio
    import random
    from types import SimpleNamespace as NS
    from bot.llm import LLMReply
    from bot.main import YunsooBot
    from bot.persona import ExampleIndex
    from bot.responder import Responder
    from bot.session import ChannelSession
    from bot.unprompted import UnpromptedSchedule
    from config import load_config
    from tests.test_persona import data
    from tests.test_responder import Fake

    sent = []

    class Typing:
        async def __aenter__(self): return None
        async def __aexit__(self, *a): return False

    async def send(text, **kw):
        sent.append(text)

    import time as _time

    def message(i, author_id, bot=False):
        return NS(id=1000 - i, author=NS(id=author_id, bot=bot, display_name="철수", name="철수"), content="점심 뭐냐", attachments=[], stickers=[],
                  embeds=[], reference=None, mentions=[], created_at=NS(timestamp=lambda: _time.time() - age_s - 60 * i))

    async def history(limit=1):
        # newest first: the bot's own message on top if it spoke last, then `humans` messages from people, the newest `age_s` old
        items = [message(0, 7, bot=True)] if last_author_id == 7 else []
        items += [message(len(items) + i, 2) for i in range(humans)]
        for m in items[:limit]:
            yield m

    channel = NS(id=5, typing=lambda: Typing(), send=send, history=history, get_partial_message=lambda i: None)
    d = data()
    d.settings.update(emoji_enabled=True, gif_enabled=False, unprompted_enabled=True)
    responder = Responder(d, ExampleIndex(d.examples), Fake(LLMReply(True, ["배고픔"], None)), rng=random.Random(0))
    bot = YunsooBot(load_config({"BOT_CHANNEL_ID": "5"}), responder, lambda: ChannelSession(), data=d, store=None)
    import tempfile
    from pathlib import Path
    from bot.unprompted import RecentUnprompted
    bot._recent_unprompted = RecentUnprompted(Path(tempfile.mkdtemp()) / "recent.json")  # never the real persona_data folder
    bot._connection.user = NS(id=7, mentioned_in=lambda m: False)
    bot.get_channel = lambda i: channel if i == 5 else None
    bot.get_emoji = lambda i: None
    bot._unprompted = UnpromptedSchedule(random.Random(0), now=0.0)
    bot._unprompted.next_at = 0.0          # due now
    bot._unprompted.due = lambda now: True
    bot._rng = random.Random(3)
    return bot, sent, asyncio


def test_unprompted_post_is_sent_and_opens_a_quiet_session():
    bot, sent, asyncio = _unprompted_bot(last_author_id=2)
    asyncio.run(bot._maybe_unprompted())
    assert len(sent) == 1
    s = bot.sessions[5]
    assert s.active and s.ends_quietly()


def test_unprompted_does_not_stack_on_its_own_message():
    bot, sent, asyncio = _unprompted_bot(last_author_id=7)
    asyncio.run(bot._maybe_unprompted())
    assert sent == [] and 5 not in bot.sessions


def test_unprompted_skips_a_channel_already_in_conversation():
    bot, sent, asyncio = _unprompted_bot(last_author_id=2)
    from bot.session import ChannelSession
    s = bot.sessions[5] = ChannelSession()
    s.on_human_message(9, invoked=True)
    asyncio.run(bot._maybe_unprompted())
    assert sent == []


def _er_bot(speaker_id=2, sent=None, lookup=None):
    import random
    from types import SimpleNamespace as NS
    from bot.er.intent import ErPlayers
    from bot.er.service import ErResult
    from bot.llm import LLMReply
    from bot.main import YunsooBot
    from bot.persona import ExampleIndex
    from bot.responder import Responder
    from bot.session import ChannelSession
    from config import load_config
    from tests.test_persona import data
    from tests.test_responder import Fake

    d = data()
    responder = Responder(d, ExampleIndex(d.examples), Fake(LLMReply(True, ["ㅅㅂ 잘하네"], None)), rng=random.Random(0))
    bot = YunsooBot(load_config({"BOT_CHANNEL_ID": "5"}), responder, lambda: ChannelSession(), data=d, store=None)
    bot.er_players = ErPlayers.from_rows([{"discord_id": 2, "name": "김성준", "nicknames": ["좝살떡"]}], people_names=["김민호"])

    class Svc:
        calls = []
        def lookup(self, view, nick, day=None, ready=None):
            Svc.calls.append((view, nick))
            if lookup is not None:
                raise lookup
            return ErResult(view, nick, [("er_recent.png", b"PNG")], f"{nick} 최근 20판: 승률 60%")
    bot.er_service = Svc()
    return bot, Svc, speaker_id


def _er_history(text, author_id):
    from bot.persona import ChatLine
    return [ChatLine("김성준", text, "human", new=True, msg_id=1, author_id=author_id)]


def test_er_request_found_in_new_messages_only():
    bot, _, _ = _er_bot()
    assert bot._er_request(_er_history("이리 내 전적 어때", 2)) is not None
    assert bot._er_request(_er_history("이리 와", 2)) is None
    old = _er_history("이리 내 전적 어때", 2)
    old[0].new = False
    assert bot._er_request(old) is None
    bot.er_service = None
    assert bot._er_request(_er_history("이리 내 전적 어때", 2)) is None      # feature off


def test_er_answer_looks_up_the_speakers_nickname_and_attaches_cards():
    import asyncio
    bot, Svc, _ = _er_bot()
    h = _er_history("이리 내 전적 어때", 2)
    out = asyncio.run(bot._answer_er(h, bot._er_request(h)))
    assert Svc.calls == [("recent", "좝살떡")]
    assert out.files == [("er_recent.png", b"PNG")] and out.messages == ["ㅅㅂ 잘하네"]


def test_er_failure_or_unknown_player_is_a_shrug():
    import asyncio
    from bot.er.client import ErError
    from bot.responder import ER_REFUSALS
    bot, _, _ = _er_bot(lookup=ErError("unavailable", "down"))
    h = _er_history("이리 내 전적 어때", 2)
    out = asyncio.run(bot._answer_er(h, bot._er_request(h)))
    assert out.files == [] and out.messages[0] in ER_REFUSALS
    bot, Svc, _ = _er_bot()
    Svc.calls.clear()
    h = _er_history("이리 내 전적 어때", 777)          # speaker has no Eternal Return nickname on file
    out = asyncio.run(bot._answer_er(h, bot._er_request(h)))
    assert Svc.calls == [] and out.messages[0] in ER_REFUSALS


def test_flowed_conversation_is_learned_and_confusion_is_remembered_as_bad(tmp_path):
    import asyncio
    import random
    from types import SimpleNamespace as NS
    from bot.flow import FlowTracker
    from bot.learning import LearnedStore
    from bot.main import YunsooBot
    from bot.persona import ExampleIndex
    from bot.responder import Responder
    from bot.session import ChannelSession
    from config import load_config
    from tests.test_persona import data
    from tests.test_responder import Fake

    d = data()
    index = ExampleIndex(d.examples)
    store = LearnedStore(tmp_path / "learned.jsonl", index, [])
    bot = YunsooBot(load_config({"BOT_CHANNEL_ID": "5"}), Responder(d, index, Fake(), rng=random.Random(0)),
                    lambda: ChannelSession(), data=d, store=store)
    bot._connection.user = NS(id=7)

    async def history(limit=6, before=None):
        yield NS(id=50, author=NS(id=2, bot=False, display_name="철수", name="철수"), content="점심 뭐먹냐", attachments=[],
                 stickers=[], embeds=[], reference=None, mentions=[])
    channel = NS(id=5, history=history)
    bot.get_channel = lambda i: channel
    t = FlowTracker(window_s=150, min_followups=2)
    bot._flow = t
    t.bot_replied(5, 100, ["라면 먹어라"], now=0.0)
    t.human_message(5, 101, 2, True, "아 라면 질림", now=5.0)
    t.human_message(5, 102, 2, False, "그럼 뭐 먹음", now=9.0)
    t.bot_replied(5, 103, ["이상한 말"], now=11.0)           # closes the first exchange: it flowed
    t.human_message(5, 104, 2, True, "뭔소리임", now=15.0)
    t.bot_replied(5, 105, ["다음 말"], now=20.0)             # closes the second: confusion
    asyncio.run(bot._learn_from_flow())
    rows = [__import__("json").loads(l) for l in (tmp_path / "learned.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [(r["source"], r["reply"]) for r in rows] == [("flowed", ["라면 먹어라"])]
    assert rows[0]["context"][-1]["text"] == "점심 뭐먹냐"
    assert store.disliked == ["이상한 말"] and d.disliked == ["이상한 말"]


def test_friends_talking_among_themselves_are_kept_a_little_at_a_time(tmp_path):
    import asyncio
    import random
    from types import SimpleNamespace as NS
    from bot.friendchat import FriendChatStore
    from bot.main import YunsooBot
    from bot.persona import ExampleIndex
    from bot.responder import Responder
    from bot.session import ChannelSession
    from config import load_config
    from tests.test_persona import data
    from tests.test_responder import Fake

    d = data()
    bot = YunsooBot(load_config({"BOT_CHANNEL_ID": "5"}), Responder(d, ExampleIndex(d.examples), Fake(), rng=random.Random(0)),
                    lambda: ChannelSession(), data=d, store=None)
    bot._connection.user = NS(id=7)
    bot.friends = FriendChatStore(tmp_path / "friends_chat.jsonl", [])

    def msg(author, text):
        return NS(channel=NS(id=5), author=NS(id=author, display_name=f"친구{author}", name=f"친구{author}"), content=text,
                  reference=None, mentions=[])

    async def run():
        for a, text in [(1, "오늘 이리 ㄱ?"), (2, "ㄱㄱ 몇시"), (1, "9시에 하자")]:
            await bot._watch_friends(msg(a, text))
    asyncio.run(run())
    assert len(bot.friends.snippets) == 1 and d.friend_chats is bot.friends.snippets
    assert [l["text"] for l in d.friend_chats[0]] == ["오늘 이리 ㄱ?", "ㄱㄱ 몇시", "9시에 하자"]

    async def run2():                                   # talking TO the bot is not friends-only talk
        for a, text in [(1, "윤수야 뭐해"), (2, "ㅋㅋ"), (1, "ㅇㅇ")]:
            await bot._watch_friends(msg(a, text))
    asyncio.run(run2())
    assert len(bot.friends.snippets) == 1


def test_a_late_stats_or_game_request_gets_its_own_turn_instead_of_being_folded_into_chat():
    from bot.main import needs_own_turn
    from bot.er.intent import ErPlayers
    from bot.persona import ChatLine
    players = ErPlayers.from_rows([{"discord_id": 2, "name": "김성준", "nicknames": ["좝살떡"]}], people_names=[])
    line = lambda text: ChatLine("철수", text, "human", new=True, msg_id=9, author_id=2)
    assert needs_own_turn([line("이리 내 전적 어때")], players)            # Eternal Return stats
    assert needs_own_turn([line("워프레임 이번 업뎃 뭐임")], players)      # game-info search
    assert needs_own_turn([line("이제 꺼져")], players)                    # being sent away
    assert not needs_own_turn([line("ㅋㅋ 그러네")], players)
    assert not needs_own_turn([line("이리 와")], players)


def test_mistyped_hangul_is_read_as_what_they_meant(monkeypatch):
    import bot.main as m
    from types import SimpleNamespace as NS
    from bot.ime import ImeFixer
    monkeypatch.setattr(m, "_IME", ImeFixer(["흠", "윤수", "하이 윤수", "뭐함", "흠 뭐함"] * 30))
    assert m.fix_typing("gma") == "흠" and m.fix_typing("gkdl dbstn") == "하이 윤수" and m.fix_typing("ok go") == "ok go"
    msg = NS(content="gma", attachments=[], stickers=[])
    assert m._message_text(msg) == "흠"                    # the chat history the model reads is corrected too
    monkeypatch.setattr(m, "_IME", None)
    assert m.fix_typing("gma") == "gma"                    # no corpus loaded: leave text alone


def _reg_bot(tmp_path, found=("미노닉",), unavailable=False):
    import json
    import random
    from types import SimpleNamespace as NS
    from bot.er.client import ErError
    from bot.er.intent import ErPlayers
    from bot.er.register import NicknameRegistrar
    from bot.er.service import ErResult
    from bot.llm import LLMReply
    from bot.main import YunsooBot
    from bot.persona import ExampleIndex
    from bot.responder import Responder
    from bot.session import ChannelSession
    from config import load_config
    from tests.test_persona import data
    from tests.test_responder import Fake

    path = tmp_path / "er_players.json"
    path.write_text(json.dumps([{"discord_id": 1, "name": "우윤수", "nicknames": ["땝쭁쭁"]}], ensure_ascii=False), encoding="utf-8")
    d = data()
    provider = Fake(LLMReply(True, ["안 하면서 전적은 왜 봄"], None), LLMReply(True, ["평가 한마디"], None))
    bot = YunsooBot(load_config({"BOT_CHANNEL_ID": "5"}), Responder(d, ExampleIndex(d.examples), provider, rng=random.Random(0)),
                    lambda: ChannelSession(), data=d, store=None)
    bot.er_players = ErPlayers.load(path, people_names=["김민호"], persona_id=1)
    bot.registrar = NicknameRegistrar(path)

    class Svc:
        looked_up = []
        def lookup_name(self, nick):
            if unavailable:
                raise ErError("unavailable", "down")
            return nick if nick in found else None
        def lookup(self, view, nick, day=None, ready=None):
            Svc.looked_up.append((view, nick))
            return ErResult(view, nick, [("er_recent.png", b"PNG")], f"{nick} 최근 20판")
    bot.er_service = Svc()
    return bot, Svc, path


def _say(text, author=5):
    from bot.persona import ChatLine
    return [ChatLine("김민호", text, "human", new=True, msg_id=1, author_id=author)]


def test_unknown_asker_is_asked_for_a_nickname_and_the_question_is_remembered(tmp_path):
    import asyncio
    bot, _, _ = _reg_bot(tmp_path)
    h = _say("이리 내 전적 어때")
    out = asyncio.run(bot._answer_er(h, bot._er_request(h), 5))
    assert "닉" in out.messages[0] and out.files == []
    assert bot.registrar.pending(5, 5).view == "recent"


def test_the_answer_is_checked_registered_and_the_original_request_is_answered(tmp_path):
    import asyncio
    import json
    bot, Svc, path = _reg_bot(tmp_path)
    h = _say("이리 내 전적 어때")
    asyncio.run(bot._answer_er(h, bot._er_request(h), 5))
    out = asyncio.run(bot._nickname_followup(5, _say("내 닉은 미노닉임")))
    assert Svc.looked_up == [("recent", "미노닉")] and out.files == [("er_recent.png", b"PNG")]
    assert json.loads(path.read_text(encoding="utf-8"))[-1]["nicknames"] == ["미노닉"]
    assert bot.registrar.pending(5, 5) is None
    h = _say("이리 내 전적 어때")
    assert bot._er_request(h)[0].targets[0].nicknames == ["미노닉"]       # next time no question


def test_a_nickname_that_does_not_exist_is_asked_again_once_then_dropped(tmp_path):
    import asyncio
    bot, Svc, _ = _reg_bot(tmp_path)
    bot.registrar.ask(5, 5, "recent")
    first = asyncio.run(bot._nickname_followup(5, _say("없는닉")))
    assert "없" in first.messages[0] and bot.registrar.pending(5, 5) is not None
    second = asyncio.run(bot._nickname_followup(5, _say("또없는닉")))
    assert second.files == [] and bot.registrar.pending(5, 5) is None and Svc.looked_up == []


def test_saying_they_do_not_play_gets_a_comeback(tmp_path):
    import asyncio
    bot, Svc, _ = _reg_bot(tmp_path)
    bot.registrar.ask(5, 5, "recent")
    out = asyncio.run(bot._nickname_followup(5, _say("나 사실 이리 안함")))
    assert out.messages == ["안 하면서 전적은 왜 봄"] and out.files == []
    assert bot.registrar.pending(5, 5) is None and Svc.looked_up == []
    assert "안 한다" in bot.responder._provider.prompts[0] or "안 하" in bot.responder._provider.prompts[0]


def test_unrelated_or_new_requests_cancel_the_waiting_instead_of_being_taken_as_a_nickname(tmp_path):
    import asyncio
    bot, _, _ = _reg_bot(tmp_path)
    bot.registrar.ask(5, 5, "recent")
    assert asyncio.run(bot._nickname_followup(5, _say("점심 뭐먹냐 오늘 진짜 고민이네 정말로"))) is None
    assert bot.registrar.pending(5, 5) is None
    bot.registrar.ask(5, 5, "recent")
    assert asyncio.run(bot._nickname_followup(5, _say("이리 니 전적 어때"))) is None     # a fresh request is handled normally
    assert bot.registrar.pending(5, 5) is None
    assert asyncio.run(bot._nickname_followup(5, _say("아무말"))) is None                # nothing pending at all


def test_other_peoples_messages_do_not_answer_for_the_asker(tmp_path):
    import asyncio
    bot, _, _ = _reg_bot(tmp_path)
    bot.registrar.ask(5, 5, "recent")
    assert asyncio.run(bot._nickname_followup(5, _say("미노닉", author=9))) is None
    assert bot.registrar.pending(5, 5) is not None


def test_site_down_while_checking_a_nickname_is_just_a_shrug(tmp_path):
    import asyncio
    from bot.responder import ER_REFUSALS
    bot, _, _ = _reg_bot(tmp_path, unavailable=True)
    bot.registrar.ask(5, 5, "recent")
    out = asyncio.run(bot._nickname_followup(5, _say("미노닉")))
    assert out.messages[0] in ER_REFUSALS


def test_the_comment_knows_whether_the_stats_are_the_askers_or_the_bots_original(tmp_path):
    import asyncio
    bot, _, _ = _reg_bot(tmp_path)
    prompts = bot.responder._provider.prompts
    # asker 1 is 우윤수 himself (the persona): "내 전적" -> his own stats, "본인"
    h = _say("이리 내 전적 어때", author=1)
    asyncio.run(bot._answer_er(h, bot._er_request(h), 5))
    assert "우윤수 (질문한 본인)" in prompts[-1]
    # someone else asks "니 전적": the stats are the original's
    bot.cfg = type("C", (), {"target_user_id": 1})()
    h = _say("이리 니 전적 어때", author=77)
    h[0].author_id = 77
    asyncio.run(bot._answer_er(h, bot._er_request(h), 5))
    assert "너 자신의 전적" in prompts[-1]


def _ctx_bot(tmp_path):
    bot, Svc, _ = _reg_bot(tmp_path)
    bot.er_players = __import__("bot.er.intent", fromlist=["ErPlayers"]).ErPlayers.from_rows(
        [{"discord_id": 1, "name": "우윤수", "nicknames": ["땝쭁쭁"]}, {"discord_id": 2, "name": "김성준", "nicknames": ["좝살떡"]}],
        people_names=["김민호"], persona_id=1)
    return bot


def test_the_player_mentioned_a_moment_ago_is_who_a_follow_up_is_about(tmp_path):
    from bot.persona import ChatLine
    bot = _ctx_bot(tmp_path)
    h = [ChatLine("김민호", "성준이 이리 전적 어때", "human", msg_id=1, author_id=5),
         ChatLine("윤수봇", "닉 뭐임", "bot", msg_id=2),
         ChatLine("김민호", "최근 플탐이나 그런 것도 보여줘", "human", new=True, msg_id=3, author_id=5)]
    req, _ = bot._er_request(h, 5)
    assert [p.name for p in req.targets] == ["김성준"] and req.view == "playtime"


def test_the_last_asked_about_player_is_remembered_for_a_while(tmp_path):
    from bot.persona import ChatLine
    bot = _ctx_bot(tmp_path)
    first = [ChatLine("김민호", "이리 좝살떡 전적 어때", "human", new=True, msg_id=1, author_id=5)]
    req, _ = bot._er_request(first, 5)
    assert [p.name for p in req.targets] == ["김성준"]
    later = [ChatLine("김민호", "이리 전적 어때", "human", msg_id=1, author_id=5), ChatLine("윤수봇", "ㅇㅇ", "bot", msg_id=2),
             ChatLine("김민호", "플탐도", "human", new=True, msg_id=3, author_id=5)]
    req, _ = bot._er_request(later, 5)
    assert [p.name for p in req.targets] == ["김성준"]                       # from memory, no name in the recent lines needed
    bot._er_last[5] = (bot._er_last[5][0], 0.0)                              # long ago: forgotten
    req, _ = bot._er_request(later, 5)
    assert req.needs_speaker_nick


def test_being_called_by_name_in_a_stats_request_targets_the_persona(tmp_path):
    from bot.persona import ChatLine
    bot = _ctx_bot(tmp_path)
    bot._er_at[5] = __import__("time").time()                       # the chat was just about Eternal Return stats
    h = [ChatLine("윤수봇", "왜", "bot", msg_id=1), ChatLine("루마", "윤수씨 플탐도 알아봐줘", "human", new=True, msg_id=2, author_id=77)]
    req, _ = bot._er_request(h, 5)
    assert [p.name for p in req.targets] == ["우윤수"] and not req.needs_speaker_nick


def test_a_nickname_that_already_belongs_to_someone_is_never_saved_for_the_asker(tmp_path):
    import asyncio
    import json
    bot, Svc, path = _reg_bot(tmp_path, found=("땝쭁쭁",))
    bot.registrar.ask(5, 77, "playtime")                                     # 루마(77) was asked for her nickname...
    h = [__import__("bot.persona", fromlist=["ChatLine"]).ChatLine("루마", "땝쭁쭁", "human", new=True, msg_id=1, author_id=77)]
    out = asyncio.run(bot._nickname_followup(5, h))
    assert Svc.looked_up == [("playtime", "땝쭁쭁")] and out.files                # ...she named 우윤수's: his stats are shown
    rows = json.loads(path.read_text(encoding="utf-8"))
    assert [r["name"] for r in rows] == ["우윤수"]                               # nobody got registered
    assert bot.er_players.for_discord(77) is None
    assert bot.registrar.pending(5, 77) is None


def test_owner_of_a_nickname():
    from bot.er.intent import ErPlayers
    p = ErPlayers.from_rows([{"discord_id": 1, "name": "우윤수", "nicknames": ["땝쭁쭁"]}], people_names=[])
    assert p.owner_of("땝쭁쭁").name == "우윤수" and p.owner_of("없는닉") is None


def test_the_answer_about_a_friend_is_saved_for_that_friend(tmp_path):
    import asyncio
    import json
    from bot.er.intent import ErPlayers
    bot, Svc, path = _reg_bot(tmp_path, found=("由比ヶ浜結衣",))
    bot.er_players = ErPlayers.load(path, people_names=["김민호", "이희건"], persona_id=1,
                                    people_ids={"김민호": 5, "민호": 5, "이희건": 7, "희건": 7})
    h = _say("희건이 이리전적 다시 보여줄 수 있어?")
    req = bot._er_request(h, 5)
    assert req[0].ask_about == ("이희건", 7)
    out = asyncio.run(bot._answer_er(h, req, 5))
    assert "희건" in out.messages[0] and "닉" in out.messages[0] and out.files == []          # "희건이 닉 뭐임"
    assert bot.registrar.pending(5, 5).about == ("이희건", 7)
    out = asyncio.run(bot._nickname_followup(5, _say("由比ヶ浜結衣")))
    assert out.files and Svc.looked_up == [("recent", "由比ヶ浜結衣")]
    rows = json.loads(path.read_text(encoding="utf-8"))
    assert rows[-1] == {"discord_id": 7, "name": "이희건", "nicknames": ["由比ヶ浜結衣"]}      # saved for 희건, not for 민호
    assert bot.er_players.for_discord(5) is None


def test_asking_about_a_friend_and_giving_a_nickname_someone_else_owns_saves_nothing(tmp_path):
    import asyncio
    from bot.er.intent import ErPlayers
    bot, Svc, path = _reg_bot(tmp_path, found=("땝쭁쭁",))
    bot.er_players = ErPlayers.load(path, people_names=["김민호", "이희건"], persona_id=1, people_ids={"이희건": 7, "희건": 7})
    bot.registrar.ask(5, 5, "recent", about=("이희건", 7))
    out = asyncio.run(bot._nickname_followup(5, _say("땝쭁쭁")))
    assert out.files and bot.er_players.for_discord(7) is None                                # shows 윤수's stats, 희건 gets nothing


def test_paused_bot_ignores_messages_and_does_not_send():
    import asyncio
    import random
    from types import SimpleNamespace
    from bot.main import YunsooBot
    from bot.responder import Responder
    from bot.session import ChannelSession
    from config import load_config

    events = []

    async def send(text, **kw):
        events.append(("send", text))

    class Typing:
        async def __aenter__(self):
            events.append("typing")
        async def __aexit__(self, *a):
            return False

    channel = SimpleNamespace(id=5, typing=lambda: Typing(), send=send, get_partial_message=lambda i: None)
    responder = Responder.__new__(Responder)
    responder._rng = random.Random(0)
    data = SimpleNamespace(settings={"paused": True})
    bot = YunsooBot(load_config({"BOT_CHANNEL_ID": "5"}), responder, lambda: ChannelSession(), data=data, store=None)
    msg = SimpleNamespace(id=1, content="하이 엄윤수", channel=channel, guild=SimpleNamespace(id=9),
                          author=SimpleNamespace(id=2, bot=False))

    async def run():
        await bot.on_message(msg)
        from bot.responder import Outcome
        return await bot._send(channel, Outcome(["안녕"], None, False))

    assert bot.paused is True
    assert asyncio.run(run()) == []
    assert events == [] and bot.sessions == {}


def test_a_silent_channel_is_left_alone_and_looked_at_again_soon():
    import time
    from bot.unprompted import RETRY_S
    bot, sent, asyncio = _unprompted_bot(last_author_id=2, humans=3)          # only 3 messages from people: not much going on
    before = time.time()
    asyncio.run(bot._maybe_unprompted())
    assert sent == [] and 5 not in bot.sessions
    assert before + RETRY_S[0] - 1 <= bot._unprompted.next_at <= before + RETRY_S[1] + 1   # looks again in 20~40 minutes, not hours


def test_an_old_conversation_is_not_a_reason_to_speak_up():
    bot, sent, asyncio = _unprompted_bot(last_author_id=2, humans=20, age_s=5 * 3600)   # plenty of messages, but the newest is 5 hours old
    asyncio.run(bot._maybe_unprompted())
    assert sent == []


def test_when_the_chat_picks_up_it_speaks_on_the_next_look():
    bot, sent, asyncio = _unprompted_bot(last_author_id=2, humans=2)
    asyncio.run(bot._maybe_unprompted())
    assert sent == []                                                          # quiet at first
    bot2, sent2, asyncio2 = _unprompted_bot(last_author_id=2, humans=12, age_s=600)   # then people start talking
    asyncio2.run(bot2._maybe_unprompted())
    assert len(sent2) == 1 and bot2._recent_unprompted.last_at() > 0           # it speaks, and remembers when


def test_chat_has_to_build_up_again_after_each_post():
    from bot.unprompted import ACTIVE_WITHIN_S, MIN_HUMAN_SINCE, chat_is_alive
    assert chat_is_alive(MIN_HUMAN_SINCE, 60) and chat_is_alive(50, ACTIVE_WITHIN_S)
    assert not chat_is_alive(MIN_HUMAN_SINCE - 1, 60)                           # not enough said since the bot last spoke
    assert not chat_is_alive(30, ACTIVE_WITHIN_S + 1) and not chat_is_alive(30, None)   # or it has all gone quiet
    assert not chat_is_alive(0, None)


def test_a_restart_does_not_bring_the_next_post_forward():
    import random
    from datetime import datetime
    from bot.unprompted import INTERVAL_S, KST, UnpromptedSchedule
    now = datetime(2026, 11, 9, 12, 0, tzinfo=KST).timestamp()                 # noon: the quiet night hours cannot move the times
    fresh = UnpromptedSchedule(random.Random(0), now)
    assert 30 * 60 <= fresh.next_at - now <= 2 * 3600                          # no history: the usual 30 min ~ 2 h first wait
    soon = UnpromptedSchedule(random.Random(0), now, last_post_at=now - 600)   # it posted 10 minutes ago, then a deploy restarted it
    assert soon.next_at >= now - 600 + INTERVAL_S[0]                           # still at least 2.5 h after that post


def test_replies_to_bot_is_only_a_discord_reply_to_its_message():
    from types import SimpleNamespace as NS
    from bot.main import replies_to_bot
    bot = NS(id=7)
    assert replies_to_bot(NS(reference=NS(resolved=NS(author=NS(id=7))), mentions=[], content="ㅋㅋ"), bot)
    assert not replies_to_bot(NS(reference=None, mentions=[bot], content="하이 윤수봇"), bot)     # a call is not a reply to its line
    assert not replies_to_bot(NS(reference=NS(resolved=NS(author=NS(id=8))), mentions=[], content="ㅇㅇ"), bot)
    assert not replies_to_bot(NS(content="그냥"), bot)


def test_answered_author_is_whom_the_reply_went_to_else_the_latest_new_speaker():
    from bot.main import answered_author
    from bot.persona import ChatLine
    hist = [ChatLine("최재열", "중학교 시절 우윤수 반영", "human", new=True, msg_id=1, author_id=11),
            ChatLine("최욱진", "ㅋㅋ", "human", new=True, msg_id=2, author_id=22)]
    assert answered_author(hist, 1) == 11                      # the Discord reply's target
    assert answered_author(hist, None) == 22                   # no reply link: the last new speaker
    assert answered_author([ChatLine("윤수봇", "왜", "bot")], None) is None


def test_uncalled_reaction_is_gated_by_its_own_chance_a_cooldown_and_quiet_channels():
    from types import SimpleNamespace as NS
    bot, sent, asyncio = _unprompted_bot(last_author_id=2)
    asked = []

    async def fake_react(message):
        asked.append(message.id)
    bot._ambient_react = fake_react
    msg = lambda i, ch=5: NS(id=i, channel=NS(id=ch))

    async def run(*msgs):
        for m in msgs:
            bot._maybe_ambient_react(m, None)
        await asyncio.sleep(0)

    bot.data.settings.update(reaction_enabled=True, ambient_reaction_probability=1.0, reaction_probability=0.0)
    asyncio.run(run(msg(1), msg(2)))
    assert asked == [1]                                   # its own chance (not the called one), then the 10-minute gap
    bot._ambient_react_at.clear()
    asyncio.run(run(msg(3, ch=99)))                       # not a channel the bot may speak up in
    assert asked == [1]
    bot.data.settings.update(ambient_reaction_probability=0.0)
    asyncio.run(run(msg(4)))
    assert asked == [1]
    bot.data.settings.update(ambient_reaction_probability=1.0, reaction_enabled=False)
    asyncio.run(run(msg(5)))
    assert asked == [1]
