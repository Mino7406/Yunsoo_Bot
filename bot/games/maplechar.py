"""MapleStory characters from Nexon's Open API (needs NEXON_API_KEY): level, combat power, stats, union, Mu Lung, popularity,
ability, equipment with star force and potential, set effects, HEXA cores. Three stat cards. Every failure is a ProfileError."""
import json
import urllib.parse
from concurrent.futures import ThreadPoolExecutor

from bot.games import cards
from bot.games.common import Cache, http_text
from bot.games.wfprofile import ProfileError

BASE = "https://open.api.nexon.com/maplestory/v1"
_cache = Cache()
FOOTER = "출처: 넥슨 오픈 API (게임 반영까지 약 15분 지연)"
# the slots worth a row, best first (a card shows at most MAX_GEAR of them)
GEAR_ORDER = ("무기", "보조무기", "엠블렘", "모자", "상의", "하의", "장갑", "신발", "망토", "어깨장식", "벨트", "펜던트", "얼굴장식", "눈장식", "귀고리",
              "반지1", "반지2", "반지3", "반지4", "기계 심장", "포켓 아이템", "뱃지", "훈장")
MAX_GEAR = 14
GRADE_TINT = {"레전드리": "#7ec850", "유니크": "#f5b731", "에픽": "#9a6cf0", "레어": "#45b8e8"}   # the game's own potential colours
_PART_CALLS = ("basic", "stat", "popularity", "dojang", "ability", "item-equipment", "set-effect", "hexamatrix")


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


def _call(path: str, key: str, get, **query) -> dict:
    url = f"{BASE}/{path}?{urllib.parse.urlencode(query)}"
    try:
        return json.loads(get(url, {"x-nxopen-api-key": key}))
    except ProfileError:
        raise
    except Exception as e:
        text = str(e)
        if "400" in text and path == "id":
            raise ProfileError("not_found", query.get("character_name", "")) from e
        if "403" in text or "401" in text:
            raise ProfileError("denied", text) from e
        raise ProfileError("unavailable", text) from e


def fetch(name: str, key: str, get=http_text) -> dict:
    """Everything the cards need, as one dict: {"basic": ..., "stat": {name: value}, ...}. A missing part is just empty; only an
    unknown name or a dead API raises."""
    def load():
        ocid = _call("id", key, get, character_name=name).get("ocid")
        if not ocid:
            raise ProfileError("not_found", name)

        def part(p):
            try:
                return p, _call(f"character/{p}", key, get, ocid=ocid)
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


def _grade(g: str | None) -> str:
    return {"레전드리": "레전", "유니크": "유니", "에픽": "에픽", "레어": "레어"}.get(g or "", "")


def _gear(parts: dict) -> list[dict]:
    items = {i["item_equipment_slot"]: i for i in parts.get("item-equipment", {}).get("item_equipment", [])}
    out = [items[s] for s in GEAR_ORDER if s in items and (_num(items[s].get("starforce")) > 0 or items[s].get("potential_option_grade"))]
    return out[:MAX_GEAR]


def card_summary(parts: dict, avatar: bytes | None, ranking: str = "") -> bytes:
    b, st, un, dj = parts["basic"], parts["stat"], parts.get("union", {}), parts.get("dojang", {})
    power = _num(st.get("전투력"))
    guild = b.get("character_guild_name")
    sub = f"{b.get('character_class', '?')} · {b.get('world_name', '?')}" + (f" · {guild}" if guild else "")
    head = f"Lv.{b.get('character_level', '?')} ({_num(b.get('character_exp_rate')):.2f}%)" + (f" · 전투력 {kr_num(power)}" if power else "") + (f" · {ranking}" if ranking else "")
    floor = int(_num(dj.get("dojang_best_floor")))
    union_lv = int(_num(un.get("union_level")))
    stats = [("전투력", kr_num(power) if power else "-"),
             ("유니온", f"Lv.{union_lv:,}" if union_lv else "-"),
             ("무릉도장", f"{floor}층" if floor else "기록 없음"),
             ("인기도", f"{int(_num(parts.get('popularity', {}).get('popularity'))):,}"),
             ("보스 데미지", f"{_num(st.get('보스 몬스터 데미지')):g}%"),
             ("방어율 무시", f"{_num(st.get('방어율 무시')):g}%"),
             ("최종 데미지", f"{_num(st.get('최종 데미지')):g}%"),
             ("스타포스", f"{int(_num(st.get('스타포스')))}")]
    rows = [cards.Row(a.get("ability_value", ""), f"{a.get('ability_grade', '')} 어빌리티", tint=GRADE_TINT.get(a.get("ability_grade"))) for a in parts.get("ability", {}).get("ability_info", [])[:3]]
    return cards.render_card("maple", b.get("character_name", "?"), sub, head, avatar, stats, rows, FOOTER, "어빌리티")


def card_gear(parts: dict, icons: list[bytes | None], avatar: bytes | None = None) -> bytes:
    b, st = parts["basic"], parts["stat"]
    gear = _gear(parts)
    rows = []
    for item, icon in zip(gear, icons):
        stars = int(_num(item.get("starforce")))
        pots = " / ".join(x for x in (_grade(item.get("potential_option_grade")), _grade(item.get("additional_potential_option_grade"))) if x)
        sub = f"{item.get('item_equipment_slot', '')} · {pots or '잠재 없음'}"
        rows.append(cards.Row(item.get("item_name", "?"), sub, stars / 30 if stars else None, f"{stars}성" if stars else "", icon, tint=GRADE_TINT.get(item.get("potential_option_grade"))))
    stats = [("스타포스 합계", f"{int(_num(st.get('스타포스')))}"), ("아케인포스", f"{int(_num(st.get('아케인포스'))):,}"),
             ("어센틱포스", f"{int(_num(st.get('어센틱포스'))):,}"), ("공격력/마력", f"{int(_num(st.get('공격력'))):,} / {int(_num(st.get('마력'))):,}")]
    return cards.render_card("maple", b.get("character_name", "?"), "장비", f"{b.get('character_class', '')} Lv.{b.get('character_level', '?')}", avatar, stats, rows,
                             FOOTER, "착용 장비", max_rows=MAX_GEAR)


def card_growth(parts: dict, avatar: bytes | None = None) -> bytes:
    b, st = parts["basic"], parts["stat"]
    rows = [cards.Row(s.get("set_name", "?"), f"{s.get('total_set_count', 0)}세트 효과 적용") for s in parts.get("set-effect", {}).get("set_effect", [])[:4]]
    cores = sorted(parts.get("hexamatrix", {}).get("character_hexa_core_equipment", []), key=lambda c: -int(_num(c.get("hexa_core_level"))))
    rows += [cards.Row(c.get("hexa_core_name", "?"), f"HEXA {c.get('hexa_core_type', '')}", min(1.0, _num(c.get("hexa_core_level")) / 30), f"Lv.{c.get('hexa_core_level')}")
             for c in cores[:5]]
    stats = [("STR", f"{int(_num(st.get('STR'))):,}"), ("DEX", f"{int(_num(st.get('DEX'))):,}"), ("INT", f"{int(_num(st.get('INT'))):,}"), ("LUK", f"{int(_num(st.get('LUK'))):,}"),
             ("HP", f"{int(_num(st.get('HP'))):,}"), ("크리티컬 확률", f"{_num(st.get('크리티컬 확률')):g}%"), ("크리티컬 데미지", f"{_num(st.get('크리티컬 데미지')):g}%"),
             ("HEXA 코어", f"{len(cores)}개")]
    return cards.render_card("maple", b.get("character_name", "?"), "능력치 · 세트 · HEXA", f"{b.get('character_class', '')} Lv.{b.get('character_level', '?')}", avatar, stats, rows,
                             FOOTER, "세트 효과 · HEXA 코어", max_rows=10)


def cards_for(name: str, key: str, ranking: str = "", get=http_text) -> list[tuple[str, bytes]]:
    """The three PNGs for one character name: [(file name, png)]."""
    parts = fetch(name, key, get)
    gear_icons = cards.fetch_icons([i.get("item_icon") for i in _gear(parts)])
    avatar = cards.fetch_icons([parts["basic"].get("character_image")])[0]
    return [("maple_1.png", card_summary(parts, avatar, ranking)), ("maple_2.png", card_gear(parts, gear_icons, avatar)), ("maple_3.png", card_growth(parts, avatar))]
