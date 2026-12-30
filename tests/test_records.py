"""The LoL, VALORANT and Overwatch pages: asking the APIs, reading their replies, and drawing. No network."""
import io
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import pytest
from PIL import Image

from bot.er.news import NewsError
from bot.games import cardkit, cards, lol, overwatch, valorant
from bot.games.common import Cache
from bot.games.wfprofile import ProfileError
from tests.test_gameprofiles import tiny_icon

NOW = datetime(2026, 12, 30, 12, tzinfo=timezone.utc).timestamp()
LONG = "아주 긴 이름 " * 5


@pytest.fixture(autouse=True)
def offline(monkeypatch, tmp_path):
    for m in (lol, valorant, overwatch):
        monkeypatch.setattr(m, "_cache", Cache())
    monkeypatch.setattr(lol, "STORE", tmp_path)
    monkeypatch.setattr(lol, "_wait_turn", lambda *a: None)
    monkeypatch.setattr(cards, "fetch_icons", lambda urls, get=None: [tiny_icon() if u else None for u in urls])
    monkeypatch.setattr(cardkit, "S", 1)


@pytest.fixture
def small(monkeypatch):
    """Every text drawn too small to read."""
    out, write = [], cardkit.Canvas._write
    monkeypatch.setattr(cardkit.Canvas, "_write", lambda self, xy, s, size, *a: (out.append((s, size)) if size < cardkit.MIN_TEXT else None, write(self, xy, s, size, *a))[1])
    return out


def nothing(url, headers=None):
    raise NewsError(f"{url}: HTTP Error 503")


def http(code):
    def get(url, headers=None):
        raise NewsError(f"{url}: HTTP Error {code}: no")
    return get


def fits(png: bytes) -> None:
    img = Image.open(io.BytesIO(png))
    assert img.format == "PNG" and img.width <= cardkit.WIDTH and img.height <= cardkit.HEIGHT


def kind_of(call) -> str:
    with pytest.raises(ProfileError) as e:
        call()
    return e.value.kind


# ------------------------------------------------------------------------------------------------------------------- LoL
def match(i, win=True, seconds=1500, **mine):
    me = {"puuid": "P", "teamId": 100, "win": win, "championName": "Ahri", "kills": 7, "deaths": 3, "assists": 9, "totalMinionsKilled": 180, "neutralMinionsKilled": 12,
          "item0": 3031, "summoner1Id": 4, "summoner2Id": 14, "teamPosition": "MIDDLE", "doubleKills": 2, "tripleKills": 1,
          "perks": {"styles": [{"style": 8100, "selections": [{"perk": 8112}]}, {"style": 8300}]}, **mine}
    return {"info": {"gameDuration": seconds, "gameEndTimestamp": int((NOW - i * 3600) * 1000), "queueId": 420,
                     "participants": [me, {"puuid": "Q", "teamId": 100, "kills": 13}, {"puuid": "R", "teamId": 200, "kills": 99}]}}


class Riot:
    def __init__(self, matches):
        self.matches, self.asked, self.down = matches, [], set()

    def __call__(self, url, headers=None):
        assert headers == {"X-Riot-Token": "KEY"}
        self.asked.append(url)
        last = url.rsplit("/", 1)[1]
        if "/accounts/" in url:
            if "Nobody" in url:
                raise NewsError(f"{url}: HTTP Error 404: Not Found")
            return json.dumps({"puuid": "P", "gameName": "Foo Bar", "tagLine": "KR1"})
        if "/summoners/" in url:
            return json.dumps({"summonerLevel": 742, "profileIconId": 29})
        if "/league/" in url:
            return json.dumps([{"queueType": "RANKED_SOLO_5x5", "tier": "MASTER", "rank": "I", "leaguePoints": 606, "wins": 60, "losses": 40},
                               {"queueType": "RANKED_FLEX_SR", "tier": "GOLD", "rank": "II", "leaguePoints": 5, "wins": 1, "losses": 0}])
        if "/ids?" in url:
            return json.dumps(list(self.matches))
        if last in self.down:
            raise NewsError(f"{url}: HTTP Error 503")
        return json.dumps(self.matches[last])


def test_lol_reads_the_account_the_ranks_and_the_last_games():
    riot = Riot({"KR_1": match(1), "KR_2": match(2, win=False), "KR_3": match(3, seconds=100)})
    p = lol.fetch("foo bar", "kr1", "KEY", riot)
    assert (p.name, p.tag, p.level, p.icon) == ("Foo Bar", "KR1", 742, 29) and "/foo%20bar/kr1" in riot.asked[0]
    assert p.solo.text == "마스터" and p.flex.text == "골드 2"                              # the top tiers have no divisions
    g = p.games[0]
    assert len(p.games) == 2                                                              # the third one was a remake
    assert (g["k"], g["cs"], g["multi"], g["team_kills"], g["lane"]) == (7, 192, 3, 20, "MIDDLE")
    s = lol.summarize(p.games)
    assert (s["n"], s["wins"], s["rating"], s["champs"]) == (2, 1, "5.33", [("Ahri", 2, 1, "5.33")])


def test_lol_games_seen_before_are_not_asked_for_again():
    riot = Riot({"KR_1": match(1)})
    lol.fetch("Foo", "KR1", "KEY", riot)
    lol._cache = Cache()
    riot.matches = {"KR_9": match(0), **riot.matches}
    riot.asked.clear()
    assert len(lol.fetch("Foo", "KR1", "KEY", riot).games) == 2
    assert [u.rsplit("/", 1)[1] for u in riot.asked if "/matches/KR" in u] == ["KR_9"]


def test_lol_keeps_the_newest_games_when_riot_stops_half_way(monkeypatch):
    monkeypatch.setattr(lol, "ThreadPoolExecutor", lambda max_workers: ThreadPoolExecutor(1))    # one after the other: which ones came is then sure
    riot = Riot({f"KR_{i}": match(i) for i in range(6)})
    riot.down = {"KR_4", "KR_5"}
    assert len(lol.fetch("Foo", "KR1", "KEY", riot).games) == 4
    lol._cache = Cache()
    riot = Riot({"KR_8": match(1)})
    riot.down = {"KR_8"}
    assert kind_of(lambda: lol.fetch("New", "KR1", "KEY", riot)) == "unavailable"            # none at all: said so


def test_lol_failures_are_told_apart(monkeypatch):
    monkeypatch.setattr(lol.time, "sleep", lambda s: None)
    assert kind_of(lambda: lol.fetch("Nobody", "KR1", "KEY", Riot({}))) == "not_found"
    for code, kind in ((403, "denied"), (429, "rate"), (500, "unavailable")):
        assert kind_of(lambda: lol._ask("https://x/y", "KEY", http(code), sleep=lambda s: None)) == kind


def test_lol_calls_stay_under_the_keys_limits(monkeypatch):
    monkeypatch.undo()
    lol._calls.clear()
    clock = [0.0]
    try:
        for _ in range(lol.CALLS_S + 1):
            lol._wait_turn(lambda: clock[0], lambda s: clock.__setitem__(0, clock[0] + s))
        assert clock[0] >= 1                                                              # one more than a second allows: held back
        lol._calls.clear()
        lol._calls.extend([clock[0]] * lol.CALLS_WINDOW)
        assert kind_of(lambda: lol._wait_turn(lambda: clock[0], lambda s: None)) == "rate"   # two minutes are used up: not a two-minute wait
    finally:
        lol._calls.clear()


def test_lol_cards(small):
    game = lol.compact(match(1), "P")
    odd = {**game, "champ": "NoSuch", "lane": "", "queue": 9999, "k": 33, "d": 0, "a": 41, "items": [0] * 7, "rune": 0, "multi": 5, "win": False, "cs": 1234}
    for p in (lol.Player("Foo", "KR1", 742, 29, lol.Rank("MASTER", "I", 606, 448, 371), None, [game] * 20), lol.Player("Foo", "KR1"),
              lol.Player(LONG, LONG, 9999, 0, lol.Rank("GRANDMASTER", "I", 12345, 1448, 1371), lol.Rank("IRON", "IV", 0, 0, 0), [odd, game])):
        fits(lol.card(p, nothing, NOW))
    assert not small


def test_lol_pages_ask_for_their_own_games_only(small):
    riot = Riot({"KR_1": match(1)})
    asked = {}
    for tab in lol.TABS:
        riot.asked.clear()
        p = lol.fetch("Foo", "KR1", "KEY", riot, tab=tab)
        asked[tab] = [u for u in riot.asked if "/ids?" in u]
        fits(lol.card(p, nothing, NOW, tab=tab))
        fits(lol.card(lol.Player("Foo", "KR1"), nothing, NOW, tab=tab))                   # nothing of that mode played
    assert len(asked["all"]) == 1 and "queue=" not in asked["all"][0] and all(asked[t] and all("queue=" in u for u in asked[t]) for t in asked if t != "all")
    assert "queue=420" in asked["solo"][0] and "queue=440" in asked["flex"][0] and not small


# -------------------------------------------------------------------------------------------------------------- VALORANT
CARD = "9fb348bc-41a0-91ad-8a3e-818035c4e561"
MMR = {"data": {"account": {"name": "Foo", "tag": "KR1"}, "peak": {"tier": {"name": "Ascendant 1"}}, "current": {"tier": {"name": "Diamond 1"}, "rr": 38}}}


def round_game(i, mode="Competitive", team="Blue", blue=13, red=8):
    return {"meta": {"id": f"m{i}", "mode": mode, "started_at": f"2026-12-{29 - i:02d}T10:00:00Z", "map": {"id": "map", "name": "Ascent"}},
            "stats": {"team": team, "character": {"id": "a1", "name": "Jett"}, "tier": 18, "kills": 20, "deaths": 10, "assists": 4, "score": 5250,
                      "shots": {"head": 25, "body": 70, "leg": 5}, "damage": {"made": 3150}},
            "teams": {"blue": blue, "red": red}}


GAMES = {"data": [round_game(1, red=13, blue=9), round_game(0), round_game(2, "Deathmatch", "some-player-id", 0, 0), {"meta": {}}, "junk"]}


def henrik(url, headers=None):
    assert headers == {"Authorization": "KEY"}
    return json.dumps(MMR if "/mmr/" in url else GAMES if "/stored-matches/" in url else {"data": {"card": CARD}})


def test_valorant_reads_the_rank_the_games_and_the_card_they_wear():
    p = valorant.fetch("Foo", "KR1", "KEY", henrik)
    assert (p.name, p.tier, p.rr, p.peak, p.card) == ("Foo#KR1", "Diamond 1", 38, "Ascendant 1", CARD) and valorant.tier_ko(p.tier) == "다이아몬드 1"
    assert [(g["result"], g["mode"]) for g in p.games] == [("win", "경쟁전"), ("loss", "경쟁전"), ("none", "데스매치")]   # newest first
    s = valorant.summarize(p.games)
    assert (s["n"], s["wins"], s["losses"], s["kd"], s["hs"]) == (3, 1, 1, "2.00", 0.25)
    assert round(s["acs"]) == round(10500 / 43)                                            # the deathmatch has no rounds to count


def test_valorant_failures_and_the_other_region():
    asked = []

    def asia(url, headers=None):
        asked.append(url)
        if "/kr/" in url:
            raise NewsError(f"{url}: HTTP Error 404: Not Found")
        return henrik(url, headers)
    assert valorant.fetch("Foo", "KR1", "KEY", asia).tier == "Diamond 1" and any("/ap/" in u for u in asked)
    assert kind_of(lambda: valorant.fetch("Foo", "1", "", henrik)) == "no_key"
    for i, (code, kind) in enumerate(((404, "not_found"), (401, "denied"), (429, "rate"), (500, "unavailable"))):
        assert kind_of(lambda: valorant.fetch(f"A{i}", "1", "KEY", http(code))) == kind
    # no games on file is no failure
    p = valorant.fetch("New", "1", "KEY", lambda url, headers=None: http(404)(url) if "/stored-matches/" in url else henrik(url, headers))
    assert p.games == [] and p.tier == "Diamond 1"


def test_valorant_cards(small):
    games = valorant.parse_games(GAMES)
    odd = {**games[0], "map_name": LONG, "agent_name": LONG, "score_line": "24 : 26", "k": 60, "d": 0, "a": 33, "result": "draw", "mode": "기타 모드"}
    for p in (valorant.Player("Foo#KR1", "Diamond 1", 38, "Ascendant 1", CARD, games * 6), valorant.Player("Foo#KR1"),
              valorant.Player(LONG, "Radiant", 1234, "Radiant", "", [odd, *games])):
        fits(valorant.card(p, nothing, NOW))
    assert not small


def test_valorant_pages_hold_the_games_of_their_mode(small, monkeypatch):
    games, seen = valorant.parse_games(GAMES), {}
    for tab in valorant.TABS:
        count = valorant.summarize
        monkeypatch.setattr(valorant, "summarize", lambda g, tab=tab: (seen.__setitem__(tab, len(g)), count(g))[1])
        fits(valorant.card(valorant.Player("Foo#KR1", "Diamond 1", 38, "Ascendant 1", CARD, games), nothing, NOW, tab=tab))
        monkeypatch.setattr(valorant, "summarize", count)
    assert seen == {**dict.fromkeys(valorant.TABS, 0), "all": 3, "comp": 2, "dm": 1} and not small


# ------------------------------------------------------------------------------------------------------------- Overwatch
def ow_stats(**amounts):
    return [{"stat": k.replace("_", " "), "amount": v} for k, v in amounts.items()]


def nexon_body(**over):
    total = ow_stats(치른_게임="100", 승리한_게임="55", 무승부_게임="5", 플레이_시간="20:30:00", 처치="2,000", 죽음="500", 지원="800", 영웅에게_준_피해="900,000", 치유="1,000")
    hero = ow_stats(치른_게임="60", 승리한_게임="40", 플레이_시간="12:00:00", 처치="1,500", 죽음="300")
    group = {"inputPool": "MouseKeyboard", "gameMode": "RankedStatGameMode", "statsByType": [{"statType": "모든 영웅", "stats": total}, {"statType": "소전", "stats": hero},
                                                                                             {"statType": "공격", "stats": hero}, {"statType": "정커퀸"}, {}]}
    return {"battleTag": "Foo#1234", "bnetAccountId": 77, "visibility": "PublicVisibility", "lastUpdatedDate": "2026-12-29 10:00:00", "heroStatsByGameMode": [group],
            "rankedProgression": [{"seasonData": [{"role": "공격", "levelTier": "UltimateTier", "rankSubTier": 3, "inputPool": "MouseKeyboard"}]}],
            "alwaysPublicData": {"endorsementInfo": {"endorsementLevel": 4}}, **over}


BLIZZARD = {"summary": {"username": "Foo", "last_updated_at": NOW - 86400, "competitive": {"pc": {"season": 24, "tank": {"division": "gold", "tier": 2}}}},
            "stats": {"pc": {"quickplay": {"career_stats": {"all-heroes": [{"stats": [{"key": "games_played", "value": 10}, {"key": "games_won", "value": 6}, {"key": "games_lost", "value": 4},
                                                                                   {"key": "time_played", "value": 7200}, {"key": "eliminations", "value": 150}, {"key": "deaths", "value": 50}]}],
                                                             "ana": [{"stats": [{"key": "games_played", "value": 10}, {"key": "time_played", "value": 7200}]}]}}}}}


def sources(nexon=None, blizzard=None, nexon_down=False):
    def get(url, headers=None):
        assert "Mozilla" not in headers["User-Agent"]                                      # Nexon turns away scripts that pose as a browser
        if "nexon" in url:
            if nexon_down:
                raise NewsError(f"{url}: HTTP Error 500")
            return json.dumps({"status": "success", "data": nexon if "/Profile/77" in url else [nexon] if nexon else []})
        if blizzard is None:
            raise NewsError(f"{url}: HTTP Error 404: Not Found")
        return json.dumps(blizzard)
    return get


def test_overwatch_asks_nexon_first_and_reads_what_it_says():
    p = overwatch.fetch("foo#1234", sources(nexon_body(), BLIZZARD))
    assert (p.name, p.tag, p.source, p.endorsement, p.ranks) == ("Foo", "1234", "nexon", 4, {"damage": ("champion", 3)}) and not p.stale
    assert (p.comp["games"], p.comp["wins"], p.comp["draws"], p.comp["seconds"], p.comp["elims"]) == (100, 55, 5, 73800, 2000) and p.quick is None
    assert [h for h, _ in p.heroes] == ["소전"]                                             # a role is no hero, nor is one never played


def test_overwatch_accounts_nexon_does_not_know_are_blizzards():
    p = overwatch.fetch("Foo#1234", sources(None, BLIZZARD))
    assert (p.source, p.ranks, p.quick["wins"], [h for h, _ in p.heroes], p.stale) == ("blizzard", {"tank": ("gold", 2)}, 6, ["ana"], False)
    old = {**BLIZZARD, "summary": {**BLIZZARD["summary"], "last_updated_at": overwatch.NEXON_SINCE - 1}}
    overwatch._cache = Cache()
    assert overwatch.fetch("Foo#1234", sources(None, old)).stale                              # may have moved to Nexon since: the card says so


def test_overwatch_failures_are_told_apart():
    assert kind_of(lambda: overwatch.fetch("A1#1234", sources())) == "hidden"                   # neither knows them: private, or a typo
    assert kind_of(lambda: overwatch.fetch("A2#1234", sources(nexon_body(battleTag="A2#1234", visibility="Private")))) == "hidden"
    assert kind_of(lambda: overwatch.fetch("A3#1234", sources(nexon_down=True))) == "unavailable"   # Nexon could not be asked: no "no such person"
    assert kind_of(lambda: overwatch.fetch("A4#1234", http(429))) == "rate"
    for bad in ("Foo", "Foo#", "#1234", "Foo#abc"):
        assert kind_of(lambda: overwatch.fetch(bad, sources())) == "bad_account"


def test_overwatch_cards(small):
    nexon, blizzard = overwatch.parse_nexon(nexon_body()), overwatch.parse_blizzard(BLIZZARD, "1234")
    huge = {k: 9_999_999 for k in overwatch.KEYS}
    blizzard.stale = True
    odd = overwatch.Player(LONG, "12345678", "blizzard", ranks={r: ("grandmaster", 5) for r in overwatch.ROLES}, quick=huge, comp=huge, comp_season=99,
                           heroes=[(LONG, huge)] * 9, stale=True, updated=NOW - 4e7)
    for p in (nexon, blizzard, overwatch.Player("Foo", "1", "nexon"), odd):
        fits(overwatch.card(p, nothing, NOW))
    assert not small


def test_overwatch_pages(small):
    huge = {k: 9_999_999 for k in overwatch.KEYS}
    full = overwatch.Player(LONG, "12345678", "blizzard", ranks={r: ("grandmaster", 5) for r in overwatch.ROLES}, quick=huge, comp=huge, comp_season=99,
                            heroes=[(LONG, huge)] * 9, updated=NOW - 4e7)
    for tab in overwatch.TABS:
        for p in (overwatch.parse_nexon(nexon_body()), overwatch.parse_blizzard(BLIZZARD, "1234"), overwatch.Player("Foo", "1", "nexon"), full):
            fits(overwatch.card(p, nothing, NOW, tab=tab))
    assert not small


def test_overwatch_words():
    assert overwatch.clock(33840) == "9시간 24분" and overwatch.clock(44 * 3600 + 3000, 10) == "44시간" and overwatch.clock(120) == "2분"
    assert overwatch.season_name(26) == "2026 시즌 6" and overwatch.season_name(27) == "2027 시즌 1"
    assert overwatch.tier_text(("gold", 2)) == "골드 2"


# ------------------------------------------------------------------------------------------------------------ the page itself
def test_a_percentage_is_rounded_the_way_people_do():
    assert cardkit.pct(0.225) == "23%" and cardkit.pct(0) == "0%" and cardkit.pct(None) == "-"


def test_the_bot_posts_one_picture_a_message(tmp_path):
    """Pictures that share a message are squeezed into small tiles."""
    import asyncio
    from bot.responder import Outcome
    from tests.test_main_games import make_bot
    sent = []

    class Channel:
        id = 5

        async def send(self, *a, **kw):
            sent.append(kw)
    asyncio.run(make_bot(tmp_path)._send(Channel(), Outcome([], None, False, files=[("a.png", b"1"), ("b.png", b"2")])))
    assert [kw["file"].filename for kw in sent] == ["a.png", "b.png"]
