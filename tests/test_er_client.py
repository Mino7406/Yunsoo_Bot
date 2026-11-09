import pytest

from bot.er.client import DakClient, ErError


class Fake:
    """fetch(path) -> parsed JSON; raises ErError like the real one. Counts calls."""
    def __init__(self, routes):
        self.routes, self.calls = routes, []

    def __call__(self, path):
        self.calls.append(path)
        r = self.routes.get(path)
        if isinstance(r, Exception):
            raise r
        if r is None:
            raise ErError("notfound", path)
        return r


def match(day, hour=12, secs=600):
    return {"startDtm": f"2026-11-{day:02d}T{hour:02d}:00:00.000+0900", "playTime": secs, "gameRank": 1}


SEASONS = {"seasons": [{"id": 40, "key": "SEASON_20"}, {"id": 41, "key": "SEASON_21", "isCurrent": True}]}


def client(routes, tmp_path, now=1_000_000.0):
    clock = type("C", (), {"t": now, "__call__": lambda s: s.t})()
    return DakClient(fetch=Fake(routes), cache_dir=tmp_path, clock=clock), clock


def test_current_season_and_profile_are_cached(tmp_path):
    c, clock = client({"/data/seasons": SEASONS, "/players/%EC%A2%9D/profile?season=SEASON_21": {"player": {"name": "좝"}}}, tmp_path)
    assert c.current_season() == ("SEASON_21", 41)
    assert c.profile("좝")["player"]["name"] == "좝"
    c.profile("좝")
    c.current_season()
    assert c._fetch.calls.count("/data/seasons") == 1 and len(c._fetch.calls) == 2   # second profile/season: from cache
    clock.t += 301                                                                   # profile cache (5 min) expired
    c.profile("좝")
    assert len(c._fetch.calls) == 3


def test_unknown_player_raises_notfound(tmp_path):
    c, _ = client({"/data/seasons": SEASONS}, tmp_path)
    with pytest.raises(ErError) as e:
        c.profile("없는사람")
    assert e.value.kind == "notfound"


def test_matches_paginates_until_the_window_is_covered(tmp_path):
    n = "%EC%A2%9D"
    routes = {"/data/seasons": SEASONS,
              f"/players/{n}/matches?page=1": {"matches": [match(9), match(8)], "meta": {"count": 6}},
              f"/players/{n}/matches?page=2": {"matches": [match(5), match(3)], "meta": {"count": 6}},
              f"/players/{n}/matches?page=3": {"matches": [match(1)], "meta": {"count": 6}}}
    c, _ = client(routes, tmp_path)
    got = c.matches_since("좝", "2026-11-04T00:00:00.000+0900")
    assert [m["startDtm"][:10] for m in got] == ["2026-11-09", "2026-11-08", "2026-11-05", "2026-11-03"]
    assert not any("page=3" in call for call in c._fetch.calls)      # page 2 already reached older-than-window games
    assert len(c.matches_since("좝", "2026-10-01T00:00:00.000+0900", max_pages=2)) == 4   # capped


def test_static_names_and_icons(tmp_path):
    routes = {"/data/characters": {"characters": [{"id": 35, "name": "카티야", "imageUrl": "//cdn.dak.gg/a/35.png"}]},
              "/data/items": {"items": [{"id": 111402, "name": "검", "imageUrl": "https://cdn.dak.gg/i/1.png", "tooltip": "x" * 50}]},
              "/data/tiers": {"tiers": [{"id": 63, "name": "이터니티", "iconUrl": "//cdn.dak.gg/t/63.png"}]}}
    c, clock = client(routes, tmp_path)
    assert c.characters()[35] == ("카티야", "https://cdn.dak.gg/a/35.png")
    assert c.items()[111402] == ("검", "https://cdn.dak.gg/i/1.png")
    assert c.tiers()[63] == ("이터니티", "https://cdn.dak.gg/t/63.png")
    c2 = DakClient(fetch=Fake({}), cache_dir=tmp_path, clock=clock)        # a restart reads the disk copy, no network
    assert c2.characters()[35][0] == "카티야" and c2._fetch.calls == []


def test_image_is_downloaded_once_and_failure_is_none(tmp_path):
    calls = []

    def dl(url):
        calls.append(url)
        if "bad" in url:
            raise OSError("boom")
        return b"PNGDATA"
    c = DakClient(fetch=Fake({}), cache_dir=tmp_path, clock=lambda: 0.0, download=dl)
    assert c.image("https://cdn.dak.gg/x.png") == b"PNGDATA" and c.image("https://cdn.dak.gg/x.png") == b"PNGDATA"
    assert calls == ["https://cdn.dak.gg/x.png"]
    assert c.image("https://cdn.dak.gg/bad.png") is None and c.image("") is None


def test_service_warm_loads_static_lists_and_survives_failures(tmp_path):
    from bot.er.service import ErService
    routes = {"/data/seasons": SEASONS, "/data/characters": {"characters": []}, "/data/tiers": {"tiers": []}}
    c, _ = client(routes, tmp_path)                       # /data/items is missing -> ErError inside warm()
    ErService(c).warm()
    assert {"/data/seasons", "/data/characters", "/data/tiers", "/data/items"} <= set(c._fetch.calls)
