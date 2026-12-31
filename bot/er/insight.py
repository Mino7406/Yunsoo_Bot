"""Turn a player's games into a few exact, ranked observations ("핵심 포인트") for the commentary to build on.

The numbers are computed here, not guessed by the model: a streak is counted, a killer is tallied, an MMR swing is summed.
Each point carries a tone - roast / praise / note - so the take aims the right way, and a weight so the strongest comes first."""
from collections import Counter
from dataclasses import dataclass

from bot.er.stats import KST, Match

MIN_GAMES = 3          # fewer games than this tell us nothing about a pattern
COBALT = 6             # matchingMode of 코발트 프로토콜: two teams, so 1st = won and 2nd = lost
TOP_POINTS = 4         # how many points go to the commentary


@dataclass
class Point:
    tone: str          # "놀림" | "칭찬" | "참고"
    text: str
    weight: float      # how loud this is; the strongest points lead


def _streak(matches: list[Match]) -> Point | None:
    """The run the newest games are in (matches are newest first)."""
    if not matches:
        return None
    first = matches[0].win
    n = 0
    for m in matches:
        if m.win != first:
            break
        n += 1
    if n < 3:
        return None
    ranks = "" if matches[0].mode == COBALT else f" ({', '.join(f'{m.rank}등' for m in matches[:min(n, 6)])})"
    if first:
        return Point("칭찬", f"지금 {n}연승 중{ranks}", 2.0 + n * 0.7)
    return Point("놀림", f"지금 {n}연패 중{ranks}", 2.4 + n * 0.8)


def _mmr(matches: list[Match]) -> Point | None:
    ranked = [m for m in matches if m.mode == 3 and m.mmr_gain][:10]
    if len(ranked) < MIN_GAMES:
        return None
    total = sum(m.mmr_gain for m in ranked)
    worst = min(ranked, key=lambda m: m.mmr_gain)
    best = max(ranked, key=lambda m: m.mmr_gain)
    if total <= -40:
        return Point("놀림", f"랭크 최근 {len(ranked)}판 RP 합계 {total:+d} (제일 크게 잃은 판 {worst.mmr_gain:+d}, {worst.rank}등)",
                     2.0 + abs(total) / 40)
    if total >= 60:
        return Point("칭찬", f"랭크 최근 {len(ranked)}판 RP 합계 {total:+d} (제일 크게 먹은 판 {best.mmr_gain:+d}, {best.rank}등)",
                     1.6 + total / 80)
    return None


def _worst_game(matches: list[Match]) -> Point | None:
    if len(matches) < MIN_GAMES:
        return None
    worst = max(matches, key=lambda m: (m.rank, m.deaths))
    if worst.rank < 6:
        return None
    return Point("놀림", f"제일 망한 판: {worst.rank}등, {worst.k}킬 {worst.deaths}데스, 딜량 {worst.damage:,}", 1.2 + (worst.rank - 5) * 0.3)


def _deaths(matches: list[Match]) -> Point | None:
    if len(matches) < MIN_GAMES:
        return None
    avg = sum(m.deaths for m in matches) / len(matches)
    if avg >= 5:
        return Point("놀림", f"한 판에 평균 {avg:.1f}번 죽음", 1.0 + avg / 5)
    if avg <= 1.2:
        return Point("칭찬", f"한 판에 평균 {avg:.1f}번밖에 안 죽음", 1.2)
    return None


def _kda(matches: list[Match]) -> Point | None:
    if len(matches) < MIN_GAMES:
        return None
    k, a, d = sum(m.k for m in matches), sum(m.a for m in matches), sum(m.deaths for m in matches)
    kda = (k + a) / max(1, d)
    if kda < 2.0:
        return Point("놀림", f"평균 KDA {kda:.2f}", 1.3 + (2.0 - kda))
    if kda >= 6.0:
        return Point("칭찬", f"평균 KDA {kda:.2f}", 1.3 + (kda - 6.0) * 0.2)
    return None


def _placing(matches: list[Match]) -> Point | None:
    """Places only mean something where many teams fight it out: cobalt is two teams, so its 1st/2nd is just a win or a loss."""
    matches = [m for m in matches if m.mode != COBALT]
    n = len(matches)
    if n < 5:
        return None
    top3 = sum(m.rank <= 3 for m in matches) / n
    wins = sum(m.win for m in matches)
    if top3 <= 0.3:
        return Point("놀림", f"{n}판 중 3등 안에 든 건 {sum(m.rank <= 3 for m in matches)}판뿐", 1.5 + (0.3 - top3) * 3)
    if wins == 0:
        return Point("놀림", f"{n}판 동안 1등이 한 번도 없음", 2.0)
    if top3 >= 0.9:
        return Point("칭찬", f"{n}판 중 {sum(m.rank <= 3 for m in matches)}판이 3등 안", 1.5)
    return None


def _damage_but_lost(matches: list[Match]) -> Point | None:
    if len(matches) < 5:
        return None
    avg = sum(m.damage for m in matches) / len(matches)
    hits = [m for m in matches if m.damage >= avg * 1.25 and m.rank >= 5]
    if len(hits) >= 2:
        return Point("참고", f"딜량은 평균({avg:,.0f})보다 많이 넣고도 5등 밖으로 밀린 판이 {len(hits)}번", 1.1)
    return None


def _killers(matches: list[Match], ko_names: dict[str, str]) -> Point | None:
    deaths = [k for m in matches for k in m.killers]
    if len(deaths) < MIN_GAMES:
        return None
    name, count = Counter(deaths).most_common(1)[0]
    if count < 4 or count / len(deaths) < 0.25:           # one random opponent now and then is not a rival
        return None
    return Point("놀림", f"{ko_names.get(_norm(name), name)}한테만 {count}번 죽음 (죽은 {len(deaths)}번 중)", 1.2 + count * 0.25)


def _quits(matches: list[Match]) -> Point | None:
    n = sum(m.give_up for m in matches)
    return Point("놀림", f"중간에 포기/탈주한 판이 {n}번", 2.5 + n) if n else None


def _night(matches: list[Match]) -> Point | None:
    timed = [m for m in matches if m.started is not None]
    if len(timed) < 3:
        return None
    late = sum(m.started.astimezone(KST).hour < 5 for m in timed)
    if late / len(timed) >= (0.5 if len(timed) >= 6 else 2 / 3):
        return Point("놀림", f"{len(timed)}판 중 {late}판이 새벽(0~5시)", 1.4 + late / len(timed))
    return None


def _one_trick(matches: list[Match], names: dict[int, str]) -> Point | None:
    if len(matches) < 6:
        return None
    cid, count = Counter(m.character_id for m in matches).most_common(1)[0]
    if count / len(matches) < 0.7:
        return None
    wins = sum(m.win for m in matches if m.character_id == cid)
    return Point("참고", f"{names.get(cid, '한 캐릭')}만 {count}판 ({len(matches)}판 중), 그 판 승률 {wins / count * 100:.0f}%", 1.0)


def _no_ranked(matches: list[Match]) -> Point | None:
    """Plenty of games, none of them ranked: dodging the ladder."""
    if len(matches) < 10 or any(m.mode == 3 for m in matches):
        return None
    modes = Counter(m.mode_name for m in matches).most_common(2)
    return Point("놀림", f"{len(matches)}판 동안 랭크는 0판 (전부 {'/'.join(name for name, _ in modes)})", 1.7)


def _kda_vs_winrate(matches: list[Match]) -> Point | None:
    """Eats kills but doesn't win: the classic."""
    n = len(matches)
    if n < 6:
        return None
    kda = (sum(m.k for m in matches) + sum(m.a for m in matches)) / max(1, sum(m.deaths for m in matches))
    wins = sum(m.win for m in matches)
    if kda >= 4.5 and wins / n <= 0.35:
        return Point("놀림", f"KDA는 {kda:.1f}로 높은데 {n}판 중 {wins}승뿐 (킬만 먹고 못 이김)", 1.9)
    return None


def _winrate(matches: list[Match]) -> Point | None:
    n = len(matches)
    if n < 8:
        return None
    wins = sum(m.win for m in matches)
    if wins / n <= 0.25:
        return Point("놀림", f"{n}판 중 {wins}승 (승률 {wins / n * 100:.0f}%)", 1.5 + (0.25 - wins / n) * 4)
    if wins / n >= 0.7:
        return Point("칭찬", f"{n}판 중 {wins}승 (승률 {wins / n * 100:.0f}%)", 1.5 + (wins / n - 0.7) * 3)
    return None


def _norm(name: str) -> str:
    return "".join(ch for ch in name.lower() if ch.isalnum())


def _one_mode(matches: list[Match]) -> tuple[list[Match], str]:
    """(the games that can be added up, what is said about the rest): in cobalt two teams fight and one of them wins, on the island one
    out of many does, so neither kills and deaths nor wins of the two make one number. The one played more is judged."""
    cobalt, island = [m for m in matches if m.mode == COBALT], [m for m in matches if m.mode != COBALT]
    mine, rest, name = (cobalt, island, "루미아 섬") if len(cobalt) > len(island) else (island, cobalt, "코발트")
    return mine, f" ({name} {len(rest)}판은 빼고 셈)" if rest else ""


def points(matches: list[Match], names: dict[int, str] | None = None, killer_names: dict[str, str] | None = None,
           shown: int | None = None) -> list[Point]:
    """The strongest few observations, loudest first. `killer_names` maps a normalised English character name to Korean.

    `shown` is how many of the newest games the card actually displays. Anything a viewer can check against those rows
    (when the games were played, which one went worst) is computed from those games only: "you play at dawn" said about
    games the card doesn't show, while the visible ones are all evening, just reads as wrong. What the side panel
    summarises (streaks, win rate, TOP3, KDA) still uses every fetched game."""
    names = names or {}
    ko = killer_names or {}
    seen = matches[:shown] if shown else matches
    mine, rest = _one_mode(matches)
    alike = [_streak(mine), _kda(mine), _deaths(mine), _damage_but_lost(_one_mode(seen)[0]), _one_trick(mine, names), _kda_vs_winrate(mine), _winrate(mine)]
    for p in alike:
        if p:
            p.text += rest
    found = [*alike, _mmr(matches), _quits(matches), _placing(matches), _worst_game(seen), _killers(matches, ko), _night(seen), _no_ranked(matches)]
    return sorted((p for p in found if p), key=lambda p: -p.weight)[:TOP_POINTS]


def facts_block(pts: list[Point]) -> str:
    """The text handed to the commentary: ONE thing to talk about, and a couple of side facts it may ignore.
    Empty when nothing stands out (then it should just react to the numbers). Several facts strung together read as nonsense."""
    if not pts:
        return ""
    main, side = pts[0], pts[1:3]
    lines = [f"말할 거리 (이 하나를 중심으로 말해라, 숫자는 계산된 값 그대로): [{main.tone}] {main.text}"]
    if side:
        lines.append("곁다리 (안 말해도 된다. 말한다면 말할 거리와 자연스럽게 이어질 때만): "
                     + " / ".join(f"[{p.tone}] {p.text}" for p in side))
    return "\n".join(lines)
