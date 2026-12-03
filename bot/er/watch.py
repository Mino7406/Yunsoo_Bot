"""Watches the registered friends' Eternal Return games and notices things worth a remark - a losing streak, a big MMR
swing, getting into (or falling out of) the top ladder places - so 윤수 can speak up first instead of waiting to be asked.

Quiet by design: the first look at someone only records where they are (nothing is announced for old games), each friend
gets at most one remark per cooldown, and one scan produces at most one event per friend."""
import json
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from bot.er import insight
from bot.er.client import ErError
from bot.er.stats import Match, match_summary, parse_match, tier_label

log = logging.getLogger("yunsoo.erwatch")

POLL_S = 300                    # how often the loop looks
COOLDOWN_S = 2 * 3600           # one remark per friend per two hours
GLOBAL_GAP_S = 3600             # and one remark in the whole chat per hour, whoever it is about (never a flood)
MILESTONES = (3, 5, 7, 10, 15)  # streak lengths worth a remark
SWING = 90                      # MMR gained / lost across the new ranked games that counts as news
MAX_PER_SCAN = 2                # never a burst of remarks at once
TIER_ORDER = {"": 0, "데미갓": 1, "이터니티": 2}


@dataclass
class Event:
    kind: str                   # "tier_up" | "tier_down" | "win_streak" | "loss_streak" | "mmr_up" | "mmr_down"
    discord_id: int
    name: str                   # the friend's name as the server knows them
    nickname: str               # their Eternal Return nickname
    facts: str                  # plain facts for the commentary
    newest_game: int = 0
    streak: tuple[str, int] | None = None
    tier: str | None = None
    game_id: int = 0            # the one game the remark (and the card under it) is about


def pick_game(rows: list[Match], kind: str) -> Match:
    """The one game a remark is about: the newest, or for a points swing the game that moved the points most."""
    rows = sorted(rows, key=lambda m: m.game_id, reverse=True)
    if kind in ("mmr_up", "mmr_down"):
        ranked = [m for m in rows[:10] if m.mode == 3 and m.mmr_gain]
        if ranked:
            return max(ranked, key=lambda m: m.mmr_gain) if kind == "mmr_up" else min(ranked, key=lambda m: m.mmr_gain)
    return rows[0]


def standout_game(fresh: list[Match], rows: list[Match]) -> Match | None:
    """A new game that sticks out against this friend's own recent form (no streak needed): a first place after a poor run, a
    last place after a good one, a pile of deaths, a damage number far from their usual. Newest first."""
    history = rows[:10]
    if len(history) < 5:
        return None
    n = len(history)
    avg_rank = sum(m.rank for m in history) / n
    avg_deaths = sum(m.deaths for m in history) / n
    avg_dmg = sum(m.damage for m in history) / n
    for m in sorted(fresh, key=lambda m: m.game_id, reverse=True):
        if (m.rank == 1 and avg_rank >= 3.5) or (avg_dmg and m.damage >= 2 * avg_dmg)                 or m.deaths >= max(6, 2.5 * avg_deaths) or (avg_dmg and m.damage <= 0.35 * avg_dmg)                 or (m.rank >= 7 and avg_rank <= 4.5):
            return m
    return None


class ErWatcher:
    def __init__(self, client, players: Callable[[], list], state_path: Path, clock: Callable[[], float] = time.time,
                 names: Callable[[], dict[int, str]] | None = None, killer_names: Callable[[], dict[str, str]] | None = None):
        self._c = client
        self._players = players            # () -> [ErPlayer]: discord_id, name, nicknames
        self._path = Path(state_path)
        self._clock = clock
        self._names = names or (lambda: {})
        self._killers = killer_names or (lambda: {})
        try:
            self._state: dict[str, dict] = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self._state = {}

    # --- persistence ----------------------------------------------------------------------------------------------
    def _save(self) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._path.write_text(json.dumps(self._state, ensure_ascii=False), encoding="utf-8")
        except OSError:
            log.warning("could not save the watch state to %s", self._path)

    # --- what counts ----------------------------------------------------------------------------------------------
    @staticmethod
    def _streak(rows: list[Match]) -> tuple[str, int]:
        """("win" | "loss", length) of the run the newest games are in."""
        kind = "win" if rows[0].win else "loss"
        n = 0
        for m in rows:
            if m.win != rows[0].win:
                break
            n += 1
        return kind, n

    def _tier(self, nick: str) -> str:
        try:
            ladder = self._c.rank(nick)
        except ErError:
            return ""
        return tier_label(ladder["mmr"], ladder["rank"])

    def _facts(self, rows: list[Match], headline: str, pick: Match) -> str:
        """The remark is about `pick`, the one game on the card under it; the run it is part of is only background."""
        names = self._safe(self._names, {})
        recent = rows[:10]
        n = max(1, len(recent))
        avg_dmg = sum(m.damage for m in recent) / n
        avg_deaths = sum(m.deaths for m in recent) / n
        avg_rank = sum(m.rank for m in recent) / n
        def versus(value: float, avg: float, more: str, less: str) -> str:
            ratio = value / avg if avg else 1.0
            return more if ratio >= 1.4 else less if ratio <= 0.7 else "평소와 비슷"

        lines = ["[카드에 나온 이 한 판]",
                 f"{pick.mode_name} {pick.rank}등으로 {'이김' if pick.win else '짐'}, 실험체 {names.get(pick.character_id, '?')}, "
                 f"개인 킬 {pick.k} 어시 {pick.a} 데스 {pick.deaths}, 팀 전체 킬(TK) {pick.tk}, 딜량 {pick.damage:,}"
                 + (f", 랭크 RP {pick.mmr_gain:+d}" if pick.mode == 3 and pick.mmr_gain else ""),
                 f"[평소 대비 - 이 말만 써도 됨] 딜량 {versus(pick.damage, avg_dmg, '평소보다 훨씬 많음', '평소보다 훨씬 적음')}, "
                 f"데스 {versus(pick.deaths, avg_deaths, '평소보다 훨씬 많음', '평소보다 훨씬 적음')}, "
                 f"등수 {versus(pick.rank, avg_rank, '평소보다 한참 낮음', '평소보다 한참 높음')}",
                 f"[흐름 참고 - 말하지 말 것] {headline}"]
        return chr(10).join(lines)

    @staticmethod
    def _safe(fn, default):
        try:
            return fn()
        except ErError:
            return default

    def _scan(self, player, nick: str, now: float) -> Event | None:
        try:
            raw = self._c.matches(nick, 1, fresh=True).get("matches", [])
        except ErError as e:
            log.info("watch: %s unavailable (%s)", nick, e.kind)
            return None
        rows = [parse_match(r) for r in raw]
        if not rows:
            return None
        st = self._state.get(nick)
        newest = max(m.game_id for m in rows)
        if st is None:                                     # first sight: remember, say nothing about what already happened
            kind, n = self._streak(rows)
            self._state[nick] = {"last_game": newest, "streak_kind": kind, "streak_n": n, "tier": self._tier(nick), "last_at": 0.0}
            self._save()
            return None
        fresh = [m for m in rows if m.game_id > st["last_game"]]
        if not fresh:
            return None
        rows.sort(key=lambda m: m.game_id, reverse=True)
        kind, n = self._streak(rows)
        ranked_new = [m for m in fresh if m.mode == 3]
        swing = sum(m.mmr_gain for m in ranked_new)
        tier = self._tier(nick) if ranked_new else st.get("tier", "")
        event: Event | None = None
        same_run = st.get("streak_kind") == kind
        announced = st.get("streak_n", 0) if same_run else 0

        def make(kind_: str, headline: str, **extra) -> Event:
            pick = extra.pop("pick", None) or pick_game(rows, kind_)
            return Event(kind_, player.discord_id, player.name, nick, self._facts(rows, headline, pick), newest,
                         game_id=pick.game_id, **extra)

        if tier != st.get("tier", "") and TIER_ORDER.get(tier, 0) != TIER_ORDER.get(st.get("tier", ""), 0):
            up = TIER_ORDER.get(tier, 0) > TIER_ORDER.get(st.get("tier", ""), 0)
            label = tier or st.get("tier", "")
            event = make("tier_up" if up else "tier_down",
                         f"방금 {'올라감' if up else '떨어짐'}: {label}{' 진입' if up else '에서 내려옴'} (랭크 순위가 바뀜)", tier=tier)
        elif n >= 3 and n in MILESTONES and n > announced:
            word = "연승" if kind == "win" else "연패"
            event = make(f"{kind}_streak", f"방금 {n}{word} 달성 (새로 {len(fresh)}판 더함)", streak=(kind, n))
        elif abs(swing) >= SWING:
            event = make("mmr_up" if swing > 0 else "mmr_down",
                         f"방금 랭크 {len(ranked_new)}판으로 RP {swing:+d} {'올림' if swing > 0 else '날림'}")
        else:
            sg = standout_game(fresh, rows)
            if sg is not None:
                event = make("standout", "방금 이번 판이 평소와 달리 눈에 띔", pick=sg)
        quiet = now - st.get("last_at", 0.0) < COOLDOWN_S or now - self._state.get("__any__", {}).get("at", 0.0) < GLOBAL_GAP_S
        if event is not None and quiet:
            event = None                                    # too soon after the last remark: swallow it
        # what the state looks like once this scan is settled (an event is only settled by confirm(), so a failed post retries)
        settled = {"last_game": newest, "streak_kind": kind, "streak_n": n if n >= 3 else 0, "tier": tier, "last_at": st.get("last_at", 0.0)}
        if event is None:
            self._state[nick] = settled
            self._save()
        return event

    def check(self) -> list[Event]:
        """One look at every registered friend. Blocking (network): call it from a thread."""
        now = self._clock()
        events: list[Event] = []
        for player in self._players():
            for nick in player.nicknames[:1]:               # a person's main account
                try:
                    event = self._scan(player, nick, now)
                except Exception:
                    log.exception("watch: scanning %s failed", nick)
                    continue
                if event is not None:
                    events.append(event)
        return events[:MAX_PER_SCAN]

    def confirm(self, event: Event) -> None:
        """The remark was posted: settle this friend's state and start their cooldown."""
        self._settle(event, self._clock())
        self._state["__any__"] = {"at": self._clock()}
        self._save()

    def skip(self, event: Event) -> None:
        """Nobody is around to hear it (night, or everyone said good night): settle this friend's state so the event does not
        come back on the next scans, without starting a cooldown (nothing was said)."""
        self._settle(event, self._state.get(event.nickname, {}).get("last_at", 0.0))
        self._save()

    def _settle(self, event: Event, last_at: float) -> None:
        st = self._state.get(event.nickname, {})
        kind, n = event.streak if event.streak else (st.get("streak_kind", "loss"), st.get("streak_n", 0))
        self._state[event.nickname] = {"last_game": event.newest_game, "streak_kind": kind, "streak_n": n,
                                       "tier": event.tier if event.tier is not None else st.get("tier", ""),
                                       "last_at": last_at}
