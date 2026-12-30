"""Who is on file and which game accounts belong to whom, as a text file to read or correct. Run on the VPS:

    python3 tools/account_list.py [bot folder] [out.txt]

/설정 > 등록 현황 shows the same. Only reads persona_data. Needs nothing installed, so it also runs from a newer branch than the one the
bot is on. Warframe account codes are not written out (they are private): only that there is one."""
import json
import sys
from pathlib import Path

GAMES = (("er", "이터널 리턴"), ("lol", "롤"), ("valorant", "발로란트"), ("overwatch", "오버워치"), ("maple", "메이플"), ("warframe", "워프레임"), ("steam", "스팀"))
RIOT = ("lol", "valorant")                      # one Riot ID covers both


def read(path: Path, empty):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return empty


def collect(folder: Path) -> tuple[dict[str, str], dict[str, dict[str, list[str]]]]:
    """({Discord id: name}, {game: {Discord id or name: accounts}})."""
    people = {str(r["discord_id"]): r["name"] for r in read(folder / "people.json", [])}
    games: dict[str, dict[str, list[str]]] = {key: {} for key, _ in GAMES}
    for r in read(folder / "er_players.json", []):
        people.setdefault(str(r["discord_id"]), r["name"])
        if r.get("nicknames"):
            games["er"][str(r["discord_id"])] = list(r["nicknames"])
    for pid, entry in read(folder / "game_accounts.json", {}).items():
        people.setdefault(pid, entry.get("name") or pid)
        accounts = entry.get("accounts") or {}
        for game, account in accounts.items():
            of = [g for g in RIOT if g not in accounts] if game == "riot" else ["warframe" if game.startswith("warframe") else game]
            for g in of:
                games.setdefault(g, {}).setdefault(pid, []).append(account)
        if entry.get("maples"):                  # one person has several characters
            games["maple"].setdefault(pid, []).extend(entry["maples"])
        if entry.get("ids"):
            games["warframe"].setdefault(pid, []).append("(계정 코드 등록됨)")
    by_name: dict[str, str] = {}
    for pid, name in people.items():
        if len(name) == 3:                       # friends are also written down by their given name
            by_name[name[1:]] = "" if name[1:] in by_name else pid
    by_name |= {name: pid for pid, name in people.items()}
    for ref, names in read(folder / "steam_friends.json", {}).items():
        if names:
            pid = next((by_name[n] for n in names if by_name.get(n)), names[0])
            others = [n for n in names if n != people.get(pid, pid)]
            mine = games["steam"].setdefault(pid, [])
            mine += [x for x in (ref, f"별명: {', '.join(others)}" if others else "") if x and x not in mine]
    return people, games


def sections(people: dict[str, str], games: dict[str, dict[str, list[str]]]) -> list[tuple[str, list[tuple[str, str]], list[str]]]:
    """For every game: (its name, [(who, the accounts)], who has none on file)."""
    out = []
    for key, label in GAMES:
        known = games.get(key) or {}
        rows = sorted((people.get(pid, pid), ", ".join(accounts)) for pid, accounts in known.items())
        out.append((label, rows, sorted(name for pid, name in people.items() if pid not in known)))
    return out


def text(people: dict[str, str], games: dict[str, dict[str, list[str]]]) -> str:
    out = [f"[명단] {len(people)}명", *sorted(people.values())]
    for label, rows, missing in sections(people, games):
        out += ["", f"[{label}] {len(rows)}명 등록됨", *(f"{name} = {accounts}" for name, accounts in rows)]
        if missing:
            out.append(f"(아직 없음: {', '.join(missing)})")
    return "\n".join(out) + "\n"


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    folder = Path(sys.argv[1] if len(sys.argv) > 1 else ".") / "persona_data"
    if not folder.is_dir():
        sys.exit(f"{folder} 가 없음")
    said = text(*collect(folder))
    if len(sys.argv) > 2:
        Path(sys.argv[2]).write_text(said, encoding="utf-8-sig")   # (the mark lets Notepad read it right)
    print(said)


if __name__ == "__main__":
    main()
