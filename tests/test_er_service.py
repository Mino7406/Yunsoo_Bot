from datetime import datetime, timedelta, timezone

from bot.er.service import ErService

KST = timezone(timedelta(hours=9))
NOW = datetime(2026, 11, 9, 15, 0, tzinfo=KST)


def game(day, hour, rank=1, secs=600):
    t = datetime(2026, 11, day, hour, 0, tzinfo=KST)
    return {"gameId": day * 100 + hour, "matchingMode": 6, "characterNum": 35, "gameRank": rank, "playerKill": 5, "playerAssistant": 5,
            "playerDeaths": 2, "teamKill": 20, "damageToPlayer": 20000, "playTime": secs, "victory": 1 if rank == 1 else 0,
            "startDtm": t.strftime("%Y-%m-%dT%H:%M:%S.000+0900"), "equipment": [], "equipmentGrade": []}


class FakeClient:
    def __init__(self, games):
        self.games = games
        self.calls = []

    def matches(self, nick, page=1):
        return {"matches": self.games[:20] if page == 1 else []}

    def matches_since(self, nick, since_iso, max_pages=15):
        self.calls.append(since_iso)
        return self.games

    def characters(self): return {35: ("카티야", "")}
    def items(self): return {}
    def tiers(self): return {}
    def image(self, url): return None
    def current_season(self): return ("SEASON_21", 41)
    def profile(self, nick): return {"player": {"name": nick}, "playerSeasons": [], "playerSeasonOverviews": []}


GAMES = [game(9, 10, rank=1), game(8, 22, rank=1), game(8, 21, rank=3), game(8, 9, rank=2), game(7, 20, rank=5)]


def svc(games=GAMES):
    return ErService(FakeClient(games), now=lambda: NOW)


def test_yesterdays_games_only():
    r = svc().lookup("recent", "좝살떡", "yesterday")
    assert r.files and "어제" in r.facts and "3판" in r.facts          # 8th: 22:00, 21:00, 09:00
    assert "10시" not in r.facts


def test_today_and_two_days_ago():
    assert "오늘" in svc().lookup("recent", "좝살떡", "today").facts and "1판" in svc().lookup("recent", "좝살떡", "today").facts
    assert "그제" in svc().lookup("recent", "좝살떡", "2days").facts


def test_a_day_without_games_says_so_and_has_no_card():
    r = svc([game(9, 10)]).lookup("recent", "좝살떡", "yesterday")
    assert r.files == [] and "어제" in r.facts and "한 판도" in r.facts


def test_without_a_day_it_is_still_the_latest_games():
    r = svc().lookup("recent", "좝살떡")
    assert r.files and "최근" in r.facts


def test_other_views_ignore_the_day():
    r = svc().lookup("characters", "좝살떡", "yesterday")                    # season data has no per-day breakdown
    assert r is not None


def test_the_facts_say_what_the_card_shows_so_the_comment_matches_it():
    games = [game(9, 10, rank=2), game(8, 22, rank=3), game(8, 21, rank=7), game(8, 9, rank=2), game(7, 20, rank=5), game(7, 19, rank=1),
             game(6, 20, rank=1), game(6, 19, rank=4)]
    r = svc(games).lookup("recent", "좝살떡")
    assert "카드에는 최근 5판만 보임" in r.facts and "0승 5패" in r.facts and "나머지 3판에 2승" in r.facts
    short = svc(games[:3]).lookup("recent", "좝살떡")
    assert "카드에는" not in short.facts                                                 # nothing hidden: nothing to explain


def test_the_comment_is_told_to_talk_about_what_the_card_shows():
    import random
    from bot.llm import LLMReply
    from bot.persona import ChatLine, ExampleIndex
    from bot.responder import Responder
    from bot.er.service import ErResult
    from tests.test_persona import data

    class Capture:
        systems = []

        def generate(self, system, prompt, images=None):
            Capture.systems.append(system)
            return LLMReply(True, ["최근 5판 전패네"], None)
    d = data()
    r = Responder(d, ExampleIndex(d.examples), Capture(), rng=random.Random(0))
    r.answer_er([ChatLine("철수", "이리 전적", "human", new=True, msg_id=1)], [("이희건", ErResult("recent", "x", [], "x 최근 20판: 4승"))])
    assert "카드에 보이는 판 기준" in Capture.systems[0]
