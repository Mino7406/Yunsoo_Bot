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
