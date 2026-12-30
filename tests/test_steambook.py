"""Steam records by name: "가람 스팀 보여줘" without a link, and registering many friends in one message (no network)."""
import json
import urllib.parse

import pytest

import bot.main as main
from bot.games import steam, steambook
from bot.games.steambook import SteamBook, parse_ask, parse_register
from bot.people import People, Person
from tests.stage import server_says
from tests.test_main_games import flow, make_bot

ME, JR, SEA = "76561190000000001", "76561190000000002", "76561190000000003"
L = "https://steamcommunity.com/profiles/"
NICKS = {ME: "Jiwoo", JR: "불꽃머리", SEA: "바다 문어"}


def steam_api(url, headers=None):
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(url).query))
    if "GetFriendList" in url:
        return json.dumps({"friendslist": {"friends": [{"steamid": s} for s in ((JR, SEA) if q["steamid"] == ME else (ME,))]}})
    return json.dumps({"response": {"players": [{"steamid": s, "personaname": NICKS[s]} for s in q["steamids"].split(",")]}})


@pytest.fixture
def bot(tmp_path, monkeypatch):
    b = make_bot(tmp_path)
    b.data.people = People([Person(1, "박가람"), Person(2, "김지우"), Person(3, "우윤수", target=True)])
    object.__setattr__(b.cfg, "steam_api_key", "K")
    monkeypatch.setattr(steam, "_cache", steam.Cache())
    monkeypatch.setattr(steambook.SteamBook.by_nickname, "__defaults__", ((), steam_api))
    monkeypatch.setattr(main.gameprofiles, "show", lambda name, game, acc, key="", **kw: ([f"{name} {game} {acc}"], []))
    return b


@pytest.mark.parametrize("text, who", [
    ("가람 스팀 보여줘", "가람"), ("가람이 스팀 알려줘", "가람이"), ("가람이 스팀 프로필 좀 보여줘", "가람이"), ("바다문어 스팀 플탐 보여줘 ㅋㅋ", "바다문어"),
    ("바다 문어 스팀 조회해줘", "바다 문어"), ("스팀 가람 보여줘", "가람"), ("내 스팀 보여줘", "내"), ("스팀 보여줘", "내"), ("steam 보여줘", "내"),
    ("가람 스팀 ㄱㄱ", "가람"), ("지우 스팀 플레이타임 알려줘", "지우")])
def test_who_is_asked_for(text, who):
    assert parse_ask(text) == who


@pytest.mark.parametrize("text", ["가람 스팀 신작 보여줘", "스팀 하자", "가람이 스팀 접속함", "스팀 조회할 수 있어?", f"가람 스팀 {L}{JR} 보여줘", "가람 스팀 등록해줘",
                                  "가람 롤 보여줘", "스팀 왜 안 알려줘"])
def test_other_talk_about_steam_is_no_request(text):
    assert parse_ask(text) is None


def test_registering_reads_names_and_nicknames_in_the_ways_people_write_them():
    def read(text):
        return [(e.names, e.ref) for e in parse_register(text)]
    assert read(f"일단이건 내껀데(지우,김지우,,찌우,지우개) {L}{ME}/") == [(("내", "지우", "김지우", "찌우", "지우개"), ME)]
    assert read(f"스팀 등록\n가람, 람쥐: {L}{JR}\n문어 {L}{SEA}") == [(("가람", "람쥐"), JR), (("문어",), SEA)]
    assert read("스팀 등록해줘\n가람, 람쥐 = 불꽃머리\n문어: 바다 문어") == [(("가람", "람쥐"), "불꽃머리"), (("문어",), "바다 문어")]
    assert read(f"내 스팀은 {L}{ME}") == [(("내",), ME)]
    for text in (f"가람 스팀 {L}{JR} 보여줘", "가람 스팀 보여줘", "롤 등록\n가람 = 불꽃머리"):
        assert read(text) == [], text


def test_many_friends_are_registered_at_once_and_found_by_any_of_their_names(bot):
    out = flow(bot, f"스팀 등록\n내꺼 (지우, 찌우) {L}{ME}\n가람, 람쥐 = 불꽃머리\n문어 = 바다문어\n아무개 = 없는사람")
    assert "3명" in out.messages[0] and "없는사람" in out.messages[1]
    assert bot.accounts.accounts(1) == {"steam": JR} and bot.accounts.accounts(2) == {"steam": ME}
    for text, ref in (("가람이 스팀 보여줘", JR), ("람쥐 스팀 알려줘", JR), ("박가람 스팀 보여줘", JR), ("찌우 스팀 알려줘", ME), ("내 스팀 보여줘", ME), ("스팀 보여줘", ME),
                      ("문어 스팀 보여줘", SEA)):
        assert flow(bot, text).messages[0].endswith(ref), text


def test_a_steam_nickname_on_a_friends_list_needs_no_registration(bot):
    flow(bot, f"내 스팀은 {L}{ME}")
    assert flow(bot, "바다문어 스팀 보여줘").messages == [f"바다 문어 steam {SEA}"]
    assert flow(bot, "처음보는사람 스팀 보여줘") is None
    bot.accounts.learn(main.Teaching(1, "박가람", "lol", "불꽃머리#KR1"))                  # the same name as in another game
    assert flow(bot, "가람이 스팀 보여줘").messages == [f"박가람 steam {JR}"]


def test_a_friend_whose_profile_is_unknown_is_asked(bot):
    assert flow(bot, "가람이 스팀 보여줘").messages[0] == "<@1> 스팀 닉 뭐임"
    assert flow(bot, "내 스팀 보여줘").messages == ["스팀 닉 뭐임"]


def test_the_register_is_kept_and_a_name_belongs_to_one_profile(tmp_path):
    book = SteamBook(tmp_path / "s.json")
    assert book.register(["가람", "람쥐"], JR) and not book.register(["람쥐"], JR)
    book.register(["람쥐"], SEA)
    again = SteamBook(tmp_path / "s.json")
    assert again.named("람쥐")[0] == SEA and again.named("가람이") == (JR, "가람") and again.named("없음") is None


def test_a_private_friends_list_still_knows_its_owner(monkeypatch):
    monkeypatch.setattr(steam, "_cache", steam.Cache())

    def private(url, headers=None):
        if "GetFriendList" in url:
            raise RuntimeError("HTTP Error 401: Unauthorized")
        return steam_api(url)
    assert steam.circle(ME, "K", private) == {ME: "Jiwoo"}


def test_the_steam_key_stays_out_of_the_log(bot, monkeypatch, caplog):
    monkeypatch.setattr(steam, "_cache", steam.Cache())
    object.__setattr__(bot.cfg, "steam_api_key", "SECRET403")
    monkeypatch.setattr(bot, "real_person", lambda: (1, "윤수"))
    monkeypatch.setattr(bot, "_steam_find", lambda name, person: (ME, name))
    server_says(monkeypatch, lambda url: (500, "down"))
    assert bot._own_steam() is None
    assert "his own Steam profile" in caplog.text and "SECRET403" not in caplog.text
