"""Several MapleStory characters of one person: remembered side by side, and one picked from a numbered list. No network."""
import asyncio
import dataclasses
import json

import pytest

from bot import holdon
from bot.games import maplechar, maplepick, recordmenu as rm, roster
from bot.games.accounts import GameAccounts, Teaching
from tests.stage import GARAM, JIWOO, Stage
from tests.test_recordmenu import Press, texts

NAMES = ("도토리", "불꽃머리", "Acorn12")


def learn(stage, *names, pid=JIWOO, who="김지우"):
    for name in names:
        stage.bot.accounts.learn(Teaching(pid, who, "maple", name))


@pytest.fixture
def stage(tmp_path, monkeypatch):
    return Stage(tmp_path, monkeypatch)


# --- what is remembered ------------------------------------------------------------------------------------------------------
def test_another_character_joins_the_first_and_survives_a_restart(tmp_path):
    store = GameAccounts(tmp_path / "a.json")
    assert [store.learn(Teaching(2, "지우", "maple", n)) for n in ("도토리", "불꽃머리", "불꽃머리", "도토리")] == [True, True, False, False]
    again = GameAccounts(tmp_path / "a.json")
    assert again.characters(2) == ["도토리", "불꽃머리"] and again.accounts(2) == {"maple": "도토리"}
    assert again.every(2) == [("maple", "도토리"), ("maple", "불꽃머리")] and again.characters(7) == []


def test_other_games_still_have_one_account(tmp_path):
    store = GameAccounts(tmp_path / "a.json")
    store.learn(Teaching(2, "지우", "lol", "A#KR1"))
    store.learn(Teaching(2, "지우", "lol", "B#KR1"))
    assert store.every(2) == [("lol", "B#KR1")]


def test_forgetting_one_character_keeps_the_others(tmp_path):
    store = GameAccounts(tmp_path / "a.json")
    for n in NAMES:
        store.learn(Teaching(2, "지우", "maple", n))
    assert store.forget(2, "maple", "불꽃머리") == [("maple", "불꽃머리")] and store.characters(2) == ["도토리", "Acorn12"]
    assert store.forget(2, "maple", "도토리") == [("maple", "도토리")] and store.characters(2) == ["Acorn12"]     # the next one is the main one now
    store.learn(Teaching(2, "지우", "maple", "도토리"))
    assert len(store.forget(2, "maple")) == 2 and store.characters(2) == []


# --- asking for the record ---------------------------------------------------------------------------------------------------
def test_one_character_is_shown_at_once(stage):
    learn(stage, "도토리")
    assert stage.turn("윤수봇 내 메이플 보여줘") == ["maple 도토리"]


def test_several_are_listed_with_numbers_and_the_number_shows_one(stage):
    learn(stage, *NAMES)
    out = stage.turn("윤수봇 내 메이플 전적 보여줘")
    assert len(out) == 1 and out[0].split("\n")[0] in maplepick.ASKS and out[0].split("\n")[1:] == ["1. 도토리", "2. 불꽃머리", "3. Acorn12"]
    assert stage.turn("2") == ["maple 불꽃머리"]
    assert stage.turn("2") == ["잡담"]                              # picked: the question is over


@pytest.mark.parametrize("text, want", [("1번", "도토리"), ("3번 보여줘", "Acorn12"), ("2번꺼 ㄱㄱ", "불꽃머리"), ("두번째", "불꽃머리"), ("불꽃머리", "불꽃머리"),
                                        ("acorn12 보여줘", "Acorn12"), ("윤수봇 1번", "도토리"), ("불꽃머리로 ㄱ", "불꽃머리"),
                                        ("ㅇㅇ 2번", "불꽃머리"), ("3번이요", "Acorn12"), ("2번 캐릭터 보여줘", "불꽃머리"), ("1번 전적 보여줘", "도토리"), ("불꽃머리 전적 보여줘", "불꽃머리")])
def test_every_way_of_picking(stage, text, want):
    learn(stage, *NAMES)
    stage.turn("윤수봇 내 메이플 보여줘")
    assert stage.turn(text) == [f"maple {want}"]


def test_a_number_that_is_not_on_the_list_is_said_and_asked_again(stage):
    learn(stage, "도토리", "불꽃머리")
    stage.turn("윤수봇 내 메이플 보여줘")
    assert stage.turn("5번") == ["1~2번 중에 고르셈"] and stage.turn("2번") == ["maple 불꽃머리"]


def test_other_talk_is_no_pick(stage):
    learn(stage, "도토리", "불꽃머리")
    stage.turn("윤수봇 내 메이플 보여줘")
    assert stage.turn("도토리 먹고싶다") == ["잡담"] and stage.turn("2시에 보자") == ["잡담"]
    assert stage.turn("1", who=GARAM) == ["잡담"]                   # only the one who asked picks


def test_the_question_does_not_wait_forever(stage, monkeypatch):
    learn(stage, "도토리", "불꽃머리")
    stage.turn("윤수봇 내 메이플 보여줘")
    now = maplepick.time.time()
    monkeypatch.setattr(maplepick.time, "time", lambda: now + 1000)
    assert stage.turn("2") == ["잡담"]


def test_a_friends_characters_are_listed_too_and_a_name_in_the_request_needs_no_list(stage):
    learn(stage, "도토리", "불꽃머리", pid=GARAM, who="박가람")
    assert stage.turn("윤수봇 가람이 메이플 보여줘")[0].endswith("1. 도토리\n2. 불꽃머리") and stage.turn("2") == ["maple 불꽃머리"]
    assert stage.turn("윤수봇 가람이 메이플 불꽃머리 보여줘") == ["maple 불꽃머리"]


def test_a_character_called_like_its_owner_is_not_picked_by_saying_whose_it_is(stage):
    learn(stage, "도토리", "가람", pid=GARAM, who="박가람")
    assert "2. 가람" in stage.turn("윤수봇 가람이 메이플 보여줘")[0]


# --- teaching ----------------------------------------------------------------------------------------------------------------
def test_a_second_character_told_in_the_chat_is_kept_beside_the_first(stage, monkeypatch):
    monkeypatch.setattr(stage.bot, "_maple_unseen_note", lambda nick: None)
    stage.turn("윤수봇 내 메이플 닉은 도토리야")
    assert "불꽃머리" in stage.turn("윤수봇 내 메이플 닉은 불꽃머리야")[0]
    assert stage.bot.accounts.characters(JIWOO) == ["도토리", "불꽃머리"]


def test_a_name_the_game_does_not_know_is_replaced_by_the_next_one(stage, monkeypatch):
    monkeypatch.setattr(stage.bot, "_maple_unseen_note", lambda nick: "오타면 다시 알려주셈" if nick == "불꽃머라" else None)
    learn(stage, "도토리")
    stage.turn("윤수봇 내 메이플 닉은 불꽃머라야")
    out = stage.turn("윤수봇 내 메이플 닉은 불꽃머리야")
    assert stage.bot.accounts.characters(JIWOO) == ["도토리", "불꽃머리"] and any("불꽃머라" in m and "잊음" in m for m in out)


def test_a_wrong_character_can_be_taken_back(stage, monkeypatch):
    monkeypatch.setattr(stage.bot, "_maple_unseen_note", lambda nick: None)
    learn(stage, "도토리")
    stage.turn("윤수봇 내 메이플 닉은 불꽃머리야")
    stage.turn("윤수봇 아니야")
    assert stage.bot.accounts.characters(JIWOO) == ["도토리"]


# --- the characters Nexon knows of -------------------------------------------------------------------------------------------
def nexon(champions):
    def get(url, headers=None):
        assert headers == {"x-nxopen-api-key": "K"}
        if "/id?" in url:
            return json.dumps({"ocid": "abc"})
        assert "/user/union-champion?" in url and "ocid=abc" in url
        if champions is None:
            raise RuntimeError("HTTP Error 500")
        return json.dumps({"date": None, "union_champion": champions})
    return get


def test_the_union_champions_are_characters_of_the_same_account():
    maplechar._cache._data.clear()
    champions = [{"champion_name": n, "champion_slot": i} for i, n in enumerate(("도토리", "불꽃머리", "", None))]
    assert maplechar.others("도토리", "K", nexon(champions)) == ["불꽃머리"]
    maplechar._cache._data.clear()
    assert maplechar.others("도토리", "K", nexon(None)) == [] and maplechar.others("도토리", "K", nexon([])) == []


def test_they_are_listed_after_the_ones_told_and_only_with_a_key(stage, monkeypatch):
    monkeypatch.setattr(maplechar, "others", lambda name, key: ["불꽃머리", "도토리"])
    learn(stage, "도토리")
    assert stage.turn("윤수봇 내 메이플 보여줘") == ["maple 도토리"]
    monkeypatch.setattr(stage.bot, "cfg", dataclasses.replace(stage.bot.cfg, nexon_api_key="K"))
    assert stage.turn("윤수봇 내 메이플 보여줘")[0].endswith("1. 도토리\n2. 불꽃머리")
    assert stage.bot.accounts.characters(JIWOO) == ["도토리"]       # looked up every time, not written down


# --- the other places that show or change them ------------------------------------------------------------------------------
def test_the_accounts_told_in_words_name_every_character(stage):
    learn(stage, "도토리", "불꽃머리")
    assert "도토리, 불꽃머리" in stage.turn("윤수봇 내 계정 알려줘")[0]


def test_the_roster_shows_and_takes_several_with_commas(stage):
    who = (JIWOO, "김지우")
    learn(stage, "도토리", "불꽃머리")
    assert roster.on_file(stage.bot, who)["maple"] == "도토리, 불꽃머리"
    assert asyncio.run(roster.save(stage.bot, who, {"maple": "Acorn12,도토리 , 도토리"})) == ""
    assert stage.bot.accounts.characters(JIWOO) == ["Acorn12", "도토리"]
    assert "띄어쓰기 없이" in asyncio.run(roster.save(stage.bot, who, {"maple": "도토리, 불꽃 머리"}))
    assert asyncio.run(roster.save(stage.bot, who, {"lol": "Foo#KR1"})) == "" and stage.bot.accounts.characters(JIWOO) == ["Acorn12", "도토리"]
    assert asyncio.run(roster.save(stage.bot, who, {"maple": ""})) == "" and stage.bot.accounts.characters(JIWOO) == []


def test_the_menu_asks_which_one_and_shows_it(stage, monkeypatch):
    learn(stage, "도토리", "불꽃머리")
    posted = []

    async def send(channel, out):
        posted.append(out)
    monkeypatch.setattr(stage.bot, "_send", send)
    from tests.test_main_games import line

    async def run():
        menu = rm.RecordMenu(stage.bot, (JIWOO, "김지우"), line("전적 보여줘", author="지우", author_id=JIWOO), [], stage.channel)
        press = Press(JIWOO)
        assert "도토리, 불꽃머리" in texts(menu)
        await [c for c in menu.walk_children() if getattr(c, "label", "") == "보기"][-1].callback(press)
        assert any(ask in press.edits[-1] for ask in maplepick.ASKS)
        await next(c for c in menu.walk_children() if getattr(c, "label", "") == "2. 불꽃머리").callback(press)
    asyncio.run(run())
    assert [f.files[0][1] for f in posted] == ["maple 불꽃머리".encode()]


def test_the_menu_can_add_another_character(stage):
    learn(stage, "도토리")
    from tests.test_main_games import line

    async def run():
        menu = rm.RecordMenu(stage.bot, (JIWOO, "김지우"), line("전적 보여줘", author="지우", author_id=JIWOO), [], stage.channel)
        return [o for c in menu.walk_children() for o in getattr(c, "options", [])]
    assert "maple" in [o.value for o in asyncio.run(run()) if "추가" in o.label]


def test_looking_for_them_says_so_when_it_takes_long(stage, monkeypatch):
    monkeypatch.setattr(holdon, "AFTER_S", 0.05)
    monkeypatch.setattr(maplechar, "others", lambda name, key: maplepick.time.sleep(0.15) or ["불꽃머리"])
    monkeypatch.setattr(stage.bot, "cfg", dataclasses.replace(stage.bot.cfg, nexon_api_key="K"))
    learn(stage, "도토리")
    out = stage.turn("윤수봇 내 메이플 보여줘")
    assert out[0] in holdon.WORDS and "2. 불꽃머리" in out[1]


def test_the_menu_shows_the_only_character_at_once_and_goes_back_from_the_list(stage, monkeypatch):
    from tests.test_main_games import line
    posted = []

    async def send(channel, out):
        posted.append(out)
    monkeypatch.setattr(stage.bot, "_send", send)
    learn(stage, "도토리")

    async def run():
        press = Press(JIWOO)
        menu = rm.RecordMenu(stage.bot, (JIWOO, "김지우"), line("전적 보여줘", author="지우", author_id=JIWOO), [], stage.channel)
        await [c for c in menu.walk_children() if getattr(c, "label", "") == "보기"][-1].callback(press)
        assert [f.files[0][1] for f in posted] == ["maple 도토리".encode()]
        learn(stage, "불꽃머리")
        menu = rm.RecordMenu(stage.bot, (JIWOO, "김지우"), line("전적 보여줘", author="지우", author_id=JIWOO), [], stage.channel)
        await [c for c in menu.walk_children() if getattr(c, "label", "") == "보기"][-1].callback(press)
        await next(c for c in menu.walk_children() if getattr(c, "label", "") == "뒤로").callback(press)
        assert "김지우 전적" in press.edits[-1]
    asyncio.run(run())


# --- what may go wrong around it ---------------------------------------------------------------------------------------------
def test_so_and_so_too_lists_the_characters_of_that_one(stage):
    learn(stage, "도토리")
    learn(stage, "불꽃머리", "Acorn12", pid=GARAM, who="박가람")
    stage.turn("윤수봇 내 메이플 보여줘")
    assert stage.turn("가람이도 보여줘")[0].endswith("1. 불꽃머리\n2. Acorn12") and stage.turn("2번") == ["maple Acorn12"]


def test_a_character_named_like_a_person_can_be_picked_by_its_name(stage):
    learn(stage, "도토리", "김치전")                                # (read as somebody new otherwise: a surname and two syllables)
    stage.turn("윤수봇 내 메이플 보여줘")
    assert stage.turn("김치전 보여줘") == ["maple 김치전"] and not stage.bot._guests


def test_the_one_just_told_is_the_one_meant(stage, monkeypatch):
    monkeypatch.setattr(stage.bot, "_maple_unseen_note", lambda nick: None)
    learn(stage, "도토리")
    assert stage.turn("윤수봇 내 메이플 닉은 불꽃머리야 전적 보여줘") == ["maple 불꽃머리", "ㅇㅋ 김지우 메이플 불꽃머리 외웠음"]


def test_another_question_is_answered_and_the_list_still_waits(stage):
    learn(stage, "도토리", "불꽃머리")
    stage.bot.accounts.learn(Teaching(JIWOO, "김지우", "lol", "Jiwoo#KR1"))
    stage.turn("윤수봇 내 메이플 보여줘")
    assert stage.turn("내 롤 보여줘") == ["lol: Jiwoo#KR1 (all)"] and stage.turn("1번") == ["maple 도토리"]


def test_a_no_without_a_name_does_not_wipe_every_character(stage):
    names = list(NAMES)
    assert maplepick.denied(names, "내 메이플 닉은 불꽃머리야", None) == []                 # (a model that takes a new one for a denial)
    assert maplepick.denied(names, "아니야", "불꽃머리") == ["불꽃머리"]                    # the one just told
    assert maplepick.denied(names, "지우 메이플 안함", "불꽃머리") == names
    assert maplepick.denied(["정보"], "내 메이플 닉 그거 아니야", None) == ["정보"] and maplepick.denied(names, "내 메이플 닉 그거 아니야", None) == []


def test_only_a_name_nexon_has_never_heard_of_is_doubted(stage, monkeypatch):
    maplechar._cache._data.clear()

    def get(url, headers=None):
        if "%EC%97%86" in url:                                      # 없는캐릭
            raise RuntimeError("HTTP Error 400: Bad Request")
        return json.dumps({"ocid": "abc"})
    assert maplechar.exists("도토리", "K", get) is True and maplechar.exists("없는캐릭", "K", get) is False
    monkeypatch.setattr(stage.bot, "cfg", dataclasses.replace(stage.bot.cfg, nexon_api_key="K"))
    monkeypatch.setattr(maplechar, "exists", lambda name, key: name == "도토리")
    assert stage.bot._maple_unseen_note("도토리") is None and "오타면" in stage.bot._maple_unseen_note("없는캐릭")


def test_another_one_of_the_list_can_be_had_right_after(stage):
    learn(stage, *NAMES)
    stage.turn("윤수봇 내 메이플 보여줘")
    assert stage.turn("2번") == ["maple 불꽃머리"] and stage.turn("3번도 보여줘") == ["maple Acorn12"] and stage.turn("도토리도") == ["maple 도토리"]
    assert stage.turn("3") == ["잡담"] and stage.turn("나도") == ["잡담"]


def test_a_character_that_is_said_to_be_wrong_is_not_learned_again(stage, monkeypatch):
    monkeypatch.setattr(stage.bot, "_maple_unseen_note", lambda nick: None)
    learn(stage, *NAMES)
    assert stage.turn("윤수봇 내 메이플 닉 불꽃머리 아님") == ["ㅇㅋ 김지우 메이플 불꽃머리 잘못 외운 거 잊음"]
    assert stage.bot.accounts.characters(JIWOO) == ["도토리", "Acorn12"]


def test_the_accounts_can_be_asked_for_right_after_a_record(stage):
    learn(stage, "도토리")
    stage.turn("윤수봇 내 메이플 보여줘")
    assert "메이플 도토리" in stage.turn("내 계정 알려줘")[0]
