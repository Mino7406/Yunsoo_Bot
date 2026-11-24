import asyncio
import json
from types import SimpleNamespace

import bot.main as main
from bot import factlearn
from bot.factlearn import Learned, Line, Pending, State, parse, prompt_for
from bot.learning import FactStore
from bot.people import People, Person
from bot.session import ChannelSession
from config import load_config

ROSTER = ["김민호", "이종률", "최재열"]
LINES = [Line(2, "김민호", "나 대구대 다님", True), Line(1, "이종률", "민호 요즘 롤 많이 함", True),
         Line(9, "윤수봇", "종률이는 서울대 다님", False), Line(3, "최재열", "종률이 맨날 지각함 ㅋㅋ", True),
         Line(3, "우윤수", "내가 워프레임 6천시간 넘게 함", True)]


def answer(*items):
    return "앞말\n" + json.dumps([{"subject": s, "fact": f, "quote": q} for s, f, q in items], ensure_ascii=False) + "\n뒷말"


def test_a_fact_said_about_oneself_with_a_real_quote_is_kept():
    got = parse(answer(("김민호", "김민호는 대구대 다님", "나 대구대 다님")), LINES, ROSTER, [])
    assert got == [Learned("김민호", "김민호는 대구대 다님", "나 대구대 다님", "김민호", True)]


def test_a_fact_said_about_someone_else_waits_for_approval():
    got = parse(answer(("김민호", "김민호는 롤을 많이 함", "민호 요즘 롤 많이 함")), LINES, ROSTER, [])
    assert len(got) == 1 and got[0].by == "이종률" and got[0].about_self is False         # 종률 said it about 민호


def test_the_real_yunsu_speaking_about_himself_is_kept():
    got = parse(answer(("우윤수(본체)", "우윤수(본체)는 워프레임을 6천시간 넘게 함", "내가 워프레임 6천시간 넘게 함")), LINES, ROSTER, [])
    assert got and got[0].about_self is True


def test_nothing_is_taken_on_the_models_word():
    bad = answer(("김민호", "김민호는 서울대 다님", "나 서울대 다님"),                         # a quote nobody said
                 ("이종률", "이종률은 서울대 다님", "종률이는 서울대 다님"),                   # said by the bot itself: never counts
                 ("모르는사람", "모르는사람은 개발자임", "맨날 지각함 ㅋㅋ"),                   # not a person in the roster
                 ("이종률", "김민호는 지각을 잘함", "종률이 맨날 지각함 ㅋㅋ"),                 # the subject is not what the fact is about
                 ("이종률", "이종률은 윤수봇 서버를 만듦", "종률이 맨날 지각함 ㅋㅋ"),         # about the bot: filtered
                 ("이종률", "이종률은 짧", "ㅋㅋ"))                                            # a quote too short to prove anything
    assert parse(bad, LINES, ROSTER, []) == []


def test_known_duplicate_long_or_crude_facts_are_dropped():
    q = "나 대구대 다님"
    assert parse(answer(("김민호", "김민호는 대구대 다님", q)), LINES, ROSTER, ["김민호는 대구대 다님"]) == []
    assert parse(answer(("김민호", "김민호는 " + "아주 " * 40 + "대구대 다님", q)), LINES, ROSTER, []) == []
    assert parse(answer(("김민호", "김민호는 야짤 좋아함", q)), LINES, ROSTER, []) == []
    assert parse(answer(("김민호", "김민호는 대구대 다님", q)), LINES, ROSTER, [], blocklist=["대구대"]) == []


def test_garbage_output_is_just_nothing():
    for raw in ("", "없음", "[깨진", "{}", "[1, 2]", "[]"):
        assert parse(raw, LINES, ROSTER, []) == []


def test_pending_facts_are_remembered_once(tmp_path):
    p = Pending(tmp_path / "p.json")
    l = Learned("김민호", "김민호는 롤을 많이 함", "민호 요즘 롤 많이 함", "이종률", False)
    assert p.add(l) and not p.add(l)
    assert Pending(tmp_path / "p.json").items[0]["by"] == "이종률"


def test_state_runs_every_ten_minutes_and_remembers_where_it_stopped(tmp_path):
    s = State(tmp_path / "s.json")
    assert s.due(1_000_000)
    s.last_ids["5"] = 77
    s.save(1_000_000)
    again = State(tmp_path / "s.json")
    assert again.last_ids == {"5": 77} and not again.due(1_000_000 + 300) and again.due(1_000_000 + 700)


def test_prompt_carries_the_people_known_facts_and_the_chat():
    text = prompt_for(LINES, ROSTER, ["김민호는 대구대 학생임"])
    assert "김민호, 이종률" in text and "- 김민호는 대구대 학생임" in text and "[김민호] 나 대구대 다님" in text and "[윤수봇(봇)]" in text


# --- the job in main.py ---------------------------------------------------------------------------------------------------
class Msg:
    def __init__(self, mid, author_id, name, text, bot=False):
        self.id, self.content, self.attachments, self.stickers, self.embeds = mid, text, [], [], []
        self.reference, self.mentions = None, []
        self.author = SimpleNamespace(id=author_id, bot=bot, display_name=name, name=name)


def make_bot(tmp_path, msgs, model_says):
    people = People([Person(1, "이종률"), Person(2, "김민호"), Person(3, "우윤수", target=True)])

    async def history(limit=100):
        for m in list(reversed(msgs))[:limit]:
            yield m

    channel = SimpleNamespace(id=5, history=history)
    provider = SimpleNamespace(complete=lambda system, prompt, max_tokens=1200: model_says)
    bot = main.YunsooBot(load_config({"BOT_CHANNEL_ID": "5", "TARGET_USER_ID": "3"}), SimpleNamespace(_provider=provider), lambda: ChannelSession(),
                         data=SimpleNamespace(people=people, settings={}, facts=[]), store=None)
    bot.get_channel = lambda i: channel if i == 5 else None
    bot.facts = FactStore(tmp_path / "facts.json")
    bot.fact_state = State(tmp_path / "state.json")
    bot.fact_pending = Pending(tmp_path / "pending.json")
    return bot


def chat(n_extra=14):
    msgs = [Msg(1, 2, "김민호", "나 대구대 다님"), Msg(2, 1, "이종률", "민호 요즘 롤 많이 함")]
    msgs += [Msg(10 + i, 1 + i % 2, "x", f"잡담 {i}") for i in range(n_extra)]
    return msgs


def test_the_job_approves_facts_from_anyone_and_clears_old_pending(tmp_path):
    says = answer(("김민호", "김민호는 대구대 다님", "나 대구대 다님"), ("김민호", "김민호는 롤을 많이 함", "민호 요즘 롤 많이 함"))
    bot = make_bot(tmp_path, chat(), says)
    bot.fact_pending.add(Learned("이종률", "이종률은 메이플을 함", "종률이 메이플 함", "김민호", False))
    asyncio.run(bot._learn_facts_from_chat())
    assert set(bot.facts.facts) == {"김민호는 대구대 다님", "김민호는 롤을 많이 함", "이종률은 메이플을 함"}
    assert bot.fact_pending.items == []


def test_replace_swaps_the_wrong_fact_for_the_corrected_one(tmp_path):
    store = FactStore(tmp_path / "facts.json")
    store.add("우윤수는 오버워치에서 탱커만 함")
    assert store.replace("우윤수는 오버워치에서 탱커만 함", "우윤수는 오버워치에서 솔져만 함")
    assert store.facts == ["우윤수는 오버워치에서 솔져만 함"]
    assert store.replace("없는 사실", "우윤수는 리오를 가장 많이 함") and "우윤수는 리오를 가장 많이 함" in store.facts


def test_the_job_remembers_where_it_stopped_and_drops_unproven_quotes(tmp_path):
    says = answer(("김민호", "김민호는 대구대 다님", "나 대구대 다님"), ("김민호", "김민호는 서울대 다님", "나 서울대 다님"))
    bot = make_bot(tmp_path, chat(), says)
    asyncio.run(bot._learn_facts_from_chat())
    assert bot.facts.facts == ["김민호는 대구대 다님"] and bot.data.facts == ["김민호는 대구대 다님"]   # the second quote is not in the chat
    assert bot.fact_state.last_ids["5"] == 23                                                         # the last message read


def test_a_quiet_channel_costs_nothing(tmp_path):
    calls = []
    bot = make_bot(tmp_path, chat(n_extra=3), "[]")
    bot.responder._provider.complete = lambda *a, **k: calls.append(1) or "[]"
    asyncio.run(bot._learn_facts_from_chat())
    assert calls == []                                                                                 # fewer than 12 new messages: no model call
    bot2 = make_bot(tmp_path, chat(), "[]")
    bot2.fact_state.last_ids["5"] = 10_000                                                             # already read everything
    bot2.responder._provider.complete = lambda *a, **k: calls.append(1) or "[]"
    asyncio.run(bot2._learn_facts_from_chat())
    assert calls == []


def test_defaults_turn_it_on():
    from bot.settings import DEFAULTS
    assert DEFAULTS["fact_learning_enabled"] is True


def test_a_sentence_without_a_first_person_word_is_not_assumed_to_be_about_the_speaker():
    lines = [Line(2, "김민호", "종률이 롤 많이 함", True), Line(2, "김민호", "대구대 다님", True)]
    got = parse(answer(("김민호", "김민호는 롤을 많이 함", "종률이 롤 많이 함"), ("김민호", "김민호는 대구대 다님", "대구대 다님")), lines, ROSTER, [])
    assert [(g.fact, g.about_self) for g in got] == [("김민호는 롤을 많이 함", False), ("김민호는 대구대 다님", False)]   # both wait for a person


def test_later_passes_read_only_what_is_new_plus_a_little_context(tmp_path):
    old = [Msg(i, 1 + i % 2, "x", f"옛날 대화 {i}") for i in range(1, 41)]        # ids 1..40, already read
    new = [Msg(100 + i, 1 + i % 2, "x", f"새 대화 {i}") for i in range(14)]        # ids 100..113
    prompts = []
    bot = make_bot(tmp_path, old + new, "[]")
    bot.responder._provider.complete = lambda system, prompt, max_tokens=1200: prompts.append(prompt) or "[]"
    bot.fact_state.last_ids["5"] = 40
    asyncio.run(bot._learn_facts_from_chat())
    text = prompts[0]
    assert "새 대화 0" in text and "새 대화 13" in text                             # everything new
    assert "옛날 대화 40" in text and "옛날 대화 26" in text                        # the 15 lines before it
    assert "옛날 대화 25" not in text and "옛날 대화 1]" not in text and "옛날 대화 1\n" not in text   # nothing older is sent again
    assert bot.fact_state.last_ids["5"] == 113


def test_the_first_pass_still_reads_the_whole_history(tmp_path):
    msgs = [Msg(i, 1 + i % 2, "x", f"대화 {i}") for i in range(1, 31)]
    prompts = []
    bot = make_bot(tmp_path, msgs, "[]")
    bot.responder._provider.complete = lambda system, prompt, max_tokens=1200: prompts.append(prompt) or "[]"
    asyncio.run(bot._learn_facts_from_chat())                                       # nothing read before: last id is 0
    assert "대화 1\n" in prompts[0] and "대화 30" in prompts[0]
