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
    assert parse_timeout_range("") == (300.0, 600.0)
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
                    {"author": "윤수", "text": "ㅇㅇ", "is_target": True}]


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

    async def send(text):
        events.append(("send", text))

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
