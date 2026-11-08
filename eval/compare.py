"""Side-by-side: what 윤수 really said vs what the bot says, on held-out conversations.

python -m eval.compare --n 15 --seed 1   ->  eval/out/compare.md
"""
import argparse
import json
import random
import sys
import time
from pathlib import Path

from bot.llm import make_provider
from bot.persona import ChatLine, ExampleIndex, PersonaData
from bot.responder import Responder
from config import load_config


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=15)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--sleep", type=float, default=4.0)
    a = ap.parse_args()

    cfg = load_config()
    data = PersonaData.load(cfg.persona_dir)
    responder = Responder(data, ExampleIndex(data.examples), make_provider(cfg), rng=random.Random(a.seed))
    data.settings["gif_probability"] = 1.0  # show every GIF the model picks

    rows = [json.loads(l) for l in (cfg.persona_dir / "holdout.jsonl").read_text(encoding="utf-8").splitlines() if l]
    rows = [r for r in rows if r["reply"] and len(r["context"]) >= 2]
    sample = random.Random(a.seed).sample(rows, min(a.n, len(rows)))

    out = ["# 진짜 윤수 vs 윤수봇\n"]
    for i, r in enumerate(sample, 1):
        # in the held-out chat, 윤수's earlier lines are "the bot's own" lines from the bot's point of view
        hist = [ChatLine(c["author"], c["text"], "bot" if c["is_target"] else "human") for c in r["context"]]
        o = responder.respond(hist)
        bot = " / ".join(o.messages) if o.messages else "(답 안 함)"
        if o.gif:
            bot += f"  [GIF {o.gif}]"
        out.append(f"## {i}\n")
        out += [f"> {'윤수' if c['is_target'] else c['author']}: {c['text']}" for c in r["context"]]
        out.append(f"\n- **진짜 윤수:** {' / '.join(r['reply'])}")
        out.append(f"- **윤수봇:** {bot}\n")
        print(f"{i}/{len(sample)} done", flush=True)
        time.sleep(a.sleep)

    out.append(f"\n---\nLLM 호출 {responder.stats['calls']}회, 막힘 {responder.stats['blocked']}회, "
               f"단답 대체 {responder.stats['fallbacks']}회, 한도 {responder.stats['rate_limited']}회")
    path = Path("eval/out/compare.md")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(out), encoding="utf-8")
    print(out[-1])
    print(f"-> {path}")


if __name__ == "__main__":
    main()
