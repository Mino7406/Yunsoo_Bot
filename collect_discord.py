"""봇이 볼 수 있는 서버 채널의 과거 기록에서 특정 유저의 메시지를 모은다.

각 메시지마다 바로 앞의 대화(맥락)도 함께 저장해서, 나중에 '이런 말에 이렇게 답한다'
형태로 말투를 학습시키는 데 쓴다. 결과는 data/ 폴더(깃에 안 올라감)에 JSONL로 저장된다.

실행:  python collect_discord.py
"""
import json
import os
import sys
from collections import deque
from datetime import datetime
from pathlib import Path

import discord
from dotenv import load_dotenv

CONTEXT_SIZE = 6  # 대상 메시지 앞에 같이 저장할 메시지 수

sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # channel names contain emoji
load_dotenv(".env")
TOKEN = os.getenv("DISCORD_TOKEN", "").strip()
TARGET_ID = int(os.getenv("TARGET_USER_ID", "339993938679169024"))
GUILD_ID = os.getenv("GUILD_ID", "").strip()
# 쉼표로 구분한 채널 ID. 지정하면 그 채널(과 그 채널의 스레드)만 수집
CHANNEL_IDS = {int(x) for x in os.getenv("CHANNEL_IDS", "").replace(" ", "").split(",") if x}

if not TOKEN:
    sys.exit(".env 에 DISCORD_TOKEN 을 넣어 주세요 (.env.example 참고).")

intents = discord.Intents.default()
intents.message_content = True  # 개발자 포털 Bot 탭에서 Message Content Intent 도 켜야 함
client = discord.Client(intents=intents)


def to_text(msg: discord.Message) -> str:
    parts = [msg.content] if msg.content else []
    parts += [f"[첨부:{a.filename}]" for a in msg.attachments]
    parts += [f"[스티커:{s.name}]" for s in msg.stickers]
    if msg.embeds and not parts:
        parts.append("[임베드]")
    return " ".join(parts)


def media_info(msg: discord.Message) -> dict:
    """GIF/이미지/이모지 재사용을 위한 상세 정보. 텐서(Tenor) GIF는 본문 링크 + gifv 임베드로 온다."""
    info = {}
    if msg.attachments:
        info["attachments"] = [{"filename": a.filename, "url": a.url,
                                "content_type": a.content_type} for a in msg.attachments]
    embeds = []
    for e in msg.embeds:
        d = {"type": e.type, "url": e.url, "title": e.title,
             "provider": e.provider.name if e.provider else None}
        if e.video and e.video.url:
            d["video"] = e.video.url
        if e.thumbnail and e.thumbnail.url:
            d["thumbnail"] = e.thumbnail.url
        embeds.append({k: v for k, v in d.items() if v})
    if embeds:
        info["embeds"] = embeds
    if msg.stickers:
        info["stickers"] = [{"name": s.name, "id": s.id} for s in msg.stickers]
    return info


def readable(ch, me) -> bool:
    perms = ch.permissions_for(me)
    return perms.view_channel and perms.read_message_history


async def iter_channels(guild: discord.Guild):
    """텍스트 채널, 음성 채널 채팅, 포럼/채널의 스레드(보관된 것 포함)."""
    me = guild.me
    seen = set()

    def wanted(ch):
        return not CHANNEL_IDS or ch.id in CHANNEL_IDS

    for ch in list(guild.text_channels) + list(guild.voice_channels):
        if wanted(ch) and readable(ch, me):
            seen.add(ch.id)
            yield ch
    parents = list(guild.text_channels) + list(guild.forums)
    for parent in parents:
        if not wanted(parent):
            continue
        if not readable(parent, me):
            continue
        threads = list(parent.threads)
        try:
            async for t in parent.archived_threads(limit=None):
                threads.append(t)
        except discord.Forbidden:
            pass
        for t in threads:
            if t.id not in seen:
                seen.add(t.id)
                yield t


async def collect():
    guilds = client.guilds
    if GUILD_ID:
        guilds = [g for g in guilds if str(g.id) == GUILD_ID]
    if not guilds:
        print("수집할 서버가 없어요. 봇을 서버에 초대했는지, GUILD_ID 가 맞는지 확인해 주세요.")
        return

    out_dir = Path("data")
    out_dir.mkdir(exist_ok=True)
    out_path = out_dir / f"discord_{TARGET_ID}_{datetime.now():%Y%m%d_%H%M%S}.jsonl"
    total = 0
    with out_path.open("w", encoding="utf-8") as f:
        for guild in guilds:
            print(f"== 서버: {guild.name}")
            async for ch in iter_channels(guild):
                count = scanned = 0
                ctx = deque(maxlen=CONTEXT_SIZE)
                try:
                    async for msg in ch.history(limit=None, oldest_first=True):
                        scanned += 1
                        text = to_text(msg)
                        if msg.author.id == TARGET_ID and text:
                            f.write(json.dumps({
                                "guild": guild.name,
                                "channel": getattr(ch, "name", str(ch.id)),
                                "time": msg.created_at.isoformat(),
                                "reply_to": msg.reference.message_id if msg.reference else None,
                                "context": list(ctx),
                                "text": text,
                                **media_info(msg),
                            }, ensure_ascii=False) + "\n")
                            count += 1
                        if text:
                            ctx.append({"author": msg.author.display_name,
                                        "is_target": msg.author.id == TARGET_ID,
                                        "text": text})
                except discord.Forbidden:
                    print(f"  #{ch} 권한 없음, 건너뜀")
                    continue
                if scanned:
                    print(f"  #{ch}: {scanned}개 중 {count}개")
                total += count
    print(f"\n완료: 메시지 {total}개 -> {out_path}")


@client.event
async def on_ready():
    print(f"{client.user} 로 로그인")
    try:
        await collect()
    finally:
        await client.close()


if __name__ == "__main__":
    client.run(TOKEN, log_handler=None)
