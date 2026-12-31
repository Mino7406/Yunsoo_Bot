"""League of Legends (Riot Data Dragon + the official Korean patch notes) and Valorant (valorant-api.com + the official
patch notes). Hero facts are the static numbers plus what the latest patch notes changed for that champion/agent."""
import json

from bot.games.common import Cache, PatchEntry, by_mode, html_lines, http_text, riot_patch_entries

DAY = 24 * 3600
LOL_BASE = "https://www.leagueoflegends.com"
VALO_BASE = "https://playvalorant.com"
_LOL_ROLES = {"Fighter": "전사", "Tank": "탱커", "Mage": "마법사", "Assassin": "암살자", "Marksman": "원거리 딜러", "Support": "서포터"}


class LeagueOfLegends:
    key = "lol"
    label = "롤"
    subject = "롤 챔피언"

    def __init__(self, get=http_text):
        self._get = get
        self._cache = Cache()

    def _version(self) -> str:
        return self._cache.get("ver", DAY, lambda: json.loads(self._get("https://ddragon.leagueoflegends.com/api/versions.json"))[0])

    def _champions(self) -> dict[str, dict]:
        def load():
            ver = self._version()
            raw = json.loads(self._get(f"https://ddragon.leagueoflegends.com/cdn/{ver}/data/ko_KR/champion.json"))["data"]
            return {c["name"]: {"title": c.get("title", ""), "tags": c.get("tags", []), "info": c.get("info", {}), "stats": c.get("stats", {}),
                                "ver": ver} for c in raw.values()}
        return self._cache.get("champs", DAY, load)

    def heroes(self) -> list[str]:
        return list(self._champions())

    def patches(self) -> list[PatchEntry]:
        return self._cache.get("patches", 600, lambda: riot_patch_entries(self._get(f"{LOL_BASE}/ko-kr/news/tags/patch-notes/"), LOL_BASE))

    def patch_text(self, entry: PatchEntry) -> list[str]:
        return self._cache.get("text:" + entry.key, 6 * 3600, lambda: html_lines(self._get(entry.url), ("h2",)))

    def facts(self, name: str) -> str:
        c = self._champions().get(name)
        lines = [f"[{name}]"]
        if c:
            i, s = c["info"], c["stats"]
            roles = "·".join(_LOL_ROLES.get(t, t) for t in c["tags"])
            lines.append(f"{c['title']}, 역할 {roles}, 난이도 {i.get('difficulty', '?')}/10 (공격 {i.get('attack', '?')} 방어 {i.get('defense', '?')} 마법 {i.get('magic', '?')})")
            lines.append(f"기본 능력치(게임 버전 {c['ver']}): 체력 {s.get('hp')}, 방어력 {s.get('armor')}, 마법 저항력 {s.get('spellblock')}, "
                         f"공격력 {s.get('attackdamage')}, 사거리 {s.get('attackrange')}, 이동 속도 {s.get('movespeed')}")
            lines.append("(승률·픽률 같은 통계는 이 자료에 없다)")
        return "\n".join(lines)


class Valorant:
    key = "valorant"
    label = "발로란트"
    subject = "발로란트 요원"

    def __init__(self, get=http_text):
        self._get = get
        self._cache = Cache()

    def _agents(self) -> dict[str, dict]:
        def load():
            raw = json.loads(self._get("https://valorant-api.com/v1/agents?language=ko-KR&isPlayableCharacter=true"))["data"]
            return {a["displayName"]: {"role": (a.get("role") or {}).get("displayName", ""), "desc": a.get("description", ""),
                                       "abilities": [(x.get("displayName", ""), x.get("description", "")) for x in a.get("abilities", [])
                                                     if x.get("slot") != "Passive" or x.get("displayName")]} for a in raw}
        return self._cache.get("agents", DAY, load)

    def heroes(self) -> list[str]:
        return list(self._agents())

    def patches(self) -> list[PatchEntry]:
        return self._cache.get("patches", 600, lambda: riot_patch_entries(self._get(f"{VALO_BASE}/ko-kr/news/game-updates/"), VALO_BASE))

    def patch_text(self, entry: PatchEntry) -> list[str]:
        return self._cache.get("text:" + entry.key, 6 * 3600, lambda: html_lines(self._get(entry.url), ("h1", "h2")))

    def facts(self, name: str) -> str:
        a = self._agents().get(name)
        lines = [f"[{name}]"]
        if a:
            lines.append(f"역할 {a['role']}. {a['desc'][:90]}")
            lines.append("스킬: " + ", ".join(n for n, _ in a["abilities"] if n))
            lines.append("(승률·픽률 같은 통계는 이 자료에 없다)")
        return "\n".join(lines)


LOOK_BACK, LOOK_DAYS = 6, 45      # notes read for one hero (most of a game's are small fixes), and how old they may be


def hero_mentions(adapter, name: str, patches: int = 2) -> list[str]:
    """What the newest patch notes that are about this hero say, each block headed by the patch title and, where a game has modes that
    are balanced apart, by the mode."""
    out: list[str] = []
    names, entries = set(adapter.heroes()), adapter.patches()
    for entry in entries[:LOOK_BACK]:
        if entry.day and entries[0].day and (entries[0].day - entry.day).days > LOOK_DAYS:
            break
        got = by_mode(adapter.key, adapter.patch_text(entry), name, names)
        for mode, lines in got:
            out.append(f"[{entry.title} 에서 {name}{' / ' + mode if mode else ''}]")
            out.extend(lines)
        patches -= bool(got)
        if not patches:
            break
    return out
