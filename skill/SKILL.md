---
name: english-arabic-ai-receptionist
description: Sets up a bilingual English and Arabic AI phone receptionist that switches language with the caller, answers questions, books viewings or appointments and saves leads. Tuned for Gulf Arabic, also understands Egyptian and Levantine Arabic. Ships a working Pipecat voice agent (Claude + Soniox, Azure or ElevenLabs speech), a 30-call Arabic and English test suite and a browser demo (a Dubai real estate office), then adapts it to your business in any city (real estate, clinic, salon, any appointment business). Use for "bilingual AI receptionist", "Arabic voice agent", "answer calls in Arabic and English", "AI receptionist Dubai / Riyadh / Cairo", "AI receptionist for my clinic/real estate office".
argument-hint: "[target folder] [business type]"
---

# Bilingual English & Arabic AI Receptionist

Built by Kuraib Ali (https://kuraib.site). MIT licence.

The project lives in `template/` next to this file (use this skill's base directory). It is a complete Python app:
a Pipecat voice pipeline, five tools, a demo office ("Sara" at Palm Key Real Estate, Dubai), tests and the Phase 0
test kit. Your job is to copy it, make it the user's office, prove it works, and show them how to take calls.

Never paste, print or commit an API key. Keys go only in the project's `.env`, which is gitignored.

## 1. Find out about the business

Ask only what you cannot see. You need:

- Business name (English and Arabic), type, city and country.
- What callers want: viewings, appointments, prices, opening hours, directions.
- Opening days and hours, appointment length, services or listings (a file, a website or a list in chat).
- Who follows up on leads, and how (WhatsApp, call back).

If the user just wants to try it, skip this and run the demo office as it is.

## 2. Copy the template

Copy `template/` into the target folder (default `./ai-receptionist`). Do not copy into a folder that already has
files without asking. Then:

```
python -m venv .venv
.venv/bin/pip install -r requirements.txt      # Windows: .venv\Scripts\pip
cp .env.example .env
```

Python 3.11 or later. On Windows `tzdata` (in requirements) supplies the Asia/Dubai time zone.

## 3. Make it their office

| What | File |
|---|---|
| Name, persona, greeting, rules, dialect | `agent/prompt.py` |
| Listings or services the agent may talk about | `agent/listings.py` |
| Days, hours, slot length, bookable services | `agent/booking.py` |
| Tool names and fields | `agent/tools.py` |
| Words the speech-to-text should expect (areas, doctor names, brands) | built from listings in `agent/providers.py` |

Rules that stay in every version:

- The greeting says the caller is talking to an AI assistant and that the call may be recorded.
- The agent never states a price, availability, slot or fact it did not get from a tool.
- Everything the model writes is spoken to the caller: no notes or summaries for staff (the tools record those).

For a **clinic**: replace listings with doctors and specialties, use appointment types as services, and add to the
prompt: never give medical advice or a diagnosis; for an emergency tell the caller to hang up and call the local
ambulance number (998 in the UAE; look up the right one for other countries). Patient data is regulated health data.
In the UAE it falls under Federal Law No. 2 of 2019 (ICT in health) and must be stored and processed inside the UAE,
so host the clinic version in a UAE cloud region and choose providers with UAE processing (Azure Speech `uaenorth`,
for example) before real patients call. Elsewhere, find the local health-data rules before going live. Tell the user
this; do not claim compliance.

Update `phase0/scenarios.json` so the test calls match the new business (keep 30, keep the language mix), then run
`pytest`: `tests/test_scoring.py` checks every scenario is complete and fair.

## 4. Keys

- **Claude** (the conversation): the user runs `ant auth login` once, or puts `ANTHROPIC_API_KEY` in `.env`.
  Default model `claude-opus-5-5` at `ANTHROPIC_EFFORT=low`. `ANTHROPIC_MODEL` can be changed to measure latency.
- **Speech**: one of Soniox (`SONIOX_API_KEY`), Azure Speech (`AZURE_SPEECH_KEY`, region `uaenorth`) or ElevenLabs
  (`ELEVENLABS_API_KEY` plus an Arabic `ELEVENLABS_VOICE_ID`). Set `STT_PROVIDER` and `TTS_PROVIDER`.
- **Telnyx** (`TELNYX_API_KEY`) only for real phone calls.

Ask the user to add keys themselves. If a key is missing, say which and continue with what works.

## 5. Prove it works, cheapest first

1. `pytest`: booking rules, tools, scenarios. No keys needed.
2. `python -m phase0.simulate`: Claude plays 30 callers (Gulf, Egyptian, Levantine, mixed, English accents) against
   the agent's real prompt and tools, then checks each booking or lead. Pass mark: 27 of 30. Read the failures in
   `phase0/results/simulate-*.json`, fix the prompt or tools, run again. Report the real score; never round it up.
3. `python -m phase0.stt_bench --providers soniox azure elevenlabs`: only once native speakers have recorded the
   caller lines (`phase0/recordings/<scenario>-<n>.wav`). Compares speech-to-text on key terms and error rate.
4. `python local.py`, open http://localhost:7860, press Call: live voice in the browser with captions.
   Before speech keys exist, `python -m phase0.make_replay <scenario>` turns a rehearsal call into a replay at
   http://localhost:7860/?replay=<scenario> (labelled on the page: no voice, simulated timing). Good for showing the
   owner what callers will experience. `docs/how-it-works.html` is an interactive diagram of the call loop.

## 6. Take real calls

`python server.py` (port 8765), expose it (`cloudflared tunnel --url http://localhost:8765`), create a Telnyx TeXML
application pointing at `https://<host>/texml`, and attach a number. Most businesses forward their existing number
to it. In the UAE the usual route is for the business
to forward its existing number: UAE numbers need a trade licence and Emirates ID, and Twilio has no voice-enabled UAE
numbers. Dubai two-way numbers also need DNCR registration for outbound calling.

Bookings and leads live in memory in the template. Before real customers, replace `AppointmentBook` and `LeadBook`
with the user's calendar or CRM.

## Report

Finish with: what was set up and where, the rehearsal score (with failures, if any), which keys are still missing,
and the next step (record calls for the speech test, or connect a number).
