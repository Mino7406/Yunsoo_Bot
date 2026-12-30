"""Who is on file and which game accounts belong to whom, as a text file to read or correct. Run on the VPS:

    python3 tools/account_list.py [bot folder] [out.txt]

Only reads persona_data. Needs nothing installed, so it also runs from a newer branch than the one the bot is on. Warframe account
codes are not written out (they are private): only that there is one."""
import json
import sys
from pathlib import Path

GAMES = (("er", "이터널 리턴"), ("riot", "라이엇 (롤·발로란트 같이)"), ("lol", "롤"), ("valorant", "발로란트"), ("overwatch", "오버워치"), ("maple", "메이플"),
         ("warframe", "워프레임"), ("steam", "스팀"))
RIOT = {"lol", "valorant"}                      # one Riot ID covers both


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
        for game, account in (entry.get("accounts") or {}).items():
            games.setdefault("warframe" if game.startswith("warframe") else game, {}).setdefault(pid, []).append(account)
        if entry.get("ids"):
            games["warframe"].setdefault(pid, []).append("(계정 코드 등록됨)")
    by_name = {name: pid for pid, name in people.items()}
    for ref, names in read(folder / "steam_friends.json", {}).items():
        if names:
            mine = games["steam"].setdefault(by_name.get(names[0], names[0]), [])
            mine += [x for x in (ref, f"별명: {', '.join(names[1:])}" if names[1:] else "") if x and x not in mine]
    return people, games


def text(people: dict[str, str], games: dict[str, dict[str, list[str]]]) -> str:
    order = sorted(people, key=lambda pid: people[pid])
    out = [f"[명단] {len(people)}명", *(people[pid] for pid in order)]
    for key, label in GAMES:
        known = games.get(key) or {}
        out += ["", f"[{label}] {len(known)}명 등록됨"]
        out += [f"{people.get(pid, pid)} = {', '.join(known[pid])}" for pid in sorted(known, key=lambda p: people.get(p, p))]
        have = set(known) | (set(games["riot"]) if key in RIOT else set())
        missing = [people[pid] for pid in order if pid not in have]
        if missing and key != "riot":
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
