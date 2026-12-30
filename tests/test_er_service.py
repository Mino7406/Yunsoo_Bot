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

    def character_names(self): return {35: "카티야"}
    def item_paths(self): return {}
    def portrait(self, cid, skin=0): return None
    def item_icon(self, iid): return None
    def prefetch(self, portraits=(), items=()): self.prefetched = (list(portraits), list(items))
    def game_players_many(self, ids): return {i: [] for i in ids}
    def killer_names(self): return {"haze": "헤이즈"}
    def current_season(self): return ("SEASON_21", 41)
    def season_start(self): return datetime(2026, 11, 1, tzinfo=KST)
    def rank(self, nick): return {"mmr": 6461, "rank": 18152}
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


def test_twenty_games_are_counted_when_the_api_hands_out_ten_a_page():
    class Paged(FakeClient):
        def matches(self, nick, page=1):
            rows = self.games[(page - 1) * 10:page * 10]
            return {"matches": rows, "next": 5 if page * 10 < len(self.games) else None}
    games = [dict(game(9 - i // 12, 23 - i % 12, rank=1 + i % 3), gameId=i) for i in range(25)]
    assert "최근 20판" in ErService(Paged(games), now=lambda: NOW).lookup("recent", "좝살떡").facts
    assert "최근 7판" in ErService(Paged(games[:7]), now=lambda: NOW).lookup("recent", "좝살떡").facts


def test_a_mode_is_looked_for_as_many_pages_back_as_it_takes():
    class Paged(FakeClient):
        pages = 0

        def matches(self, nick, page=1):
            self.pages = max(self.pages, page)
            return {"matches": self.games[(page - 1) * 10:page * 10], "next": page + 1 if page * 10 < len(self.games) else None}
    games = [dict(game(9 - i // 12, 23 - i % 12, rank=1 + i % 3), gameId=i, matchingMode=3 if i % 10 == 0 else 2 if i % 2 else 6) for i in range(60)]
    client = Paged(games)
    ranked = ErService(client, now=lambda: NOW).lookup("rank", "떠돌이")
    assert ranked.view == "rank" and ranked.files and "랭크 최근 6판" in ranked.facts and client.pages == 6        # six in all of them
    client = Paged(games)
    assert "일반 최근 20판" in ErService(client, now=lambda: NOW).lookup("normal", "떠돌이").facts and client.pages == 4
    assert "코발트 최근 20판" in ErService(Paged(games), now=lambda: NOW).lookup("cobalt", "떠돌이").facts
    assert ErService(Paged(games[1:9]), now=lambda: NOW).lookup("rank", "떠돌이").files                             # none: the card says so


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


def test_unranked_modes_count_for_the_season_when_they_started_after_it_began():
    in_season = dict(game(9, 10, rank=1), seasonId=0)                     # cobalt rows carry season 0
    old = dict(game(1, 10, rank=1), seasonId=0, gameId=1, startDtm="2026-10-20T10:00:00.000+0900")   # before the season began
    other = dict(game(8, 10, rank=2), seasonId=40, gameId=2)              # a ranked game of another season
    ranked = dict(game(7, 10, rank=3), seasonId=41, gameId=3)
    r = svc([in_season, old, other, ranked]).lookup("season", "좝살떡")
    assert "최근 2판 기준" in r.facts                                            # the cobalt game and the ranked one, nothing else


def test_the_facts_carry_the_computed_key_points_for_the_comment():
    losing = [game(9, 10, rank=7), game(9, 9, rank=8), game(9, 8, rank=6), game(8, 20, rank=1)]
    r = svc(losing).lookup("recent", "좝살떡")
    assert "말할 거리" in r.facts and "[놀림] 지금 3연패 중" in r.facts


def test_the_facts_are_handed_out_before_the_card_is_drawn_so_the_take_can_start_early(monkeypatch):
    from bot.er import render
    order = []
    monkeypatch.setattr(render, "render_recent", lambda *a, **k: order.append("draw") or b"PNG")
    seen = {}

    def ready(partial):
        order.append("facts")
        seen["partial"] = partial
    r = svc().lookup("recent", "좝살떡", None, ready)
    assert order == ["facts", "draw"]                                              # facts first, then the slow drawing
    assert seen["partial"].files == [] and "좝살떡" in seen["partial"].facts and seen["partial"].facts == r.facts
    assert r.files == [("er_recent.png", b"PNG")]


def test_the_watch_card_is_the_recent_card_shrunk_to_sit_under_a_remark():
    import io
    from PIL import Image

    class Fresh(FakeClient):
        def matches(self, nick, page=1, fresh=False):
            return super().matches(nick, page)
    png = ErService(Fresh(GAMES), now=lambda: NOW).watch_card("좝살떡")
    assert Image.open(io.BytesIO(png)).width < 700
