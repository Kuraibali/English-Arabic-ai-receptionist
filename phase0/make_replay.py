"""Turn one text-rehearsal call into a replay for the browser page.

    python -m phase0.make_replay ar01                     # from the newest simulate-*.json
    python -m phase0.make_replay ar01 --from phase0/results/simulate-20261207-000542.json

Writes web/replays/<id>.json; open http://localhost:7860/?replay=<id> with local.py running
(or any static server on web/). English captions are made with Claude, as on a live call.
Timing is estimated from the length of each line; no audio is involved.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
load_dotenv(ROOT / ".env")

from agent.captions import Translator  # noqa: E402


def seconds_for(text: str) -> float:
    words = len(text.split())
    return round(max(1.2, min(9.0, words / 2.6)), 1)  # about 2.6 spoken words a second


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("id")
    ap.add_argument("--from", dest="src")
    args = ap.parse_args()
    src = Path(args.src) if args.src else sorted((ROOT / "phase0" / "results").glob("simulate-*.json"))[-1]
    run = json.loads(src.read_text(encoding="utf-8"))
    call = next(r for r in run["results"] if r["id"] == args.id)
    booking = next((t["result"] for t in call["tool_log"] if t["tool"] == "book_viewing" and t["result"].get("booked")), None)

    translator = Translator()
    turns = []
    for t in call["transcript"]:
        role, text = ("assistant", t["agent"]) if "agent" in t else ("user", t["caller"])
        if not text.strip():
            continue
        turns.append({"role": role, "text": text, "seconds": seconds_for(text), "en": await translator.to_english(text)})
    if booking:  # show the card after the turn where Sara confirms it
        said_booked = ("i've booked", "is booked", "booked your", "your booking is confirmed", "booking is done")
        confirm = next((i for i, t in enumerate(turns) if t["role"] == "assistant"
                        and any(w in t["en"].lower() for w in said_booked)), len(turns) - 2)
        turns[confirm]["booking"] = {k: booking[k] for k in ("name", "service", "when", "listing_ref")}

    out = ROOT / "web" / "replays" / f"{args.id}.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps({"id": args.id, "source": src.name, "model": run.get("model"), "turns": turns},
                              ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{out} ({len(turns)} turns, {sum(t['seconds'] for t in turns):.0f}s of speech)")


if __name__ == "__main__":
    asyncio.run(main())
