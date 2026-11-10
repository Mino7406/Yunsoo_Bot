"""Warframe's own numbers by account code: the profile JSON, the fetch with every way it can fail, the questions that ask
for it, and main.py's flow (code taught or asked for, then the numbers). No network."""
import json

import pytest

import bot.main as main
from bot.er.news import NewsError
from bot.games import wfprofile
from bot.games.accounts import GameAccounts, detect_wf_code, detect_wf_stats
from bot.games.common import Cache
from tests.test_main_games import flow, make_bot

CODE = "5f3a9c0b1d2e4f6a7b8c9d0e"
CODE2 = "0123456789abcdef01234567"
SPEAKER, ROSTER, NAMES = (2, "김민호"), {"김민호": 2, "민호": 2, "종률": 1, "이종률": 1}, {1: "이종률", 2: "김민호"}

DATA = {
    "Results": [{"AccountId": {"$oid": CODE}, "DisplayName": "_Groovy", "PlayerLevel": 30, "GuildName": "감비아",
                 "Created": {"$date": {"$numberLong": "1462464026233"}}}],
    "Stats": {"MissionsCompleted": 12345, "TimePlayedSec": 6076 * 3600 + 10, "Deaths": 99, "Weapons": [
        {"type": "/Lotus/Weapons/Tenno/Rifle/Soma", "equipTime": 7200, "kills": 5000, "xp": 1},
        {"type": "/Lotus/Weapons/Tenno/Melee/BoltoRifle", "equipTime": 90000, "kills": 123456, "xp": 2},
        {"type": "/Lotus/Weapons/Tenno/Pistol/Lato", "equipTime": 45, "kills": 0, "xp": 3},
        {"nope": 1}]},
}


@pytest.fixture(autouse=True)
def fresh_cache(monkeypatch):
    monkeypatch.setattr(wfprofile, "_cache", Cache())
    monkeypatch.setattr(wfprofile, "_misses", {})
    monkeypatch.setattr(wfprofile, "_host_for", {})


def getter(table):
    def get(url):
        for part, val in table.items():
            if part in url:
                if isinstance(val, Exception):
                    raise val
                return val
        raise NewsError(f"{url}: HTTP Error 404")
    return get


def test_parse_profile_reads_the_numbers():
    p = wfprofile.parse_profile(DATA)
    assert (p.name, p.mastery, p.created, p.missions, p.guild) == ("_Groovy", 30, "2016-05-05", 12345, "감비아")
    assert [w.unique.rsplit("/", 1)[-1] for w in p.weapons] == ["BoltoRifle", "Soma", "Lato"]   # most used first, junk row dropped


def test_parse_profile_survives_missing_and_wrong_fields():
    p = wfprofile.parse_profile({"Results": [{"DisplayName": 5}], "Stats": {"Weapons": "x", "MissionsCompleted": "many"}})
    assert p.mastery is None and p.missions is None and p.weapons == []
    assert wfprofile.summary_lines(p) == ["5"]
    for bad in (None, [], {}, {"Results": []}, {"Results": ["x"]}):
        with pytest.raises(wfprofile.ProfileError):
            wfprofile.parse_profile(bad)


def test_summary_and_weapon_lines():
    p = wfprofile.parse_profile(DATA)
    names = {"/Lotus/Weapons/Tenno/Rifle/Soma": "소마"}.get
    name_of = lambda u: names(u) or wfprofile.fallback_name(u)
    lines = wfprofile.summary_lines(p, name_of)
    assert lines[0] == "_Groovy 마스터리 30"
    assert "플레이 시간 약 6076시간" in lines[1] and "미션 클리어 12,345번" in lines[1]
    assert lines[2] == "가입 2016-05-05, 클랜 감비아" and lines[3].startswith("제일 많이 쓴 무기: Bolto Rifle 25시간(킬 123,456), 소마 2시간")
    w = wfprofile.weapon_lines(p, name_of)
    assert w[0].startswith("_Groovy 무기 사용") and w[1].startswith("1. Bolto Rifle 25시간") and w[3] == "3. Lato 45초"
    assert wfprofile.weapon_lines(wfprofile.Profile(name="a")) == ["a 무기 기록이 비어 있음"]


def test_fetch_every_way_to_fail_and_to_succeed():
    ok = json.dumps(DATA)
    assert wfprofile.fetch(CODE.upper(), "warframe_pc", getter({CODE: ok})).mastery == 30
    for bad in ("", "abc", "g" * 24, CODE + "0", None):
        with pytest.raises(wfprofile.ProfileError) as e:
            wfprofile.fetch(bad)
        assert e.value.kind == "bad_id"
    with pytest.raises(wfprofile.ProfileError) as e:
        wfprofile.fetch("b" * 24, "warframe_pc", getter({}))                                   # 404 everywhere
    assert e.value.kind == "not_found"
    with pytest.raises(wfprofile.ProfileError) as e:
        wfprofile.fetch("c" * 24, "warframe_pc", getter({"c" * 24: NewsError("timed out")}))   # the server did not answer
    assert e.value.kind == "unavailable"
    for i, body in enumerate(("", "<html>no</html>", "{not json", "[]", "{}")):
        code = f"{i}" * 24
        with pytest.raises(wfprofile.ProfileError) as e:
            wfprofile.fetch(code, "warframe_pc", getter({code: body}))
        assert e.value.kind in ("not_found", "unavailable")
    assert all(wfprofile.error_line(wfprofile.ProfileError(k)) for k in ("bad_id", "not_found", "unavailable", "weird"))


def test_fetch_hosts_per_platform_and_the_host_that_worked_is_remembered():
    ok = json.dumps(DATA)
    seen = []

    def get(url):
        seen.append(url.split("/")[2])
        if "api-and" in url:
            return ok
        raise NewsError("HTTP Error 404")
    code = "a" * 24
    assert wfprofile.fetch(code, "warframe_mobile", get).name == "_Groovy"
    assert seen == ["api-mob.warframe.com", "api-and.warframe.com"]          # iOS first, then Android
    seen.clear()
    wfprofile._cache = Cache()
    assert wfprofile.fetch(code, "warframe", get).name == "_Groovy" and seen == ["api-and.warframe.com"]   # remembered: no wasted requests
    seen.clear()
    wfprofile.fetch("d" * 24, "warframe_pc", lambda url: (seen.append(url), ok)[1])
    assert seen == [f"https://api.warframe.com/cdn/getProfileViewingData.php?playerId={'d' * 24}"]


def test_a_failed_code_is_not_asked_again_and_rate_limits_stop_at_once():
    seen = []

    def get(url):
        seen.append(url)
        raise NewsError("HTTP Error 404: Not Found")
    for _ in range(3):
        with pytest.raises(wfprofile.ProfileError) as e:
            wfprofile.fetch("e" * 24, "warframe", get)
        assert e.value.kind == "not_found"
    assert len(seen) == 3                                                       # once per host, only on the first try
    seen.clear()

    def limited(url):
        seen.append(url)
        raise NewsError("HTTP Error 429: Too Many Requests")
    with pytest.raises(wfprofile.ProfileError) as e:
        wfprofile.fetch("f" * 24, "warframe", limited)
    assert e.value.kind == "unavailable" and len(seen) == 1                    # no other host is tried
    with pytest.raises(wfprofile.ProfileError):
        wfprofile.fetch("f" * 24, "warframe", limited)
    assert len(seen) == 1


def test_the_card_skips_pets_and_warframes_that_share_the_weapon_list():
    data = json.loads(json.dumps(DATA))
    data["Stats"]["Weapons"] = [{"type": "/Lotus/Types/Friendly/Pets/CatbrowPetMeleeWeapon", "equipTime": 999999, "kills": 1, "xp": 0},
                                {"type": "/Lotus/Weapons/Tenno/Rifle/Soma", "equipTime": 100, "kills": 2, "xp": 0}]
    p = wfprofile.parse_profile(data)
    seen = []
    real = wfprofile.cards.render_card
    wfprofile.cards.render_card = lambda *a, **k: (seen.append(k.get("rows") or a[6]), real(*a, **k))[1]
    try:
        wfprofile.card(p, lambda u: "소마" if u.endswith("Soma") else None)
    finally:
        wfprofile.cards.render_card = real
    assert [r.name for r in seen[0]] == ["소마"]


def test_detect_wf_code():
    t = detect_wf_code(f"내 워프 코드는 {CODE}", SPEAKER, ROSTER, NAMES)
    assert (t.person_id, t.key, t.code) == (2, "warframe", CODE)
    assert detect_wf_code(f"내 모바일 워프 id {CODE.upper()}", SPEAKER, ROSTER, NAMES).key == "warframe_mobile"
    assert detect_wf_code(f"종률이 pc 워프레임 코드 {CODE}", SPEAKER, ROSTER, NAMES).person_id == 1
    assert detect_wf_code(f"코드 {CODE}", SPEAKER, ROSTER, NAMES) is None                           # no Warframe word, nothing asked
    assert detect_wf_code(CODE, SPEAKER, ROSTER, NAMES, pending_key="warframe_pc").key == "warframe_pc"
    assert detect_wf_code("내 워프 코드는 abc", SPEAKER, ROSTER, NAMES) is None


@pytest.mark.parametrize("text,key,kind", [
    ("내 워프 전적 보여줘", "warframe", "summary"), ("내 워프 마스터리 몇임", "warframe", "summary"),
    ("내 모바일 워프 무기 사용 빈도 보여줘", "warframe_mobile", "weapons"), ("워프레임 플레이 시간 알려줘", "warframe", "summary"),
    ("pc 워프 클리어 수 얼마임", "warframe_pc", "summary")])
def test_stats_questions(text, key, kind):
    r = detect_wf_stats(text, SPEAKER, ROSTER, NAMES)
    assert r and (r.key, r.kind, r.people) == (key, kind, [SPEAKER])


def test_stats_questions_name_whose_and_ignore_general_talk():
    assert detect_wf_stats("종률이 워프 전적 보여줘", SPEAKER, ROSTER, NAMES).people == [(1, "이종률")]
    assert detect_wf_stats("보유 무기 중 사용 빈도도 볼 수 있음?", SPEAKER, ROSTER, NAMES, chat_is_warframe=True).kind == "weapons"
    assert detect_wf_stats("보유 무기 중 사용 빈도도 볼 수 있음?", SPEAKER, ROSTER, NAMES) is None        # no Warframe in the chat
    for text in ("워프레임 마스터리 올리는 법", "워프 무기 추천해줘", "워프 클리어 어떻게 함", "내 워프 닉 뭐임", "워프 하자", "내 롤 전적 보여줘"):
        assert detect_wf_stats(text, SPEAKER, ROSTER, NAMES) is None, text


def test_ids_are_kept_per_person_and_platform(tmp_path):
    s = GameAccounts(tmp_path / "a.json")
    assert s.learn_id(2, "김민호", "warframe_pc", CODE.upper()) and not s.learn_id(2, "김민호", "warframe_pc", CODE)
    assert s.learn_id(2, "김민호", "warframe_mobile", CODE2)
    assert GameAccounts(tmp_path / "a.json").ids(2) == {"warframe_pc": CODE, "warframe_mobile": CODE2}
    assert s.accounts(2) == {} and s.ids(9) == {}                       # codes are not nicknames


def is_png(outcome) -> bool:
    return bool(outcome.files) and all(data[1:4] == b"PNG" for _, data in outcome.files)


def fake_fetch(monkeypatch):
    calls = []

    def fetch(code, key="warframe", get=None):
        calls.append((key, code))
        return wfprofile.parse_profile(DATA)
    monkeypatch.setattr(main.wfprofile, "fetch", fetch)
    return calls


def test_flow_a_code_is_taught_and_shows_the_numbers(tmp_path, monkeypatch):
    calls = fake_fetch(monkeypatch)
    bot = make_bot(tmp_path)
    out = flow(bot, f"내 워프 코드는 {CODE}")
    assert out.messages == ["ㅇㅋ 김민호 워프레임 코드 외웠음", "_Groovy 워프레임 프로필"] and is_png(out)          # a picture, not a bare link
    assert bot.accounts.ids(2) == {"warframe": CODE} and bot.accounts.accounts(2) == {}
    assert calls == [("warframe", CODE)]
    assert is_png(flow(bot, "내 워프 전적 보여줘"))
    assert is_png(flow(bot, "내 워프 무기 사용 빈도 보여줘"))
    assert is_png(flow(bot, "민호 워프 마스터리 몇임", author="이종률", author_id=1))                          # someone else asks


def test_flow_without_a_code_asks_and_the_next_message_is_the_code(tmp_path, monkeypatch):
    fake_fetch(monkeypatch)
    bot = make_bot(tmp_path)
    ask = flow(bot, "워프레임 보유 무기 중 사용 빈도 보여줘").messages           # no code yet
    assert len(ask) == 2 and "코드(24자리)" in ask[0] and "내 워프 코드는" in ask[0] and "warframe.com/api/user-data" in ask[1]   # and how to find it
    reply = flow(bot, CODE)                                               # the bare code is the answer
    out = reply.messages
    assert is_png(reply)
    assert out[0] == "ㅇㅋ 김민호 워프레임 코드 외웠음" and out[1] == "_Groovy 워프레임 프로필"
    assert bot.accounts.ids(2) == {"warframe": CODE}
    assert flow(bot, CODE) is None                                        # no longer pending


def test_flow_asking_about_someone_else_who_has_no_code(tmp_path, monkeypatch):
    fake_fetch(monkeypatch)
    bot = make_bot(tmp_path)
    out = flow(bot, "종률이 워프 전적 보여줘").messages
    assert out[0].startswith("<@1> 워프레임 코드(24자리)")
    assert flow(bot, CODE, author="이종률", author_id=1).messages[0] == "ㅇㅋ 이종률 워프레임 코드 외웠음"   # his own answer
    assert bot.accounts.ids(1) == {"warframe": CODE}


def test_flow_pc_and_mobile_codes_are_separate(tmp_path, monkeypatch):
    calls = fake_fetch(monkeypatch)
    bot = make_bot(tmp_path)
    flow(bot, f"내 pc 워프 코드는 {CODE}")
    flow(bot, f"내 모바일 워프 코드는 {CODE2}")
    assert bot.accounts.ids(2) == {"warframe_pc": CODE, "warframe_mobile": CODE2}
    calls.clear()
    both = flow(bot, "내 워프 전적 보여줘")                                    # no platform said: both
    assert both.messages[0] == "[김민호 워프 PC]" and "[김민호 워프 모바일]" in both.messages and len(calls) == 2 and len(both.files) == 2
    calls.clear()
    one = flow(bot, "내 모바일 워프 전적 보여줘")
    assert one.messages == ["_Groovy 워프레임 프로필"] and is_png(one) and calls == [("warframe_mobile", CODE2)]


def test_flow_failures_are_said_not_swallowed(tmp_path, monkeypatch):
    def not_found(*a, **k):
        raise wfprofile.ProfileError("not_found")
    monkeypatch.setattr(main.wfprofile, "fetch", not_found)
    bot = make_bot(tmp_path)
    out = flow(bot, f"내 워프 코드는 {CODE}").messages
    assert out[0] == "ㅇㅋ 김민호 워프레임 코드 외웠음" and "프로필이 안 나옴" in out[1]

    def boom(*a, **k):
        raise RuntimeError("boom")
    monkeypatch.setattr(main.wfprofile, "fetch", boom)
    assert "서버가 지금 안 열림" in flow(bot, "내 워프 전적 보여줘").messages[0]       # an unexpected crash is still an answer


def test_the_nickname_flow_is_untouched(tmp_path, monkeypatch):
    monkeypatch.setattr(main.gameprofiles, "show", lambda name, game, acc, key="", get=None: ([f"{name} {game}: {acc}"], []))
    bot = make_bot(tmp_path)
    assert flow(bot, "내 워프 닉은 Tenno7").messages == ["ㅇㅋ 김민호 워프레임 Tenno7 외웠음"]
    assert flow(bot, "내 워프 닉 뭐임").messages == ["김민호 warframe: Tenno7"]
    assert flow(bot, "워프레임 마스터리 올리는 법") is None


def test_one_message_can_teach_and_ask_and_teach_several(tmp_path, monkeypatch):
    monkeypatch.setattr(main.gameprofiles, "show", lambda name, game, acc, key="", get=None: ([f"{name} {game}: {acc}"], [("c.png", b"\x89PNG")]))
    calls = fake_fetch(monkeypatch)
    bot = make_bot(tmp_path)
    out = flow(bot, "하이엄윤수 내 오버워치이름은 Mino#31848 인데 오버워치 전적 알려줘")      # taught and asked in one go
    assert out.messages == ["ㅇㅋ 김민호 옵치 Mino#31848 외웠음", "김민호 overwatch: Mino#31848"] and len(out.files) == 1
    assert bot.accounts.accounts(2) == {"overwatch": "Mino#31848"}
    out = flow(bot, "내 롤 닉은 Hide on bush#KR1 이고 옵치 닉은 Foo#1234 이야")             # two accounts, nothing asked
    assert out.messages == ["ㅇㅋ 김민호 롤 Hide on bush#KR1 외웠음", "ㅇㅋ 김민호 옵치 Foo#1234 외웠음"]
    assert bot.accounts.accounts(2) == {"overwatch": "Foo#1234", "lol": "Hide on bush#KR1"}
    out = flow(bot, "종률이 메이플 닉은 불꽃머리인데 메이플 전적 보여줘")                      # someone else's account, asked at once
    assert out.messages[0] == "ㅇㅋ 이종률 메이플 불꽃머리 외웠음" and "이종률 maple: 불꽃머리" in out.messages[1]
    out = flow(bot, f"내 워프 코드는 {CODE} 인데 무기 사용 빈도 보여줘")                      # a Warframe code and the weapons question
    assert out.messages[0] == "ㅇㅋ 김민호 워프레임 코드 외웠음" and is_png(out)
    assert flow(bot, "내 메이플 닉은 데스녀야").messages == ["ㅇㅋ 김민호 메이플 데스녀 외웠음"]    # a plain teaching stays a plain teaching
