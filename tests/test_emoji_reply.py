import random

from bot.llm import LLMReply
from bot.persona import ChatLine, ExampleIndex, build_prompt, is_emoji_only
from bot.responder import Responder
from tests.test_persona import data
from tests.test_responder import Fake


def test_what_counts_as_an_emoji_only_message():
    assert is_emoji_only("<:cat:123456> [이미지: 고양이가 손을 들고 있는 이모지]")
    assert is_emoji_only("<a:catdance:99>")
    assert is_emoji_only("😂😂")
    assert is_emoji_only("[스티커:웃는고양이] [이미지: 웃는 고양이]")
    assert is_emoji_only("🦆 <:cat:1>")
    assert not is_emoji_only("ㅋㅋ <:cat:123456>")                      # words next to it: ordinary chat
    assert not is_emoji_only("[사진/파일] [이미지: 밥 사진]")              # a photo deserves a real reaction
    assert not is_emoji_only("")
    assert not is_emoji_only("이거 봐 😂")


def hist(text):
    return [ChatLine("철수", "하이 윤수", "human", msg_id=1), ChatLine("윤수봇", "왜", "bot", msg_id=2),
            ChatLine("철수", text, "human", new=True, msg_id=3)]


def test_the_prompt_tells_it_to_answer_an_emoji_with_an_emoji_and_not_to_describe_the_picture():
    d = data()
    d.emojis = [{"emoji": "💀", "count": 10}]
    _, prompt = build_prompt(d, ExampleIndex(d.examples), hist("<:cat:1> [이미지: 항복하는 고양이]"))
    assert "이모지로 받아쳐라" in prompt and "설명" in prompt
    _, prompt = build_prompt(d, ExampleIndex(d.examples), hist("ㅋㅋ 점심 뭐먹냐"))
    assert "이모지로 받아쳐라" not in prompt


def responder(llm, emojis=(("💀", 87), ("🦆", 700)), emoji_enabled=True):
    d = data()
    d.emojis = [{"emoji": e, "count": c} for e, c in emojis]
    d.settings.update(emoji_enabled=emoji_enabled, reaction_enabled=True, reaction_probability=1.0)
    return Responder(d, ExampleIndex(d.examples), Fake(llm), rng=random.Random(0))


def test_an_emoji_gets_an_emoji_back_even_if_the_model_wrote_a_comment():
    r = responder(LLMReply(True, ["그 고양이 손드는 거 보니까 할 말 없는 사람이 항복하는 짤 같은데"], None, reaction="💀"))
    out = r.respond(hist("<:cat:1> [이미지: 손드는 고양이]"))
    assert out.messages == ["💀"] and out.gif is None and out.reaction is None


def test_an_emoji_the_model_already_chose_is_kept_and_the_chatter_dropped():
    r = responder(LLMReply(True, ["ㅋㅋ 항복이냐 💀"], None, reaction=None))
    assert r.respond(hist("😂")).messages == ["💀"]


def test_with_no_matching_emoji_keep_the_models_words():
    out = responder(LLMReply(True, ["뭐임 그건"], None, reaction="🥴")).respond(hist("<:cat:1> [이미지: 고양이]"))
    assert out.messages == ["뭐임 그건"]


def test_ordinary_messages_and_emoji_off_are_untouched():
    assert responder(LLMReply(True, ["ㅋㅋ 한솥 ㄱ"], None)).respond(hist("ㅋㅋ 점심 뭐먹냐")).messages == ["ㅋㅋ 한솥 ㄱ"]
    off = responder(LLMReply(True, ["뭔 고양이임"], None), emoji_enabled=False).respond(hist("<:cat:1> [이미지: 고양이]"))
    assert off.messages == ["뭔 고양이임"]


def test_wistful_sticker_can_get_words_and_playful_one_can_get_a_duck():
    sad = hist("[스티커:별] [이미지: 눈물을 글썽이며 별을 안고 있음]")
    assert responder(LLMReply(True, ["별은 꼭 쥐고 있네"], None)).respond(sad).messages == ["별은 꼭 쥐고 있네"]
    assert responder(LLMReply(True, ["🦆"], None)).respond(hist("😂")).messages == ["🦆"]


def test_the_prompt_forbids_inventing_what_people_said():
    d = data()
    system, _ = build_prompt(d, ExampleIndex(d.examples), hist("ㅋㅋ"))
    assert "하지도 않은 말" in system and "'또'" in system


def test_a_gif_only_message_is_also_answered_with_an_emoji():
    assert is_emoji_only("https://tenor.com/view/furret-pokemon-cute-gif-17963577")
    assert is_emoji_only("https://klipy.com/gifs/bangboo-zenless")
    assert is_emoji_only("https://klipy.com/gifs/eternal-return-irem <:cat:1>")
    assert not is_emoji_only("이거 봐 https://tenor.com/view/furret-pokemon-cute-gif-17963577")
    assert not is_emoji_only("https://example.com/article")           # an ordinary link is not a GIF


def test_a_gif_gets_an_emoji_back():
    r = responder(LLMReply(True, ["귀여운 고양이네 ㅋㅋ"], None, reaction="💀"))
    out = r.respond(hist("https://tenor.com/view/furret-pokemon-cute-gif-17963577"))
    assert out.messages == ["💀"]


IREM = "<:Irem:1502738258197610587>"
IREM_GIF = "<a:Irem_GIF:1561614474857816114>"


def after_bot_said(said, text="<:cat:1> [이미지: 웃는 고양이]"):
    return [ChatLine("철수", "<:cat:1>", "human", msg_id=1), ChatLine("윤수봇", said, "bot", msg_id=2),
            ChatLine("철수", text, "human", new=True, msg_id=3)]


def test_skull_is_still_sent_but_not_twice_in_a_row():
    assert responder(LLMReply(True, ["💀"], None, reaction="💀")).respond(hist("😂")).messages == ["💀"]  # nothing recent
    for seed in range(20):
        r = responder(LLMReply(True, ["💀"], None, reaction="💀"))
        r._rng = random.Random(seed)
        assert r.respond(after_bot_said("💀")).messages == ["🦆"]   # it just sent 💀: the duck instead


def test_a_repeat_falls_to_the_models_next_pick_or_a_reaction_never_to_its_backup_line():
    picks = set()
    for seed in range(30):
        r = responder(LLMReply(True, ["💀"], None, reaction=IREM))
        r._data.server_emojis = [{"emoji": IREM, "caption": "눈물 글썽 — 억울할 때"}]
        r._rng = random.Random(seed)
        picks.add(r.respond(after_bot_said("💀")).messages[0])
    assert picks == {IREM, "🦆"}
    no_duck = responder(LLMReply(True, ["뭐가 안 와닿음? ㅋㅋ 방금 성준이 얘기임"], None, reaction="🦆"))
    out = no_duck.respond(after_bot_said("🦆", "<:Irem:1> [이미지: 머리 위 물음표 띄운 멍한 얼굴]"))
    assert out.messages == [] and out.reaction == "🦆" and out.reply_to_id == 3


def test_the_duck_takes_some_emoji_answers_but_the_models_pick_wins_most():
    out = []
    for seed in range(200):
        r = responder(LLMReply(True, ["💀"], None, reaction="💀"))
        r._rng = random.Random(seed)
        out.append(r.respond(hist("😂")).messages[0])
    assert 0.1 < out.count("🦆") / len(out) < 0.35 and set(out) == {"💀", "🦆"}


def test_server_irem_emojis_are_listed_with_captions_and_may_be_sent_or_reacted():
    d = data()
    d.emojis = [{"emoji": "🦆", "count": 700}]
    d.server_emojis = [{"emoji": IREM, "caption": "눈물 글썽 — 억울할 때"}, {"emoji": IREM_GIF, "caption": "춤춤 — 신날 때"}]
    system, _ = build_prompt(d, ExampleIndex(d.examples), hist("ㅋㅋ"))
    assert "[서버 이렘 이모지]" in system and f"{IREM}(눈물 글썽 — 억울할 때)" in system and IREM_GIF in system
    sent = set()
    for seed in range(20):
        r = responder(LLMReply(True, [IREM_GIF], None))
        r._data.server_emojis = d.server_emojis
        r._rng = random.Random(seed)
        sent.add(r.respond(hist(IREM + " [이미지: 웃는 이렘]")).messages[0])
    assert IREM_GIF in sent and sent - {IREM_GIF} and sent <= {IREM_GIF, IREM, "🦆"}   # now and then the signature emoji instead
    assert any(r._reaction(IREM) == IREM for _ in range(20))


def test_without_server_emojis_the_prompt_has_no_irem_section():
    d = data()
    d.emojis = [{"emoji": "🦆", "count": 700}]
    system, _ = build_prompt(d, ExampleIndex(d.examples), hist("ㅋㅋ"))
    assert "[서버 이렘 이모지]\n" not in system and "이 중에서만" in system


def test_server_emoji_captions_are_made_once_and_kept(tmp_path):
    from bot.server_emojis import ServerEmojis, emoji_id_of, wanted

    calls = []

    def describe(url, prompt):
        calls.append(url)
        return "" if "222" in url else "  눈물 글썽 —   억울할 때 "

    store = ServerEmojis(tmp_path / "server_emojis.json")
    found = [(111, "<:Irem:111>"), (222, "<a:Irem_GIF:222>")]
    assert store.refresh(found, describe) == [{"emoji": "<:Irem:111>", "caption": "눈물 글썽 — 억울할 때"}]
    again = ServerEmojis(tmp_path / "server_emojis.json")
    assert again.refresh(found, describe) == [{"emoji": "<:Irem:111>", "caption": "눈물 글썽 — 억울할 때"}]
    assert calls.count("https://cdn.discordapp.com/emojis/111.png") == 1   # cached; the failed one is tried again
    assert calls.count("https://cdn.discordapp.com/emojis/222.png") == 2
    assert again.caption(emoji_id_of("https://cdn.discordapp.com/emojis/111.png")) == "눈물 글썽 — 억울할 때"
    assert again.caption(None) is None and emoji_id_of("https://tenor.com/view/x") is None
    assert wanted("Irem_GIF") and wanted("irem") and not wanted("PEPE")
