"""The list of everyone and their game accounts, as text (no network)."""
import json

from tools.account_list import collect, sections, text


def test_everyone_and_every_game_is_listed_and_private_codes_are_not(tmp_path):
    def put(name, data):
        (tmp_path / name).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    assert "[명단] 0명" in text(*collect(tmp_path))                                 # nothing on file yet
    put("people.json", [{"discord_id": 1, "name": "박가람"}, {"discord_id": 2, "name": "김지우"}])
    put("er_players.json", [{"discord_id": 1, "name": "박가람", "nicknames": ["람쥐", "도토리"]}, {"discord_id": 9, "name": "최하늘", "nicknames": []}])
    put("game_accounts.json", {"2": {"name": "김지우", "accounts": {"riot": "Jiwoo#KR1", "warframe": "Tenno"}, "ids": {"warframe": "a" * 24}}})
    put("steam_friends.json", {"76561190000000001": ["김지우", "지우개"], "76561190000000002": ["동네형"]})
    said = text(*collect(tmp_path))
    assert "[명단] 3명\n김지우\n박가람\n최하늘" in said and "박가람 = 람쥐, 도토리" in said
    assert "김지우 = Jiwoo#KR1" in said and "김지우 = Tenno, (계정 코드 등록됨)" in said and "a" * 24 not in said
    assert "김지우 = 76561190000000001, 별명: 지우개" in said and "동네형 = 76561190000000002" in said
    for game, after in (("[롤]", "[발로란트]"), ("[발로란트]", "[오버워치]")):               # one Riot ID covers both
        part = said[said.index(game):said.index(after)]
        assert "1명 등록됨\n김지우 = Jiwoo#KR1\n(아직 없음: 박가람, 최하늘)" in part


def test_a_game_with_its_own_riot_id_and_friends_written_by_their_given_name(tmp_path):
    def put(name, data):
        (tmp_path / name).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    put("people.json", [{"discord_id": 1, "name": "박가람"}, {"discord_id": 2, "name": "김지우"}, {"discord_id": 3, "name": "이지우"}])
    put("game_accounts.json", {"1": {"name": "박가람", "accounts": {"riot": "Foo#KR1", "valorant": "Bar#KR1"}}, "-7": {"name": "길동", "accounts": {"maple": "도토리"}, "maples": ["불꽃머리"]}})
    put("steam_friends.json", {"76561190000000001": ["가람", "람쥐"], "76561190000000002": ["지우"]})
    games = {label: (rows, missing) for label, rows, missing in sections(*collect(tmp_path))}
    assert games["롤"][0] == [("박가람", "Foo#KR1")] and games["발로란트"][0] == [("박가람", "Bar#KR1")]
    assert games["메이플"] == ([("길동", "도토리, 불꽃머리")], ["김지우", "박가람", "이지우"])                    # somebody the bot was told of later
    assert games["스팀"][0] == [("박가람", "76561190000000001, 별명: 가람, 람쥐"), ("지우", "76561190000000002")]   # which 지우 is anybody's guess
