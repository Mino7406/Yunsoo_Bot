"""Summarize each friend's style from KakaoTalk into persona_data/people.json (uses the Claude API once per person).

python -m persona.people_build --kakao <카톡.txt> --seed persona_data/people_seed.json --out persona_data/people.json
"""
import argparse
import json
import random
import sys
from collections import defaultdict
from pathlib import Path

import anthropic

from config import load_config
from persona.sources import is_media, parse_kakao

SAMPLE = 300

PROMPT = """아래는 단톡방 친구 '{name}'의 실제 카톡 메시지 샘플이다. (방장 메모: {note})
이 사람을 한 번도 본 적 없는 사람이 대화 상대로 알아볼 수 있게, 메모체 반말로 3줄 이내 요약해라:
말투 특징, 성격/성향, 자주 하는 얘기(게임 등), 윤수(우윤수)와의 관계나 티키타카 느낌.
실명 외의 개인정보(주소, 전화번호, 학교/회사 이름)는 쓰지 마라. 요약만 출력.

{messages}"""


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--kakao", type=Path, required=True)
    ap.add_argument("--seed", type=Path, default=Path("persona_data/people_seed.json"))
    ap.add_argument("--out", type=Path, default=Path("persona_data/people.json"))
    a = ap.parse_args()

    seed = json.loads(a.seed.read_text(encoding="utf-8"))
    by_name = defaultdict(list)
    for line in parse_kakao(a.kakao):
        if not is_media(line.text) and len(line.text) >= 3:
            by_name[line.author].append(line.text.replace("\n", " ")[:120])

    client = anthropic.Anthropic(api_key=load_config().anthropic_api_key, timeout=60)
    rng = random.Random(7)
    out = []
    for p in seed:
        msgs = by_name.get(p["name"], [])
        sample = rng.sample(msgs, min(SAMPLE, len(msgs)))
        traits = ""
        if sample:
            r = client.messages.create(
                model="claude-haiku-5-5", max_tokens=1024, output_config={"effort": "low"},
                messages=[{"role": "user", "content": PROMPT.format(name=p["name"], note=p.get("note") or "없음",
                                                                     messages="\n".join(sample))}])
            traits = " ".join("".join(b.text for b in r.content if b.type == "text").split())
        out.append({**p, "traits": traits})
        print(f"{p['name']}: {traits[:90]}")
    a.out.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"-> {a.out}")


if __name__ == "__main__":
    main()
