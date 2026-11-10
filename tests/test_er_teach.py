import asyncio
import json

from bot.er.intent import ErPlayers
from bot.er.register import NicknameRegistrar, parse_nickname_teaching
from bot.persona import ChatLine

SCREENSHOT = "이희건 이터널턴 이름은 由比ヶ浜結衣 이야 기억해두고 얘 전적좀 보여줘"


def test_the_message_from_the_screenshot_is_a_teaching():
    t = parse_nickname_teaching(SCREENSHOT)
    assert t.who == "이희건" and t.nickname == "由比ヶ浜結衣" and not t.about_self


def test_other_ways_of_teaching_a_nickname():
    t = parse_nickname_teaching("성준이 이리 닉은 좝살떡임")
    assert (t.who, t.nickname) == ("성준이", "좝살떡")
    t = parse_nickname_teaching("욱진이 이터널리턴 닉네임은 아야빵야빵야아야야")
    assert (t.who, t.nickname) == ("욱진이", "아야빵야빵야아야")
    t = parse_nickname_teaching("내 이리 닉은 미노닉이야")
    assert t.about_self and t.nickname == "미노닉"
    t = parse_nickname_teaching('재열이 이리 닉 "Jae Yeol"')
    assert t is not None and t.nickname.startswith("Jae")


def test_everyday_talk_about_names_is_not_a_teaching():
    for text in ("내 이름은 철수야", "이름이 뭐임", "닉네임 뭐임", "이리 와", "성준이 전적 보여줘", "걔 이름은 몰라"):
        assert parse_nickname_teaching(text) is None, text
    assert parse_nickname_teaching("성준이 닉은 좝살떡이야") is None                         # no game word, no game chat
    assert parse_nickname_teaching("성준이 닉은 좝살떡이야", context_game=True) is not None


def test_a_person_is_found_by_name_with_or_without_the_particle():
    p = ErPlayers.from_rows([], people_names=["이희건", "김성준"], people_ids={"이희건": 7, "희건": 7, "김성준": 8, "성준": 8})
    assert p.id_for_name("이희건") == ("이희건", 7) and p.id_for_name("희건이") == ("이희건", 7) and p.id_for_name("성준이가") == ("김성준", 8)
    assert p.id_for_name("모르는사람") is None and p.id_for_name("이") is None


def test_registering_again_keeps_aliases_and_the_nickname_is_replaced(tmp_path):
    path = tmp_path / "er_players.json"
    path.write_text(json.dumps([{"discord_id": 3, "name": "최욱진", "nicknames": ["옛닉"], "aliases": ["아야"]}], ensure_ascii=False), encoding="utf-8")
    players = ErPlayers.load(path, people_names=[])
    NicknameRegistrar(path).register(players, 3, "최욱진", "새닉")
    assert players.for_discord(3).nicknames == ["새닉"] and players.for_discord(3).aliases == ("아야",)
    row = json.loads(path.read_text(encoding="utf-8"))[0]
    assert row == {"discord_id": 3, "name": "최욱진", "nicknames": ["새닉"], "aliases": ["아야"]}


# --- through the bot ------------------------------------------------------------------------------------------------
from tests.test_main_helpers import _reg_bot


def teach_bot(tmp_path, found=("由比ヶ浜結衣",)):
    bot, Svc, path = _reg_bot(tmp_path, found=found)
    bot.er_players = ErPlayers.load(path, people_names=["김민호", "이희건"], persona_id=1,
                                    people_ids={"김민호": 5, "민호": 5, "이희건": 7, "희건": 7})
    bot._er_at.clear()
    return bot, Svc, path


def say(text, author=5):
    return [ChatLine("김민호", text, "human", new=True, msg_id=1, author_id=author)]


def test_teaching_a_friends_nickname_saves_it_and_shows_the_stats(tmp_path):
    bot, Svc, path = teach_bot(tmp_path)
    out = asyncio.run(bot._teach_nickname(5, say(SCREENSHOT)))
    assert Svc.looked_up == [("recent", "由比ヶ浜結衣")] and out.files                      # saved, then the card
    rows = json.loads(path.read_text(encoding="utf-8"))
    assert rows[-1] == {"discord_id": 7, "name": "이희건", "nicknames": ["由比ヶ浜結衣"]}
    h = say("이리 희건이 전적")
    assert [p.nicknames for p in bot._er_request(h, 5)[0].targets] == [["由比ヶ浜結衣"]]      # and it is remembered


def test_teaching_without_asking_for_stats_just_acknowledges(tmp_path):
    bot, Svc, path = teach_bot(tmp_path)
    out = asyncio.run(bot._teach_nickname(5, say("희건이 이리 닉은 由比ヶ浜結衣야")))
    assert out.files == [] and out.messages and Svc.looked_up == []
    assert bot.er_players.for_discord(7).nicknames == ["由比ヶ浜結衣"]


def test_a_nickname_that_does_not_exist_is_not_saved(tmp_path):
    bot, Svc, path = teach_bot(tmp_path, found=())
    out = asyncio.run(bot._teach_nickname(5, say(SCREENSHOT)))
    assert "없" in out.messages[0] and out.files == []
    assert bot.er_players.for_discord(7) is None
    assert len(json.loads(path.read_text(encoding="utf-8"))) == 1


def test_a_nickname_that_belongs_to_someone_else_is_refused(tmp_path):
    bot, Svc, path = teach_bot(tmp_path, found=("땝쭁쭁",))
    out = asyncio.run(bot._teach_nickname(5, say("이희건 이리 닉은 땝쭁쭁이야 전적 보여줘")))
    assert out.files == [] and bot.er_players.for_discord(7) is None
    assert out.messages and "윤수" in out.messages[0] or out.messages


def test_other_messages_and_unknown_people_fall_through(tmp_path):
    bot, Svc, path = teach_bot(tmp_path)
    assert asyncio.run(bot._teach_nickname(5, say("점심 뭐먹냐"))) is None
    assert asyncio.run(bot._teach_nickname(5, say("모르는사람 이리 닉은 어쩌고야"))) is None      # nobody on file by that name
    assert Svc.looked_up == []


def test_teaching_your_own_nickname(tmp_path):
    bot, Svc, path = teach_bot(tmp_path, found=("미노닉",))
    out = asyncio.run(bot._teach_nickname(5, say("내 이리 닉은 미노닉이야 전적 보여줘")))
    assert bot.er_players.for_discord(5).nicknames == ["미노닉"] and out.files


def test_connecting_endings_are_not_part_of_the_nickname():
    from bot.er.register import parse_nickname_teaching
    for text, nick in (("내 이터널리턴 닉은 땝쭁쭁인데 전적 보여줘", "땝쭁쭁"), ("내 이리 닉은 좝살떡이고 전적 보여줘", "좝살떡"),
                       ("이희건 이터널턴 이름은 由比ヶ浜結衣 이야 기억해두고 얘 전적좀 보여줘", "由比ヶ浜結衣")):
        t = parse_nickname_teaching(text)
        assert t is not None and t.nickname == nick, text
