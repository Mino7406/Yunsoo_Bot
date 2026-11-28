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
