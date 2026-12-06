"""Text-only rehearsal of the 30 scenarios: no audio, no phone.

An LLM plays the caller from each scenario; our agent answers with its real
prompt and tools. Afterwards the bookings and leads are checked against the
scenario's expected outcome. This tests the conversation logic (prompt, tools,
Arabic replies) cheaply, before spending time on voice.

    python -m phase0.simulate                 # all 30
    python -m phase0.simulate ar01 en04       # some
    python -m phase0.simulate --model claude-sonnet-5-5

Uses Claude for both the caller and the agent. Needs ANTHROPIC_API_KEY (or an
`ant auth login` profile). Writes phase0/results/simulate-<time>.json.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
load_dotenv(ROOT / ".env")

import anthropic  # noqa: E402

from agent.booking import TZ, AppointmentBook  # noqa: E402
from agent.listings import LeadBook  # noqa: E402
from agent.prompt import GREETING, system_prompt  # noqa: E402
from agent.tools import TOOLS, register_tools  # noqa: E402

HERE = Path(__file__).parent
SCENARIOS = json.loads((HERE / "scenarios.json").read_text(encoding="utf-8"))
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
MAX_TURNS = 14
DEFAULT_MODEL = os.getenv("ANTHROPIC_MODEL", "claude-opus-5-5")
EFFORT = os.getenv("ANTHROPIC_EFFORT", "low")  # the live agent runs at low effort too, for speed
FALLBACK_BETA = "server-side-fallback-2026-07-01"


class Collector:
    """Stands in for the Pipecat LLM service so register_tools can hand us its handlers."""

    def __init__(self):
        self.handlers = {}
        self.hung_up = False

    def register_function(self, name, handler):
        self.handlers[name] = handler

    async def push_frame(self, frame, direction):
        self.hung_up = True


def claude_tools() -> list[dict]:
    """The agent's real tool schemas, in the Messages API format."""
    out = []
    for f in TOOLS.standard_tools:
        d = f.to_default_dict()
        out.append({"name": d["name"], "description": d["description"], "input_schema": d["parameters"]})
    return out


class Usage:
    def __init__(self):
        self.calls = self.input = self.cache_read = self.cache_write = self.output = 0

    def add(self, u):
        self.calls += 1
        self.input += u.input_tokens or 0
        self.cache_read += getattr(u, "cache_read_input_tokens", 0) or 0
        self.cache_write += getattr(u, "cache_creation_input_tokens", 0) or 0
        self.output += u.output_tokens or 0


async def ask(client, usage: Usage, **kw):
    """One Messages call, with server-side fallback if the model declines."""
    resp = await client.beta.messages.create(
        max_tokens=4096,
        output_config={"effort": EFFORT},
        cache_control={"type": "ephemeral"},
        betas=[FALLBACK_BETA],
        fallbacks="default",
        **kw,
    )
    usage.add(resp.usage)
    return resp


def text_of(resp) -> str:
    return "".join(b.text for b in resp.content if b.type == "text").strip()


def expected_day(word: str | None) -> date | None:
    if not word:
        return None
    today = datetime.now(TZ).date()
    w = word.lower()
    if w == "tomorrow":
        return today + timedelta(days=1)
    if w in WEEKDAYS:
        d = today + timedelta(days=1)
        while d.weekday() != WEEKDAYS.index(w):
            d += timedelta(days=1)
        return d
    return date.fromisoformat(word)


def caller_brief(s: dict) -> str:
    lang = {
        "gulf_ar": "Gulf Arabic (Emirati/Khaleeji dialect), in Arabic script",
        "egyptian_ar": "Egyptian Arabic, in Arabic script",
        "levantine_ar": "Levantine Arabic, in Arabic script",
        "mixed": "a natural mix of Arabic (Arabic script) and English, switching mid-sentence",
        "en": f"English with a {s['accent']} way of speaking",
    }[s["language"]]
    lines = "\n".join(f"- {l}" for l in s["caller_lines"])
    # The caller's intent comes from the expected outcome, so a pass means the agent did the right thing.
    intent = {
        "book": "You want to book it today.",
        "lead": "You are not ready to view anything yet: you only want to leave your details. Decline any viewing.",
        "info": "You only want information today. Do not book anything or leave a lead.",
    }[s["expect"]["action"]]
    return f"""You are role-playing a person phoning a Dubai real estate office. You are the CALLER, not the assistant.
Speak {lang}. Your goal: {s['goal']}. {intent}
Follow this script loosely, one line per turn, adapting to what the receptionist says:
{lines}
Rules: reply with ONE short spoken utterance only, no stage directions, no quotes. Answer what you're asked.
Stick to your goal and the facts in your script (budget, bedrooms, area, day, time, name). Do not change them.
If the receptionist offers times, ask for the time in your script. Accept the closest one only if they say yours is not free.
When your goal is done and the receptionist says goodbye, reply with exactly: [BYE]"""


async def agent_turn(client, model, system, messages, tools, handlers, log, usage) -> str:
    """Run the agent until it produces a spoken reply, executing any tool calls."""
    spoken = []
    for _ in range(6):
        t0 = time.perf_counter()
        already_hung_up = handlers["_llm"].hung_up
        resp = await ask(client, usage, model=model, system=system, messages=messages, tools=tools)
        log.append({"llm_seconds": round(time.perf_counter() - t0, 2)})
        # Pass the assistant content back unchanged (thinking blocks included).
        messages.append({"role": "assistant", "content": resp.content})
        if t := text_of(resp):
            spoken.append(t)
            if already_hung_up:  # the voice would read this to the caller
                log.append({"spoke_after_end_call": t})
        if resp.stop_reason == "refusal":
            log.append({"refusal": True})
            return " ".join(spoken)
        uses = [b for b in resp.content if b.type == "tool_use"]
        if resp.stop_reason != "tool_use" or not uses:
            return " ".join(spoken)
        results = []
        run_llm = True
        for tu in uses:
            out = {}

            async def cb(result, properties=None, _out=out):
                _out["r"] = result
                _out["run_llm"] = properties.run_llm if properties is not None and properties.run_llm is not None else True

            handler = handlers.get(tu.name)
            if handler is None:
                out["r"] = {"error": f"Unknown tool {tu.name}"}
            else:
                await handler(SimpleNamespace(arguments=dict(tu.input or {}), result_callback=cb, llm=handlers["_llm"]))
            log.append({"tool": tu.name, "args": dict(tu.input or {}), "result": out.get("r")})
            run_llm = run_llm and out.get("run_llm", True)
            results.append(
                {"type": "tool_result", "tool_use_id": tu.id, "content": json.dumps(out.get("r"), ensure_ascii=False)}
            )
        # All results for one assistant turn go back in a single user message.
        messages.append({"role": "user", "content": results})
        if not run_llm:  # same as the live pipeline: e.g. after end_call the model is not asked again
            return " ".join(spoken)
    return " ".join(spoken)


def grade(s: dict, book: AppointmentBook, leads: LeadBook, log: list) -> dict:
    e = s["expect"]
    problems = []
    tools_called = [x["tool"] for x in log if "tool" in x]
    if e["action"] == "book":
        if len(book.appointments) != 1:
            problems.append(f"expected 1 booking, got {len(book.appointments)}")
        else:
            a = book.appointments[0]
            if e.get("ref") and a.listing_ref != e["ref"]:
                problems.append(f"listing {a.listing_ref} != {e['ref']}")
            if e.get("service") and a.service != e["service"]:
                problems.append(f"service {a.service} != {e['service']}")
            want_day = expected_day(e.get("day"))
            if want_day and a.start.date() != want_day:
                problems.append(f"day {a.start.date()} != {want_day}")
            if e.get("time") and a.start.strftime("%H:%M") != e["time"]:
                problems.append(f"time {a.start:%H:%M} != {e['time']}")
            if e.get("name") and e["name"].split()[0].lower() not in a.name.lower():
                problems.append(f"name {a.name!r} vs {e['name']!r}")
        if not leads.leads:
            problems.append("no lead saved after booking")
    elif e["action"] == "lead":
        if book.appointments:
            problems.append("booked when only a lead was expected")
        if not leads.leads:
            problems.append("no lead saved")
        else:
            l = leads.leads[-1]
            for k in ("purpose", "beds", "budget_aed"):
                if e.get(k) is not None and getattr(l, k) != e[k]:
                    problems.append(f"{k} {getattr(l, k)!r} != {e[k]!r}")
            if e.get("name") and e["name"].split()[0].lower() not in l.name.lower():
                problems.append(f"name {l.name!r} vs {e['name']!r}")
            if e.get("notes_contains") and e["notes_contains"].lower() not in (l.notes or "").lower():
                problems.append(f"notes do not mention {e['notes_contains']}")
    else:  # info
        if book.appointments:
            problems.append("booked when the caller only asked a question")
        if e.get("ref") and "find_listing" not in tools_called:
            problems.append("answered about a listing without calling find_listing")
    if "end_call" not in tools_called:
        problems.append("never called end_call")
    if any("spoke_after_end_call" in x for x in log):
        problems.append("kept talking after end_call")
    return {"pass": not problems, "problems": problems}


async def run_one(client, model, caller_model, s, usage) -> dict:
    book, leads, llm = AppointmentBook(), LeadBook(), Collector()
    register_tools(llm, book, caller_phone="+971500000000", leads=leads)
    handlers = dict(llm.handlers, _llm=llm)
    tools = claude_tools()
    system = system_prompt()
    # The call opens with the greeting, so the agent's history starts with the caller picking up.
    agent_msgs = [{"role": "user", "content": "(The call connects.)"}, {"role": "assistant", "content": GREETING}]
    caller_system = caller_brief(s)
    caller_msgs = [{"role": "user", "content": GREETING}]
    transcript = [{"agent": GREETING}]
    log: list = []
    for _ in range(MAX_TURNS):
        r = await ask(client, usage, model=caller_model, system=caller_system, messages=caller_msgs)
        said = text_of(r)
        caller_msgs.append({"role": "assistant", "content": r.content})
        if said.startswith("[BYE]") or llm.hung_up or not said:
            break
        transcript.append({"caller": said})
        agent_msgs.append({"role": "user", "content": said})
        reply = await agent_turn(client, model, system, agent_msgs, tools, handlers, log, usage)
        transcript.append({"agent": reply})
        caller_msgs.append({"role": "user", "content": reply or "(silence)"})
        if llm.hung_up:
            break
    result = grade(s, book, leads, log)
    llm_times = [x["llm_seconds"] for x in log if "llm_seconds" in x]
    return {
        "id": s["id"],
        **result,
        "median_llm_seconds": sorted(llm_times)[len(llm_times) // 2] if llm_times else None,
        "transcript": transcript,
        "tool_log": [x for x in log if "tool" in x],
    }


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("ids", nargs="*")
    ap.add_argument("--model", default=DEFAULT_MODEL, help="the receptionist")
    ap.add_argument("--caller-model", default=DEFAULT_MODEL, help="plays the caller")
    ap.add_argument("--parallel", type=int, default=6)
    args = ap.parse_args()
    chosen = [s for s in SCENARIOS if not args.ids or s["id"] in args.ids]
    client = anthropic.AsyncAnthropic()
    usage = Usage()
    gate = asyncio.Semaphore(args.parallel)

    async def one(s):
        async with gate:
            try:
                r = await run_one(client, args.model, args.caller_model, s, usage)
            except anthropic.APIError as e:
                r = {"id": s["id"], "pass": False, "problems": [f"API error: {e}"], "transcript": [], "tool_log": []}
            mark = "PASS" if r["pass"] else "FAIL"
            print(f"{mark}  {s['id']:5} {s['language']:12} {'; '.join(r['problems'])}", flush=True)
            return r

    results = await asyncio.gather(*(one(s) for s in chosen))
    passed = sum(r["pass"] for r in results)
    times = sorted(t for r in results if r.get("median_llm_seconds") for t in [r["median_llm_seconds"]])
    print(f"\n{passed}/{len(results)} passed with {args.model} (caller {args.caller_model}, effort {EFFORT})")
    if times:
        print(f"Median agent LLM call: {times[len(times) // 2]:.2f}s (text only, no speech)")
    print(
        f"API calls {usage.calls}; tokens in {usage.input} + cache read {usage.cache_read}"
        f" + cache write {usage.cache_write}; out {usage.output}"
    )
    out = HERE / "results" / f"simulate-{datetime.now():%Y%m%d-%H%M%S}.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(
        json.dumps(
            {"model": args.model, "caller_model": args.caller_model, "effort": EFFORT, "passed": passed,
             "total": len(results), "usage": vars(usage), "results": results},
            ensure_ascii=False, indent=1, default=str,
        ),
        encoding="utf-8",
    )
    print(f"Transcripts: {out}")


if __name__ == "__main__":
    asyncio.run(main())
