import pytest

from bot.er.client import ErError
from bot.er.official import ART_LIST_URL, ASSET_BASE, OfficialClient, slug_variants, slugify, weapon_group

SEASONS = {"code": 200, "data": [{"seasonID": 42, "seasonName": "Pre", "isCurrent": 0}, {"seasonID": 43, "seasonName": "Season22", "isCurrent": 1}]}
SEP = "┃"
KO = SEP.join(["Character/Name/1", "재키"]) + "\n" + SEP.join(["Character/Name/35", "카티야"]) + "\n" + SEP.join(["Item/Name/114101", "무시"]) + "\n"
EN = "\n".join(SEP.join(p) for p in [("Item/Name/114501", "Failnaught"), ("Item/Name/201101", "Shooting Star Jacket"),
                                      ("Item/Name/205404", "Schrodinger's Box"), ("Character/Name/1", "Jackie")])


class Fake:
    def __init__(self, routes):
        self.routes, self.calls = routes, []

    def __call__(self, path):
        self.calls.append(path)
        return self.routes[path]


def client(routes, tmp_path, downloads=None):
    clock = [0.0]
    c = OfficialClient("key", fetch=Fake(routes), clock=lambda: clock[0], cache_dir=tmp_path,
                       text=lambda url: {"ko": KO, "en": EN}[url], download=(downloads or (lambda u: b"IMG")))
    return c, clock


def test_slugs_follow_the_sites_folder_names():
    assert slugify("Shooting Star Jacket") == "shooting-star-jacket" and slugify("O.D.I") == "o-d-i"
    assert slugify("Devil's Marksman") == "devils-marksman"
    assert slug_variants("Devil's Marksman") == ["devils-marksman", "devil-s-marksman"]
    assert slug_variants("Peacebringer Crimson")[-1] == "peacebringer"               # recolours fall back to the base item
    assert weapon_group("AssaultRifle") == "assault-rifle" and weapon_group("OneHandSword") == "dagger"
    assert weapon_group("HighAngleFire") == "throw" and weapon_group("CrossBow") == "crossbow"


def test_unknown_player_is_notfound_and_errors_are_unavailable(tmp_path):
    c, _ = client({"/v1/user/nickname?query=x": {"code": 404, "message": "Not Found"}}, tmp_path)
    with pytest.raises(ErError) as e:
        c.player_name("x")
    assert e.value.kind == "notfound"
    c, _ = client({"/v1/user/nickname?query=x": {"code": 429, "message": "Too Many Requests"}}, tmp_path)
    with pytest.raises(ErError) as e:
        c.player_name("x")
    assert e.value.kind == "unavailable"


def test_player_lookups_are_cached(tmp_path):
    routes = {"/v1/user/nickname?query=a": {"code": 200, "user": {"userId": "U1", "nickname": "A"}}}
    c, clock = client(routes, tmp_path)
    assert c.player_name("a") == "A" and c.player_name("a") == "A"
    assert c._fetch.calls == ["/v1/user/nickname?query=a"]
    clock[0] = 10_000                                                                 # past the user-id lifetime
    c.player_name("a")
    assert len(c._fetch.calls) == 2


def test_matches_follow_the_next_cursor_until_the_window_is_covered(tmp_path):
    def page(ids, nxt):
        return {"code": 200, "userGames": [{"gameId": i, "startDtm": f"2026-11-{d:02d}T10:00:00.000+0900"} for i, d in ids], "next": nxt}
    routes = {"/v1/user/nickname?query=a": {"code": 200, "user": {"userId": "U1", "nickname": "A"}},
              "/v1/user/games/uid/U1": page([(3, 30), (2, 29)], 100),
              "/v1/user/games/uid/U1?next=100": page([(1, 28), (0, 20)], 50),
              "/v1/user/games/uid/U1?next=50": page([(-1, 1)], None)}
    c, _ = client(routes, tmp_path)
    rows = c.matches_since("a", "2026-11-27T00:00:00.000+0900")
    assert [r["gameId"] for r in rows] == [3, 2, 1, 0]                                 # stops at the page holding an older game
    assert [r["gameId"] for r in c.matches("a", 2)["matches"]] == [1, 0]
    assert c.matches("a", 9)["matches"] == []                                          # past the last page


def test_rank_uses_the_current_season(tmp_path):
    routes = {"/v1/user/nickname?query=a": {"code": 200, "user": {"userId": "U1"}}, "/v2/data/Season": SEASONS,
              "/v1/rank/uid/U1/43/3": {"code": 200, "userRank": {"mmr": 6306, "rank": 18152}}}
    c, _ = client(routes, tmp_path)
    assert c.current_season() == ("Season22", 43) and c.rank("a") == {"mmr": 6306, "rank": 18152}


def test_the_season_is_called_what_players_call_it(tmp_path):
    from bot.er.official import SEASON_LIST_URL
    c, _ = client({"/v2/data/Season": SEASONS}, tmp_path)
    c._text = lambda url: {SEASON_LIST_URL: '{"seasons": [{"id": 43, "name": "시즌 13"}]}'}[url]
    assert c.current_season() == ("시즌 13", 43)


def test_names_come_from_the_korean_localisation_file_and_are_kept_on_disk(tmp_path):
    routes = {"/v1/l10n/Korean": {"code": 200, "data": {"l10Path": "ko"}}}
    c, _ = client(routes, tmp_path)
    assert c.character_names() == {1: "재키", 35: "카티야"}
    c2, _ = client({}, tmp_path)                                                       # a restart reads the disk copy
    assert c2.character_names()[35] == "카티야"


def test_item_paths_join_the_game_data_with_english_names(tmp_path):
    routes = {"/v1/l10n/English": {"code": 200, "data": {"l10Path": "en"}},
              "/v2/data/ItemWeapon": {"code": 200, "data": [{"code": 114501, "weaponType": "Bow"}, {"code": 999, "weaponType": "Bow"}]},
              "/v2/data/ItemArmor": {"code": 200, "data": [{"code": 201101, "armorType": "Chest"}, {"code": 205404, "armorType": "Arm"}]}}
    c, _ = client(routes, tmp_path)
    paths = c.item_paths()
    assert paths[114501] == ["weapons/bow/failnaught"] and paths[201101] == ["armor/chest/shooting-star-jacket"]
    assert paths[205404][0].startswith("armor/arm-accessory/schr")
    assert 999 not in paths                                                            # no English name -> no icon


def test_images_are_downloaded_once_and_misses_are_not_retried(tmp_path):
    seen = []

    def dl(url):
        seen.append(url)
        if "missing" in url:
            raise OSError("404")
        return b"PNG"
    c, _ = client({}, tmp_path, downloads=dl)
    assert c.image("https://x/a.webp") == b"PNG" and c.image("https://x/a.webp") == b"PNG" and seen == ["https://x/a.webp"]
    assert c.image("https://x/missing.webp") is None and c.image("https://x/missing.webp") is None
    assert seen.count("https://x/missing.webp") == 1 and c.image("") is None


def test_portrait_prefers_the_played_skin_and_falls_back_to_the_character(tmp_path):
    seen = []

    def dl(url):
        seen.append(url)
        if "/skins/" in url:
            raise OSError("404")
        return b"ART"
    c, _ = client({}, tmp_path, downloads=dl)
    assert c.portrait(48, 1048003) == b"ART"
    assert seen == [f"{ASSET_BASE}/skins/1048003.webp", f"{ASSET_BASE}/characters/48.webp"]
    seen.clear()
    assert c.portrait(35, 1035000) == b"ART"                                            # the default skin (...000) is never on the site
    assert seen == [f"{ASSET_BASE}/characters/35.webp"]


def test_service_warm_survives_failures(tmp_path):
    from bot.er.service import ErService
    c, _ = client({"/v2/data/Season": SEASONS}, tmp_path)                              # no l10n route -> KeyError path is an ErError
    c._fetch = lambda path: SEASONS if path == "/v2/data/Season" else {"code": 500, "message": "boom"}
    ErService(c).warm()


# --- speed: no fixed 1 s wait between calls, 429 is retried, side-by-side downloads ---------------------------------------
class _Resp:
    def __init__(self, body):
        self._b = body

    def __enter__(self): return self
    def __exit__(self, *a): return False
    def read(self): return self._b


def test_requests_are_only_spaced_by_the_short_gap_and_a_429_is_retried_with_backoff(monkeypatch):
    import json
    import urllib.request
    from bot.er import official
    replies = [{"code": 429, "message": "slow down"}, {"code": 200, "data": "ok"}]
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout=0: _Resp(json.dumps(replies.pop(0)).encode()))
    sleeps, now = [], [100.0]
    c = OfficialClient("key", clock=lambda: now[0], sleep=lambda s: sleeps.append(s))
    assert c._http("/x")["data"] == "ok"
    assert sleeps == [official.RETRY_AFTER_S, official.MIN_INTERVAL_S]                 # one back-off, then only the short gap
    sleeps.clear()
    now[0] = 100.05                                                                    # a request started 0.0 s ago: only the short gap
    c._last_call = now[0]
    replies.append({"code": 200})
    c._http("/y")
    assert sleeps and sleeps[0] <= official.MIN_INTERVAL_S


def test_a_persistent_429_comes_back_as_unavailable_not_a_hang(tmp_path):
    c, _ = client({"/v1/games/1": {"code": 429, "message": "slow down"}}, tmp_path)
    with pytest.raises(ErError):
        c.game_players(1)


def test_rosters_are_fetched_side_by_side_and_one_failure_does_not_lose_the_rest(tmp_path):
    routes = {"/v1/games/1": {"code": 200, "userGames": [{"nickname": "a", "teamNumber": 1}]},
              "/v1/games/2": {"code": 500, "message": "boom"},
              "/v1/games/3": {"code": 200, "userGames": [{"nickname": "b", "teamNumber": 2}]}}
    c, _ = client(routes, tmp_path)
    got = c.game_players_many([1, 2, 3])
    assert got[1][0]["nickname"] == "a" and got[2] == [] and got[3][0]["nickname"] == "b"


def test_prefetch_fills_the_disk_cache_so_drawing_never_waits(tmp_path):
    seen = []
    c, _ = client({}, tmp_path, downloads=lambda url: seen.append(url) or b"IMG")
    c.prefetch([(35, 0), (35, 0), (48, 1048003)], [])
    assert sorted(set(seen)) == sorted({f"{ASSET_BASE}/characters/35.webp", f"{ASSET_BASE}/skins/1048003.webp"})
    seen.clear()
    assert c.portrait(35) == b"IMG" and seen == []                                     # already cached by the prefetch


ARTS = ('{"characters": [{"id": 35, "skins": [{"id": 1035000, "imageUrl": "//cdn/35.png"}, {"id": 1035001, "imageUrl": "https://cdn/35b.png"}, {"id": 1035002}]},'
        ' {"id": 48, "skins": []}]}')


def art_client(tmp_path, listing, downloads=None):
    clock, asked, seen = [0.0], [], []

    def text(url):
        asked.append(url)
        return listing()

    def download(url):
        seen.append(url)
        return (downloads or (lambda u: b"ART"))(url)
    return OfficialClient("key", fetch=Fake({}), clock=lambda: clock[0], cache_dir=tmp_path, text=text, download=download), clock, asked, seen


def test_the_big_picture_is_the_worn_skins_else_the_default_one(tmp_path):
    c, _, asked, seen = art_client(tmp_path, lambda: ARTS)
    assert c.art(35, 1035001) == b"ART" and seen == ["https://cdn/35b.png"]
    assert c.art(35, 1035002) == b"ART" and seen[-1] == "https://cdn/35.png"           # a skin without a picture: the default one
    assert c.art(35) == b"ART" and c.art(48) is None and c.art(999, 1999001) is None
    assert asked == [ART_LIST_URL]                                                     # one list for all of them
    again, _, asked2, _ = art_client(tmp_path, lambda: ARTS)
    assert again.art(35) == b"ART" and asked2 == []                                    # and it is on disk for the next start


@pytest.mark.parametrize("broken", ["<html>", "{}", '{"characters": [{"name": "no id", "skins": [{"imageUrl": "https://x"}]}]}'])
def test_without_the_picture_list_the_small_portraits_are_used(tmp_path, broken):
    c, clock, asked, seen = art_client(tmp_path, lambda: broken)
    assert c.art(35) is None and c.art(48) is None and len(asked) == 1                 # not asked again for every character
    c.prefetch([(35, 0), (48, 0)], [])
    assert sorted(seen) == sorted([f"{ASSET_BASE}/characters/35.webp", f"{ASSET_BASE}/characters/48.webp"])
    clock[0] = 10 ** 7
    c.art(35)
    assert len(asked) == 2                                                             # but some time later it is


def test_prefetch_takes_the_big_pictures_and_leaves_the_small_ones(tmp_path):
    c, _, _, seen = art_client(tmp_path, lambda: ARTS)
    c.prefetch([(35, 0), (48, 0)], [])
    assert sorted(seen) == sorted(["https://cdn/35.png", f"{ASSET_BASE}/characters/48.webp"])


def test_the_tier_emblem_is_the_base_tiers_picture(tmp_path):
    seen = []
    c = OfficialClient("key", fetch=lambda u: {}, cache_dir=tmp_path, download=lambda u: seen.append(u) or b"png")
    assert c.tier_image("플래티넘 2 · 312 RP") == b"png" and seen[-1].endswith("/rank/full/5.png")
    assert c.tier_image("이터니티 · 9위") == b"png" and seen[-1].endswith("/rank/full/8.png")
    assert c.tier_image("") is None and c.tier_image("뭔티어") is None
