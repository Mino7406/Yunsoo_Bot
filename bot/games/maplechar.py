"""MapleStory characters from Nexon's Open API (needs NEXON_API_KEY): level, combat power, stats, union, Mu Lung, popularity,
ability, equipment with star force and potential, set effects, HEXA cores. One card (maplecard.py). Every failure is a ProfileError."""
import json
import logging
import urllib.parse
from concurrent.futures import ThreadPoolExecutor

from bot.games import analysis, cards, maplecard
from bot.games.common import Cache, http_error_text, http_status, http_text
from bot.games.maplecard import short_ability, short_set
from bot.games.wfprofile import ProfileError

log = logging.getLogger(__name__)
BASE = "https://open.api.nexon.com/maplestory/v1"
_cache, _looks = Cache(), Cache()
_PART_CALLS = ("basic", "stat", "popularity", "dojang", "ability", "item-equipment", "set-effect", "hexamatrix", "skill")


def kr_num(n: int | float) -> str:
    """65122157 -> "6,512만", 123456789 -> "1억 2,345만" (how Korean players read combat power)."""
    n = int(n)
    if n >= 10 ** 8:
        eok, man = divmod(n, 10 ** 8)
        return f"{eok:,}억 {man // 10 ** 4:,}만" if man // 10 ** 4 else f"{eok:,}억"
    if n >= 10 ** 4:
        return f"{n // 10 ** 4:,}만"
    return f"{n:,}"


def _num(value, default: float = 0) -> float:
    try:
        return float(str(value).replace(",", ""))
    except (TypeError, ValueError):
        return default


# Nexon says 400 to a name nobody has, and to all of this too (openapi.nexon.com/ko/guide/request-api)
_NOT_THE_NAME = {"OPENAPI00005": "denied",                                                          # the key is wrong
                 "OPENAPI00006": "unavailable", "OPENAPI00009": "unavailable", "OPENAPI00010": "unavailable"}   # path, data not ready, game down


def _call(path: str, key: str, get, **query) -> dict:
    url = f"{BASE}/{path}?{urllib.parse.urlencode(query)}"
    try:
        return json.loads(get(url, {"x-nxopen-api-key": key}))
    except ProfileError:
        raise
    except Exception as e:
        status, said = http_status(e), http_error_text(e)
        kind = {401: "denied", 403: "denied", 400: "not_found" if path == "id" else "unavailable"}.get(status, "unavailable")
        if status == 400:
            kind = next((k for code, k in _NOT_THE_NAME.items() if code in said), kind)
        raise ProfileError(kind, f"{e} {said[:200]}".strip()) from e


def fetch(name: str, key: str, get=http_text) -> dict:
    """Everything the cards need, as one dict: {"basic": ..., "stat": {name: value}, ...}. A missing part is just empty; only an
    unknown name or a dead API raises."""
    def load():
        ocid = _call("id", key, get, character_name=name).get("ocid")
        if not ocid:
            raise ProfileError("not_found", name)

        def part(p):
            try:
                more = {"character_skill_grade": "6"} if p == "skill" else {}          # the HEXA skills, for their pictures
                return p, _call(f"character/{p}", key, get, ocid=ocid, **more)
            except ProfileError:
                return p, {}
        with ThreadPoolExecutor(max_workers=len(_PART_CALLS) + 1) as pool:
            fut = pool.submit(lambda: _call("user/union", key, get, ocid=ocid))
            parts = dict(pool.map(part, _PART_CALLS))
            try:
                parts["union"] = fut.result()
            except ProfileError:
                parts["union"] = {}
        if not parts.get("basic"):
            raise ProfileError("unavailable", "basic")
        parts["stat"] = {s["stat_name"]: s["stat_value"] for s in parts.get("stat", {}).get("final_stat", [])}
        return parts
    return _cache.get("maplechar:" + name, 300, load)


def exists(name: str, key: str, get=http_text) -> bool:
    """Does Nexon know a character of this name? Raises when it could not be asked."""
    try:
        return bool(_call("id", key, get, character_name=name).get("ocid"))
    except ProfileError as e:
        if e.kind == "not_found":
            return False
        raise


def others(name: str, key: str, get=http_text) -> list[str]:
    """Other characters of whoever has this one. The key opens nobody's account, but the champions of a union are characters of the same
    person (level 260 and up in the same world, five at most). [] when there are none or it could not be asked."""
    def load():
        ocid = _call("id", key, get, character_name=name).get("ocid")
        found = _call("user/union-champion", key, get, ocid=ocid).get("union_champion") if ocid else None
        return list(dict.fromkeys(c["champion_name"] for c in found or [] if c.get("champion_name")))
    try:
        return [n for n in _cache.get("maplechampions:" + name, 3600, load) if n.casefold() != name.casefold()]
    except Exception as e:
        log.warning("could not read the union champions of a character: %s", e)
        return []


def lineup(names: list[str], key: str = "", get=http_text) -> list[dict]:
    """What the character list shows of each: {"name", "level", "job", "world", "sprite"}, empty where nothing can be had. From Nexon with a
    key, else (or when that fails) from the official ranking page."""
    from bot.games.accounts import maple_data

    def by_key(name):
        ocid = _call("id", key, get, character_name=name).get("ocid")
        b = _call("character/basic", key, get, ocid=ocid)
        return {"level": b["character_level"], "job": b.get("character_class") or "", "world": b.get("world_name") or "", "avatar": b.get("character_image")}

    def by_ranking(name):
        d = maple_data(name, get)
        return {"level": d["level"], "job": d["job"], "world": "", "avatar": d.get("avatar")}

    def one(name):
        for load in ([by_key] if key else []) + [by_ranking]:
            try:
                return _looks.get(name, 600, lambda: load(name))
            except Exception as e:
                log.info("nothing for the list on a character: %r", e)
        return {"level": "", "job": "", "world": "", "avatar": None}
    with ThreadPoolExecutor(max_workers=8) as pool:
        found = list(pool.map(one, names))
    sprites = cards.fetch_icons([f["avatar"] for f in found])
    return [{"name": n, "level": f["level"], "job": f["job"], "world": f["world"], "sprite": s} for n, f, s in zip(names, found, sprites)]


def _int(value) -> int:
    return int(_num(value))


def view(parts: dict, ranking: str = "") -> dict:
    """What maplecard.draw() shows of the replies. ranking: the place on the official ranking ("2,938위"), when it is known."""
    b, st = parts["basic"], parts["stat"]
    items = [i for i in parts.get("item-equipment", {}).get("item_equipment") or [] if i.get("item_equipment_slot")]
    gear = {i["item_equipment_slot"]: {"name": i.get("item_name") or "?", "icon": i.get("item_icon"), "stars": _int(i.get("starforce")),
                                       "grade": i.get("potential_option_grade"), "more": i.get("additional_potential_option_grade")} for i in items}
    main = max(("STR", "DEX", "INT", "LUK"), key=lambda k: _num(st.get(k)))
    attack = max(("공격력", "마력"), key=lambda k: _num(st.get(k)))
    floor, union, power = _int(parts.get("dojang", {}).get("dojang_best_floor")), _int(parts.get("union", {}).get("union_level")), _num(st.get("전투력"))
    percent = [("보스 데미지", "보스 몬스터 데미지"), ("방어율 무시", "방어율 무시"), ("최종 데미지", "최종 데미지"), ("크리티컬 데미지", "크리티컬 데미지")]
    sets = [f"{short_set(s.get('set_name') or '?')} {s.get('total_set_count') or 0}" for s in parts.get("set-effect", {}).get("set_effect") or []]
    icons = {s.get("skill_name"): s.get("skill_icon") for s in parts.get("skill", {}).get("character_skill") or []}
    cores = []
    for k in parts.get("hexamatrix", {}).get("character_hexa_core_equipment") or []:
        names = [k.get("hexa_core_name") or "?", *(x.get("hexa_skill_id") for x in k.get("linked_skill") or [])]
        names += [part.strip() for n in names[:1] for part in n.split("/")]              # one mastery core can carry several skills
        cores.append({"name": names[0], "type": k.get("hexa_core_type") or "", "level": _int(k.get("hexa_core_level")),
                      "icon": next((icons[n] for n in names if icons.get(n)), None)})
    return {"name": b.get("character_name") or "?", "world": b.get("world_name") or "", "job": b.get("character_class") or "?", "guild": b.get("character_guild_name") or "",
            "level": b.get("character_level") or "?", "exp": _num(b.get("character_exp_rate")), "power": kr_num(power) if power else "",
            "records": [("월드 랭킹", ranking or "-"), ("유니온", f"Lv.{union:,}" if union else "-"), ("무릉도장", f"{floor}층" if floor else "기록 없음"),
                        ("인기도", f"{_int(parts.get('popularity', {}).get('popularity')):,}")],
            "stats": [(main, f"{_int(st.get(main)):,}"), (attack, f"{_int(st.get(attack)):,}"),
                      *((label, f"{_num(st.get(key)):g}%") for label, key in percent), ("스타포스", f"{_int(st.get('스타포스')):,}"),
                      ("아케인 / 어센틱", f"{_int(st.get('아케인포스')):,} / {_int(st.get('어센틱포스')):,}")],
            "ability": [(short_ability(a.get("ability_value") or ""), a.get("ability_grade") or "") for a in parts.get("ability", {}).get("ability_info") or []],
            "gear": gear, "sets": " · ".join(sets[:4]), "cores": cores}


def card_for(name: str, key: str, ranking: str = "", get=http_text) -> bytes:
    """The card of one character, as PNG."""
    parts = fetch(name, key, get)
    v = view(parts, ranking)
    pics = cards.fetch_named({"me": parts["basic"].get("character_image"), **{("gear", s): g["icon"] for s, g in v["gear"].items()},
                              **{("core", k["name"]): k["icon"] for k in v["cores"]}})
    best = sorted(v["gear"].items(), key=lambda x: -x[1]["stars"])[:5]
    cards.add_facts([f"{v['name']} / {v['job']} · {v['world']} / Lv.{v['level']} ({v['exp']:.2f}%)", f"전투력 {v['power']}" if v["power"] else "",
                     *(f"{label} {value}" for label, value in [*v["records"], *v["stats"]]), *(f"{a} ({g} 어빌리티)" for a, g in v["ability"]),
                     *(f"{slot} {g['name']} {g['stars']}성 {g['grade'] or '잠재 없음'}" for slot, g in best), analysis.maple(parts)])
    return maplecard.draw(v, pics.get("me"), {k[1]: p for k, p in pics.items() if k[0] == "gear"}, {k[1]: p for k, p in pics.items() if k[0] == "core"})
