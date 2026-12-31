"""What a record adds up to: strengths, weaknesses and where it is heading, game by game, for the verdict under a stats card.

It is worked out here and not by the model, like bot/er/insight.py. Two things keep it honest. A yardstick is taken from the record
itself wherever there is one (the opponent of the same lane, the other heroes of the same player, damage given against damage taken),
since "a good CS" is another number in every tier. And a win rate counts only when luck cannot explain it: otherwise the line says so."""
import functools
import logging
import math
import re
from dataclasses import dataclass
from statistics import NormalDist

from bot.games.cardkit import pct
from bot.games.maplecard import short_set
from bot.games.modes import LOL_QUEUES as QUEUES

log = logging.getLogger(__name__)
HEAD = "[분석]"
MOST = 8                                         # lines handed to the model, the loudest first
FEW = 8                                          # fewer games than this say nothing about a win rate
LABELS = {"lol": "리그 오브 레전드", "valorant": "발로란트", "overwatch": "오버워치 2", "maple": "메이플스토리", "steam": "스팀"}
GOOD, BAD, NOTE = "강점", "약점", "참고"
MAYBE = "우연일 수 있는 차이라 단정 못 함"

GUIDES = {
    "lol": "- 괄호 안에 모드가 적혀 있으면 그 모드 판만 따진 분석이다. 협곡, 칼바람, 아레나는 서로 다른 게임이니 어느 모드 얘기인지 말하고 뺀 모드와 견주지 마라.\n"
           "- '맞라인' 비교는 같은 판에서 같은 자리에 선 상대와 잰 것이라 티어 차이가 이미 빠져 있다. 개인 기량은 이걸 제일 먼저 봐라 (경기 끝 기준이라 라인전만 본 건 아니다).\n"
           "- 성장은 앞서는데 지면 데스·한타·운영 문제고, 성장이 밀리는데 이기면 팀이 이겨준 것이다. 이긴 판과 진 판이 어떻게 다른지를 짚어라.\n"
           "- 서폿은 CS·골드·딜로 깎아내리지 말고 시야·킬관여·데스로 봐라.\n"
           "- 랭크 승률이 50% 근처면 제 티어에 있다는 뜻이지 못한다는 뜻이 아니다. 칼바람·아레나만 있으면 실력 판정 말고 노는 판으로 봐라.\n",
    "valorant": "- K/D 1.00과 라운드당 피해 차이 0이 딱 평균이다. 실력은 이 둘을 먼저 보고, ACS는 같은 사람의 전후 비교로만 써라.\n"
                "- 타격대는 먼저 들어가는 역할이라 데스가 많은 게 정상이지만 그만큼 킬이 있어야 한다. 척후대·감시자·전략가는 K/D가 평균쯤이면 제 몫을 한 것이다.\n"
                "- 헤드샷 비율은 오퍼레이터나 산탄총을 쓰면 낮아진다. 그것만으로 에임을 판정하지 마라.\n"
                "- 개인 성적과 승률이 어긋나면 그게 이 사람의 핵심이다.\n",
    "overwatch": "- 역할마다 보는 게 다르다. 공격은 처치·피해, 지원은 치유와 안 죽는 것, 돌격은 덜 죽으면서 이기는 것이다. 지원을 피해로, 공격을 치유로 평가하지 마라.\n"
                 "- 역할 고정과 자유 역할, 빠른 대전과 경쟁전은 룰이 다른 게임이다. 괄호 안에 적힌 쪽만 따진 분석이니 그쪽 얘기로만 말해라.\n"
                 "- '본인의 다른 영웅'과의 비교는 같은 사람끼리라 제일 믿을 만하다. 어떤 영웅을 잡아야 하는지, 버려야 하는지로 결론을 내라.\n"
                 "- 티어와 경쟁전이 먼저고, 빠른 대전 승률은 실력의 근거로는 약하다.\n",
    "maple": "- 전투력이나 레벨을 읽어 주지 말고 스펙의 구멍이 어디고 다음에 뭘 올려야 하는지를 짚어라. 스타포스·잠재·HEXA 코어·방어율 무시의 균형을 봐라.\n"
             "- 윗잠재는 잠재능력, 아랫잠재는 에디셔널 잠재능력이다. 방어구 급은 에테르넬 > 아케인셰이드 > 앱솔랩스 > 루타비스 순이다.\n"
             "- 실력이 아니라 투자 얘기다. 레벨에 비해 장비가 좋은지, 장비에 비해 덜 큰 건지로 말해라.\n",
    "steam": "- 실력 얘기가 아니라 취향과 습관을 봐라: 한 우물인지, 요즘 뭘로 갈아탔는지, 사 놓고 안 하는지, 한때 살다가 접은 게임이 뭔지.\n"
             "- 게임의 장르나 분위기는 네가 확실히 아는 것만 말하고, 값이나 산 때처럼 자료에 없는 건 말하지 마라.\n",
}


@dataclass
class Note:
    tone: str                                    # GOOD | BAD | NOTE
    text: str
    weight: float                                # how loud it is


def block(game: str, who: str, basis: str, notes: list[Note | None]) -> str:
    """One card's analysis as the model gets it, "" when there is nothing to say."""
    found = sorted((n for n in notes if n), key=lambda n: -n.weight)[:MOST]
    head = f"{HEAD} {who} / {LABELS[game]}" + (f" ({basis})" if basis else "")
    return "\n".join([head, *(f"- ({n.tone}) {n.text}" for n in found)]) if found else ""


def games_in(facts: list[str]) -> list[str]:
    """The games these facts hold an analysis of."""
    heads = [f.splitlines()[0] for f in facts if f.startswith(HEAD)]
    return [g for g, label in LABELS.items() if any(f"/ {label}" in h for h in heads)]


def _never_raises(make):
    """The card is out already: an analysis that fails costs only itself."""
    @functools.wraps(make)
    def safe(*args, **kw) -> str:
        try:
            return make(*args, **kw)
        except Exception:
            log.exception("the %s analysis failed", make.__name__)
            return ""
    return safe


# --- what luck can do --------------------------------------------------------------------------------------------------------
def _beyond_luck(looked_at: int = 1) -> float:
    """How many standard deviations luck stays within in 97 cases out of 100, for the most extreme of so many things looked at."""
    return NormalDist().inv_cdf(1 - 0.03 / 2 / looked_at)


def sure(wins: int, games: int) -> bool:
    """Is this win rate off 50% by more than luck explains?"""
    return games >= 10 and abs(wins - games / 2) >= _beyond_luck() * math.sqrt(games) / 2


def apart(w1: int, n1: int, w2: int, n2: int, looked_at: int = 1) -> bool:
    """Are these two win rates different by more than luck explains? looked_at: out of how many the first one was picked for being the best
    or the worst. Of ten heroes that are all the same to somebody, one looks special."""
    if min(n1, n2) < FEW:
        return False
    p = (w1 + w2) / (n1 + n2)
    return 0 < p < 1 and abs(w1 / n1 - w2 / n2) >= _beyond_luck(looked_at) * math.sqrt(p * (1 - p) * (1 / n1 + 1 / n2))


def _wl(w: int, n: int) -> str:
    return f"{pct(w / n)} ({w:,}승 {n - w:,}패)"


def _record(what: str, w: int, n: int) -> Note | None:
    if not n:
        return None
    if n < FEW:
        return Note(NOTE, f"{what}({w}승 {n - w}패)뿐이라 승률로는 판단 못 함", 1.0)
    rate = w / n
    if sure(w, n):
        return Note(GOOD if rate > 0.5 else BAD, f"{what} 승률 {_wl(w, n)}: 운으로 나올 차이가 아님", 1.6 + abs(rate - 0.5) * 6)
    return Note(NOTE, f"{what} 승률 {_wl(w, n)}: " + ("거의 반반" if abs(rate - 0.5) < 0.04 else MAYBE), 0.8)


def _trend(new: str, w1: int, n1: int, old: str, w2: int, n2: int) -> Note | None:
    if min(n1, n2) < FEW or abs(w1 / n1 - w2 / n2) < 0.1:
        return None
    up, said = w1 / n1 > w2 / n2, f"{new} 승률 {_wl(w1, n1)}, {old} {_wl(w2, n2)}: "
    if apart(w1, n1, w2, n2):
        return Note(GOOD if up else BAD, said + ("상승세" if up else "하락세"), 3.2)
    return Note(NOTE, said + ("오른" if up else "떨어진") + " 것처럼 보여도 " + MAYBE, 1.0)


def _mismatch(said: str, why: str, w: int, n: int, luck: str) -> Note:
    """Their own numbers say one thing and the wins another: the reason is told only when the wins are no luck."""
    return Note(BAD, f"{said}: {why}", 3.0) if sure(w, n) else Note(NOTE, f"{said}: {luck}, 아직 단정 못 함", 1.5)


def _stand_outs(groups: list[tuple[str, int, int]], least: int) -> list[Note]:
    """The best and the worst of (name, wins, games), each measured against all the others together."""
    w, n, out = sum(g[1] for g in groups), sum(g[2] for g in groups), []
    known = sorted((g for g in groups if g[2] >= least and n - g[2] >= least), key=lambda g: g[1] / g[2])
    for g, tone in ([(known[-1], GOOD)] if known else []) + ([(known[0], BAD)] if known else []):
        name, w1, n1 = g
        w2, n2 = w - w1, n - n1
        if (w1 / n1 > w2 / n2) != (tone == GOOD):
            continue
        said = f"{name} {n1:,}판 승률 {_wl(w1, n1)}, 나머지는 {pct(w2 / n2)}"
        if apart(w1, n1, w2, n2, len(known)):
            out.append(Note(tone, said + (": 확실히 잘 맞음" if tone == GOOD else ": 확실히 안 맞음"), 2.4))
        elif abs(w1 / n1 - w2 / n2) >= 0.2:
            out.append(Note(NOTE, said + ": " + MAYBE, 0.7))
    return out


def _groups(games: list, name_of, won) -> list[tuple[str, int, int]]:
    found: dict[str, list[int]] = {}
    for g in games:
        at = found.setdefault(name_of(g), [0, 0])
        at[0] += bool(won(g))
        at[1] += 1
    return [(name, w, n) for name, (w, n) in found.items() if name]


def _mean(values) -> float:
    values = list(values)
    return sum(values) / len(values) if values else 0.0


def _one_mode(games: list, mode_of, won, first: str) -> tuple[str, list, str]:
    """(mode, its games, what was left out): games of different modes are different games and are not added up. The mode played most
    is the one judged, `first` when it is a tie."""
    by: dict[str, list] = {}
    for g in games:
        by.setdefault(mode_of(g), []).append(g)
    if not by:
        return first, [], ""
    mode = max(by, key=lambda m: (len(by[m]), m == first))
    return mode, by[mode], _left_out([(m, sum(map(won, gs)), len(gs)) for m, gs in by.items() if m != mode])


def _left_out(others: list[tuple[str, int, int]]) -> str:
    said = [f"{name} {n:,}판({w:,}승 {n - w:,}패)" for name, w, n in others if n]
    return ", ".join(said) + "은 뺌" if said else ""


# --- League of Legends ---------------------------------------------------------------------------------------------------------
RIFT, ARENA = "소환사의 협곡", "아레나"          # (in the arena, teams of two or three: what share of "the team" somebody had means nothing)


def _lol_mode(g: dict) -> str:
    return next((mode for mode, queues in QUEUES.items() if g["queue"] in queues), RIFT if g["lane"] else "그 밖의 모드")


@_never_raises
def lol(p, champs: dict[str, str], lanes: dict[str, str]) -> str:
    """p: lol.Player. champs, lanes: their Korean names."""
    mode, games, left = _one_mode(p.games, _lol_mode, lambda g: g["win"], RIFT)
    n, won, lost = len(games), [g for g in games if g["win"]], [g for g in games if not g["win"]]
    basis = f"최근 {n}판" if mode == RIFT and not left else f"{mode} {n}판"
    notes = [_record(basis, len(won), n)]
    for label, rank, queue in (("솔로랭크", p.solo, 420), ("자유랭크", p.flex, 440)):
        if rank:
            notes += _season(label, rank.wins, rank.wins + rank.losses, [g["win"] for g in p.games if g["queue"] == queue])
    run = next((i for i, g in enumerate(games) if g["win"] != games[0]["win"]), n)
    if run >= 3:
        notes.append(Note(GOOD if games[0]["win"] else BAD, f"{mode + '만 치면 ' if left else ''}지금 {run}연{'승' if games[0]['win'] else '패'} 중", 1.2 + run * 0.2))

    main = max(lanes, key=lambda l: sum(g["lane"] == l for g in games))
    notes += _lane(lanes[main], main, [g for g in games if g["lane"] == main and g.get("foe_gold")])
    team = [g for g in games if mode != ARENA and g.get("team_deaths") and g.get("team_gold") and g.get("team_dmg")]
    if len(team) >= 5:
        notes += _share(team, main if any(g["lane"] == main for g in games) else "")

    if n >= 10:
        k_a, d = sum(g["k"] + g["a"] for g in games), sum(g["d"] for g in games)
        if k_a / max(1, d) >= 4 and len(won) / n <= 0.4:
            notes.append(_mismatch(f"평점은 {k_a / max(1, d):.2f}인데 {n}판 중 {len(won)}승", "킬은 챙기는데 승리로 못 이음", len(won), n, "운이 나빴을 수도 있음"))
    picks = _groups(games, lambda g: champs.get(g["champ"], g["champ"]), lambda g: g["win"])
    notes += _stand_outs(picks, 4)
    if n >= 15:
        name, _, most = max(picks, key=lambda x: x[2])
        if most / n >= 0.6:
            notes.append(Note(NOTE, f"{n}판 중 {most}판이 {name}: 한 챔피언만 팜", 1.1))
        elif len(picks) / n >= 0.55:
            notes.append(Note(NOTE, f"{n}판에 챔피언이 {len(picks)}개: 하나를 파지 않고 돌려 씀", 1.1))
    notes += _stand_outs(_groups([g for g in games if g["lane"] in lanes], lambda g: lanes[g["lane"]] + " 자리", lambda g: g["win"]), 5)
    long = [g for g in games if g["seconds"] >= 1800]
    if apart(sum(g["win"] for g in long), len(long), len(won) - sum(g["win"] for g in long), n - len(long)):
        w, short = sum(g["win"] for g in long), n - len(long)
        notes.append(Note(NOTE, f"30분 넘긴 판 승률 {_wl(w, len(long))}, 그 전에 끝난 판은 {_wl(len(won) - w, short)}", 1.8))
    return block("lol", p.name, ", ".join(x for x in (basis if n else "", left) if x), notes)


def _season(label: str, wins: int, games: int, last: list[bool]) -> list[Note | None]:
    """A ranked season: does the tier fit, and are the last games like the ones before them?"""
    out: list[Note | None] = []
    if games >= 50:
        said = f"{label} 시즌 승률 {_wl(wins, games)}: "
        if sure(wins, games):
            up = wins * 2 > games
            out.append(Note(GOOD if up else BAD, said + ("지금 티어보다 잘해서 더 올라갈 성적" if up else "지금 티어가 버거운 성적"), 2.6))
        else:
            out.append(Note(NOTE, said + "지금 티어가 제자리", 1.3))
    w, n = sum(last), len(last)
    if games - n >= 20 and 0 <= wins - w <= games - n:       # (else the season is younger than the games)
        out.append(_trend(f"{label} 최근 {n}판", w, n, "그 전까지는", wins - w, games - n))
    return out


def _lane(name: str, lane: str, games: list[dict]) -> list[Note]:
    """Beside whoever stood in the same place on the other team, by the end of the game."""
    n = len(games)
    if n < 5:
        return []
    ahead, gold = sum(g["gold"] > g["foe_gold"] for g in games), _mean(g["gold"] - g["foe_gold"] for g in games)
    said = f"{name} {n}판에서 맞라인보다 골드가 평균 {abs(gold):,.0f} {'많음' if gold >= 0 else '적음'} (앞선 판 {ahead}판)"
    if lane == "UTILITY":
        eyes = _mean(g["vision"] - g["foe_vision"] for g in games)
        said += f", 시야 점수는 평균 {abs(eyes):.1f} {'높음' if eyes >= 0 else '낮음'}"
    else:
        cs = _mean(g["cs"] - g["foe_cs"] for g in games)
        said += f", CS는 평균 {abs(cs):.1f}개 {'많음' if cs >= 0 else '적음'}"
    better = ahead / n >= 0.65 and gold > 0
    worse = ahead / n <= 0.35 and gold < 0
    out = [Note(GOOD if better else BAD if worse else NOTE, said, 2.5 if better or worse else 1.4)]
    won, lost = [g for g in games if g["win"]], [g for g in games if not g["win"]]
    if len(lost) >= 4 and (more := _mean(g["gold"] - g["foe_gold"] for g in lost)) > 200:
        out.append(Note(GOOD, f"진 {len(lost)}판에서도 골드는 맞라인보다 앞섬 (평균 {more:,.0f}): 지는 게 본인 성장 탓은 아님", 2.7))
    if len(won) >= 4 and (less := _mean(g["gold"] - g["foe_gold"] for g in won)) < -200:
        out.append(Note(BAD, f"이긴 {len(won)}판에서도 골드는 맞라인에 밀림 (평균 {-less:,.0f}): 팀이 이겨준 판이 많음", 2.7))
    return out


def _share(games: list[dict], lane: str) -> list[Note]:
    """What part of the team's deaths, gold and damage was theirs. Five people: a fair share is 20%."""
    def of(key):
        return sum(g[key] for g in games) / sum(g["team_" + key] for g in games)
    out = []
    dead = sum(g["d"] for g in games) / sum(g["team_deaths"] for g in games)
    sides = ", ".join(f"{name} 판은 {'평균 ' if name == '진' else ''}{_mean(g['d'] for g in side):.1f}데스"
                      for name, side in (("이긴", [g for g in games if g["win"]]), ("진", [g for g in games if not g["win"]])) if side)
    if dead >= 0.25:
        out.append(Note(BAD, f"팀 데스의 {pct(dead)}를 혼자 함 (다섯이 똑같이 나누면 20%). {sides}", 2.3 + (dead - 0.25) * 8))
    elif dead <= 0.16:
        out.append(Note(GOOD, f"팀 데스의 {pct(dead)}만 차지함 (다섯이 똑같이 나누면 20%). {sides}", 1.9))
    else:
        out.append(Note(NOTE, f"팀 데스의 {pct(dead)} (다섯이 똑같이 나누면 20%). {sides}", 1.0))
    gold, damage = of("gold"), of("dmg")
    if damage >= gold * 1.15:
        out.append(Note(GOOD, f"팀 골드의 {pct(gold)}를 먹고 딜은 {pct(damage)}를 넣음: 먹은 값 이상을 함", 2.1))
    elif damage <= gold * 0.85 and lane in ("MIDDLE", "BOTTOM"):
        out.append(Note(BAD, f"팀 골드의 {pct(gold)}를 먹고 딜은 {pct(damage)}밖에 못 넣음: 먹은 값을 못 함", 2.3))
    fights = [g for g in games if g["team_kills"]]
    if fights:
        out.append(Note(NOTE, f"킬관여 평균 {pct(_mean((g['k'] + g['a']) / g['team_kills'] for g in fights))}", 0.6))
    return out


# --- VALORANT ------------------------------------------------------------------------------------------------------------------
STANDARD = ("경쟁전", "일반전", "프리미어")      # one and the same game: first to 13 rounds, with the same money and abilities
LATEST = 15                                      # the games "lately" is, beside at least as many before them


@_never_raises
def valorant(p, mixed: bool, label: str, games: list[dict], agent_name, role_of, map_name, tier_number, tier_of) -> str:
    """games: all there are of the page's mode, more than the card shows. mixed: of every mode, then ranked ones go first, or else the
    ones of the mode played most: a K/D out of a deathmatch is none of a game with rounds."""
    ranked, left = [g for g in games if g["mode"] == "경쟁전"], ""
    if mixed and len(ranked) >= 10:
        games, label = ranked, "경쟁전"
    elif mixed and games:
        same = "·".join(m for m in STANDARD if any(g["mode"] == m for g in games))
        kind, mine, _ = _one_mode(games, lambda g: same if g["mode"] in STANDARD else g["mode"], lambda g: False, same)
        others = dict.fromkeys(g["mode"] for g in games if not any(g is x for x in mine))
        left = ", ".join(f"{m} {sum(g['mode'] == m for g in games)}판" for m in others)
        games, label = mine, kind
    n, decided = len(games), [g for g in games if g["result"] in ("win", "loss")]
    won = lambda g: g["result"] == "win"
    wins = sum(map(won, decided))
    notes = [_record(f"{label} {len(decided)}판", wins, len(decided))]
    kd = sum(g["k"] for g in games) / max(1, sum(g["d"] for g in games))
    if n >= FEW:
        good, bad = kd >= 1.1, kd <= 0.9
        notes.append(Note(GOOD if good else BAD if bad else NOTE, f"K/D {kd:.2f} (1.00이 딱 평균)", 1.6 + abs(kd - 1) * 2 if good or bad else 1.0))
        hits = sum(g["shots"] for g in games)
        if hits:
            notes.append(Note(NOTE, f"헤드샷 {pct(sum(g['head'] for g in games) / hits)}", 0.4))
        if len(decided) >= 15:
            rate = wins / len(decided)
            if good and rate <= 0.45:
                notes.append(_mismatch(f"개인 성적은 평균 이상인데 승률은 {pct(rate)}", "킬이 라운드 승리로 안 이어짐", wins, len(decided), "운이 나빴을 수도 있음"))
            if bad and rate >= 0.55:
                notes.append(_mismatch(f"개인 성적은 평균 이하인데 승률은 {pct(rate)}", "팀이 이겨주는 쪽", wins, len(decided), "운이 좋았을 수도 있음"))
        great, awful = sum(g["k"] >= 1.5 * max(1, g["d"]) for g in games), sum(g["k"] * 1.5 <= g["d"] for g in games)
        if n >= 10 and min(great, awful) / n >= 0.25:
            notes.append(Note(NOTE, f"{n}판 중 {great}판은 날아다니고 (K/D 1.5 이상) {awful}판은 무너짐: 기복이 큼", 1.9))
    in_rounds = [g for g in games if sum(g["rounds"])]

    def per_round(group, key):
        return sum(g[key] for g in group) / sum(sum(g["rounds"]) for g in group)
    measured = [g for g in in_rounds if g.get("taken")]
    if len(measured) >= FEW:
        more = per_round(measured, "damage") - per_round(measured, "taken")
        said = f"피해를 라운드마다 받은 것보다 {abs(more):.0f} {'더' if more >= 0 else '덜'} 줌 (0이 딱 평균)"
        notes.append(Note(GOOD if more >= 10 else BAD if more <= -10 else NOTE, said, 1.8 + min(1.0, abs(more) / 40) if abs(more) >= 10 else 0.9))
    new, old = in_rounds[:LATEST], in_rounds[LATEST:]
    if len(old) >= LATEST:
        a, b = per_round(new, "score"), per_round(old, "score")
        if abs(a - b) >= 0.08 * b:
            notes.append(Note(GOOD if a > b else BAD, f"최근 {len(new)}판 ACS {a:.0f}, 그 전 {len(old)}판 {b:.0f}: 폼이 {'올라오는' if a > b else '떨어지는'} 중", 2.4))
    if len(decided) >= 2 * LATEST:
        last, first = decided[:LATEST], decided[LATEST:]
        notes.append(_trend(f"최근 {LATEST}판", sum(map(won, last)), LATEST, f"그 전 {len(first)}판은", sum(map(won, first)), len(first)))

    now, peak, tiers = tier_number(p.tier), tier_number(p.peak), [g["tier"] for g in ranked if tier_of(g["tier"])]
    if now and peak:
        down = peak - now
        notes.append(Note(BAD if down >= 3 else NOTE, f"최고 티어 {tier_of(peak)}보다 지금 {tier_of(now)}: {down}단계 아래", 1.2 + min(down, 6) * 0.2) if down > 0
                     else Note(GOOD, f"지금 {tier_of(now)}: 이게 최고 티어", 1.8))
    if len(tiers) >= 10 and tiers[0] != tiers[-1]:
        step = tiers[0] - tiers[-1]
        notes.append(Note(GOOD if step > 0 else BAD, f"경쟁전 {len(tiers)}판 사이에 {tier_of(tiers[-1])}에서 {tier_of(tiers[0])}까지 {abs(step)}단계 {'올라감' if step > 0 else '떨어짐'}",
                          2.0 + min(abs(step), 5) * 0.2))

    roles = sorted(((sum(role_of(g["agent"]) == r for g in games), r) for r in {role_of(g["agent"]) for g in games} - {""}), reverse=True)
    if roles and n >= 10 and roles[0][0] / n >= 0.5:
        count, role = roles[0]
        mine = [g for g in games if role_of(g["agent"]) == role]
        own = sum(g["k"] for g in mine) / max(1, sum(g["d"] for g in mine))
        notes.append(Note(BAD, f"{n}판 중 {count}판이 타격대인데 그 판 K/D가 {own:.2f}: 먼저 들어가는 만큼 킬을 못 냄", 2.8) if role == "타격대" and own <= 0.9
                     else Note(NOTE, f"{n}판 중 {count}판이 {role}", 0.9))
    notes += _stand_outs(_groups(decided, lambda g: agent_name(g["agent"], g["agent_name"]), won), 5)
    notes += _stand_outs(_groups(decided, lambda g: map_name(g["map"], g["map_name"]), won), 5)
    close = [g for g in decided if sum(g["rounds"]) >= 20 and abs(g["rounds"][0] - g["rounds"][1]) <= 2]
    if len(close) >= 6:
        w = sum(map(won, close))
        if not 0.3 < w / len(close) < 0.7:
            up = w * 2 > len(close)
            notes.append(Note(GOOD if up else BAD, f"두 라운드 차 이내 접전 {len(close)}판 중 {w}승: 접전에 {'강함' if up else '약함'}", 1.8) if sure(w, len(close))
                         else Note(NOTE, f"두 라운드 차 이내 접전 {len(close)}판 중 {w}승: {MAYBE}", 0.8))
    return block("valorant", p.name, f"{label} 최근 {n}판" + (f", {left}은 뺌" if left else "") if n else "", notes)


# --- Overwatch ------------------------------------------------------------------------------------------------------------------
_OW_ROLES = {"tank": "돌격", "damage": "공격", "support": "지원"}
_OW_TIERS = ("bronze", "silver", "gold", "platinum", "emerald", "diamond", "master", "grandmaster", "champion")
HOURS = 3 * 3600                                 # a hero played for less than this has no style to speak of


def _per10(t: dict, key: str) -> float:
    return t[key] * 600 / t["seconds"] if t["seconds"] else 0.0


def _steps(rank: tuple[str, int]) -> int:
    """A tier as a number: five divisions to a tier, 5 the lowest."""
    return _OW_TIERS.index(rank[0]) * 5 + 5 - (rank[1] or 5)


@_never_raises
def overwatch(p, tab: str, name_of, role_of, tier_text, season_name) -> str:
    """p: overwatch.Player. role_of: hero -> tank, damage, support, None when it is not known."""
    label, heroes, notes = "전체", p.heroes, []
    lost = lambda t: max(0, t["games"] - t["wins"] - t["draws"])
    record = lambda what, t: _record(what, t["wins"], t["wins"] + lost(t))
    queue = None                                                          # role queue and open queue are different games: one of them is judged
    if tab in ("comp", "season"):
        season, t, heroes = p.seasons[0] if p.seasons else (None, dict.fromkeys(("games", "wins", "draws"), 0), [])
        label = "경쟁전" + (f" {season_name(season)}" if season else "")
        parts = p.queues.get(season) or {}
        if parts:
            queue = max(parts, key=lambda q: parts[q][0]["games"])
            t, heroes = parts[queue]
            label += f" {queue}"
        notes.append(record(label, t))
        left = _left_out([(q, x["wins"], x["wins"] + lost(x)) for q, (x, _) in parts.items() if q != queue])
        label += f", {left}" if left else ""
    elif tab == "quick":
        label, heroes = "빠른 대전", p.quick_heroes
    if tab in ("all", "quick") and p.quick:
        notes.append(_record("빠른 대전", p.quick["wins"], p.quick["wins"] + lost(p.quick)))
    if tab == "all" and p.comp:
        parts = p.queues.get(None) or {}
        notes += [record(f"경쟁전 {q}", t) for q, (t, _) in parts.items()] if len(parts) > 1 else [record("경쟁전", p.comp)]
        kinds = {"빠른 대전": p.quick_heroes, **({f"경쟁전 {q}": hs for q, (_, hs) in parts.items()} or {"경쟁전": p.comp_heroes})}
        kinds = {k: hs for k, hs in kinds.items() if hs}
        if len(kinds) > 1:                                                # a hero's numbers in one are no yardstick for another's in the other
            kind = max(kinds, key=lambda k: sum(t["seconds"] for _, t in kinds[k]))
            label, heroes = f"전체, 영웅은 {kind} 기준", kinds[kind]
        if p.quick and p.comp["games"] * 10 <= p.quick["games"]:
            notes.append(Note(NOTE, f"경쟁전은 {p.comp['games']:,}판, 빠른 대전은 {p.quick['games']:,}판: 경쟁전은 거의 안 함", 1.5))
    if tab != "quick":
        if queue is None and p.queues.get(None):
            queue = max(p.queues[None], key=lambda q: p.queues[None][q][0]["games"])
        played = [(s, t) for s, whole, _ in p.seasons if s and (t := p.queues[s][queue][0] if queue in p.queues.get(s, {}) else None if queue else whole)
                  and t["wins"] + lost(t)]
        if len(played) >= 2 and played[0][0] == p.seasons[0][0]:
            (s1, a), (s2, b) = played[:2]
            notes.append(_trend(season_name(s1) + (f" {queue}" if queue else ""), a["wins"], a["wins"] + lost(a), f"직전 {season_name(s2)}", b["wins"], b["wins"] + lost(b)))

    time = sum(t["seconds"] for _, t in heroes)
    roles: dict[str, int] = {}
    for h, t in heroes:
        if role_of(h) in _OW_ROLES:
            roles[role_of(h)] = roles.get(role_of(h), 0) + t["seconds"]
    ranks = {r: v for r, v in p.ranks.items() if r in _OW_ROLES and v[0] in _OW_TIERS}
    main = max(roles, key=roles.get) if roles else None
    if main and time >= HOURS:
        share = pct(roles[main] / time)
        best = max(ranks, key=lambda r: _steps(ranks[r])) if ranks and tab != "quick" else None
        if best and best != main and roles[main] / time >= 0.5 and (main not in ranks or _steps(ranks[best]) - _steps(ranks[main]) >= 2):
            own = f"({tier_text(ranks[main])})" if main in ranks else "(배치 전)"
            notes.append(Note(BAD, f"제일 높은 티어는 {_OW_ROLES[best]}({tier_text(ranks[best])})인데 플레이 시간의 {share}는 {_OW_ROLES[main]}{own}: 잘하는 걸 안 함", 3.1))
        else:
            notes.append(Note(NOTE, f"플레이 시간의 {share}가 {_OW_ROLES[main]}" + (f", 그 역할 티어 {tier_text(ranks[main])}" if main in ranks and tab != "quick" else ""), 1.0))
    if time >= HOURS:
        name, t = heroes[0]
        if t["seconds"] / time >= 0.5:
            notes.append(Note(NOTE, f"플레이 시간의 {pct(t['seconds'] / time)}가 {name_of(name)}: 한 영웅에 몰려 있음", 1.4))
    notes += _stand_outs([(name_of(h), t["wins"], t["wins"] + lost(t)) for h, t in heroes], 10)
    notes += _beside_own(heroes, name_of, role_of)
    if p.stale:
        notes.append(Note(NOTE, "최신 기록이 아닐 수 있음: 지금 실력이라고 단정하지 말 것", 9.0))
    return block("overwatch", p.name, label, notes)


def _beside_own(heroes: list[tuple[str, dict]], name_of, role_of) -> list[Note]:
    """The hero played longest beside this player's other heroes of the same role: how often they die, and what the role is there for."""
    if not heroes or role_of(heroes[0][0]) not in _OW_ROLES or heroes[0][1]["seconds"] < HOURS:
        return []
    (hero, t), role, out = heroes[0], role_of(heroes[0][0]), []
    others = [v for h, v in heroes[1:] if role_of(h) == role]
    rest = {k: sum(v[k] for v in others) for k in ("seconds", "deaths", "damage", "healing")}
    if rest["seconds"] < HOURS:
        return []
    a, b = _per10(t, "deaths"), _per10(rest, "deaths")
    if b and abs(a - b) >= 0.15 * b:
        out.append(Note(GOOD if a < b else BAD, f"{name_of(hero)}: 10분당 {a:.1f}번 죽음, 본인의 다른 {_OW_ROLES[role]} 영웅은 {b:.1f}번", 2.0))
    key, what = ("healing", "치유") if role == "support" else ("damage", "피해")
    a, b = _per10(t, key), _per10(rest, key)
    if role != "tank" and b and abs(a - b) >= 0.15 * b:
        out.append(Note(GOOD if a > b else NOTE, f"{name_of(hero)} {what}: 10분당 {a:,.0f}, 본인의 다른 {_OW_ROLES[role]}은 {b:,.0f}", 1.5))
    return out


# --- MapleStory ----------------------------------------------------------------------------------------------------------------
_STARRED = ("무기", "모자", "상의", "하의", "신발", "장갑", "망토", "어깨장식", "얼굴장식", "눈장식", "귀고리", "벨트")
_ENCHANTED = (*_STARRED, "보조무기", "엠블렘")
_PLAIN = ("반지1", "반지2", "반지3", "반지4", "펜던트", "펜던트2", "기계 심장")   # these also come as pieces that take no stars and no potential
_CAPS = ((138, 30), (128, 20), (118, 15), (108, 10), (95, 8), (0, 5))        # item level -> the most stars it takes
GOAL = 22
_WEAPONS = ("무기", "보조무기", "엠블렘")


def _number(value) -> float:
    try:
        return float(str(value).replace(",", ""))
    except (TypeError, ValueError):
        return 0.0


def _useful(line: str, slot: str, stats: list[str], attack: str) -> bool:
    if slot in _WEAPONS:
        return bool(re.search(rf"{attack}\s*:?\s*\+\d+%|보스 몬스터|방어율 무시", line))
    return bool(re.search(rf"(?:{'|'.join(stats)}|올스탯)\s*:?\s*\+\d+%|레벨\s?당 (?:{'|'.join(stats)})|크리티컬 데미지|재사용 대기시간|드롭률|메소 획득", line))


@_never_raises
def maple(parts: dict) -> str:
    """parts: maplechar.fetch(). A part that did not come is left out, not taken for nothing."""
    basic, stat, notes = parts["basic"], parts.get("stat") or {}, []
    level, job = int(_number(basic.get("character_level"))), basic.get("character_class") or ""
    items = [i for i in (parts.get("item-equipment") or {}).get("item_equipment") or [] if not _number(i.get("special_ring_level"))]
    notes += _stars([i for i in items if "타일런트" not in (i.get("item_name") or "")])             # (superior gear has stars of its own)
    stats = ["STR", "DEX", "LUK"] if job == "제논" else [max(("STR", "DEX", "INT", "LUK"), key=lambda k: _number(stat.get(k)))]
    notes += _potentials(items, None if job == "데몬어벤져" or not _number(stat.get(stats[0])) else stats,    # (HP is that one's stat)
                         max(("공격력", "마력"), key=lambda k: _number(stat.get(k))))
    ignore = _number(stat.get("방어율 무시")) / 100
    if ignore and level >= 260:
        left, easier = 1 - 3.8 * (1 - ignore), 1 - 3 * (1 - ignore)
        said = f"방어율 무시 {ignore * 100:g}%: 방어율 380% 보스(세렌, 칼로스, 카링, 림보)한테 딜이 " + (f"{pct(left)} 들어감" if left > 0 else "사실상 안 들어감")
        said += (f", 300% 보스(루시드, 윌, 검은 마법사)는 {pct(easier)}" if easier > 0 else "") + " (스킬에 붙은 방무는 뺀 값)"
        notes.append(Note(BAD if left <= 0.6 else GOOD if left >= 0.8 else NOTE, said, 2.6 if left <= 0.6 else 1.6 if left >= 0.8 else 1.4))
    notes.append(_cores(parts.get("hexamatrix") or {}, level))
    sets = [f"{short_set(s['set_name'])} {s.get('total_set_count')}부위" for s in (parts.get("set-effect") or {}).get("set_effect") or []
            if s.get("set_name") and _number(s.get("total_set_count")) >= 2]
    if sets:
        notes.append(Note(NOTE, "세트 효과: " + ", ".join(sets[:5]), 1.3))
    return block("maple", basic["character_name"], "", notes)


def _some(names: list[str], most: int = 5) -> str:
    return ", ".join(names[:most]) + (f" 외 {len(names) - most}곳" if len(names) > most else "")


def _place(i: dict) -> str:
    return f"{i['item_equipment_slot']} {i.get('item_name') or ''}".strip()


def _stars(items: list[dict]) -> list[Note]:
    """How far the gear is, a piece that takes fewer than 22 stars measured by what it does take."""
    found = []
    for i in items:
        slot, stars = i.get("item_equipment_slot"), int(_number(i.get("starforce")))
        worn = _number((i.get("item_base_option") or {}).get("base_equipment_level"))
        if worn and (slot in _STARRED or slot in _PLAIN and stars):
            found.append((min(GOAL, next(cap for least, cap in _CAPS if worn >= least)), stars, i))
    if len(found) < 3:
        return []
    done, short = sum(stars >= goal for goal, stars, _ in found), sorted((f for f in found if f[1] < f[0]), key=lambda f: f[1] - f[0])
    said = f"스타포스 {len(found)}부위 중 {done}부위가 {GOAL}성까지 됨 (레벨 낮은 장비는 그 장비 상한 기준)"
    if short:
        said += ", 제일 덜 된 건 " + ", ".join(f"{_place(i)} {stars}성" for _, stars, i in short[:2])
    share = done / len(found)
    return [Note(GOOD if share >= 0.9 else BAD if share <= 0.5 else NOTE, said, 2.2 if share >= 0.9 or share <= 0.5 else 1.7)]


def _potentials(items: list[dict], stats: list[str] | None, attack: str) -> list[Note]:
    able = [i for i in items if i.get("item_equipment_slot") in _ENCHANTED or i.get("item_equipment_slot") in _PLAIN and i.get("potential_option_grade")]
    if len(able) < 3:
        return []
    top = [i for i in able if i.get("potential_option_grade") == "레전드리"]
    rest = [i["item_equipment_slot"] for i in able if i not in top]
    share = len(top) / len(able)
    out = [Note(GOOD if share >= 0.9 else BAD if share <= 0.5 else NOTE, f"윗잠재 레전드리 {len(able)}부위 중 {len(top)}부위" + (f", 아닌 곳은 {_some(rest)}" if rest else ""),
                2.1 if share >= 0.9 or share <= 0.5 else 1.6)]
    if stats:
        empty = [i["item_equipment_slot"] for i in top if (lines := [i.get(f"potential_option_{k}") or "" for k in (1, 2, 3)]) and any(lines)
                 and sum(_useful(l, i["item_equipment_slot"], stats, attack) for l in lines) <= 1]
        if empty:
            out.append(Note(BAD, f"등급만 레전드리고 쓸모 있는 옵션은 한 줄 이하인 곳: {_some(empty)}", 2.5))
    grades = [i.get("additional_potential_option_grade") for i in able]
    high = sum(g in ("레전드리", "유니크") for g in grades)
    out.append(Note(BAD if high / len(able) <= 0.3 else NOTE, f"아랫잠재 유니크 이상 {len(able)}부위 중 {high}부위", 1.5 if high / len(able) <= 0.3 else 1.1))
    return out


def _cores(hexa: dict, level: int) -> Note | None:
    if "character_hexa_core_equipment" not in hexa or level < 260:           # the sixth job starts at 260
        return None
    kinds: dict[str, list[tuple[int, str]]] = {}
    for c in hexa["character_hexa_core_equipment"] or []:
        kinds.setdefault(c.get("hexa_core_type") or "기타 코어", []).append((int(_number(c.get("hexa_core_level"))), c.get("hexa_core_name") or "?"))
    if not kinds:
        return Note(BAD, f"{level}레벨인데 HEXA 코어가 하나도 없음", 2.6)
    means = {k: _mean(l for l, _ in v) for k, v in kinds.items()}
    worst, name = min(c for v in kinds.values() for c in v)
    behind = min(means.values()) < 10 or max(means.values()) - min(means.values()) >= 15
    return Note(BAD if behind else NOTE, "HEXA 코어: " + ", ".join(f"{k} 평균 {m:.1f}" for k, m in means.items()) + f", 제일 낮은 건 {name} {worst}레벨", 2.0 if behind else 1.5)


# --- Steam ---------------------------------------------------------------------------------------------------------------------
COUNTED_SINCE = 1235865600                       # Steam counts hours since March 2009
LEFT_DAYS, LEFT_HOURS = 180, 50                  # a game played this much and not opened for this long was given up


def _span(hours: float) -> str:
    hours = round(hours, 1)
    return f"{hours:,.0f}시간" if hours >= 100 or hours == int(hours) else f"{hours}시간"


def _while(days: float) -> str:
    years, months = divmod(int(days / 30.44), 12)
    return " ".join([*([f"{years}년"] if years else []), *([f"{months}개월"] if months else [])])


@_never_raises
def steam(p: dict, now: float) -> str:
    """p: steam.fetch(). Habits, not skill."""
    hours = lambda g, key="playtime_forever": (g.get(key) or 0) / 60
    name = lambda g: g.get("name") or "?"
    games = sorted((g for g in p["games"] if hours(g) > 0), key=lambda g: -hours(g))
    total, notes = sum(map(hours, games)), []
    if not games:
        return ""
    share = hours(games[0]) / total
    if len(games) >= 3 and share >= 0.4:
        notes.append(Note(NOTE, f"총 {_span(total)}의 {pct(share)}({_span(hours(games[0]))})가 {name(games[0])}에 몰려 있음", 1.8 + share))
    elif len(games) >= 5:
        notes.append(Note(NOTE, f"제일 오래 한 {name(games[0])}도 총 {_span(total)}의 {pct(share)}: 여러 게임을 골고루 함", 1.8))
    lately = sum(hours(g, "playtime_2weeks") for g in p["recent"])
    if lately:
        top = max(p["recent"], key=lambda g: hours(g, "playtime_2weeks"))
        notes.append(Note(NOTE, f"최근 2주에 {_span(lately)}, 하루 평균 {_span(lately / 14)}. 제일 많이 한 건 {name(top)} {_span(hours(top, 'playtime_2weeks'))}", 1.7 + min(1.5, lately / 60)))
    else:
        notes.append(Note(NOTE, "최근 2주 동안 스팀 게임을 안 함", 2.0))
    new = [g for g in p["recent"] if hours(g, "playtime_2weeks") >= 10 and hours(g, "playtime_2weeks") >= hours(g) / 2]
    if new:
        notes.append(Note(NOTE, "새로 빠진 게임: " + ", ".join(f"{name(g)} (총 {_span(hours(g))} 중 {_span(hours(g, 'playtime_2weeks'))}이 최근 2주)" for g in new[:2]), 2.7))
    left = [g for g in games if hours(g) >= LEFT_HOURS and g.get("rtime_last_played") and now - g["rtime_last_played"] >= LEFT_DAYS * 86400]
    if left:
        notes.append(Note(NOTE, "한때 하다가 접은 게임: " + ", ".join(f"{name(g)} ({_span(hours(g))} 하고 {_while((now - g['rtime_last_played']) / 86400)}째 안 켬)" for g in left[:2]), 2.5))
    never, tried = p["count"] - len(games), sum(hours(g) < 2 for g in games)
    if never > 0 and p["count"] >= 5:
        notes.append(Note(NOTE, f"보유 {p['count']:,}개 중 {never:,}개는 한 번도 안 해본 게임", 1.2 + never / p["count"]))
    if tried >= 5:
        notes.append(Note(NOTE, f"켜 보기만 하고 2시간도 안 한 게임이 {tried:,}개", 1.3))
    if p.get("since"):
        days = (now - max(p["since"], COUNTED_SINCE)) / 86400
        if days >= 365:
            notes.append(Note(NOTE, f"계정을 만든 뒤로 하루 평균 {_span(total / days)}", 1.4))
    return block("steam", p["name"], "", notes)
