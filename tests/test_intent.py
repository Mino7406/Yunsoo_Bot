"""The model's reading of game-account messages (fake model, no network): real chat cases, and what the checks refuse to believe."""
import asyncio
import json
from types import SimpleNamespace

import bot.main as main
from bot.games import intent
from bot.games.accounts import GameAccounts, Query, Teaching
from tests.test_main_games import line, make_bot

ROSTER = {"최욱진": 1, "최재열": 2}
NAMES = {1: "최욱진", 2: "최재열"}
ME = (1, "최욱진")


def reply(*items):
    return lambda system, prompt, max_tokens=400: json.dumps({"items": list(items)}, ensure_ascii=False)


def item(action, game=None, owner="self", account=None, conf=0.95):
    return {"action": action, "game": game, "owner": owner, "account": account, "confidence": conf}


def read(complete, text, known=None, speaker=ME):
    known = known or {}
    return intent.classify(complete, text, speaker, ROSTER, NAMES, lambda pid: list(known.get(pid, {}).items()), [])


def test_a_request_is_not_a_name_and_the_name_said_apart_is_taught():
    text = "내 메이플 캐릭터 조회해줘 닉네임은 반마겸상안함 이야"
    plan = read(reply(item("teach", "maple", "self", "반마겸상안함"), item("query", "maple", "self")), text)
    assert plan.teachings == [Teaching(1, "최욱진", "maple", "반마겸상안함")] and plan.query == Query([ME], "maple")
    # a model that falls for the request word is not believed
    assert read(reply(item("teach", "maple", "self", "조회해줘")), "내 메이플 캐릭터 조회해줘").teachings == []
    assert read(reply(item("teach", "maple", "self", "정보")), "내 메이플 캐릭터 정보 알려줘").teachings == []


def test_a_name_that_is_not_in_the_message_is_refused():
    assert read(reply(item("teach", "maple", "self", "지어낸이름")), "내 메이플 닉은 데스녀야").teachings == []
    assert read(reply(item("teach", "maple", "self", "진정")), "진정").teachings == []      # chat words are no names


def test_a_denial_must_hit_something_on_file():
    known = {1: {"maple": "정보"}, 2: {"maple": "진정"}}
    plan = read(reply(item("deny", "maple", "self", "정보"), item("teach", "maple", "self", "반마겸상안함")),
                "내 닉네임이 정보가 아니라 내 캐릭터는 반마겸상안함이야", known)
    assert plan.denials == [(1, "최욱진", "maple", "정보")] and plan.teachings[0].account == "반마겸상안함"
    assert read(reply(item("deny", "maple", "최재열")), "최재열은 메이플을 아예안함", known).denials == [(2, "최재열", "maple", None)]
    assert read(reply(item("deny", "maple", "self", "다른이름")), "그거 아니야", known).denials == []          # nothing like that on file
    assert read(reply(item("deny", "lol", "self")), "롤 안함", known).denials == []                          # no lol account on file


def test_the_owner_must_be_the_speaker_or_in_the_roster():
    assert read(reply(item("teach", "maple", "모르는사람", "데스녀")), "모르는사람 메이플 닉은 데스녀").teachings == []
    assert read(reply(item("teach", "maple", "최재열", "데스녀")), "재열이 메이플 닉은 데스녀").teachings == [Teaching(2, "최재열", "maple", "데스녀")]


def test_low_confidence_is_dropped_and_middling_is_asked_back():
    assert read(reply(item("teach", "maple", "self", "데스녀", 0.5)), "내 메이플 닉은 데스녀").teachings == []
    plan = read(reply(item("teach", "maple", "self", "데스녀", 0.75)), "내 메이플 닉은 데스녀")
    assert plan.teachings == [] and plan.unsure == [Teaching(1, "최욱진", "maple", "데스녀")]


def test_a_public_nick_is_a_lookup_without_saving():
    plan = read(reply(item("query", "maple", None, "오교굣")), "오교굣 메이플 전적 보여줘")
    assert plan.query == Query([], "maple", "오교굣") and plan.teachings == []


def test_a_broken_or_failing_model_means_none_so_the_patterns_take_over():
    assert read(lambda *a, **k: "이건 JSON이 아님", "내 메이플 닉은 데스녀") is None
    def boom(*a, **k):
        raise RuntimeError("rate limited")
    assert read(boom, "내 메이플 닉은 데스녀") is None


# ---- through the bot -----------------------------------------------------------------------------------------------------------
def llm_bot(tmp_path, monkeypatch, *items):
    monkeypatch.setattr(main.gameprofiles, "show", lambda name, game, acc, key="", get=None: ([f"{name} {game}: {acc}"], []))
    monkeypatch.setattr(main.accounts_mod, "maple_data", lambda nick, get=None: {"name": nick})
    bot = make_bot(tmp_path)
    bot.responder = SimpleNamespace(_provider=SimpleNamespace(complete=reply(*items)))
    return bot


def flow(bot, text):
    return asyncio.run(bot._account_flow([line(text)], 5))


def test_real_chat_nick_said_after_the_request_is_saved_and_shown(tmp_path, monkeypatch):
    bot = llm_bot(tmp_path, monkeypatch, item("teach", "maple", "self", "반마겸상안함"), item("query", "maple", "self"))
    out = flow(bot, "내 메이플 캐릭터 조회해줘 닉네임은 반마겸상안함 이야")
    assert out.messages == ["ㅇㅋ 김민호 메이플 반마겸상안함 외웠음", "김민호 maple: 반마겸상안함"]


def test_real_chat_the_model_saying_none_beats_a_pattern_match(tmp_path, monkeypatch):
    bot = llm_bot(tmp_path, monkeypatch)            # the model sees no account talk in it
    assert flow(bot, "내 메이플 캐릭터 조회해줘 닉네임은 반마겸상안함 이야") is None
    assert bot.accounts.accounts(2) == {}


def test_real_chat_a_denial_forgets_the_wrong_name(tmp_path, monkeypatch):
    bot = llm_bot(tmp_path, monkeypatch, item("deny", "maple", "self", "정보"), item("teach", "maple", "self", "반마겸상안함"))
    bot.accounts.learn(Teaching(2, "김민호", "maple", "정보"))
    out = flow(bot, "내 닉네임이 정보가 아니라 내 캐릭터는 반마겸상안함이야")
    assert out.messages[0] == "ㅇㅋ 김민호 메이플 정보 잘못 외운 거 잊음"
    assert bot.accounts.accounts(2) == {"maple": "반마겸상안함"}


def test_a_name_missing_from_the_maple_ranking_is_saved_with_a_doubt(tmp_path, monkeypatch):
    bot = llm_bot(tmp_path, monkeypatch, item("teach", "maple", "self", "데스녀"))
    monkeypatch.setattr(main.accounts_mod, "maple_data", lambda nick, get=None: None)
    out = flow(bot, "내 메이플 닉은 데스녀야")
    assert out.messages[0] == "ㅇㅋ 김민호 메이플 데스녀 외웠음" and "랭킹에서 안 보임" in out.messages[1]


def test_a_fairly_sure_name_is_asked_back_and_saved_on_yes(tmp_path, monkeypatch):
    bot = llm_bot(tmp_path, monkeypatch, item("teach", "maple", "self", "데스녀", 0.75))
    assert flow(bot, "메이플 데스녀임").messages == ["김민호 메이플 닉 데스녀 맞음? 맞으면 '응'"]
    assert bot.accounts.accounts(2) == {}
    assert flow(bot, "응").messages == ["ㅇㅋ 김민호 메이플 데스녀 외웠음"]
    assert bot.accounts.accounts(2) == {"maple": "데스녀"}


def test_a_message_without_any_game_account_word_never_asks_the_model(tmp_path, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("asked the model about lunch")
    bot = llm_bot(tmp_path, monkeypatch)
    bot.responder = SimpleNamespace(_provider=SimpleNamespace(complete=boom))
    assert flow(bot, "오늘 점심 뭐먹지") is None


def test_a_new_tag_may_come_with_the_nickname_on_file():
    known = {1: {"lol": "달토끼"}}
    told = reply(item("teach", "lol", "self", "달토끼#KR2"))
    assert read(told, "내 롤 아이디 뒤에꺼 KR2라니까", known).teachings == [Teaching(1, "최욱진", "lol", "달토끼#KR2")]
    assert read(told, "내 롤 아이디 뒤에꺼 바꿔줘", known).teachings == []                         # a tag nobody said
    assert read(told, "내 롤 아이디 뒤에꺼 KR2라니까", {1: {"lol": "별토끼"}}).teachings == []     # a nickname that is neither said nor on file
