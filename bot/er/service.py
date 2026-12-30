"""One lookup = fetch from the official API, draw the card(s), and write down the plain facts the commentary talks about."""
import io
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta

from PIL import Image

from bot.er import insight, render
from bot.er.client import ErError
from bot.er.official import OfficialClient
from bot.er.watch import pick_game
from bot.er.stats import (COBALT, KST, NORMAL, RANKED, Match, character_rows, duo_rows, match_summary, parse_match, playtime, season_summary, tier_label,
                          tier_text)

PLAYTIME_DAYS = 7
SEASON_SINCE = "2000-01-01T00:00:00.000+0900"  # "as far back as the pages go"
SEASON_PAGES = 12  # 10 games a page, one request a second
DUO_GAMES = 8      # each game needs its own request for the full roster
MODES = {"rank": (RANKED, "랭크"), "normal": (NORMAL, "일반"), "cobalt": (COBALT, "코발트")}   # the views of one mode's last games
MODE_GAMES, MODE_PAGES = 20, 12
DAYS = {"today": (0, "오늘"), "yesterday": (1, "어제"), "2days": (2, "그제")}  # key -> (days back, label)


class ErAssets:
    """render.Assets: Korean names from the game's localisation file, character pictures from dak.gg, portraits and item icons
    from ercraft.net (all cached)."""

    def __init__(self, client: OfficialClient):
        self._c = client

    def char_name(self, cid: int) -> str:
        try:
            return self._c.character_names().get(cid) or f"실험체 {cid}"
        except ErError:
            return f"실험체 {cid}"

    def portrait(self, cid: int, skin: int = 0) -> bytes | None:
        return self._c.portrait(cid, skin)

    def art(self, cid: int, skin: int = 0) -> bytes | None:
        get = getattr(self._c, "art", None)
        return get(cid, skin) if get else None

    def tier_image(self, tier: str) -> bytes | None:
        get = getattr(self._c, "tier_image", None)
        try:
            return get(tier) if get else None
        except ErError:
            return None

    def item(self, iid: int) -> bytes | None:
        try:
            return self._c.item_icon(iid)
        except ErError:
            return None

    def prefetch(self, matches: list[Match] = (), characters: list[tuple[int, int]] = ()) -> None:
        """Download everything a card is about to draw side by side, so the drawing itself never waits on the network."""
        try:
            self._c.prefetch([(m.character_id, m.skin_code) for m in matches] + list(characters),
                             [iid for m in matches for iid, _ in m.items])
        except ErError:
            pass


@dataclass
class ErResult:
    view: str
    nickname: str
    files: list[tuple[str, bytes]] = field(default_factory=list)
    facts: str = ""  # what the commentary may talk about; plain numbers and names


def _winloss(m: Match) -> str:
    return "승" if m.win else "패"


class ErService:
    def __init__(self, client: OfficialClient, now=lambda: datetime.now(KST)):
        self._c = client
        self._assets = ErAssets(client)
        self._now = now

    def warm(self) -> None:
        """Load the name/icon lists and the current season ahead of time, so the first request isn't the slow one."""
        for loader in (self._c.current_season, self._c.character_names, self._c.item_paths):
            try:
                loader()
            except ErError:
                pass

    def watch_card(self, nick: str, kind: str = "", game_id: int = 0, scale: float = 0.8) -> bytes:
        """The one game a remark is about, as a small card in the same design as the stats card: the newest game, or for a
        points swing the game that moved the points most. Raises ErError / RenderError."""
        matches = [parse_match(m) for m in self._c.matches(nick, 1, fresh=True).get("matches", [])]
        if not matches:
            raise render.RenderError("no games")
        matches.sort(key=lambda m: m.game_id, reverse=True)
        pick = next((m for m in matches if m.game_id == game_id), None) or pick_game(matches, kind)
        self._assets.prefetch([pick], [])
        png = render.render_recent(nick, [pick], match_summary([pick]), self._assets, self._now(), limit=1, compact=True)
        img = Image.open(io.BytesIO(png))
        out = io.BytesIO()
        img.resize((round(img.width * scale), round(img.height * scale)), Image.LANCZOS).save(out, "PNG", optimize=True)
        return out.getvalue()

    def lookup_name(self, nickname: str) -> str | None:
        """The nickname as the game spells it, or None if there is no such player. ErError("unavailable") if the API is down."""
        try:
            name = self._c.player_name(nickname)
        except ErError as e:
            if e.kind == "notfound":
                return None
            raise
        return name.strip() or None

    def lookup(self, view: str, nickname: str, day: str | None = None, ready: Callable[[ErResult], None] | None = None) -> ErResult:
        """Raises ErError (notfound / unavailable) or render.RenderError; the caller turns that into a shrug.
        `ready`, if given, is called with the facts (no card yet) the moment they are known, before the slow card drawing,
        so the commentary can be written while the card is still being drawn."""
        if view == "recent" or view in MODES:
            return self._recent(nickname, day, ready, view)
        return getattr(self, f"_{view}")(nickname, ready)

    @staticmethod
    def _finish(view: str, nick: str, facts: str, filename: str, draw: Callable[[], bytes],
                ready: Callable[[ErResult], None] | None) -> ErResult:
        if ready is not None:
            ready(ErResult(view, nick, [], facts))
        return ErResult(view, nick, [(filename, draw())], facts)

    # --- views --------------------------------------------------------------------------------------------------
    def _mode_games(self, nick: str, mode: int) -> list[Match]:
        """The last games of one mode, as many pages back as that takes."""
        out: list[Match] = []
        for page in range(1, MODE_PAGES + 1):
            got = self._c.matches(nick, page)
            out += [m for m in map(parse_match, got.get("matches", [])) if m.mode == mode]
            if len(out) >= MODE_GAMES or not got.get("next"):
                break
        return out[:MODE_GAMES]

    def _recent(self, nick: str, day: str | None = None, ready=None, view: str = "recent") -> ErResult:
        now = self._now()
        names = self._assets.char_name
        if day:
            offset, label = DAYS[day]
            target = (now - timedelta(days=offset)).date()
            since = datetime.combine(target, datetime.min.time(), KST).strftime("%Y-%m-%dT%H:%M:%S.000%z")
            matches = [m for m in map(parse_match, self._c.matches_since(nick, since))
                       if m.started is not None and m.started.astimezone(KST).date() == target]
            if not matches:
                return ErResult("recent", nick, [], f"{nick}: {label}는 한 판도 안 했음 (기록 없음)")
            period, limit = label, render.SHOWN
        elif view in MODES:
            matches, period, limit = self._mode_games(nick, MODES[view][0]), f"{MODES[view][1]} 최근", render.SHOWN
        else:
            first = self._c.matches(nick, 1)                                          # 10 games a page: two make the 20 the card counts
            more = self._c.matches(nick, 2) if first.get("next") else {}
            matches = [parse_match(m) for m in [*first.get("matches", []), *more.get("matches", [])]]
            period, limit = "최근", render.SHOWN
        summary = match_summary(matches)
        lines = [f"{nick} {period} {summary.n}판: 승률 {summary.win_rate * 100:.0f}% ({summary.wins}승), 평균 {summary.avg_rank:.1f}등, "
                 f"평균 KDA {summary.avg_kda:.2f}, 평균 딜량 {summary.avg_damage:,.0f}"]
        for m in matches[:limit]:
            lines.append(f"- {m.mode_name} {_winloss(m)} {m.rank}등 {names(m.character_id)} "
                         f"TK/K/A {m.tk}/{m.k}/{m.a} 데스 {m.deaths} 딜량 {m.damage:,} KDA {m.kda:.2f}")
        if len(matches) > limit:
            shown_wins = sum(m.win for m in matches[:limit])
            lines.append(f"카드에는 최근 {limit}판만 보임: {shown_wins}승 {limit - shown_wins}패 "
                         f"(나머지 {len(matches) - limit}판에 {summary.wins - shown_wins}승)")
        lines += self._points(matches, limit)
        if matches:
            worst = max(matches[:20], key=lambda m: m.deaths)
            lines.append(f"{period} 판 중 데스 최다: {worst.deaths}데스 ({names(worst.character_id)}, {worst.rank}등)")

        def draw() -> bytes:
            self._assets.prefetch(matches[:limit], [(m.character_id, m.skin_code) for m in matches])
            return render.render_recent(nick, matches, summary, self._assets, now, period=period, limit=limit,
                                        level=matches[0].account_level if matches else 0, **self._standing(nick))
        return self._finish(view, nick, "\n".join(lines), "er_recent.png", draw, ready)

    def _season_games(self, nick: str) -> tuple[int, str, list[Match]]:
        """This season's games we can see (the API pages 10 at a time, so a long season is only partly covered).
        Ranked games carry the season id; normal/cobalt/union games carry 0, so those count when they started after the season did."""
        name, sid = self._c.current_season()
        begin = self._c.season_start()
        raw = self._c.matches_since(nick, SEASON_SINCE, SEASON_PAGES)
        games = []
        for m in map(parse_match, raw):
            if m.season_id == sid or (m.season_id == 0 and m.started is not None and (begin is None or m.started >= begin)):
                games.append(replace(m, season_id=sid))
        return sid, name, games

    def _ladder(self, nick: str) -> dict:
        try:
            return self._c.rank(nick)
        except ErError:
            return {"mmr": 0, "rank": 0}

    def _standing(self, nick: str) -> dict:
        """The rank part of a card's header."""
        ladder = self._ladder(nick)
        try:
            season = self._c.current_season()[0]
        except ErError:
            season = ""
        return {"season": season, "mmr": ladder["mmr"], "ladder_rank": ladder["rank"], "tier_label": tier_label(ladder["mmr"], ladder["rank"]),
                "tier_text": tier_text(ladder["mmr"], ladder["rank"])}

    def _who(self, nick: str, matches: list[Match]) -> dict:
        """The header of a card that is not about characters: rank, level and the character played last."""
        last = matches[0] if matches else None
        return {"assets": self._assets, "hero": (last.character_id, last.skin_code) if last else (0, 0), "level": last.account_level if last else 0,
                **self._standing(nick)}

    def _season(self, nick: str, ready=None) -> ErResult:
        sid, season_name, games = self._season_games(nick)
        ladder = self._ladder(nick)
        s = season_summary(games, sid, nick, ladder["mmr"], ladder["rank"])
        if s is None:
            return ErResult("season", nick, [], f"{nick}: 이번 시즌 기록이 하나도 없음")
        names = self._safe_names()
        chars = character_rows(games, sid, names)
        rank_txt = (f"랭크 {s.mmr:,} RP, 등급 {s.tier_text} (랭킹 {s.ladder_rank:,}위)" if s.ladder_rank
                    else "랭크 기록 없음")
        lines = [f"{nick} 이번 시즌({season_name}) 최근 {s.play}판 기준: {rank_txt}, "
                 f"승률 {s.win_rate * 100:.1f}% ({s.win}승), TOP3 {s.top3_rate * 100:.0f}%, 평균 {s.avg_rank:.1f}등, KDA {s.kda:.2f}, "
                 f"평균 딜량 {s.avg_damage:,.0f}, 플레이타임 {render.fmt_minutes(s.play_seconds / 60)}"]
        if s.ranked:
            lines.append(f"랭크: {s.ranked.play}게임 승률 {s.ranked.win_rate * 100:.0f}%")
        lines += [f"모드 {m.name}: {m.play}게임 승률 {m.win_rate * 100:.0f}%" for m in s.modes[:3]]
        lines += [f"많이 한 실험체: {c.name} {c.play}게임 승률 {c.win_rate * 100:.0f}%" for c in chars[:3]]
        lines += self._points(games)

        def draw() -> bytes:
            self._assets.prefetch([], [(c.character_id, c.skin_code) for c in chars[:render.SEASON_CHARS]])
            return render.render_season(s, chars, self._assets, season_name)
        return self._finish("season", nick, "\n".join(lines), "er_season.png", draw, ready)

    def _characters(self, nick: str, ready=None) -> ErResult:
        sid, _, games = self._season_games(nick)
        names = self._safe_names()
        rows = character_rows(games, sid, names)
        if not rows:
            return ErResult("characters", nick, [], f"{nick}: 이번 시즌 기록이 하나도 없음")
        lines = [f"{nick} 이번 시즌 최근 {len(games)}판 중 많이 한 실험체:"] + [
            f"- {r.name} {r.play}게임 승률 {r.win_rate * 100:.0f}% 평균 {r.avg_rank:.1f}등 KDA {r.kda:.2f}" for r in rows[:6]]

        def draw() -> bytes:
            self._assets.prefetch([], [(r.character_id, r.skin_code) for r in rows[:render.CHAR_ROWS]])
            return render.render_characters(nick, rows, self._assets, len(games), games[0].account_level, **self._standing(nick))
        return self._finish("characters", nick, "\n".join(lines), "er_characters.png", draw, ready)

    def _duo(self, nick: str, ready=None) -> ErResult:
        mine = [parse_match(m) for m in self._c.matches(nick, 1).get("matches", [])][:DUO_GAMES]
        rosters = self._c.game_players_many([m.game_id for m in mine])
        teams = {m.game_id: [p.get("nickname", "") for p in rosters.get(m.game_id, []) if p.get("teamNumber") == m.team_number]
                 for m in mine}
        rows = duo_rows(mine, teams, nick)
        if not rows:
            return ErResult("duo", nick, [], f"{nick}: 최근 같이 한 사람 기록이 없음 (혼자 한 판뿐)")
        lines = [f"{nick} 최근 {len(mine)}판에서 같이 한 사람:"] + [
            f"- {r.nickname} {r.play}게임 승률 {r.win_rate * 100:.0f}% 평균 {r.avg_rank:.1f}등" for r in rows[:6]]
        return self._finish("duo", nick, "\n".join(lines), "er_duo.png", lambda: render.render_duo(nick, rows, len(mine), **self._who(nick, mine)), ready)

    def _playtime(self, nick: str, ready=None) -> ErResult:
        now = self._now()
        since = (now - timedelta(days=2 * PLAYTIME_DAYS)).strftime("%Y-%m-%dT%H:%M:%S.000%z")
        matches = [parse_match(m) for m in self._c.matches_since(nick, since)]
        report = playtime(matches, now, PLAYTIME_DAYS)
        lines = [f"{nick} 최근 {PLAYTIME_DAYS}일 플레이타임: {render.fmt_minutes(report.total)} ({report.games}게임), "
                 f"하루 평균 {render.fmt_minutes(report.avg_per_day)}, 게임당 {render.fmt_minutes(report.avg_per_game)}, "
                 f"최장 연속 {render.fmt_minutes(report.longest_session)}",
                 f"그 전 {PLAYTIME_DAYS}일은 {render.fmt_minutes(report.prev_total)}"]
        return self._finish("playtime", nick, "\n".join(lines), "er_playtime.png", lambda: render.render_playtime(nick, report, **self._who(nick, matches)), ready)

    def _points(self, games: list[Match], shown: int | None = None) -> list[str]:
        """The exact observations about these games ("핵심 포인트") as fact lines; empty when nothing stands out."""
        try:
            killers = self._c.killer_names()
        except ErError:
            killers = {}
        block = insight.facts_block(insight.points(games, self._safe_names(), killers, shown))
        return block.split("\n") if block else []

    def _safe_names(self) -> dict[int, str]:
        try:
            return self._c.character_names()
        except ErError:
            return {}
