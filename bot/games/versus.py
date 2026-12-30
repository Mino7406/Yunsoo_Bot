"""The bot speaks as the real 윤수, so "나보다 많네" under a friend's record is a claim about his. It has to be true: the comparison is worked
out here from both records and given to the model, and a line that says otherwise, or compares where nothing is known, is left out."""
import re

HIS_OWN = "이건 바로 너(윤수) 자신의 기록이다. 남의 것처럼 평가하지 말고 네 얘기로(나, 내가) 말해라"
RULE = ("- '나보다', '내가 더', '난 몇 시간인데'처럼 너(윤수) 자신과 비교하는 말은 자료에 '[너와 비교]' 줄이 있을 때만, 거기 적힌 대로만 해라. "
        "그 줄이 없으면 네 전적이나 시간을 아는 척하지 마라.\n")
_CLAIM = re.compile(r"(?<![가-힣])(?:(?:나|내)\s?보[다단]|(?:나|내)\s?만큼|나랑\s?(?:비슷|똑같|맞먹)|내가\s?(?:\S+\s?)?[더덜]\s?|내가\s?(?:이김|이겼|졌|짐)|"
                    r"(?:난|나는|나도|내\s?(?:꺼|껀|꺼는|건|기록은?|전적은?|시간은?|티어는?|레벨은?))\s[^.]*\d)")
_ROW = re.compile(r"\[너와 비교\] (?P<what>.+): 이 사람 (?P<theirs>\d+)시간, 너\(윤수\) (?P<mine>\d+)시간")
_LESS = re.compile(r"적|짧|덜|낮|안\s?(?:했|함)|못\s?(?:했|함)|모자|밑|아래|멀었")


def rows(theirs: dict[str, float], mine: dict[str, float]) -> list[str]:
    """For the model: {what: hours} of the friend beside his, as far as both have it."""
    out = []
    for what, hours in theirs.items():
        if what in mine:
            a, b = round(hours), round(mine[what])
            who = "둘이 비슷함" if abs(a - b) <= 0.05 * max(a, b) else "이 사람이 더 많음" if a > b else "네(윤수)가 더 많음"
            out.append(f"[너와 비교] {what}: 이 사람 {a}시간, 너(윤수) {b}시간 → {who}")
    return out


def honest(message: str, facts: list[str]) -> bool:
    """False for a line that sets the bot beside the friend and is wrong, or cannot be checked."""
    if HIS_OWN in facts or not _CLAIM.search(message):
        return True
    known = [m for m in map(_ROW.match, facts) if m]
    plain = message.replace(",", "")
    about = [m for m in known if m["what"].casefold() in message.casefold() or re.search(rf"(?<!\d){m['theirs']}(?!\d)", plain)]
    about = about or (known[:1] if re.search(r"총|전체|통틀|스팀", message) else known)      # (the total comes first)
    if re.search(r"만큼|비슷|똑같|맞먹", message):
        return bool(about) and all(abs(int(m["theirs"]) - int(m["mine"])) <= 0.1 * max(int(m["theirs"]), int(m["mine"])) for m in about)
    numbers = re.search(r"(?<![가-힣])(?:난|나는|나도|내\s?\S+)\s[^.]*?(\d+)", plain)
    if numbers and not re.search(r"보[다단]|내가", message):
        return any(m["mine"] == numbers.group(1) for m in known)
    mine_more = bool(re.search(r"내가(?!\s?(?:졌|짐))", message)) != bool(_LESS.search(message))
    return bool(about) and all((int(m["mine"]) > int(m["theirs"])) == mine_more and m["mine"] != m["theirs"] for m in about)
