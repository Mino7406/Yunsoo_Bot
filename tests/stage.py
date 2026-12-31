"""A whole turn of the bot without Discord, the model or the network: what friends say goes in at the channel, what the bot posts comes out."""
import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from types import SimpleNamespace

import bot.main as main
from bot.er.client import ErError
from bot.er.intent import ErPlayer, ErPlayers
from bot.er.register import NicknameRegistrar
from bot.er.service import ErResult
from bot.games import gameprofiles, maplepick
from bot.games.accounts import GameAccounts
from bot.games.steambook import SteamBook
from bot.people import People, Person
from bot.responder import Outcome
from bot.session import ChannelSession
from config import load_config

BOT, JIWOO, GARAM, REAL = 99, 2, 1, 3


class Channel:
    id = 5
    guild = None

    def __init__(self):
        self.log, self.sent = [], []

    def say(self, author, name, text, reply=None):
        n = len(self.log) + 1
        self.log.append(SimpleNamespace(
            id=n, content=text, author=SimpleNamespace(id=author, bot=author == BOT, display_name=name, name=name, global_name=name), attachments=[], embeds=[],
            stickers=[], mentions=[], components=[], reference=SimpleNamespace(message_id=reply, resolved=None) if reply else None,
            created_at=datetime.now(timezone.utc)))
        return n

    async def history(self, limit=None):
        for m in reversed(self.log[-limit:]):
            yield m

    async def send(self, text="", **kw):
        said = text or next((f"[{type(v).__name__}]" for k, v in kw.items()), "")
        self.sent.append((text, kw))
        return SimpleNamespace(id=self.say(BOT, "윤수봇", said), content=text, delete=lambda: asyncio.sleep(0), edit=lambda content: asyncio.sleep(0))

    def get_partial_message(self, _):
        return None

    @asynccontextmanager
    async def typing(self):
        yield


class Responder:
    """The model's part: ordinary talk is answered with "잡담", and only the words in `people` stand for somebody."""
    stats = {}

    def __init__(self, people=()):
        self.people = set(people)
        self._provider = SimpleNamespace(complete=self.complete)

    def complete(self, system, prompt, max_tokens=0):
        if "[낱말]" not in prompt:
            raise RuntimeError("no model here")                    # everything else falls back on the patterns
        return "사람" if prompt.rsplit("[낱말] ", 1)[1] in self.people else "아님"

    def respond(self, history):
        return Outcome(["잡담"], None, False)

    def greet(self):
        return Outcome(["ㅎㅇ"], None, False)

    def er_refusal(self):
        return Outcome(["귀찮음"], None, False)

    def er_nick_unknown(self):
        return Outcome(["그런 닉 없는데"], None, False)

    def er_nick_giveup(self):
        return Outcome(["됐다"], None, False)

    def er_nick_saved(self):
        return Outcome(["이리 닉 외움"], None, False)

    def er_nick_taken(self, owner):
        return Outcome([f"그거 {owner} 닉임"], None, False)

    def er_ask_nickname(self):
        return Outcome(["이리 닉 뭐임"], None, False)

    def er_ask_nickname_of(self, name):
        return Outcome([f"{name} 이리 닉 뭐임"], None, False)

    def __getattr__(self, name):
        if name.startswith("__") or name in ("know_accounts",):
            raise AttributeError(name)
        return lambda *a, **kw: Outcome([], None, False)


class ErService:
    """Knows the players in `nicks`."""

    def __init__(self, nicks):
        self.nicks = set(nicks)

    def lookup_name(self, nick):
        return nick if nick in self.nicks else None

    def lookup(self, view, nick, day=None, ready=None):
        if nick not in self.nicks:
            raise ErError("notfound")
        return ErResult(view, nick, [(f"{view}.png", f"er {view} {nick}".encode())], "")


def server_says(monkeypatch, answer) -> None:
    """The web answers http_text like this: answer(url) -> the text, or (status, text) for a refusal (packed, as http_text asks for it), or
    an exception when there is no answer."""
    import gzip
    import io
    import urllib.error
    import urllib.request

    def urlopen(req, timeout=None):
        said = answer(req.full_url)
        if isinstance(said, Exception):
            raise said
        if isinstance(said, tuple):
            raise urllib.error.HTTPError(req.full_url, said[0], "no", {"Content-Encoding": "gzip"}, io.BytesIO(gzip.compress(said[1].encode())))
        reply = io.BytesIO(said.encode())
        reply.headers = {}
        return reply
    monkeypatch.setattr(urllib.request, "urlopen", urlopen)


class Stage:
    """`missing`: accounts that do not exist. turn(...) -> what the bot posted: texts, and "game: account (tab)" for every record."""

    def __init__(self, tmp_path, monkeypatch, people=(), missing=(), er_nicks=("찌우", "떠돌이"), characters=("케일", "레이나")):
        friends = People([Person(GARAM, "박가람"), Person(JIWOO, "김지우"), Person(REAL, "우윤수", target=True)])
        self.bot = main.YunsooBot(load_config({"BOT_CHANNEL_ID": "5", "TARGET_USER_ID": str(REAL)}), Responder(people), ChannelSession,
                                  data=SimpleNamespace(people=friends, settings={}, gifs={}, examples=[], facts=[]), store=None)
        self.bot._connection.user = SimpleNamespace(id=BOT, display_name="윤수봇", name="윤수봇", mentioned_in=lambda m: False)
        self.bot.accounts = GameAccounts(tmp_path / "accounts.json")
        self.bot.steam_book = SteamBook(tmp_path / "steam.json")
        self.bot.er_players = ErPlayers([ErPlayer(JIWOO, "김지우", ["찌우"])], set())
        self.bot.registrar = NicknameRegistrar(tmp_path / "er_players.json")
        self.bot.er_service = ErService(er_nicks)
        self.bot.game_adapters = [SimpleNamespace(key="lol", subject="롤 챔피언", heroes=lambda: list(characters), patches=lambda: [])]
        self.channel, self.session, self.missing = Channel(), ChannelSession(debounce_s=0, reply_gap_s=0), set(missing)
        monkeypatch.setattr(self.bot, "get_channel", lambda _: self.channel)
        monkeypatch.setattr(self.bot, "_game_request", lambda *a: None)
        monkeypatch.setattr(main, "split_delays", lambda texts: [0] * len(texts))
        monkeypatch.setattr(main, "TYPING_BEFORE_FIRST_S", 0)
        monkeypatch.setattr(main, "should_answer", lambda *a: True)
        monkeypatch.setattr(gameprofiles, "show", self.show)
        monkeypatch.setattr(maplepick, "pictures", self.pictures)

    def show(self, name, game, account, henrik_key="", get=None, tab="all", **keys):
        if account in self.missing:
            return [gameprofiles.ERRORS["not_found"]], []
        png = f"{game} {account}".encode()
        return [], [(f"{game}.png", gameprofiles.Page(png, game, tab, account) if game in ("lol", "valorant", "overwatch") else png)]

    def pictures(self, owner, names, key=""):
        return names, [("characters1.png", f"{owner}: {' '.join(f'{i}.{n}' for i, n in enumerate(names, 1))}".encode())]

    def turn(self, text, who=JIWOO):
        name = {JIWOO: "지우", GARAM: "가람", REAL: "윤수"}.get(who, "손님")
        self.channel.sent.clear()
        self.session.on_human_message(self.channel.say(who, name, text), invoked=True, direct=True)
        asyncio.run(self.bot._step(5, self.session))
        out = []
        for said, kw in self.channel.sent:
            if kw.get("view") is not None and kw.get("file") is not None:
                button = next(c.custom_id for c in kw["view"].walk_children() if getattr(c, "custom_id", None))
                _, game, _, tab, account = button.split("|", 4)
                out.append(f"{game}: {account} ({tab})")
            elif kw.get("view") is not None:
                out.append("[메뉴]")
            elif kw.get("file") is not None:
                out.append(kw["file"].fp.read().decode())
            else:
                out.append(said)
        return out
