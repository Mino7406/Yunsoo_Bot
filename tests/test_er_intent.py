import json

import pytest

from bot.er.intent import ErPlayers, detect_er_request

PLAYERS = [
    {"discord_id": 1, "name": "우윤수", "nicknames": ["땝쭁쭁"]},
    {"discord_id": 2, "name": "김성준", "nicknames": ["좝살떡"]},
    {"discord_id": 3, "name": "최욱진", "nicknames": ["아야빵야빵야아야"], "aliases": ["아야"]},
]


def players(extra_people=("김민호", "최재열")):
    return ErPlayers.from_rows(PLAYERS, people_names=list(extra_people), persona_id=1)


def view(text, speaker=2):
    r = detect_er_request(text, speaker, players())
    return None if r is None else r.view


@pytest.mark.parametrize("text, expected", [
    ("이터리 내 전적 어때", "recent"),
    ("이리 전적 보여줘", "recent"),
    ("이터널 리턴 최근 전적", "recent"),
    ("터널턴 방금 판 어땠음", "recent"),
    ("이리 티어 몇임", "season"),
    ("이터널리턴 승률 어때", "season"),
    ("이리 랭크 어디까지 갔냐", "season"),
    ("이리 얼마나 했지", "playtime"),
    ("이리 플탐 얼마임", "playtime"),
    ("이터 몇 시간 했냐", "playtime"),
    ("이리 모스트 뭐임", "characters"),
    ("이리 실험체 뭐 많이 함", "characters"),
    ("이리 듀오 누구랑 많이 함", "duo"),
    ("이터널 리턴 같이 많이 한 사람", "duo"),
])
def test_views(text, expected):
    assert view(text) == expected


@pytest.mark.parametrize("text", [
    "이리 와", "이리 ㄱ?", "이리 한판 ㄱㄱ", "이터널 리턴 재밌냐", "내 전적 어때", "전적 보여줘", "오늘 날씨 어때",
    "이리 와서 밥 먹어", "", "워프레임 전적 어때",
])
def test_no_request_without_game_and_stat_words(text):
    assert detect_er_request(text, 2, players()) is None


def test_target_is_the_speaker_by_default_and_for_i_me():
    r = detect_er_request("이리 내 전적 어때", 2, players())
    assert [p.name for p in r.targets] == ["김성준"] and not r.unresolved
    r = detect_er_request("이터널 리턴 전적 어때", 3, players())
    assert [p.name for p in r.targets] == ["최욱진"]


def test_friend_by_name_nickname_or_alias():
    assert [p.name for p in detect_er_request("이리 성준이 전적", 3, players()).targets] == ["김성준"]
    assert [p.name for p in detect_er_request("이리 좝살떡 티어", 3, players()).targets] == ["김성준"]
    assert [p.name for p in detect_er_request("이리 아야 전적 어때", 2, players()).targets] == ["최욱진"]
    assert [p.name for p in detect_er_request("이리 우윤수 전적", 2, players()).targets] == ["우윤수"]


def test_the_bots_own_name_is_not_the_real_yunsoo():
    r = detect_er_request("하이 윤수 이리 내 전적 어때", 2, players())
    assert [p.name for p in r.targets] == ["김성준"]


def test_two_friends_at_most_two_targets():
    r = detect_er_request("이리 성준이랑 욱진이 전적 비교", 1, players())
    assert sorted(p.name for p in r.targets) == ["김성준", "최욱진"]


def test_unmapped_speaker_or_friend_is_unresolved_not_guessed():
    r = detect_er_request("이리 내 전적 어때", 99, players())          # nobody we know
    assert r.unresolved and r.targets == []
    r = detect_er_request("이리 재열이 전적 어때", 2, players())        # a friend without a nickname
    assert r.unresolved and r.targets == []
    r = detect_er_request("이리 민호 티어 몇임", 2, players())
    assert r.unresolved


def test_from_file(tmp_path):
    f = tmp_path / "er_players.json"
    f.write_text(json.dumps(PLAYERS, ensure_ascii=False), encoding="utf-8")
    p = ErPlayers.load(f, people_names=[])
    assert p.for_discord(2).nicknames == ["좝살떡"]
    assert ErPlayers.load(tmp_path / "missing.json", people_names=[]).for_discord(2) is None


def names(text, speaker=99):
    r = detect_er_request(text, speaker, players())
    return None if r is None else ([p.name for p in r.targets], r.unresolved)


def test_you_means_the_bot_which_is_the_real_yunsoo():
    # "윤수 너 최근 이리 전적 어때": the friend asks about the bot's (우윤수's) stats, whoever is asking
    assert names("윤수 너 최근 이리 전적 어때") == (["우윤수"], False)
    assert names("이리 니 전적 어때") == (["우윤수"], False)
    assert names("이리 네 티어 몇임") == (["우윤수"], False)
    assert names("이리 너 얼마나 했냐") == (["우윤수"], False)
    assert names("이리 니가 모스트 뭐임") == (["우윤수"], False)


def test_a_correction_with_malgo_keeps_only_what_comes_after():
    assert names("내 이리전적말고 우윤수 니 전적말이야") == (["우윤수"], False)
    assert names("이리 내 전적말고 성준이 전적", speaker=3) == (["김성준"], False)
    assert names("이리 내 전적 어때", speaker=3) == (["최욱진"], False)           # without a correction, "내" is the speaker


def test_stats_words_glued_to_the_game_name_still_count():
    assert view("이리전적 어때") == "recent"
    assert view("이터티어 몇임") == "season"
    assert detect_er_request("이리와", 2, players()) is None


def test_without_a_persona_mapping_you_is_unresolved_not_guessed():
    p = ErPlayers.from_rows(PLAYERS[1:], people_names=[], persona_id=None)
    r = detect_er_request("이리 니 전적 어때", 2, p)
    assert r.unresolved and r.targets == []


def test_the_real_yunsoo_asking_about_himself_gets_his_own_stats():
    p = ErPlayers.from_rows([{"discord_id": 339993938679169024, "name": "우윤수", "nicknames": ["땝쭁쭁"]}] + PLAYERS[1:],
                            people_names=[], persona_id=339993938679169024)
    for text in ("내 이리전적 어때", "이리 내 전적 봐줘", "이터리 내 전적 보여줘", "이리 전적 봐줘", "내 이리 티어 몇임",
                 "내 이리 얼마나 했냐", "이리 내 모스트 뭐냐"):
        r = detect_er_request(text, 339993938679169024, p)
        assert [(x.name, x.nicknames[0]) for x in r.targets] == [("우윤수", "땝쭁쭁")] and not r.unresolved, text


def req(text, speaker=99, context_game=False):
    return detect_er_request(text, speaker, players(), context_game=context_game)


def test_a_follow_up_without_the_game_name_works_when_the_chat_was_about_it():
    r = req("어제자 니 전적도 보여줘", context_game=True)
    assert [p.name for p in r.targets] == ["우윤수"] and r.view == "recent" and r.day == "yesterday"
    assert req("어제자 니 전적도 보여줘") is None                      # no game context: just talk
    assert req("내 전적 보여줘") is None


def test_a_players_nickname_is_enough_to_know_it_is_about_the_game():
    r = req("땝쭁쭁 어제 전적")
    assert [p.name for p in r.targets] == ["우윤수"] and r.day == "yesterday"
    assert [p.name for p in req("좝살떡 전적 어때").targets] == ["김성준"]
    assert [p.name for p in req("좝살떡 티어").targets] == ["김성준"]


def test_weak_stat_words_alone_are_not_enough_even_in_a_game_chat():
    assert req("최근 어때", context_game=True) is None
    assert req("성적 어때", context_game=True) is None
    assert req("티어 몇임", context_game=True).view == "season"


def test_which_day_is_asked_for():
    assert req("이리 오늘 전적").day == "today"
    assert req("이리 어제 전적").day == "yesterday"
    assert req("이리 어제자 전적").day == "yesterday"
    assert req("이리 그제 전적").day == "2days"
    assert req("이리 전적").day is None


def test_an_unknown_asker_in_a_follow_up_is_asked_for_a_nickname():
    r = req("어제 내 전적도 보여줘", speaker=777, context_game=True)
    assert r.needs_speaker_nick


# --- whose stats: the one addressed, or whoever the chat was just on, before falling back to the speaker -------------
def req2(text, speaker=99, context_game=True, context_targets=None):
    return detect_er_request(text, speaker, players(), context_game=context_game, context_targets=context_targets)


def test_calling_the_bot_by_name_and_asking_for_stats_is_about_the_one_called():
    # "윤수씨 플탐도 알아봐줘": the stats of 윤수 (the bot's original), not of whoever is asking
    r = req2("윤수씨 플탐도 알아봐줘")
    assert r.view == "playtime" and [p.name for p in r.targets] == ["우윤수"] and not r.unresolved and not r.needs_speaker_nick
    assert [p.name for p in req2("하이 윤수 이리 전적 어때").targets] == ["우윤수"]
    assert [p.name for p in req2("야 윤수봇 이리 티어 몇임", speaker=2).targets] == ["우윤수"]


def test_a_bare_name_of_the_bot_is_about_the_bot_not_the_previous_target():
    sungjun = [p for p in players()._players if p.name == "김성준"]
    for text in ("윤수 이터널리턴 전적 보여줘", "?윤수전적보여달라니까"):
        assert [p.name for p in req2(text, speaker=2, context_targets=sungjun).targets] == ["우윤수"]


def test_an_explicit_self_or_name_still_wins_over_the_one_called():
    assert [p.name for p in req2("윤수씨 내 플탐도 알아봐줘", speaker=2).targets] == ["김성준"]
    assert [p.name for p in req2("윤수씨 욱진이 플탐도 알아봐줘", speaker=2).targets] == ["최욱진"]


def test_a_follow_up_without_a_subject_is_about_whoever_the_chat_was_on():
    sungjun = [p for p in players()._players if p.name == "김성준"]
    r = req2("최근 플탐이나 그런 것도 보여줘", speaker=99, context_targets=sungjun)
    assert [p.name for p in r.targets] == ["김성준"] and r.view == "playtime" and not r.needs_speaker_nick
    r = req2("최근 플탐이나 그런 것도 보여줘", speaker=99)                      # nothing to carry over: it is the speaker (unknown here)
    assert r.needs_speaker_nick
    assert [p.name for p in req2("이리 전적 보여줘", speaker=3, context_targets=sungjun).targets] == ["김성준"]


def test_the_chat_context_never_overrides_what_was_said():
    sungjun = [p for p in players()._players if p.name == "김성준"]
    assert [p.name for p in req2("이리 내 전적 보여줘", speaker=3, context_targets=sungjun).targets] == ["최욱진"]
    assert [p.name for p in req2("이리 욱진이 전적 보여줘", speaker=2, context_targets=sungjun).targets] == ["최욱진"]
    assert [p.name for p in req2("이리 니 전적 보여줘", speaker=2, context_targets=sungjun).targets] == ["우윤수"]


# --- a friend with no nickname on file: ask for it (the answer is saved for THEM, not the asker) -----------------------
def ids_players(path=None):
    rows = [{"discord_id": 1, "name": "우윤수", "nicknames": ["땝쭁쭁"]}, {"discord_id": 2, "name": "김성준", "nicknames": ["좝살떡"]}]
    return ErPlayers.from_rows(rows, people_names=["김민호", "이희건", "최재열", "우윤수", "김성준"], persona_id=1,
                               people_ids={"김민호": 5, "민호": 5, "이희건": 7, "희건": 7, "최재열": 9, "재열": 9})


def test_asking_about_a_friend_without_a_nickname_says_who_to_ask_about():
    r = detect_er_request("희건이 이리전적 다시 보여줄 수 있어?", 5, ids_players())
    assert r.unresolved and r.ask_about == ("이희건", 7) and not r.needs_speaker_nick
    r = detect_er_request("이리 재열이 티어 몇임", 5, ids_players())
    assert r.ask_about == ("최재열", 9)


def test_without_the_ids_it_is_still_just_a_shrug():
    p = ErPlayers.from_rows([], people_names=["이희건"])
    r = detect_er_request("희건이 이리전적 보여줘", 5, p)
    assert r.unresolved and r.ask_about is None


def test_someone_with_a_nickname_is_not_asked_about():
    r = detect_er_request("성준이 이리전적 보여줘", 5, ids_players())
    assert not r.unresolved and r.ask_about is None and [p.name for p in r.targets] == ["김성준"]


@pytest.mark.parametrize("text", [
    "윤수봇 새벽의 사전적 정의 찾아줘", "사전적 의미가 뭐임", "전적으로 동의함", "나도 전적으로 그렇게 생각함", "윤수봇 사전적 정의 알려줘",
])
def test_words_that_merely_contain_jeonjeok_are_not_a_stats_request(text):
    """"사전적" (dictionary-like) and "전적으로" (entirely) are ordinary words, even in a game chat and even when the bot is called."""
    assert detect_er_request(text, 2, players(), context_game=True) is None
    assert detect_er_request(text, 2, players()) is None


def test_the_real_stats_word_still_works_next_to_those_words():
    assert detect_er_request("이리 전적 어때", 2, players()).view == "recent"
    assert detect_er_request("윤수봇 내 전적 보여줘", 2, players(), context_game=True).view == "recent"
    assert detect_er_request("이리전적 보여줘", 2, players()).view == "recent"
    assert detect_er_request("이리 상대 전적 보여줘", 2, players()).view == "recent"
