"""Dump what was said in the bot's channels so its behaviour can be reviewed.

python -m tools.review_chat --since 2026-11-08T13:00 [--channel ID ...]  ->  eval/out/chat_<id>.txt (gitignored)
Uses the bot token over HTTP only (no gateway), so it can run while the bot is online.
"""
import argparse
import asyncio
import datetime
import sys
from pathlib import Path

import discord

from config import load_config

KST = datetime.timezone(datetime.timedelta(hours=9))


async def dump(token: str, channel_ids: list[int], since: datetime.datetime, out: Path) -> None:
    client = discord.Client(intents=discord.Intents.default())
    await client.login(token)
    try:
        for ch_id in channel_ids:
            ch = await client.fetch_channel(ch_id)
            lines = []
            async for m in ch.history(after=since, oldest_first=True, limit=None):
                text = m.content + "".join(f" [첨부:{a.content_type}]" for a in m.attachments)
                text += "".join(f" [스티커:{s.name}]" for s in m.stickers)
                react = " ".join(f"{r.emoji}x{r.count}" for r in m.reactions)
                ref = " (답장)" if m.reference else ""
                lines.append(f"{m.created_at.astimezone(KST):%m-%d %H:%M} {m.author.display_name}({m.author.id}){ref}: {text}"
                             + (f"   <<반응 {react}>>" if react else ""))
            path = out / f"chat_{ch_id}.txt"
            path.write_text("\n".join(lines), encoding="utf-8")
            print(f"{ch_id}: {len(lines)} messages -> {path}")
    finally:
        await client.close()


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    cfg = load_config()
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", default=(datetime.datetime.now(KST) - datetime.timedelta(days=1)).strftime("%Y-%m-%dT%H:%M"))
    ap.add_argument("--channel", type=int, nargs="*", default=sorted(cfg.bot_channel_ids))
    a = ap.parse_args()
    since = datetime.datetime.fromisoformat(a.since).replace(tzinfo=KST)
    out = Path("eval/out")
    out.mkdir(parents=True, exist_ok=True)
    asyncio.run(dump(cfg.discord_token, a.channel, since, out))


if __name__ == "__main__":
    main()
