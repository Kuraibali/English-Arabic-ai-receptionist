# Phase 0: does Gulf Arabic work?

Before building the product, we prove that a voice stack can hold a real estate call in Gulf Arabic and English:
understand names, numbers, areas and times, reply fast, and sound natural to native speakers.

**Pass mark:** one stack gets the outcome right in at least 27 of the 30 scenarios (9 in 10), with a median reply
delay under about 1.5 seconds and a voice rated at least 4 out of 5 by native Arabic speakers.
If no stack passes, that is the finding. We fix it (other provider, custom vocabulary, a different voice) before
building anything else.

## The 30 scenarios

[`scenarios.json`](scenarios.json) holds 30 calls to a fictional Dubai office, "Palm Key Real Estate":

| Language | Calls | What they stress |
|---|---|---|
| Gulf Arabic (Emirati, Saudi) | 10 | Dialect words, Arabic numbers ("ألف واثنين وأربعين"), family names, interrupting |
| Egyptian and Levantine Arabic | 5 | Non-Gulf Arabic, which many Dubai callers speak |
| Arabic-English mixed | 5 | Switching mid-sentence: "أبغي viewing للvilla" |
| English, many accents | 10 | Indian, Pakistani, Filipino, British, Russian, Nigerian, American, Iranian, noise |

Each scenario has the caller's lines, the expected outcome (booking, lead or information only), the key terms the
speech-to-text must catch (`must_hear`), and any rule the agent must not break (no invented listings, no promised
discount or mortgage approval).

## Three tests, cheapest first

### 1. Text rehearsal (no voice, about 10 minutes)

An AI plays each caller against our agent's real prompt and tools. This checks the conversation logic: does it
book the right listing, day and time, save the lead, and keep to the rules?

```bash
python -m phase0.simulate            # all 30
python -m phase0.simulate ar01 mx01  # a few
```

Uses Claude for both sides (`ant auth login`, or `ANTHROPIC_API_KEY` in `.env`). Fix the prompt until it passes at least 27 of 30, then move on.

### 2. Speech-to-text benchmark (recorded lines)

1. Native speakers read each scenario's caller lines aloud. Save one file per line as
   `phase0/recordings/<scenario>-<line number>.wav` (for example `ar01-1.wav`), recorded on a phone so it sounds
   like a call.
2. Run every provider over the same recordings:

```bash
python -m phase0.stt_bench --providers soniox azure elevenlabs
```

It reports, per provider and language group: key terms caught (names, numbers, areas, times), character error
rate, and how long the final transcript took after the speaker stopped.

### 3. Live calls (the real test)

```bash
STT_PROVIDER=soniox TTS_PROVIDER=elevenlabs python local.py
```

Open http://localhost:7860, press **Call**, and play each scenario as the caller. Fill in one row per call in
[`scorecard.csv`](scorecard.csv): outcome right, which field was wrong, reply delay, voice rating, whether a rule
was broken. Repeat for the two best stacks from test 2.

## Providers and keys

Set in `.env` (see `.env.example`). Only the providers you test need keys.

| Setting | Options |
|---|---|
| `STT_PROVIDER` | `soniox` (default), `azure`, `elevenlabs` |
| `TTS_PROVIDER` | `soniox` (default), `azure`, `elevenlabs` |
| `LLM_PROVIDER` | `anthropic` (default, `ANTHROPIC_MODEL`, default `claude-opus-5-5`), `openai` |

## Results so far

### Text rehearsal, 7 December 2026

Claude plays each caller; the agent runs with its real prompt and tools. `claude-opus-5-5` at low effort for both.

| Run | Result | What changed before it |
|---|---|---|
| 1 | 24/30 | first run |
| 2 | 27/30 | fixes below |
| 3 | 27/30 | code restructured, same behaviour; run just after midnight |

Fixes between run 1 and run 2, all found by the rehearsal:

- **Area names (agent bug).** Callers say "JVC", "Marina", "Downtown"; listings store "Jumeirah Village Circle" and so
  on, so the search found nothing and Sara said no studios existed. Added area aliases, and listings up to 10% over
  budget are now offered instead of hidden.
- **Talking after hanging up (agent bug).** After `end_call` the model wrote an English summary for staff, which the
  voice would read to the caller. `end_call` now returns with `run_llm=False`, so no further reply is generated, and
  the prompt says everything written is spoken.
- **Caller drift (test bug).** The simulated caller accepted viewings when its scenario only wanted to leave details,
  took offered times instead of its own, or raised its budget. Its brief now keeps to the scenario's facts and intent.

The three failures in run 2:

- `mx02`, `ar07`: names spelled "Noor" and "Mariam" where the test expects "Nour" and "Maryam" (both valid).
- `ar07`: run on a Sunday, so the caller's "Sunday" was today; Sara offered the following Monday, read the full date
  back and the caller agreed. The test expected tomorrow.
- `ar03`: lead saved without bedrooms; in that run the simulated caller never said how many.

The three failures in run 3 all come from the clock: it ran at about 00:50 Dubai time, early Monday.

- `ar01`, `mx01`: the caller asked for "tomorrow afternoon". Sara pointed out it was already Monday and asked whether
  they meant today or Tuesday; the simulated caller said today. The test expected Tuesday.
- `mx05`: the caller asked for "Monday" and Sara booked today, Monday. The test expected next Monday.

Median model reply in run 3: 1.88 s (text only). 367 API calls; about 0.78M input tokens (81% read from cache), 31k
output tokens.

Speed against accuracy, same 30 calls, Opus 5.5 playing the callers:

| Receptionist model | Calls right | Median model reply (text only) |
|---|---|---|
| `claude-opus-5-5`, low effort (default) | 27/30 | 2.33 s |
| `claude-haiku-5-5`, low effort | 25/30 | 1.18 s |

Speech adds its own delay, so the 1.5 s target needs live tests (test 3) to choose between them. Set
`ANTHROPIC_MODEL` to switch.

Median model reply with Opus: 2.3 s (text only, no speech). Run 2 used about 0.74M input tokens (80% read from cache) and
29k output tokens.

### Not measured yet

- Speech-to-text on real Gulf Arabic recordings (test 2): needs recordings and a Soniox, Azure or ElevenLabs key.
- Live calls, reply delay with speech, and native-speaker voice ratings (test 3).
