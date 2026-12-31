import random

from bot.llm import CHAT, Finding, LLMBlocked, LLMRateLimited, LLMReply, LLMUnavailable, Research
from bot.persona import ChatLine, ExampleIndex
from bot.responder import QUOTA_MESSAGE, UNSURE, Responder
from tests.test_persona import data

HIST = [ChatLine("철수", "하이 윤수", "human")]


class Fake:
    def __init__(self, *results):
        self.results = list(results)
        self.prompts = []
        self.tiers = []

    def generate(self, system, prompt, tier=CHAT):
        self.prompts.append(prompt)
        self.tiers.append(tier)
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


def test_what_the_friends_read_is_written_by_the_chat_model():
    p = Fake(LLMReply(True, ["왜 날 부름"], None))
    responder(p).respond(HIST)
    assert p.tiers == [CHAT]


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
    out = responder(Fake(LLMReply(True, ["ㅋㅋ"], "https://tenor.com/view/made-up-9")), gif_probability=0.0).respond(HIST)
    assert out.gif is None


def test_model_picked_gif_sent_when_probability_hits():
    out = responder(Fake(LLMReply(True, ["ㅋㅋ"], "https://tenor.com/view/duck-1")), gif_probability=1.0).respond(HIST)
    assert out.gif == "https://tenor.com/view/duck-1"


def test_auto_gif_added_at_probability_when_model_picked_none():
    lunch = [ChatLine("철수", "점심 뭐 먹냐", "human", new=True)]
    out = responder(Fake(LLMReply(True, ["ㅋㅋ"], None)), gif_probability=1.0).respond(lunch)
    assert out.gif == "https://tenor.com/view/duck-1"   # context match ("점심")
    out = responder(Fake(LLMReply(True, ["ㅋㅋ"], None)), gif_probability=0.0).respond(lunch)
    assert out.gif is None


def test_a_hit_roll_sends_no_random_favourite_when_nothing_fits():
    odd = [ChatLine("철수", "zzqx vvkj", "human", new=True)]
    out = responder(Fake(LLMReply(True, ["ㅋㅋ"], None)), gif_probability=1.0).respond(odd)
    assert out.gif is None                       # an off-topic favourite read as "doesn't get the context"


def test_auto_gif_prefers_context_match():
    from bot.responder import pick_gif
    import random as _r
    gifs = {"u-cat": {"url": "u-cat", "slug": "oiia cat", "contexts": [], "count": 151},
            "u-cinema": {"url": "u-cinema", "slug": "absolute cinema", "contexts": ["명작이네"], "count": 15}}
    assert pick_gif(gifs, "이 영화 명작이네", _r.Random(0)) == "u-cinema"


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
                    gif_probability=0.0).respond(HIST)
    assert out.messages == ["ㅋㅋ", "봐라"] and out.gif is None


def test_catalog_url_inside_messages_becomes_the_gif():
    out = responder(Fake(LLMReply(True, ["https://tenor.com/view/duck-1"], None)), gif_probability=1.0).respond(HIST)
    assert out.messages == [] and out.gif == "https://tenor.com/view/duck-1"


class FakeSearch(Fake):
    """search: what every lookup comes back with, or a list with one answer for each."""

    def __init__(self, *results, search=None):
        super().__init__(*results)
        self.search = search
        self.search_calls, self.search_systems, self.systems = [], [], []

    def research(self, system, prompt, domains=()):
        self.search_systems.append(system)
        self.search_calls.append((prompt, domains))
        found = self.search.pop(0) if isinstance(self.search, list) else self.search
        if isinstance(found, Exception):
            raise found
        return found

    def generate(self, system, prompt):
        self.systems.append(system)
        return super().generate(system, prompt)


def looked_up(*lines, url="https://namu.wiki/w/x"):
    """A lookup that found these facts."""
    return Research([Finding(line, url) for line in lines])


def told(*lines):
    return LLMReply(True, list(lines), None)


def test_game_answer_includes_source_link():
    from bot.gameinfo import detect_info_question
    p = FakeSearch(told("이번 건 Icebind임"), search=looked_up("이번 업데이트는 Icebind다", url="https://wiki.warframe.com/w/U41"))
    out = responder(p).answer_game([ChatLine("민호", "워프 이번 업뎃 뭐임", "human", new=True)],
                                   detect_info_question("워프 이번 업뎃 뭐임"))
    assert out.messages == ["이번 건 Icebind임\n-# 출처: <https://wiki.warframe.com/w/U41>"]
    assert p.search_calls[0][1] == ()      # the whole web, not a list of sites


def test_game_answer_falls_back_to_chat_when_provider_cannot_search():
    from bot.gameinfo import detect_info_question
    p = Fake(LLMReply(True, ["몰라 시1발"], None))  # it has no research method (e.g. Gemini)
    out = responder(p).answer_game([ChatLine("민호", "워프 이번 업뎃 뭐임", "human", new=True)],
                                   detect_info_question("워프 이번 업뎃 뭐임"))
    assert out.messages == ["몰라 시1발"]


def test_game_answer_quota():
    from bot.gameinfo import detect_info_question
    out = responder(FakeSearch(search=LLMRateLimited("q"))).answer_game(
        [ChatLine("민호", "옵치 메타 알려줘", "human", new=True)], detect_info_question("옵치 메타 알려줘"))
    assert out.messages == ["아. 씨12발 한도 끝남;; ㅂㅂ."] and out.end_session


def _hist():
    return [ChatLine("최욱진", "옛날말", "human", msg_id=10),
            ChatLine("최욱진", "이터리 ㄱㄱ", "human", new=True, msg_id=11, to_bot=True)]


def test_reply_to_number_maps_to_message_id_and_caps_two_messages():
    out = responder(Fake(LLMReply(True, ["a", "b", "c", "d"], None, reply_to=2))).respond(_hist())
    assert out.reply_to_id == 11 and out.messages == ["a", "b", "c"]


def test_duck_only_alone():
    out = responder(Fake(LLMReply(True, ["사과는 받아줌 🦆", "🦆"], None))).respond(_hist())
    assert out.messages == ["사과는 받아줌", "🦆"]


def test_emoji_off_strips_all_emojis():
    r = responder(Fake(LLMReply(True, ["오리 🦆 💀 <:cat:1>", "🦆"], None)))
    r._data.settings["emoji_enabled"] = False
    out = r.respond(_hist())
    assert out.messages == ["오리"]


def test_gif_probability_zero_blocks_even_model_pick():
    out = responder(Fake(LLMReply(True, ["ㅋㅋ"], "https://tenor.com/view/duck-1")), gif_probability=0.0).respond(_hist())
    assert out.gif is None


def test_reaction_must_be_his_emoji_and_respects_probability():
    def run(reaction, prob):
        r = responder(Fake(LLMReply(True, ["ㅇㅇ"], None, reaction=reaction)))
        r._data.emojis = [{"emoji": "💀", "count": 87}]
        r._data.settings.update(reaction_enabled=True, reaction_probability=prob)
        return r.respond(_hist()).reaction
    assert run("💀", 1.0) == "💀"
    assert run("😊", 1.0) is None      # not one of his emojis
    assert run("💀", 0.0) is None      # probability gate


def test_pick_gif_no_match_returns_none():
    from bot.responder import pick_gif
    import random as _r
    gifs = {"u-cat": {"url": "u-cat", "slug": "oiia cat", "contexts": [], "count": 151}}
    assert pick_gif(gifs, "전혀 상관없는 말", _r.Random(0)) is None


def test_no_gif_right_after_bot_sent_one():
    h = [ChatLine("윤수봇", "[네가 보낸 짤: duck]", "bot", msg_id=5),
         ChatLine("철수", "점심 뭐 먹냐", "human", new=True, msg_id=6)]
    out = responder(Fake(LLMReply(True, ["ㅇㅇ"], "https://tenor.com/view/duck-1")), gif_probability=1.0).respond(h)
    assert out.gif is None


def test_reaction_only_when_model_skips_reply():
    h = [ChatLine("최욱진", "옛날말", "human", msg_id=10),
         ChatLine("최욱진", "ㅋㅋ 그거 웃기네", "human", new=True, msg_id=11)]
    r = responder(Fake(LLMReply(False, [], None, reply_to=2, reaction="💀")))
    r._data.emojis = [{"emoji": "💀", "count": 87}]
    r._data.settings.update(reaction_enabled=True, reaction_probability=1.0)
    out = r.respond(h)
    assert out.messages == [] and out.reaction == "💀" and out.reply_to_id == 11


def test_skipped_message_aimed_at_bot_gets_lone_duck():
    out = responder(Fake(LLMReply(False, [], None, reply_to=2))).respond(_hist())
    assert out.messages == ["🦆"] and out.reply_to_id == 11


def test_reactions_are_mostly_duck():
    def picks(model_pick):
        got = []
        for seed in range(200):
            r = responder(Fake(LLMReply(True, ["ㅇㅇ"], None, reaction=model_pick)))
            r._rng = random.Random(seed)
            r._data.emojis = [{"emoji": "🦆", "count": 740}, {"emoji": "💀", "count": 87}]
            r._data.settings.update(reaction_enabled=True, reaction_probability=1.0)
            got.append(r.respond(_hist()).reaction)
        return got
    skull = picks("💀")
    assert 0.1 < skull.count("🦆") / len(skull) < 0.45 and set(skull) == {"🦆", "💀"}
    assert set(picks(None)) == {"🦆"}   # no (valid) pick from the model: the duck


IREM = "<:Irem:1502738258197610587>"


def _with_irem(reply, seed):
    r = responder(Fake(reply))
    r._rng = random.Random(seed)
    r._data.emojis = [{"emoji": "🦆", "count": 740}, {"emoji": "💀", "count": 87}, {"emoji": "❓", "count": 68}]  # ❓ = 물음표 이렘
    r._data.settings.update(reaction_enabled=True, reaction_probability=1.0)
    return r


def _mostly_irem(got):
    assert set(got) == {IREM, "🦆"} and 0.5 < got.count(IREM) / len(got) < 0.8


def test_where_the_duck_used_to_go_it_is_mostly_the_question_irem_now_but_still_a_duck_sometimes():
    _mostly_irem([_with_irem(LLMReply(False, [], None, reply_to=2), s).respond(_hist()).messages[0] for s in range(300)])
    _mostly_irem([_with_irem(LLMReply(True, ["ㅇㅇ"], None, reaction=None), s).respond(_hist()).reaction for s in range(300)])
    _mostly_irem([_with_irem(LLMReply(True, ["🦆"], None), s).respond(_hist()).messages[0] for s in range(300)])


def test_learned_fact_passed_through():
    out = responder(Fake(LLMReply(True, ["아 그거 시렌이구나"], None, learn="시렌 = 이터널 리턴 실험체"))).respond(_hist())
    assert out.learn == "시렌 = 이터널 리턴 실험체"


def test_auto_gif_needs_real_overlap_not_one_shared_bigram():
    from bot.responder import pick_gif
    import random as _r
    gifs = {"u": {"url": "u", "slug": "duck", "contexts": ["점심 뭐먹냐"], "count": 5}}
    assert pick_gif(gifs, "점심시간이다", _r.Random(0)) is None      # only "점심" overlaps
    assert pick_gif(gifs, "점심 뭐먹냐", _r.Random(0)) == "u"


def test_pick_gif_uses_curated_when_hint():
    from bot.responder import pick_gif
    import random as _r
    gifs = {"u": {"url": "u", "slug": "emoji disintegrating", "contexts": [], "when": "현타 와서 사라지고 싶을 때"}}
    assert pick_gif(gifs, "아 진짜 사라지고 싶다", _r.Random(0)) == "u"


def test_reaction_prefers_models_situational_pick_over_duck():
    ducks = 0
    for seed in range(200):
        r = Responder(data(), ExampleIndex(data().examples), Fake(LLMReply(True, ["ㅇㅇ"], None, reaction="💀")), rng=random.Random(seed))
        r._data.emojis = [{"emoji": "💀", "count": 87}, {"emoji": "🦆", "count": 700}]
        r._data.settings.update(reaction_enabled=True, reaction_probability=1.0)
        ducks += r.respond(HIST).reaction == "🦆"
    assert ducks < 80   # was ~50%; a fitting pick should win most of the time


def _game_history():
    return [ChatLine("민호", "하이 윤수", "human", msg_id=1), ChatLine("윤수봇", "왜", "bot", msg_id=2),
            ChatLine("민호", "워프 이번 업뎃 뭐임", "human", new=True, msg_id=3)]


def test_game_answer_speaks_with_the_persona_and_sees_the_conversation():
    from bot.gameinfo import detect_info_question
    p = FakeSearch(told("이번 건 Icebind임"), search=looked_up("이번 업데이트는 Icebind다"))
    responder(p).answer_game(_game_history(), detect_info_question("워프 이번 업뎃 뭐임"))
    system, prompt = p.systems[0], p.prompts[0]
    assert "윤수봇(너): 왜" in p.search_calls[0][0]   # the lookup sees what "이번" and "그거" are about
    assert "STYLE_GUIDE_TEXT" in system              # same voice as normal chat, not a bare instruction
    assert "ㅇㅇ" in system                           # his real short replies
    assert "검색해보니" in system and "금지" in system  # told not to narrate the lookup
    assert "윤수봇(너): 왜" in prompt                 # bot lines are marked, so the answer continues the chat


def test_game_answer_is_cleaned_to_plain_chat_lines():
    from bot.gameinfo import detect_info_question
    raw = ["- **이번 업뎃은 Icebind임** https://x.example/a", "검색해보니 3월 패치라고 함", "2. 근데 별로임"]
    p = FakeSearch(told(*raw), search=looked_up("3월 업데이트의 이름은 Icebind다"))
    out = responder(p).answer_game(_game_history(), detect_info_question("이번 업뎃 검색해줘"))
    assert out.messages == ["이번 업뎃은 Icebind임", "3월 패치라고 함\n-# 출처: <https://namu.wiki/w/x>"]   # capped at two lines


def test_game_answer_at_most_two_lines_and_no_duck_in_text():
    from bot.gameinfo import detect_info_question
    raw = ["이번 업뎃은 Icebind임 🦆 추가된 건 많음", "핫픽스도 나옴", "다음은 12월임"]
    out = responder(FakeSearch(told(*raw), search=looked_up("이번 업데이트는 Icebind다"))).answer_game(
        _game_history(), detect_info_question("이번 업뎃 검색해줘"))
    assert out.messages == ["이번 업뎃은 Icebind임 추가된 건 많음", "핫픽스도 나옴\n-# 출처: <https://namu.wiki/w/x>"]


def test_warframe_answers_may_run_to_four_lines_and_get_the_expert_brief():
    from bot.gameinfo import detect_info_question
    raw = ["토리드는 이번에 바뀜", "아케인 에너자이즈 12스택임", "파밍은 사냥터가 빠름", "정확한 수치는 모르겠음", "다섯째 줄"]
    facts = looked_up("토리드가 이번 업데이트에서 바뀌었다", "아케인 에너자이즈는 12스택이다")
    p = FakeSearch(told(*raw), search=facts)
    out = responder(p).answer_game(_game_history(), detect_info_question("워프 이번 업뎃 뭐임"))
    assert out.messages == [*raw[:3], raw[3] + "\n-# 출처: <https://namu.wiki/w/x>"]
    assert "워프레임 전문가 모드" in p.systems[0]
    p2 = FakeSearch(told(*raw), search=facts)
    responder(p2).answer_game(_game_history(), detect_info_question("이번 업뎃 검색해줘"))
    assert "워프레임 전문가 모드" not in p2.systems[0]  # only Warframe gets it


def test_game_answer_drops_quoted_english_but_keeps_names():
    from bot.responder import _plain_chat_line
    assert _plain_chat_line("아비게일은 버프임Abigail is underperforming across most metrics. 확인해라") == "아비게일은 버프임 확인해라"
    assert _plain_chat_line("다음은 Warframe: Tau (December 2026)임") == "다음은 Warframe: Tau (December 2026)임"
    assert _plain_chat_line("Icebind 같이 들어옴") == "Icebind 같이 들어옴"


def _er_result(view="recent", nick="좝살떡", facts="좝살떡 최근 20판: 승률 60%, 평균 1.4등", files=(("er_recent.png", b"PNG"),)):
    from bot.er.service import ErResult
    return ErResult(view, nick, list(files), facts)


def test_er_answer_attaches_the_cards_and_comments_in_voice():
    p = Fake(LLMReply(True, ["ㅅㅂ 이건 좀 잘하네", "근데 데스 9번은 뭐냐"], None))
    out = responder(p).answer_er(_game_history(), [("김성준", _er_result())])
    assert out.files == [("er_recent.png", b"PNG")]
    assert out.messages == ["ㅅㅂ 이건 좀 잘하네", "근데 데스 9번은 뭐냐"]
    prompt = p.prompts[0]
    assert "좝살떡 최근 20판: 승률 60%" in prompt and "김성준" in prompt and "윤수봇(너): 왜" in prompt


def test_er_answer_is_two_lines_at_most_and_plain():
    p = Fake(LLMReply(True, ["- **잘하네** https://dak.gg/x", "근데 좀 거슬림 🦆", "세번째"], None))
    out = responder(p).answer_er(_game_history(), [("김성준", _er_result())])
    assert out.messages == ["잘하네", "근데 좀 거슬림"][:2]


def test_er_answer_without_commentary_when_model_fails_still_sends_cards():
    out = responder(Fake(LLMUnavailable("x"))).answer_er(_game_history(), [("김성준", _er_result())])
    assert out.files and out.messages == []
    out = responder(Fake(LLMReply(False, [], None))).answer_er(_game_history(), [("김성준", _er_result())])
    assert out.files and out.messages == []


def test_er_answer_quota():
    out = responder(Fake(LLMRateLimited("q"))).answer_er(_game_history(), [("김성준", _er_result())])
    assert out.messages == [QUOTA_MESSAGE] and out.files and out.end_session


def test_er_refusal_is_a_plain_shrug_never_an_error_message():
    from bot.responder import ER_REFUSALS
    outs = {responder(Fake()).er_refusal().messages[0] for _ in range(1)}
    assert outs <= set(ER_REFUSALS)
    bad = ("dak", "에러", "오류", "안 열", "서버", "실패", "닉네임")
    assert not any(b in r for r in ER_REFUSALS for b in bad)
    assert responder(Fake()).er_refusal().files == []


def test_the_why_are_you_asking_tail_is_cut_but_the_answer_stays():
    r = responder(Fake(LLMReply(True, ["딜 넣는 맛이 있지 근데 뭘 물음", "원딜이 제일 재밌음 왜 물어?", "ㅇㅇ 맞음 뭘 그렇게 궁금해함"], None)))
    out = r.respond(HIST)
    assert out.messages == ["딜 넣는 맛이 있지", "원딜이 제일 재밌음", "ㅇㅇ 맞음"]


def test_a_reply_that_is_only_that_formula_is_dropped_when_there_is_something_else():
    r = responder(Fake(LLMReply(True, ["원딜임", "근데 왜 물음"], None)))
    assert r.respond(HIST).messages == ["원딜임"]
    assert responder(Fake(LLMReply(True, ["왜 물음"], None), LLMReply(True, ["ㅇㅇ"], None))).respond(HIST).messages == ["ㅇㅇ"]   # never silent: redone


def test_ordinary_questions_back_are_left_alone():
    r = responder(Fake(LLMReply(True, ["너는 뭐 좋아함", "이 캐릭 왜 이렇게 약해졌냐"], None)))
    assert r.respond(HIST).messages == ["너는 뭐 좋아함", "이 캐릭 왜 이렇게 약해졌냐"]


def test_the_prompt_bans_asking_why_they_ask():
    from bot.persona import RULES
    assert "왜 물음" in RULES and "뭘 물음" in RULES


def test_the_er_comebacks_do_not_use_the_asking_formula():
    from bot.responder import ER_DENIAL_FALLBACK
    assert not any("물음" in x or "물어" in x for x in ER_DENIAL_FALLBACK)


def test_character_take_asks_for_exact_before_and_after_numbers():
    from bot.llm import LLMReply
    class Recording(Fake):
        def generate(self, system, prompt):
            self.system = system
            return super().generate(system, prompt)

    p = Recording(LLMReply(True, ["12.7에서 기본 체력 930에서 900으로 깎임", "지금 티어 B임", "승률 14.3%", "넷째 줄"], None))
    out = responder(p).answer_character(_game_history(), ["[리오]\n12.7 패치, 티어 B, 승률 14.3%\n기본 체력 930 → 900"])
    assert out.messages == ["12.7에서 기본 체력 930에서 900으로 깎임", "지금 티어 B임", "승률 14.3%"]   # up to three lines
    assert "몇에서 몇으로" in p.system                       # the brief asks for the exact before/after values
    assert "기본 체력 930 → 900" in p.prompts[0]            # and the numbers are in the data it is given


def test_echo_question_is_caught_even_behind_a_laugh():
    from bot.persona import ChatLine
    from bot.responder import is_echo_question
    hist = [ChatLine("라노벨수집가", "윤수 빵댕이", "human", new=True)]
    assert is_echo_question(["ㅋㅋ 빵댕이는 또 뭐임"], hist)         # the real miss: "ㅋㅋ" hid the word
    assert is_echo_question(["아 빵댕이가 뭔데"], hist)
    assert is_echo_question(["ㅋㅋ ㅋㅋ 빵댕이는 또 뭐임"], hist)
    assert not is_echo_question(["ㅋㅋ 엉덩이 말하는거임"], hist)    # answering, not asking
    assert not is_echo_question(["ㅋㅋ 그게 뭐임"], hist)            # no word of theirs repeated


def test_not_knowing_means_searching_first_and_only_then_saying_so():
    from bot.persona import ChatLine
    hist = [ChatLine("민호", "마커스 매그너스 맷돌 돌리기가 뭔지알아?", "human", new=True, msg_id=7)]

    # the chat model brushes it off -> the web is asked instead, and its answer is what goes out
    p = FakeSearch(told("ㅋㅋ 그 얘기는 안 함", "패치노트나 보셈"), told("매그너스 스킬을 연속으로 써서 도는 거임"), search=looked_up("매그너스 스킬을 연속으로 써서 도는 것을 말한다"))
    out = responder(p).respond(hist)
    assert out.messages[0].startswith("매그너스 스킬을 연속으로 써서 도는 거임\n") and p.search_calls    # searched, and answered from it

    # the search finds nothing: it is said plainly, once, and with no source for it
    p2 = FakeSearch(told("ㅋㅋ 그 얘기는 안 함"), search=looked_up())
    out2 = responder(p2).respond(hist)
    assert len(out2.messages) == 1 and out2.messages[0] in UNSURE
    where = [domains for _, domains in p2.search_calls]               # the open web, then the sites of the game that was named, and no more
    assert len(where) == 2 and where[0] == () and "playeternalreturn.com" in where[1]
    p2 = FakeSearch(told("모르겠음"), search=looked_up())      # in its own words, when it had said so itself
    assert responder(p2).respond(hist).messages == ["모르겠음"] and len(p2.search_calls) == 2

    # a failed search never loops: the original reply stands
    p3 = FakeSearch(told("ㅋㅋ 그 얘기는 안 함"), told("ㅋㅋ 그 얘기는 안 함"), search=LLMUnavailable("down"))
    out3 = responder(p3).respond(hist)
    assert out3.messages and len(p3.search_calls) == 1

    # plain chatter that is not a question is not searched, even if the reply is dismissive
    chat = [ChatLine("민호", "ㅋㅋ 오늘 피곤", "human", new=True, msg_id=8)]
    p4 = FakeSearch(told("모르겠음 ㅋㅋ"), search=looked_up("x"))
    responder(p4).respond(chat)
    assert not p4.search_calls

    # once per message
    p5 = FakeSearch(told("그 얘기는 안 함"), search=looked_up())
    r5 = responder(p5)
    r5.respond(hist)
    searched = len(p5.search_calls)
    assert r5.search_instead(hist) is None and len(p5.search_calls) == searched


def test_a_get_lost_only_talked_about_does_not_end_the_session():
    fake = Fake(LLMReply(False, [], None))
    assert responder(fake).farewell(HIST, check=True) is None                         # answered as plain chat instead
    assert "인용" in fake.prompts[-1]                                                  # the model was asked whether it was meant
    meant = responder(Fake(LLMReply(True, ["갈 데 많음 ㅂㅂ"], None))).farewell(HIST, check=True)
    assert meant.messages == ["갈 데 많음 ㅂㅂ"] and meant.end_session


def test_small_talk_does_not_claim_to_have_saved_an_account():
    def said(line, *answer):
        return responder(Fake(LLMReply(True, list(answer), None)), gif_probability=0.0).respond([ChatLine("지우", line, "human", new=True, to_bot=True)]).messages
    out = said("내 롤 아이디 해시태그 #KR2 야 수정해줘", "ㅇㅋ 달토끼 #KR2로 고쳐서 외움")
    assert len(out) == 1 and "못 외웠음" in out[0] and "내 롤 닉은" in out[0]
    assert "못 외웠음" in said("내 옵치 닉 바꿔줘", "ㅇㅋ 바꿨음")[0]
    assert said("내 롤 아이디 해시태그 #KR2 야 수정해줘", "그 태그 뭐임") == ["그 태그 뭐임"]        # claims nothing
    assert said("내 롤 닉 외움?", "ㅇㅇ 외움") == ["ㅇㅇ 외움"]                                      # asked, not told
    assert said("나 영단어 바꿔서 외워야됨", "난 다 외웠음") == ["난 다 외웠음"]                     # no account in there
