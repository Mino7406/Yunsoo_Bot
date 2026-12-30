"""Whole turns: a record asked for by name alone, and somebody the bot has not heard of, whose account it asks for and remembers."""
import asyncio

import pytest

import bot.main as main
from bot.games.accounts import GameAccounts, Teaching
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


SELF = ("나", "내", "내꺼", "내거", "내것", "내껀", "내 거", "내 꺼", "내꺼만", "나도", "난", "나는", "내가", "나꺼", "제", "제꺼", "제 거", "저", "저도", "나의", "나의 거", "본인", "본인꺼")


@pytest.mark.parametrize("game, want", [("오버워치", "overwatch: Jiwoo#1234 (all)"), ("롤", "lol: Jiwoo#KR1 (all)"), ("메이플", "maple 지우개"),
                                        ("스팀", "steam 76561190000000002"), ("이리", "er: 찌우 (all)")])
def test_the_one_who_asks_is_meant_however_they_say_it(stage, game, want):
    """Never the real 윤수, who has records in every game too."""
    from bot.er.intent import ErPlayer
    for g, account in (("overwatch", "Jiwoo#1234"), ("lol", "Jiwoo#KR1"), ("maple", "지우개"), ("steam", "76561190000000002")):
        stage.bot.accounts.learn(Teaching(JIWOO, "김지우", g, account))
        stage.bot.accounts.learn(Teaching(REAL, "우윤수", g, account.replace("Jiwoo", "Yunsoo").replace("2", "3").replace("지우개", "연필")))
    stage.bot.registrar.save(stage.bot.er_players, ErPlayer(REAL, "우윤수", ["떠돌이"]))
    stage.bot.er_players._persona_id = REAL
    said = [f"{me} {game} 전적보여줘" for me in SELF] + [f"{game} {me} 보여줘" for me in SELF] + [f"{me} {game} 전적" for me in SELF]
    for text in [*said, f"{game} 전적보여줘", f"{game} 보여줘", f"{game} 전적", f"{game} 전적 ㄱㄱ", f"{game} 전적 좀 줘봐", f"내꺼{game} 보여줘", f"{game} 전적 보여줘 내꺼", f"나 {game} 전적 볼래"]:
        assert stage.turn(f"윤수봇 {text}")[0] == want, text
        stage.bot._er_last.clear()
    assert stage.turn(f"윤수봇 니꺼 {game} 전적 보여줘")[0] != want and stage.turn(f"윤수씨 {game} 전적 보여줘")[0] != want


def test_me_along_with_somebody_else(stage):
    for pid, name in ((JIWOO, "김지우"), (GARAM, "박가람")):
        stage.bot.accounts.learn(Teaching(pid, name, "lol", f"{name}#KR1"))
    mine, theirs = "lol: 김지우#KR1 (all)", "lol: 박가람#KR1 (all)"
    assert stage.turn("윤수봇 나랑 가람이 롤 보여줘")[:2] == [mine, theirs] and stage.turn("윤수봇 내꺼랑 가람이꺼 롤 전적")[:2] == [mine, theirs]
    assert stage.turn("윤수봇 가람이랑 나 롤 보여줘")[:2] == [theirs, mine]
    for text in ("나 가람이 롤 보여줘", "나한테 가람이 롤 보여줘", "가람이 롤 전적", "가람 롤 전적 ㄱㄱ"):                 # to me, of 가람
        assert stage.turn(f"윤수봇 {text}") == [theirs], text


@pytest.mark.parametrize("text", ["나 롤 전적 망함", "내 롤 전적 왜 안 나옴", "내 롤 전적 ㅋㅋㅋ", "내가 롤 보여줄게", "나 롤 볼래", "롤 전적 초기화됨", "나 옵치 전적 봤음", "나도 전적으로 동의함"])
def test_talk_about_records_is_no_request(stage, text):
    for game in ("lol", "overwatch"):
        stage.bot.accounts.learn(Teaching(JIWOO, "김지우", game, "Jiwoo#1234"))
    assert stage.turn("윤수봇 내 이리 전적 보여줘")[0] == "er: 찌우 (all)"                     # the chat was just on Eternal Return: still not about that
    assert stage.turn(f"윤수봇 {text}") == ["잡담"]


@pytest.fixture
def played(stage):
    """Three people with an account in every game: the one asking, a friend and the real 윤수."""
    from bot.er.intent import ErPlayer
    stage.bot.er_service.nicks.add("람쥐")
    for pid, name, nick in ((JIWOO, "김지우", "Jiwoo"), (GARAM, "박가람", "Garam"), (REAL, "우윤수", "Yunsoo")):
        learn(stage, *((pid, name, game, f"{nick}{tag}") for game, tag in (("lol", "#KR1"), ("overwatch", "#1234"), ("maple", ""), ("steam", ""))))
    for pid, name, nick in ((GARAM, "박가람", "떠돌이"), (REAL, "우윤수", "람쥐")):
        stage.bot.registrar.save(stage.bot.er_players, ErPlayer(pid, name, [nick]))
    stage.bot.er_players._persona_id = REAL
    return stage


def after(stage, first, text):
    """What `text` gets when `first` was the last record shown."""
    stage.session.end()
    for kept in (stage.bot._last_record, stage.bot._acct_pending, stage.bot._acct_asked, stage.bot.registrar._pending):
        kept.clear()
    stage.turn(first)
    return stage.turn(text)


@pytest.mark.parametrize("first, want", [
    ("메이플", "maple {}"), ("스팀", "steam {}"), ("롤", "lol: {}#KR1 (all)"), ("롤 솔랭", "lol: {}#KR1 (solo)"), ("옵치 빠대", "overwatch: {}#1234 (quick)"),
    ("이리", "er: {} (all)"), ("이리 모스트", "er: {} (chars)"), ("이리 코발트", "er: {} (cobalt)")])
def test_after_a_record_the_name_alone_gets_the_same_page_of_somebody_else(played, first, want):
    er = first.startswith("이리")
    for whose, nick in ((("가람이 것도 보여줘", "가람이꺼도", "가람이는?", "박가람 거 보여줘", "가람이도 보여줘", "가람 것도", "그럼 가람이는?", "가람이 전적도 보여줘",
                          "윤수봇 가람이 것도 보여줘", "가람이 것도 ㄱㄱ"), "떠돌이" if er else "Garam"),
                        (("내꺼도 보여줘", "내 것도", "나는?"), "찌우" if er else "Jiwoo"),
                        (("윤수 것도 보여줘", "윤수씨 것도", "니꺼는?", "우윤수 것도 보여줘"), "람쥐" if er else "Yunsoo")):
        for text in whose:
            assert after(played, f"윤수봇 내 {first} 보여줘", text)[0] == want.format(nick), text


def test_one_after_another_and_another_page(played):
    assert after(played, "윤수봇 내 메이플 보여줘", "가람이 것도 보여줘") == ["maple Garam"] and played.turn("윤수씨 것도") == ["maple Yunsoo"]
    assert played.turn("내 롤 보여줘") == ["lol: Jiwoo#KR1 (all)"] and played.turn("가람이 것도 보여줘") == ["lol: Garam#KR1 (all)"]
    assert played.turn("가람이 자랭도 보여줘") == ["lol: Garam#KR1 (flex)"] and played.turn("내꺼도") == ["lol: Jiwoo#KR1 (flex)"]
    assert after(played, "윤수봇 내 롤 보여줘", "길동이 것도 보여줘")[0] == UNKNOWN.format("길동", "롤")                 # asked for, and then:
    assert played.turn("Gildong#KR1")[0] == "lol: Gildong#KR1 (all)" and played.turn("가람이는?") == ["lol: Garam#KR1 (all)"]
    assert after(played, "윤수봇 내 메이플 보여줘", "길동이 것도 보여줘")[0] == UNKNOWN.format("길동", "메이플")


@pytest.mark.parametrize("text", ["나도", "너도", "장비도 보여줘", "이것도 보여줘", "다른 것도 보여줘", "그거 보여줘", "가람이는 ㅋㅋㅋ", "가람이 못생김", "가람이는 뭐함",
                                  "가람이 것도 쎄던데", "사진도 보여줘", "가람이한테 보여줘", "가람이 개쎔", "가람이 것도 안 보여줘?"])
def test_other_talk_after_a_record_is_still_talk(played, text):
    assert after(played, "윤수봇 내 메이플 보여줘", text) == ["잡담"]


def test_only_right_after_a_record(played, monkeypatch):
    assert played.turn("윤수봇 가람이 것도 보여줘") == ["잡담"]                                  # none was shown yet
    assert after(played, "윤수봇 내 메이플 보여줘", "가람이 전적 보여줘") == ["[메뉴]"]          # all of them are asked for
    now = main.time.time()
    monkeypatch.setattr(main.time, "time", lambda: now + 300)
    assert played.turn("가람이는?") == ["잡담"] and played.turn("가람이 것도 보여줘") == ["maple Garam"]
    monkeypatch.setattr(main.time, "time", lambda: now + 1200)
    assert played.turn("가람이 것도 보여줘") == ["잡담"]


def test_every_page_with_a_button_can_be_followed_up():
    from bot.games import asking, recordtabs
    for game, (_, rows) in recordtabs.TABS.items():
        for key in [key for row in rows for key, *_ in row if key != "all"]:
            assert (game, key) in asking._SAID_TAB, (game, key)


@pytest.mark.parametrize("text", ["윤수 프로필도 보여줘", "윤수 프로필 보여줘", "윤수 전적도 보여줘", "윤수 정보도 띄워줘", "우윤수 프로필도 보여줘", "윤수 프로필은?"])
def test_his_profile_after_a_record_is_his_and_not_a_call(played, text):
    assert after(played, "윤수봇 가람이 스팀 보여줘", text) == ["steam Yunsoo"]


def test_it_is_shown_even_when_nobody_spoke_to_the_bot_and_more_was_said_around_it(played, monkeypatch):
    from bot.engage import should_answer
    monkeypatch.setattr(main, "should_answer", lambda history, rng, p=0: should_answer(history, rng, 0))
    played.turn("윤수봇 가람이 스팀 보여줘", who=JIWOO)
    played.channel.sent.clear()
    for text in ("꺼드럭보소", "윤수 프로필도 보여줘", "대답."):
        played.session.on_human_message(played.channel.say(GARAM, "가람", text), invoked=True, direct=False)
    asyncio.run(played.bot._step(5, played.session))
    assert [kw["file"].fp.read().decode() for _, kw in played.channel.sent] == ["steam Yunsoo"]


def test_calling_the_bot_by_name_is_still_a_call(played):
    assert after(played, "윤수봇 가람이 스팀 보여줘", "윤수야 프로필도 보여줘") == ["잡담"]
    assert played.turn("윤수 프로필 사진 바꿨네") == ["잡담"]


@pytest.mark.parametrize("say", [
    "{}도 보여줘", "{}도 전적 보여줘", "{}도 프로필 보여줘", "{}도 정보 보여줘", "{}도 기록 좀 보여줘", "{}도 보여줄래?", "{}도 보여주셈", "{}도 검색해줘", "{}도 전적 검색해줘", "{}도 해줘", "{}도 해주셈",
    "{}도 찾아줘", "{}도 알려줘", "{}도 띄워줘", "{}도 보자", "{}도 ㄱㄱ", "{} 프로필도 보여줘", "{} 전적도 보여줘", "{} 정보도", "그럼 {}도 전적 보여줘", "윤수봇 {}도 전적 보여줘", "{}도 전적 보여줘 ㅋㅋ"])
@pytest.mark.parametrize("first, want", [("메이플", "maple {}"), ("스팀", "steam {}"), ("롤 솔랭", "lol: {}#KR1 (solo)"), ("이리", "er: {} (all)")])
def test_so_and_so_too_however_it_is_asked(played, first, want, say):
    for who, nick, er in (("가람이", "Garam", "떠돌이"), ("윤수", "Yunsoo", "람쥐"), ("윤수씨", "Yunsoo", "람쥐"), ("나", "Jiwoo", "찌우")):
        shown = after(played, f"윤수봇 {'가람이' if who == '나' else '내'} {first} 보여줘", say.format(who))
        assert shown[:1] == [want.format(er if first == "이리" else nick)], say.format(who)


@pytest.mark.parametrize("first, text, want", [
    ("메이플", "가람이도 장비 보여줘", "maple Garam"), ("메이플", "가람이 장비도 보여줘", "maple Garam"), ("메이플", "가람이도 스펙 보여줘", "maple Garam"),
    ("스팀", "가람이도 게임 보여줘", "steam Garam"), ("스팀", "가람이도 플레이 시간 보여줘", "steam Garam"), ("스팀", "가람이도 플탐 보여줘", "steam Garam"),
    ("롤", "가람이도 모스트 보여줘", "lol: Garam#KR1 (all)"), ("롤", "가람이도 솔랭 전적 보여줘", "lol: Garam#KR1 (solo)"), ("옵치 빠대", "가람이도 영웅 보여줘", "overwatch: Garam#1234 (quick)"),
    ("이리", "가람이도 게임 시간 보여줘", "er: 떠돌이 (time)"), ("메이플", "가람이도 롤 전적 보여줘", "lol: Garam#KR1 (all)")])
def test_so_and_so_too_with_what_is_on_the_card(played, first, text, want):
    assert after(played, f"윤수봇 내 {first} 보여줘", text) == [want]


def test_somebody_new_too_is_asked_for_and_a_thing_too_is_not_somebody(played):
    assert after(played, "윤수봇 내 메이플 보여줘", "길동이도 전적 보여줘")[0] == UNKNOWN.format("길동", "메이플")
    for text in ("오늘도 전적 보여줘", "이것도 전적 보여줘", "사진도 해줘", "장비도 보여줘", "가람이도 해봐", "가람이도 게임함", "가람이도 전적 쎄던데"):
        assert after(played, "윤수봇 내 메이플 보여줘", text) == ["잡담"], text


def test_so_and_so_too_without_a_record_before_it_opens_the_menu(played):
    assert played.turn("윤수봇 가람이도 전적 보여줘") == ["[메뉴]"]


@pytest.mark.parametrize("text, want", [
    ("가람이랑 윤수도 보여줘", ["Garam", "Yunsoo"]), ("가람이랑 윤수씨 메이플 보여줘", ["Garam", "Yunsoo"]), ("나랑 가람이도 보여줘", ["Jiwoo", "Garam"]), ("윤수씨 메이플 보여줘", ["Yunsoo"])])
def test_the_real_one_and_somebody_else_are_both_shown(played, text, want):
    after(played, "윤수봇 내 메이플 보여줘", text)
    assert [kw["file"].fp.getvalue().decode() for _, kw in played.channel.sent if "file" in kw] == [f"maple {nick}" for nick in want]
