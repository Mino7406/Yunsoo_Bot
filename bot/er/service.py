"""One lookup = fetch from dak.gg, draw the card(s), and write down the plain facts the commentary talks about."""
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from bot.er import render
from bot.er.client import DakClient, ErError
from bot.er.stats import (KST, Match, character_rows, duo_rows, match_summary, parse_match, playtime, season_summary)

PLAYTIME_DAYS = 7
DAYS = {"today": (0, "오늘"), "yesterday": (1, "어제"), "2days": (2, "그제")}  # key -> (days back, label)


class ErAssets:
    """render.Assets on top of dak.gg: names, character portraits, item and tier icons (all cached)."""

    def __init__(self, client: DakClient):
        self._c = client

    def _safe(self, loader, key) -> tuple[str, str]:
        try:
            return loader().get(key, ("", ""))
        except ErError:
            return ("", "")

    def char_name(self, cid: int) -> str:
        return self._safe(self._c.characters, cid)[0] or f"실험체 {cid}"

    def portrait(self, cid: int) -> bytes | None:
        return self._c.image(self._safe(self._c.characters, cid)[1])

    def item(self, iid: int) -> bytes | None:
        return self._c.image(self._safe(self._c.items, iid)[1])

    def tier(self, tid: int) -> tuple[str, bytes | None]:
        name, url = self._safe(self._c.tiers, tid)
        return name, self._c.image(url)


@dataclass
class ErResult:
    view: str
    nickname: str
    files: list[tuple[str, bytes]] = field(default_factory=list)
    facts: str = ""  # what the commentary may talk about; plain numbers and names


def _winloss(m: Match) -> str:
    return "승" if m.win else "패"


class ErService:
    def __init__(self, client: DakClient, now=lambda: datetime.now(KST)):
        self._c = client
        self._assets = ErAssets(client)
        self._now = now

    def warm(self) -> None:
        """Load the name/icon lists and the current season ahead of time, so the first request isn't the slow one."""
        for loader in (self._c.current_season, self._c.characters, self._c.tiers, self._c.items):
            try:
                loader()
            except ErError:
                pass

    def lookup_name(self, nickname: str) -> str | None:
        """The nickname as dak.gg spells it, or None if there is no such player. ErError("unavailable") if the site is down."""
        try:
            name = self._c.profile(nickname).get("player", {}).get("name", "")
        except ErError as e:
            if e.kind == "notfound":
                return None
            raise
        return name.strip() or None

    def lookup(self, view: str, nickname: str, day: str | None = None) -> ErResult:
        """Raises ErError (notfound / unavailable) or render.RenderError; the caller turns that into a shrug."""
        if view == "recent":
            return self._recent(nickname, day)
        return getattr(self, f"_{view}")(nickname)

    # --- views --------------------------------------------------------------------------------------------------
    def _recent(self, nick: str, day: str | None = None) -> ErResult:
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
            period, limit = label, 8
        else:
            matches = [parse_match(m) for m in self._c.matches(nick, 1).get("matches", [])]
            period, limit = "최근", 5
        summary = match_summary(matches)
        png = render.render_recent(nick, matches, summary, self._assets, now, period=period, limit=limit)
        lines = [f"{nick} {period} {summary.n}판: 승률 {summary.win_rate * 100:.0f}% ({summary.wins}승), 평균 {summary.avg_rank:.1f}등, "
                 f"평균 KDA {summary.avg_kda:.2f}, 평균 딜량 {summary.avg_damage:,.0f}"]
        for m in matches[:limit]:
            lines.append(f"- {m.mode_name} {_winloss(m)} {m.rank}등 {names(m.character_id)} "
                         f"TK/K/A {m.tk}/{m.k}/{m.a} 데스 {m.deaths} 딜량 {m.damage:,} KDA {m.kda:.2f}")
        if len(matches) > limit:
            shown_wins = sum(m.win for m in matches[:limit])
            lines.append(f"카드에는 최근 {limit}판만 보임: {shown_wins}승 {limit - shown_wins}패 "
                         f"(나머지 {len(matches) - limit}판에 {summary.wins - shown_wins}승)")
        if matches:
            worst = max(matches[:20], key=lambda m: m.deaths)
            lines.append(f"{period} 판 중 데스 최다: {worst.deaths}데스 ({names(worst.character_id)}, {worst.rank}등)")
        return ErResult("recent", nick, [("er_recent.png", png)], "\n".join(lines))

    def _season(self, nick: str) -> ErResult:
        key, sid = self._c.current_season()
        profile = self._c.profile(nick)
        s = season_summary(profile, sid)
        if s is None:
            return ErResult("season", nick, [], f"{nick}: 이번 시즌 기록이 하나도 없음")
        names = {cid: v[0] for cid, v in self._safe_chars().items()}
        chars = character_rows(profile, sid, names)
        png = render.render_season(s, chars, self._assets)
        tier_name = self._assets.tier(s.tier_id)[0]
        lines = [f"{nick} 이번 시즌: 티어 {tier_name} {s.grade or ''} ({s.mmr} MMR, {s.rp} RP), {s.play}게임, 승률 {s.win_rate * 100:.1f}%, "
                 f"TOP3 {s.top3_rate * 100:.0f}%, 평균 {s.avg_rank:.1f}등, KDA {s.kda:.2f}, 평균 딜량 {s.avg_damage:,.0f}, "
                 f"플레이타임 {render.fmt_minutes(s.play_seconds / 60)}"]
        if s.ranked:
            lines.append(f"랭크: {s.ranked.play}게임 승률 {s.ranked.win_rate * 100:.0f}%")
        lines += [f"모드 {m.name}: {m.play}게임 승률 {m.win_rate * 100:.0f}%" for m in s.modes[:3]]
        lines += [f"많이 한 실험체: {c.name} {c.play}게임 승률 {c.win_rate * 100:.0f}%" for c in chars[:3]]
        return ErResult("season", nick, [("er_season.png", png)], "\n".join(lines))

    def _characters(self, nick: str) -> ErResult:
        key, sid = self._c.current_season()
        names = {cid: v[0] for cid, v in self._safe_chars().items()}
        rows = character_rows(self._c.profile(nick), sid, names)
        if not rows:
            return ErResult("characters", nick, [], f"{nick}: 이번 시즌 기록이 하나도 없음")
        png = render.render_characters(nick, rows, self._assets)
        lines = [f"{nick} 이번 시즌 많이 한 실험체:"] + [
            f"- {r.name} {r.play}게임 승률 {r.win_rate * 100:.0f}% 평균 {r.avg_rank:.1f}등 KDA {r.kda:.2f}" for r in rows[:6]]
        return ErResult("characters", nick, [("er_characters.png", png)], "\n".join(lines))

    def _duo(self, nick: str) -> ErResult:
        key, sid = self._c.current_season()
        rows = duo_rows(self._c.profile(nick), sid)
        if not rows:
            return ErResult("duo", nick, [], f"{nick}: 이번 시즌 같이 한 사람 기록이 없음")
        png = render.render_duo(nick, rows)
        lines = [f"{nick} 이번 시즌 같이 많이 한 사람:"] + [
            f"- {r.nickname} {r.play}게임 승률 {r.win_rate * 100:.0f}% 평균 {r.avg_rank:.1f}등" for r in rows[:6]]
        return ErResult("duo", nick, [("er_duo.png", png)], "\n".join(lines))

    def _playtime(self, nick: str) -> ErResult:
        now = self._now()
        since = (now - timedelta(days=2 * PLAYTIME_DAYS)).strftime("%Y-%m-%dT%H:%M:%S.000%z")
        matches = [parse_match(m) for m in self._c.matches_since(nick, since)]
        report = playtime(matches, now, PLAYTIME_DAYS)
        png = render.render_playtime(nick, report)
        key, sid = self._c.current_season()
        s = season_summary(self._c.profile(nick), sid)
        lines = [f"{nick} 최근 {PLAYTIME_DAYS}일 플레이타임: {render.fmt_minutes(report.total)} ({report.games}게임), "
                 f"하루 평균 {render.fmt_minutes(report.avg_per_day)}, 게임당 {render.fmt_minutes(report.avg_per_game)}, "
                 f"최장 연속 {render.fmt_minutes(report.longest_session)}",
                 f"그 전 {PLAYTIME_DAYS}일은 {render.fmt_minutes(report.prev_total)}"]
        if s:
            lines.append(f"이번 시즌 전체: {render.fmt_minutes(s.play_seconds / 60)} ({s.play}게임)")
        return ErResult("playtime", nick, [("er_playtime.png", png)], "\n".join(lines))

    def _safe_chars(self) -> dict[int, tuple[str, str]]:
        try:
            return self._c.characters()
        except ErError:
            return {}
