"""Whole turns: a record asked for by name alone, and somebody the bot has not heard of, whose account it asks for and remembers."""
import pytest

import bot.main as main
from bot.games.accounts import GameAccounts
from bot.games.gameprofiles import ERRORS
from tests.stage import GARAM, JIWOO, REAL, Stage

UNKNOWN = "{} {} 닉은 아직 모름. 알려주면 외워둠"
PEOPLE = ("길동이", "길동", "홍길동", "고길동", "최하늘")


@pytest.fixture
def stage(tmp_path, monkeypatch):
    return Stage(tmp_path, monkeypatch, people=PEOPLE, missing=("없는닉#KR1", "없는닉#KR2", "홍길동"))


def learn(stage, *rows):
    for row in rows:
        stage.bot.accounts.learn(main.Teaching(*row))


def accounts(stage):
    return {name: stage.bot.accounts.accounts(pid) for pid, name in stage.bot.accounts.people() if stage.bot.accounts.accounts(pid)}


def test_a_name_and_a_game_are_enough_whatever_hangs_behind_the_name(stage):
    learn(stage, (GARAM, "박가람", "overwatch", "Garam#31234"))
    for name in ("가람", "가람이", "박가람", "가람씨", "가람 씨", "가람님", "가람이형", "가람이 형", "가람이꺼", "가람이네"):
        assert stage.turn(f"{name} 오버워치 보여줘")[0] == "overwatch: Garam#31234 (all)", name
    assert stage.turn("가람이 옵치 빠대 보여줘")[0] == "overwatch: Garam#31234 (quick)"
    assert stage.turn("가람이 오버워치 하자") == ["잡담"] == stage.turn("가람이 오버워치 하는거 보여줘")


def test_one_riot_id_shows_the_game_that_was_named(stage):
    learn(stage, (JIWOO, "김지우", "riot", "Jiwoo#KR1"))
    assert stage.turn("롤 보여줘")[0] == "lol: Jiwoo#KR1 (all)" and stage.turn("내 발로 데스매치 보여줘")[0] == "valorant: Jiwoo#KR1 (dm)"
    assert stage.turn("Foo Bar#KR1 롤 보여줘")[0] == "lol: Foo Bar#KR1 (all)" and accounts(stage) == {"김지우": {"riot": "Jiwoo#KR1"}}


def test_somebody_new_is_asked_about_and_kept(stage, tmp_path):
    assert stage.turn("길동이 롤 알려줘")[0] == UNKNOWN.format("길동", "롤")
    said = stage.turn("아 그거 Gildong Hong#KR1 이야 ㅋㅋ")
    assert said[0] == "lol: Gildong Hong#KR1 (all)" and said[1] in ("ㅇㅋ 외웠음", "알겠음 외움")
    assert stage.turn("길동씨 롤 솔랭 보여줘")[0] == "lol: Gildong Hong#KR1 (solo)"
    assert stage.turn("홍길동 롤 보여줘", who=GARAM)[0] == "lol: Gildong Hong#KR1 (all)"          # the same one, by the whole name
    assert [n for _, n in GameAccounts(tmp_path / "accounts.json").people()] == ["길동"]             # on file: still known after a restart
    assert stage.turn("길동이 옵치 보여줘")[0] == UNKNOWN.format("길동", "옵치")


def test_two_people_may_share_a_given_name(stage):
    stage.turn("홍길동 롤 보여줘"), stage.turn("Hong#KR1")
    assert stage.turn("고길동 롤 보여줘")[0] == UNKNOWN.format("고길동", "롤")
    stage.turn("Go#KR1")
    assert accounts(stage) == {"홍길동": {"lol": "Hong#KR1"}, "고길동": {"lol": "Go#KR1"}}


def test_an_account_that_does_not_exist_is_not_kept(stage):
    stage.turn("길동이 롤 보여줘")
    assert stage.turn("없는닉#KR1") == [ERRORS["not_found"], "다시 말해보셈"] and not accounts(stage)
    assert stage.turn("Gildong#KR1")[0] == "lol: Gildong#KR1 (all)" and accounts(stage) == {"길동": {"lol": "Gildong#KR1"}}
    stage.turn("최하늘 롤 보여줘"), stage.turn("없는닉#KR1")
    assert stage.turn("없는닉#KR2")[1] == "정확히 알면 그때 다시 알려주셈" and stage.turn("Go#KR1") == ["잡담"]      # twice wrong: that is it


def test_talk_in_between_is_no_answer(stage):
    stage.turn("길동이 롤 보여줘")
    for text in ("몰라", "점심 뭐먹지", "ㅋㅋㅋ", "도토리"):
        assert stage.turn(text) == ["잡담"], text
    assert stage.turn("내 롤 닉은 Jiwoo#KR1") == ["ㅇㅋ 김지우 롤 Jiwoo#KR1 외웠음"]                    # their own, not the one asked for
    assert stage.turn("Gildong#KR1")[0] == "lol: Gildong#KR1 (all)"
    assert accounts(stage) == {"김지우": {"lol": "Jiwoo#KR1"}, "길동": {"lol": "Gildong#KR1"}}


def test_a_new_name_can_be_told_outright(stage):
    assert stage.turn("길동이 형 롤 닉은 Gildong#KR1") == ["ㅇㅋ 길동 롤 Gildong#KR1 외웠음"]
    assert stage.turn("길동이 롤 보여줘")[0] == "lol: Gildong#KR1 (all)"
    assert stage.turn("길동이 이리 닉은 떠돌이") == ["이리 닉 외움"] and stage.turn("길동이 이리 보여줘")[0] == "er: 떠돌이 (all)"


def test_a_friend_is_asked_himself_but_the_one_asking_may_answer_too(stage):
    assert stage.turn("가람이 발로 보여줘")[0] == "<@1> 발로란트 닉 뭐임"
    assert stage.turn("Garam#KR1")[0] == "valorant: Garam#KR1 (all)" and accounts(stage) == {"박가람": {"valorant": "Garam#KR1"}}
    assert stage.turn("가람이 메이플 보여줘")[0] == "<@1> 메이플 닉 뭐임"
    assert stage.turn("불꽃머리", who=GARAM) == ["잡담"] and stage.turn("내 메이플 닉은 불꽃머리", who=GARAM)[0] == "maple 불꽃머리"


def test_other_words_beside_a_game_are_nobody(tmp_path, monkeypatch):
    stage = Stage(tmp_path, monkeypatch)                                                          # (here the model calls nothing a person)
    for text in ("케일 롤 보여줘", "롤 신작 보여줘", "오늘 롤 보여줘", "고양이 롤 보여줘", "롤 패치 보여줘"):
        assert stage.turn(text) in (["잡담"], []) and not stage.bot._guests, text
    assert stage.turn("길동씨 롤 보여줘")[0] == UNKNOWN.format("길동", "롤")                             # only a person is called 씨


def test_a_maplestory_name_is_looked_up_before_it_is_somebody(stage):
    assert stage.turn("도토리 메이플 보여줘")[0] == "maple 도토리"
    assert stage.turn("홍길동 메이플 보여줘") == [UNKNOWN.format("홍길동", "메이플")]                     # no character of that name
    assert stage.turn("불꽃머리야")[0] == "maple 불꽃머리" and stage.turn("길동이 메이플 보여줘")[0] == "maple 불꽃머리"


def test_eternal_return_for_a_stranger_a_player_and_a_mode(tmp_path, monkeypatch):
    stage = Stage(tmp_path, monkeypatch, people=("길동이",), er_nicks=("찌우", "람쥐", "떠돌이"))
    assert stage.turn("이리 보여줘") == ["잡담"] and stage.turn("내 이리 보여줘")[0] == "er: 찌우 (all)"      # (이리 alone is also "over here")
    assert stage.turn("이터리 보여줘")[0] == "er: 찌우 (all)" and stage.turn("이리 코발트 전적 보여줘")[0] == "er: 찌우 (cobalt)"
    assert stage.turn("람쥐 이리 전적 보여줘")[0] == "er: 람쥐 (all)" and stage.bot.er_players.owner_of("람쥐") is None      # a nickname, nobody's
    assert stage.turn("길동이 이리 보여줘") == ["길동 이리 닉 뭐임"] and stage.turn("떠돌이")[0] == "er: 떠돌이 (all)"
    assert stage.turn("길동이 이리 일반 전적 보여줘")[0] == "er: 떠돌이 (normal)"


def test_the_real_one_and_the_bot(stage):
    learn(stage, (REAL, "우윤수", "lol", "Yunsoo#KR1"), (JIWOO, "김지우", "lol", "Jiwoo#KR1"))
    for text in ("윤수씨 롤 보여줘", "니 롤 보여줘", "우윤수 롤 보여줘", "하이 윤수 윤수꺼 롤 보여줘"):
        assert stage.turn(text)[0] == "lol: Yunsoo#KR1 (all)", text
    for text in ("하이 윤수 롤 보여줘", "윤수야 롤 보여줘", "윤수봇 롤 보여줘"):
        assert stage.turn(text)[0] == "lol: Jiwoo#KR1 (all)", text


def test_with_records_switched_off_nobody_is_asked_anything(stage):
    stage.bot.data.settings["stats_enabled"] = False
    stage.turn("길동이 롤 보여줘")
    assert not stage.bot._guests and not stage.bot._acct_pending
