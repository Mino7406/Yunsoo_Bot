"""Which taught "facts" belong in the persona. The server's own log showed a fact like "우윤수봇은 롤첩이며 ... 놀림" in every
prompt made the bot fixate on 롤첩 (a fifth of its replies had to be redone), and facts about the bot's own development
("프롬프트를 수정 중", "서버 메모리를 늘려줌") are not things 윤수 would say or know. Those stay out."""
import re

# talk about the bot itself, its code or its server: a friend testing or building it, not something about the people
_META = re.compile(r"윤수봇|우윤수봇|프롬프트|서버|메모리|\bmb\b|\bgb\b|토큰|\bapi\b|코드|개발|디버그|테스트|업데이트\s?(?:함|중)|봇(?:을|이|은|한테|에게)|모델|claude|클로드|gpt|제미나이|gemini", re.I)


def usable_fact(fact: str) -> bool:
    """False for facts about the bot itself (its development, or a friend teasing it: "우윤수봇은 롤첩이며 ... 놀림").
    Friends teasing each other is fine and stays."""
    return bool(fact) and not _META.search(fact)
