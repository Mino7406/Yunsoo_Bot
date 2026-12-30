"""What a friend's message means for the game-account feature, decided by the LLM instead of by a pile of regular expressions.

Korean chat is too loose for patterns ("내 메이플 캐릭터 조회해줘" once saved 조회해줘 as a nickname, "진정" was taken for a nick). The model
reads the message with the chat around it and the accounts already on file, and answers in JSON: teach (a friend names an account),
query (a friend asks to see one), deny (what was saved is wrong: "그거 아니야", "정보가 아니라 …", "메이플 안 함"). A small model can still
be wrong, so nothing is taken on its word: every account name must literally stand in the message, the owner must be the speaker or
someone in the roster, a denial must hit something really on file, and low confidence is dropped. If the model is unavailable the caller
falls back to the old pattern detection."""
import json
import re
from dataclasses import dataclass, field

from bot.games.accounts import LABELS, Query, Teaching, _BARE_CHAT, _NICK_STOP, _NOT_IDS, _clean_account, _find_person, _people_in

GAMES = ("maple", "overwatch", "lol", "valorant", "riot", "steam", "warframe", "warframe_pc", "warframe_mobile")
MIN_CONFIDENCE = 0.7
SURE = 0.85            # a teaching between the two is asked back ("맞음?") instead of saved
MAX_TOKENS = 400
# a message with none of these has nothing to do with game accounts: no model call
GATE = re.compile(r"메이플|옵치|오버워치|배틀\s?태그|배넷|롤(?![가-힣])|리그\s?오브|소환사|발로|라이엇|스팀|[Ss]team|워프|와프|닉네임|닉|계정|캐릭|본캐|부캐|아이디|전투력|유니온|무릉|헥사|스타포스|플탐|플레이\s?타임")
# short denials that need no game word when the bot has just learned something
BARE_DENIAL = re.compile(r"아니|아냐|아님|틀렸|틀림|잘못|그거\s?말고|그게\s?아니")

SYSTEM = (
    "너는 디스코드 친구방 봇의 '게임 계정' 담당이다. 친구 메시지 하나를 읽고 계정과 관련해 무엇을 원하는지 JSON으로만 답해라.\n"
    "출력 형식: {\"items\": [ {\"action\": \"teach|query|deny\", \"game\": \"...\", \"owner\": \"self|이름|null\", \"account\": \"...|null\", "
    "\"confidence\": 0.0~1.0} ]} . 해당 없으면 {\"items\": []}.\n"
    "- action=teach: 친구가 게임 계정/닉네임을 직접 알려준다(\"내 메이플 닉은 바보야\", \"닉네임은 반마겸상안함이야\"). account는 메시지에 적힌 이름 그대로.\n"
    "- action=query: 계정·전적·캐릭터 정보를 보여달라는 요청(\"내 메이플 조회해줘\", \"종률이 롤 전적\", \"오교굣 메이플 보여줘\"). "
    "저장된 친구 것이면 owner에 \"self\" 또는 이름, 친구가 아닌 공개 닉네임을 직접 말했으면 owner=null에 account에 그 닉네임.\n"
    "- action=deny: 봇이 외운 것이 틀렸다고 말한다(\"내 닉네임이 정보가 아니라 …\", \"그거 아니야\", \"재열이 메이플 안 함\"). "
    "owner와 game을 채우고, 어떤 계정인지 말했으면 account도.\n"
    "- 메이플은 한 사람이 캐릭터를 여러 개 가진다. 새 캐릭터를 알려주면 teach 하나뿐이고, 전에 외운 캐릭터가 틀렸다는 말(deny)이 아니다.\n"
    "- game: maple(메이플) overwatch(옵치·배틀태그) lol(롤) valorant(발로란트) riot(라이엇 계정) steam(스팀) warframe(워프레임) "
    "warframe_pc warframe_mobile 중 하나. 대화 흐름상 분명하면 메시지에 게임 이름이 없어도 된다.\n"
    "- owner: 말한 본인 얘기면 \"self\", 다른 사람이면 [사람들]에 있는 이름 그대로.\n"
    "절대 규칙: 요청하는 말(조회해줘·정보·전적·보여줘·알려줘)이나 감탄·잡담(진정, 안함, 아니, 잠깐)은 계정 이름이 아니다. "
    "account는 반드시 메시지에 그대로 적힌 글자여야 하고, 없으면 null. (예외: 롤·발로·옵치 닉의 # 뒤 태그만 새로 알려주면, 외우고 있는 이름에 그 태그를 붙여 적는다.) 계정 얘기가 아니거나 과거 일에 대한 잡담·질문(\"조회할 때 링크로 입력했다는 게 실화야?\")이면 빈 목록. "
    "확신이 없으면 confidence를 낮게(0.5 이하) 써라. 지어내지 마라.\n"
    "예시:\n"
    "\"내 메이플 캐릭터 조회해줘 닉네임은 반마겸상안함 이야\" → teach(maple, self, 반마겸상안함) + query(maple, self, null)\n"
    "\"내 메이플 캐릭터 정보 알려줘\" → query(maple, self, null)  (정보는 이름이 아님)\n"
    "\"내 닉네임이 정보가 아니라 내 캐릭터는 반마겸상안함이야\" → deny(maple, self, 정보) + teach(maple, self, 반마겸상안함)\n"
    "\"내 메이플 부캐는 불꽃머리야\" → teach(maple, self, 불꽃머리)  (이미 외운 캐릭터가 있어도 deny는 없음)\n"
    "\"내 롤 뒤에 태그 KR2임\" (외우고 있는 롤 계정이 달토끼일 때) → teach(lol, self, 달토끼#KR2)\n"
    "\"최재열은 메이플을 아예안함\" → deny(maple, 최재열, null)\n"
    "\"진정\" (봇이 누구에게 닉을 물은 뒤) → 빈 목록\n"
    "\"오늘 점심 뭐먹지\" → 빈 목록"
)


@dataclass
class Plan:
    teachings: list[Teaching]
    denials: list[tuple[int, str, str, str | None]]   # (person id, name, game, account or None = whatever is on file for that game)
    query: Query | None
    unsure: list[Teaching] = field(default_factory=list)   # teachings the model was only fairly sure of: to be confirmed first


def _prompt(text: str, speaker_name: str, roster_names: list[str], recent: list[str], known_lines: list[str], last_bot: str | None) -> str:
    parts = [f"[말한 사람] {speaker_name}", "[사람들] " + ", ".join(roster_names) if roster_names else "[사람들] (없음)"]
    if known_lines:
        parts.append("[봇이 외우고 있는 계정]\n" + "\n".join(known_lines))
    if recent:
        parts.append("[직전 대화]\n" + "\n".join(recent[-6:]))
    if last_bot:
        parts.append(f"[봇의 마지막 말] {last_bot}")
    parts.append(f"[이번 메시지] {text}")
    return "\n".join(parts)


def _parse(raw: str) -> list[dict] | None:
    raw = (raw or "").strip()
    raw = re.sub(r"^```(?:json)?|```$", "", raw, flags=re.M).strip()
    m = re.search(r"\{.*\}", raw, re.S)
    if not m:
        return None
    try:
        items = json.loads(m.group(0)).get("items", [])
    except (ValueError, AttributeError):
        return None
    return [i for i in items if isinstance(i, dict)] if isinstance(items, list) else None


def validate(items: list[dict], text: str, speaker: tuple[int, str], roster: dict[str, int], names: dict[int, str], known) -> Plan:
    """Keep only what the message really backs up. `known(pid)` gives the accounts on file for a person as (game, account)."""
    teachings: list[Teaching] = []
    unsure: list[Teaching] = []
    denials: list[tuple[int, str, str, str | None]] = []
    query: Query | None = None

    def owner_of(raw) -> tuple[int, str] | None:
        if raw in (None, "", "null", "None"):
            return None
        if str(raw) in ("self", "나", "본인"):
            return speaker
        who = _find_person(str(raw), speaker, roster, names)
        return (who[0], who[1]) if who and who[0] is not None else None

    for it in items:
        try:
            conf = float(it.get("confidence", 0))
        except (TypeError, ValueError):
            continue
        action, game = it.get("action"), it.get("game")
        if conf < MIN_CONFIDENCE or action not in ("teach", "query", "deny"):
            continue
        game = game if game in GAMES else None
        acc_raw = it.get("account")
        acc = None
        if isinstance(acc_raw, str) and acc_raw.strip():
            acc_raw = acc_raw.strip()
            if acc_raw in text:                       # the name must really stand in the message
                acc = _clean_account(acc_raw)         # (also drops request words like 조회해줘)
                if acc in _BARE_CHAT or acc in _NICK_STOP or acc in _NOT_IDS:
                    acc = None                        # chat words like 진정 / 잠깐 are no names
        owner = owner_of(it.get("owner"))
        if action == "teach":
            if acc is None and owner and isinstance(acc_raw, str) and "#" in acc_raw:     # only the new tag was said: the name is on file
                name, tag = (part.strip() for part in acc_raw.split("#", 1))
                have = {a.partition("#")[0].strip().casefold() for g, a in known(owner[0]) if g in (game, "riot")}
                if name.casefold() in have and re.search(rf"(?<![A-Za-z0-9]){re.escape(tag)}(?![A-Za-z0-9])", text) and len(tag) > 1:
                    acc = f"{name}#{tag}"
            if game and acc and owner:
                (teachings if conf >= SURE else unsure).append(Teaching(owner[0], owner[1], game, acc))
        elif action == "deny":
            if owner is None:
                continue
            on_file = known(owner[0])
            if isinstance(acc_raw, str) and acc_raw.strip() and acc_raw.strip() not in text:
                continue                              # it named something the message never said
            acc = acc_raw if isinstance(acc_raw, str) and acc_raw.strip() and acc_raw.strip() in text else None   # (a saved name may be a word like 정보)
            if game is None and acc:
                game = next((g for g, a in on_file if a == acc), None)
            if game is None:
                continue
            if any(g == game and acc in (None, a) for g, a in on_file):
                denials.append((owner[0], owner[1], game, acc))
        elif action == "query" and query is None:
            if owner is not None:
                query = Query([owner], game)
            elif acc and game in ("maple", "steam"):
                query = Query([], game, acc)
            elif game and acc is None and it.get("owner") in (None, "", "null"):
                query = Query([speaker], game)        # "메이플 전적 보여줘": nobody named is the one asking
    return Plan(teachings, denials, query, unsure)


PERSON = ("디스코드 친구방에서 친구가 게임 전적 봇에게 한 메시지다. [낱말]이 사람(친구의 이름이나 별명, 게임하는 사람)을 가리키면 \"사람\", "
          "게임 캐릭터·게임 용어·날짜·물건·동작 같은 다른 것이면 \"아님\"이라고만 답해라. 다른 말은 쓰지 마라.")


def is_person(complete, text: str, word: str) -> bool | None:
    """Does this word stand for somebody in the message ("길동 롤 전적 보여줘")? None when the model could not say."""
    try:
        said = complete(PERSON, f"[메시지] {text}\n[낱말] {word}", 20).strip(" .\"'")
    except Exception:
        return None
    return True if said.startswith("사람") else False if said.startswith("아") else None


def classify(complete, text: str, speaker: tuple[int, str], roster: dict[str, int], names: dict[int, str], known,
             recent: list[str], last_bot: str | None = None) -> Plan | None:
    """The model's reading of one message as a validated Plan, or None when the model could not be asked or answered nonsense
    (the caller then uses the pattern detection)."""
    people = _people_in(text, speaker, roster, names)
    known_lines = []
    for pid, pname in {speaker, *people}:
        for g, a in known(pid):
            known_lines.append(f"{pname}: {LABELS.get(g, g)}({g}) = {a}")
    prompt = _prompt(text, speaker[1], sorted({n for n in names.values()}), recent, known_lines, last_bot)
    try:
        raw = complete(SYSTEM, prompt, MAX_TOKENS)
    except Exception:
        return None
    items = _parse(raw)
    if items is None:
        return None
    return validate(items, text, speaker, roster, names, known)
