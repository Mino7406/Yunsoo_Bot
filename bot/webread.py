"""Reading a page the friends point to: "이 링크 읽고 정리해줘". The bot opens the link itself and hands the text to the answer step,
so it tells what is on the page instead of guessing. Only public web addresses; never the VPS's own network."""
import ipaddress
import re
import socket
import urllib.parse

from bot.games.common import html_lines, http_text

URL_RE = re.compile(r"https?://[^\s<>\"')\]]+")
_MEDIA_HOST = re.compile(r"(?:^|\.)(?:discordapp\.com|discordapp\.net|discord\.com|tenor\.com|giphy\.com|imgur\.com|redd\.it)$", re.I)
_MEDIA_FILE = re.compile(r"\.(?:png|jpe?g|gif|webp|mp4|mov|webm|mp3|wav|pdf|zip|exe)(?:\?|#|$)", re.I)
_ASK = re.compile(r"읽어|요약|정리|알려|설명|뭐라|내용|확인|봐줘|봐봐|분석|핵심|한줄|짧게|뭔데|뭐임|뭐야|어때|뭔지")
MAX_CHARS = 6000


def link_request(text: str) -> str | None:
    """A message that hands over a web page and asks about it: the first usable link, else None."""
    urls = URL_RE.findall(text)
    if not urls or not _ASK.search(URL_RE.sub(" ", text)):
        return None
    for u in urls:
        host = urllib.parse.urlsplit(u).hostname or ""
        if not _MEDIA_HOST.search(host) and not _MEDIA_FILE.search(u):
            return u.rstrip(".,~!?")
    return None


def public(url: str) -> bool:
    """http(s) and a host that resolves only to public addresses (no localhost, LAN, metadata endpoint)."""
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return False
    try:
        infos = socket.getaddrinfo(parts.hostname, parts.port or (443 if parts.scheme == "https" else 80))
        return bool(infos) and all(ipaddress.ip_address(i[4][0]).is_global for i in infos)
    except (OSError, ValueError):
        return False


def read(url: str, get=http_text, check=public) -> list[str]:
    """The visible text of the page as a few facts for the answer step (title first, then the body up to MAX_CHARS)."""
    if not check(url):
        raise ValueError("not a public address")
    lines = html_lines(get(url))
    out, size = [f"주소: {url}"], 0
    for line in lines:
        if len(line) < 4:
            continue
        size += len(line)
        out.append(line[:400])
        if size > MAX_CHARS:
            break
    return out
