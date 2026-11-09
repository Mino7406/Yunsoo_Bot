"""Refresh persona_data/steam.json from the real 윤수's public Steam profile.

    python -m tools.steam_sync https://steamcommunity.com/id/Feedmehighnoon

Reads only what the public profile page shows. Copy the file to the server with scp (it is not in git)."""
import json
import sys
from pathlib import Path

from bot.steam import fetch_profile, steam_text


def main() -> None:
    if len(sys.argv) < 2:
        sys.exit("usage: python -m tools.steam_sync <steam profile url> [out.json]")
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("persona_data") / "steam.json"
    profile = fetch_profile(sys.argv[1])
    if profile is None:
        sys.exit("could not read a public profile from that page (private, or not a profile)")
    out.write_text(json.dumps(profile, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"saved {out}\n{steam_text(profile)}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    main()
