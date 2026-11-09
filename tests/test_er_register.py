import json

from bot.er.intent import ErPlayers, detect_er_request
from bot.er.register import NicknameRegistrar, is_denial, parse_nickname_answer


def test_nickname_candidates_from_a_short_answer():
    assert parse_nickname_answer("좝살떡") == ["좝살떡"]
    assert parse_nickname_answer("내 닉은 좝살떡임") == ["좝살떡"]
    assert parse_nickname_answer("닉네임: 땝쭁쭁") == ["땝쭁쭁"]
    assert parse_nickname_answer('"아야빵야빵야아야"') == ["아야빵야빵야아야"]
    assert parse_nickname_answer("아야빵야빵야아야이야")[0] == "아야빵야빵야아야이야"       # the whole thing is tried first
    assert "아야빵야빵야아야" in parse_nickname_answer("아야빵야빵야아야이야")             # then without the ending
    assert parse_nickname_answer("내 닉은 좝살떡이고 점심은 라면 먹을거임 ㅋㅋ 그리고 내일은 뭐함") == []   # a sentence, not a name
    assert parse_nickname_answer("") == [] and parse_nickname_answer("   ") == []


def test_not_playing_is_recognised():
    for text in ("나 사실 이리 안함", "이리 안해", "안 함", "나 그거 안하는데", "계정 없는데", "해본 적 없음", "몰라 안함ㅋㅋ"):
        assert is_denial(text), text
    for text in ("좝살떡", "내 닉은 좝살떡임", "ㅋㅋ 이거임 땝쭁쭁", "점심 뭐 먹지"):
        assert not is_denial(text), text


def test_pending_questions_expire_and_are_per_person_per_channel():
    now = [0.0]
    r = NicknameRegistrar(path=None, clock=lambda: now[0], ttl_s=180)
    r.ask(1, 7, "recent")
    assert r.pending(1, 7).view == "recent" and r.pending(1, 8) is None and r.pending(2, 7) is None
    now[0] = 181.0
    assert r.pending(1, 7) is None                         # nobody answered in time
    r.ask(1, 7, "season")
    r.drop(1, 7)
    assert r.pending(1, 7) is None


def test_attempts_are_counted():
    r = NicknameRegistrar(path=None, clock=lambda: 0.0)
    r.ask(1, 7, "recent")
    assert r.failed_attempt(1, 7) == 1 and r.failed_attempt(1, 7) == 2


def test_register_writes_the_file_and_teaches_the_live_player_list(tmp_path):
    path = tmp_path / "er_players.json"
    path.write_text(json.dumps([{"discord_id": 1, "name": "우윤수", "nicknames": ["땝쭁쭁"]}], ensure_ascii=False), encoding="utf-8")
    players = ErPlayers.load(path, people_names=["김민호"], persona_id=1)
    r = NicknameRegistrar(path=path, clock=lambda: 0.0)
    assert detect_er_request("이리 내 전적 어때", 5, players).needs_speaker_nick       # nobody on file yet
    me = r.register(players, 5, "김민호", "미노닉")
    assert me.nicknames == ["미노닉"] and players.for_discord(5) is me
    assert [p.name for p in detect_er_request("이리 내 전적 어때", 5, players).targets] == ["김민호"]
    assert [p.name for p in detect_er_request("이리 민호 전적 어때", 1, players).targets] == ["김민호"]
    rows = json.loads(path.read_text(encoding="utf-8"))
    assert rows[-1] == {"discord_id": 5, "name": "김민호", "nicknames": ["미노닉"]} and len(rows) == 2
    r.register(players, 5, "김민호", "새닉")                                              # a second registration replaces
    assert [row["nicknames"] for row in json.loads(path.read_text(encoding="utf-8")) if row["discord_id"] == 5] == [["새닉"]]


def test_only_a_missing_own_nickname_triggers_the_question():
    players = ErPlayers.from_rows([{"discord_id": 1, "name": "우윤수", "nicknames": ["땝쭁쭁"]}], people_names=["김민호", "최재열"], persona_id=1)
    assert detect_er_request("이리 내 전적 어때", 5, players).needs_speaker_nick
    other = detect_er_request("이리 재열이 전적 어때", 5, players)          # someone else's missing nickname: just a shrug
    assert other.unresolved and not other.needs_speaker_nick
    assert not detect_er_request("이리 니 전적 어때", 5, players).unresolved   # "you" = the persona, always known
