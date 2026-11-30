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

    def _facts(self, rows: list[Match], headline: str) -> str:
        names = self._safe(self._names, {})
        s = match_summary(rows[:10])
        kda = (sum(m.k for m in rows[:10]) + sum(m.a for m in rows[:10])) / max(1, sum(m.deaths for m in rows[:10]))   # same maths as the key points
        lines = [headline, f"최근 {s.n}판: {s.wins}승, 평균 {s.avg_rank:.1f}등, KDA {kda:.2f}"]
        for m in rows[:5]:
            lines.append(f"- {m.mode_name} {'승' if m.win else '패'} {m.rank}등 {names.get(m.character_id, '?')} "
                         f"{m.k}킬 {m.deaths}데스 딜량 {m.damage:,}" + (f" MMR {m.mmr_gain:+d}" if m.mode == 3 and m.mmr_gain else ""))
        block = insight.facts_block(insight.points(rows[:10], names, self._safe(self._killers, {}), shown=5))
        return "\n".join(lines + ([block] if block else []))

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
            return Event(kind_, player.discord_id, player.name, nick, self._facts(rows, headline), newest, **extra)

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
                         f"방금 랭크 {len(ranked_new)}판으로 MMR {swing:+d}점 {'올림' if swing > 0 else '날림'}")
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
        st = self._state.get(event.nickname, {})
        kind, n = event.streak if event.streak else (st.get("streak_kind", "loss"), st.get("streak_n", 0))
        self._state[event.nickname] = {"last_game": event.newest_game, "streak_kind": kind, "streak_n": n,
                                       "tier": event.tier if event.tier is not None else st.get("tier", ""),
                                       "last_at": self._clock()}
        self._state["__any__"] = {"at": self._clock()}
        self._save()
