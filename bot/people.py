"""Who is who in the server: Discord ID -> real name, the owner's note, and traits summarized from KakaoTalk."""
import json
from dataclasses import dataclass
from pathlib import Path


@dataclass
class Person:
    discord_id: int
    name: str
    note: str = ""
    traits: str = ""
    target: bool = False  # the real 윤수


class People:
    def __init__(self, people: list[Person]):
        self._by_id = {p.discord_id: p for p in people}

    @classmethod
    def load(cls, path: Path) -> "People":
        if not path.exists():
            return cls([])
        rows = json.loads(path.read_text(encoding="utf-8"))
        return cls([Person(int(r["discord_id"]), r["name"], r.get("note", ""), r.get("traits", ""),
                           bool(r.get("target"))) for r in rows])

    def name_for(self, discord_id: int, fallback: str) -> str:
        p = self._by_id.get(discord_id)
        return p.name if p else fallback

    def id_map(self) -> dict[str, int]:
        """Name -> Discord id, for the full name and the given name ("이희건" and "희건")."""
        out: dict[str, int] = {}
        for p in self._by_id.values():
            out[p.name] = p.discord_id
            if len(p.name) == 3 and p.name[1:] != "윤수":
                out[p.name[1:]] = p.discord_id
        return out

    def rename(self, discord_id: int, name: str, path: Path) -> None:
        """Somebody's real name from now on, on file too. Whoever was not among the people yet is added."""
        rows = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
        row = next((r for r in rows if int(r["discord_id"]) == discord_id), None)
        if row is None:
            rows.append({"discord_id": discord_id, "name": name})
        else:
            row["name"] = name
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(path)
        if discord_id in self._by_id:
            self._by_id[discord_id].name = name
        else:
            self._by_id[discord_id] = Person(discord_id, name)

    def names(self) -> list[str]:
        return [p.name for p in self._by_id.values()]

    def roster_text(self) -> str:
        lines = []
        for p in self._by_id.values():
            bits = [b for b in (p.note, p.traits) if b]
            lines.append(f"- {p.name}: " + " / ".join(bits) if bits else f"- {p.name}")
        return "\n".join(lines)
