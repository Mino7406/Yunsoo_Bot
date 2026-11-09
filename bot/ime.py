"""Notice words typed with the Korean input method switched off ("gma" is 흠, "dbstn" is 윤수).

Each Latin letter is mapped to the Korean keyboard key it sits on and assembled into syllables the way an IME would.
A word only counts as mistyped Korean when it assembles cleanly AND every syllable is one the chat really uses,
so real English ("ok", "lol", "go", "the") is left alone."""
import re
from collections import Counter

_LOWER = dict(zip("qwertyuiopasdfghjklzxcvbnm", "ㅂㅈㄷㄱㅅㅛㅕㅑㅐㅔㅁㄴㅇㄹㅎㅗㅓㅏㅣㅋㅌㅊㅍㅠㅜㅡ"))
_SHIFT = {"Q": "ㅃ", "W": "ㅉ", "E": "ㄸ", "R": "ㄲ", "T": "ㅆ", "O": "ㅒ", "P": "ㅖ"}
_CHO = "ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ"
_JUNG = "ㅏㅐㅑㅒㅓㅔㅕㅖㅗㅘㅙㅚㅛㅜㅝㅞㅟㅠㅡㅢㅣ"
_JONG = " ㄱㄲㄳㄴㄵㄶㄷㄹㄺㄻㄼㄽㄾㄿㅀㅁㅂㅄㅅㅆㅇㅈㅊㅋㅌㅍㅎ"  # index 0 = no final
_VOWELS = set(_JUNG)
_V_COMBO = {("ㅗ", "ㅏ"): "ㅘ", ("ㅗ", "ㅐ"): "ㅙ", ("ㅗ", "ㅣ"): "ㅚ", ("ㅜ", "ㅓ"): "ㅝ", ("ㅜ", "ㅔ"): "ㅞ",
            ("ㅜ", "ㅣ"): "ㅟ", ("ㅡ", "ㅣ"): "ㅢ"}
_F_COMBO = {("ㄱ", "ㅅ"): "ㄳ", ("ㄴ", "ㅈ"): "ㄵ", ("ㄴ", "ㅎ"): "ㄶ", ("ㄹ", "ㄱ"): "ㄺ", ("ㄹ", "ㅁ"): "ㄻ",
            ("ㄹ", "ㅂ"): "ㄼ", ("ㄹ", "ㅅ"): "ㄽ", ("ㄹ", "ㅌ"): "ㄾ", ("ㄹ", "ㅍ"): "ㄿ", ("ㄹ", "ㅎ"): "ㅀ",
            ("ㅂ", "ㅅ"): "ㅄ"}
_F_SPLIT = {v: k for k, v in _F_COMBO.items()}
_SINGLE_FINAL = {c for c in _JONG[1:] if c not in _F_SPLIT}

MIN_SYLLABLE_USES = 5
# real English that happens to assemble into Korean syllables
ENGLISH = frozenset("""go no so do to me my we he she it is as at be by if in of on or up us am an and the you are for not but
can all any out new now one two yes yep nope hey yo hi ok okay lol lmao omg wtf idk btw brb afk dm pc tv ui ai ez rip gg wp
ty thx nice wow cool good bad play game win lose with due than also girls gpt cu skt guru cock sns ah uh hm hmm sk em ex ps tmi ceo cpu gpu ssd pvp pve ost mvp vip dlc rpg fps mmo npc buff nerf hp mp lv exp""".split())
_WORD_RE = re.compile(r"^([A-Za-z]{2,12})([?!.,~]*)$")
_HANGUL_RE = re.compile("[가-힣]")


def qwerty_to_jamo(word: str) -> list[str]:
    """Latin letters -> the Korean jamo on the same keys. All-caps (caps lock) is read as plain keys."""
    if word.isupper():
        word = word.lower()
    return [_SHIFT.get(ch) or _LOWER.get(ch.lower(), "") for ch in word]


def _syllable(cho: str, jung: str, jong: str | None) -> str:
    return chr(0xAC00 + (_CHO.index(cho) * 21 + _JUNG.index(jung)) * 28 + (_JONG.index(jong) if jong else 0))


def compose_2set(jamos: list[str]) -> str | None:
    """Assemble jamo into syllables like a two-set IME. None if anything is left as a lone jamo."""
    out: list[str] = []
    cho = jung = jong = None
    for j in jamos:
        if not j:
            return None
        if j in _VOWELS:
            if cho is None:
                return None
            if jung is None:
                jung = j
            elif jong is None:
                combo = _V_COMBO.get((jung, j))
                if combo is None:
                    return None
                jung = combo
            elif jong in _F_SPLIT:  # a double final: its second consonant starts the next syllable
                first, second = _F_SPLIT[jong]
                out.append(_syllable(cho, jung, first))
                cho, jung, jong = second, j, None
            else:                   # a single final moves in front of the vowel
                out.append(_syllable(cho, jung, None))
                cho, jung, jong = jong, j, None
        else:
            if cho is None:
                if j not in _CHO:
                    return None
                cho = j
            elif jung is None:
                return None
            elif jong is None and j in _SINGLE_FINAL:
                jong = j
            elif jong is not None and (jong, j) in _F_COMBO:
                jong = _F_COMBO[(jong, j)]
            else:
                if j not in _CHO:
                    return None
                out.append(_syllable(cho, jung, jong))
                cho, jung, jong = j, None, None
    if cho is None or jung is None:
        return None
    out.append(_syllable(cho, jung, jong))
    return "".join(out)


_TOKEN_TAIL_RE = re.compile(r"[?!.,~ㅋㅎ]+$")
MIN_PAIR_USES = 3     # a two-syllable-or-longer result needs every neighbouring pair seen this often in the chat
MIN_WORD_USES = 20    # a one-syllable result (엄, 헐, 준...) must be a word the chat says on its own this often


class ImeFixer:
    def __init__(self, corpus: list[str], min_syllable_uses: int = MIN_SYLLABLE_USES):
        self._min_syllable = min_syllable_uses
        self._syllables: Counter = Counter()
        self._pairs: Counter = Counter()
        self._words: Counter = Counter()
        for line in corpus:
            for token in line.split():
                word = _TOKEN_TAIL_RE.sub("", token)
                hangul = "".join(_HANGUL_RE.findall(word))
                if hangul == word and hangul:
                    self._words[word] += 1
                self._syllables.update(_HANGUL_RE.findall(token))
                self._pairs.update(zip(word, word[1:]))

    @classmethod
    def cached(cls, examples: list[dict], path, signature: str) -> "ImeFixer":
        """Counting syllables over every example takes a few seconds even on a fast PC: keep the counts on disk."""
        import pickle
        try:
            with open(path, "rb") as f:
                saved = pickle.load(f)
            if saved.get("v") == 1 and saved.get("sig") == signature:
                fixer = cls([])
                fixer._syllables, fixer._pairs, fixer._words = saved["syllables"], saved["pairs"], saved["words"]
                return fixer
        except Exception:
            pass
        fixer = cls.from_examples(examples)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, "wb") as f:
                pickle.dump({"v": 1, "sig": signature, "syllables": fixer._syllables, "pairs": fixer._pairs,
                             "words": fixer._words}, f, protocol=pickle.HIGHEST_PROTOCOL)
        except OSError:
            pass
        return fixer

    @classmethod
    def from_examples(cls, examples: list[dict]) -> "ImeFixer":
        return cls([text for e in examples for text in [c["text"] for c in e.get("context", [])] + list(e.get("reply", []))])

    def _plausible(self, korean: str) -> bool:
        if any(self._syllables[c] < self._min_syllable for c in korean):
            return False
        if len(korean) == 1:
            return self._words[korean] >= MIN_WORD_USES
        return all(self._pairs[pair] >= MIN_PAIR_USES for pair in zip(korean, korean[1:]))

    def _fix_word(self, token: str) -> str:
        m = _WORD_RE.match(token)
        if not m or m.group(1) != m.group(1).lower() or m.group(1) in ENGLISH:  # names, caps and real English stay
            return token
        korean = compose_2set(qwerty_to_jamo(m.group(1)))
        if korean is None or not self._plausible(korean):
            return token
        return korean + m.group(2)

    def fix(self, text: str) -> str:
        if not text:
            return text
        return "".join(part if part.isspace() or not part else self._fix_word(part) for part in re.split(r"(\s+)", text))
