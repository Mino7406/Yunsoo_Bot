"""A tag told by itself ("내 롤 태그는 #KR2"): it goes behind the nickname that is on file, and nothing is said to be saved that was not."""
import json
from types import SimpleNamespace

import pytest

from bot.games.accounts import Teaching
from bot.games.gameprofiles import ERRORS
from tests.stage import GARAM, JIWOO, Stage


@pytest.fixture
def stage(tmp_path, monkeypatch):
    return Stage(tmp_path, monkeypatch)


def on_file(stage, account, game="lol", who=JIWOO, name="김지우"):
    stage.bot.accounts.learn(Teaching(who, name, game, account))


def model(stage, *items):
    """The model reads every message like this."""
    said = json.dumps({"items": list(items)}, ensure_ascii=False)
    stage.bot.responder._provider = SimpleNamespace(complete=lambda *a, **k: said)


@pytest.mark.parametrize("known", ["달토끼", "달토끼#KR1"])
@pytest.mark.parametrize("text", [
    "내 롤 아이디 해시태그 #KR2 야 수정해줘", "내 롤 태그 #KR2야", "내 롤 태그는 #KR2임", "내 롤 닉 태그 KR2로 바꿔줘", "내 롤 아이디 #KR2로 수정", "롤 태그 #KR2로 변경해줘",
    "내 롤 태그 #KR1 아니고 #KR2임", "내 롤 닉 #KR1 말고 #KR2로 고쳐줘", "내 롤 태그 KR1이 아니라 KR2임", "내 롤 닉 뒤에 #KR2 붙여줘", "내 롤 아이디 이거 #KR2로 수정좀",
    "내 롤 계정 태그 #KR2로 수정해줘", "내 롤 태그 바꿨음 #KR2임", "내 롤 아이디 달토끼 #KR2 야", "내 롤 아이디 달토끼 # KR2 야"])
def test_a_tag_goes_behind_the_nickname_on_file(stage, known, text):
    on_file(stage, known)
    assert stage.turn(text) == ["ㅇㅋ 김지우 롤 달토끼#KR2 외웠음"] and stage.bot.accounts.accounts(JIWOO) == {"lol": "달토끼#KR2"}


def test_it_does_not_hang_on_what_the_model_reads(stage):
    on_file(stage, "달토끼")
    model(stage)                                                        # "nothing about accounts in there": what happened in the chat
    assert stage.turn("내 롤 아이디 해시태그 #KR2 야 수정해줘") == ["ㅇㅋ 김지우 롤 달토끼#KR2 외웠음"]


def test_a_friends_tag_and_the_other_games(stage):
    on_file(stage, "별사탕", who=GARAM, name="박가람")
    on_file(stage, "달토끼#9999", "overwatch")
    on_file(stage, "달토끼", "riot")
    assert stage.turn("가람이 롤 태그는 #KR2임") == ["ㅇㅋ 박가람 롤 별사탕#KR2 외웠음"]
    assert stage.turn("내 옵치 배틀태그 #1234로 고쳐줘") == ["ㅇㅋ 김지우 옵치 달토끼#1234 외웠음"]
    assert stage.turn("내 발로 태그 #KR2로 고쳐줘") == ["ㅇㅋ 김지우 라이엇 달토끼#KR2 외웠음"]      # one Riot ID for both games
    assert stage.bot.accounts.accounts(JIWOO) == {"overwatch": "달토끼#1234", "riot": "달토끼#KR2"}


def test_told_and_asked_for_in_one_message(stage):
    on_file(stage, "달토끼")
    assert stage.turn("내 롤 태그 #KR2로 고치고 전적 보여줘") == ["lol: 달토끼#KR2 (all)", "ㅇㅋ 김지우 롤 달토끼#KR2 외웠음"]


@pytest.mark.parametrize("text", ["#KR2", "#KR2임", "#KR2로 고쳐줘", "태그 KR2임", "태그는 #KR2야"])
def test_after_a_record_the_game_need_not_be_said(tmp_path, monkeypatch, text):
    stage = Stage(tmp_path, monkeypatch, missing=("달토끼",))
    on_file(stage, "달토끼")
    stage.turn("내 롤 전적 보여줘")
    assert stage.turn(text) == ["ㅇㅋ 김지우 롤 달토끼#KR2 외웠음"]


@pytest.mark.parametrize("text", ["내 롤 태그 #KR2 맞음?", "롤 태그 뭐가 좋음", "#우승 가자", "#KR2 이거 뭐임", "내 롤 태그 #KR2 아님", "오늘 #롤스타그램 올림", "롤 #KR2 애들 개못함", "롤 태그 KR2 어떻게 바꿈", "내 롤 태그 왜 #KR2로 바뀜"])
def test_talk_about_tags_changes_nothing(stage, text):
    on_file(stage, "달토끼")
    stage.turn(text)
    assert stage.bot.accounts.accounts(JIWOO) == {"lol": "달토끼"}


def test_a_whole_new_account_is_still_that(stage):
    on_file(stage, "달토끼")
    assert stage.turn("내 롤 닉은 별토끼#KR9야") == ["ㅇㅋ 김지우 롤 별토끼#KR9 외웠음"]


def test_with_no_nickname_on_file_it_is_asked_for(stage):
    said = stage.turn("내 롤 태그는 #KR2임")
    assert len(said) == 1 and "이름#KR2" in said[0] and not stage.bot.accounts.accounts(JIWOO)


def test_the_line_for_a_missing_tag_counts_as_no_such_account():
    from bot.games.gameprofiles import refused
    assert refused([ERRORS["no_tag"]]) and "태그" in ERRORS["no_tag"]
