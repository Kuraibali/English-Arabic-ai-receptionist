# Bilingual English & Arabic AI receptionist

A phone receptionist that speaks English and Arabic and switches with the caller, mid-sentence if they do. It is tuned
for Gulf Arabic and also understands Egyptian and Levantine Arabic. The demo is "Sara" at Palm Key Real Estate, a
fictional Dubai office: she answers questions about listings, qualifies the caller, books viewings and saves the lead
for an agent. Swap in your own business, city and services (see [Customising](#customising)).

Built by [Kuraib Ali](https://kuraib.site).

**Status: Phase 0.** We are proving that Gulf Arabic works before building the product. See
[phase0/README.md](phase0/README.md) for the 30 test calls, the scorecard and the three tests.

![Sara books a viewing in Gulf Arabic: replay of a real rehearsal call in the browser demo](docs/demo.gif)

*A real text-rehearsal call replayed in the browser call page at 2.5x speed (`index.html?replay=ar01`). No voice is
recorded yet: the voice levels and timing are simulated; the words, translations, tool calls and booking are real.
Full-speed video: [docs/demo.mp4](docs/demo.mp4). Interactive diagram of the call loop: [docs/how-it-works.html](docs/how-it-works.html)
(download and open in a browser).*

From the same rehearsal (Claude Opus 5.5 playing the caller, `python -m phase0.simulate ar01`):

```
Sara:    مرحبا، معك سارة من بالم كي للعقارات، المساعدة الذكية للمكتب. المكالمة ممكن تتسجل للجودة. كيف أقدر أساعدك؟
Caller:  السلام عليكم، شفت عندكم شقة في دبي مارينا، الرقم بي كي ألف واثنين وأربعين
Sara:    وعليكم السلام، حياك الله! الشقة P K ten forty-two غرفة وصالة في Marina Gate 2 في دبي مارينا، مساحتها ثمنمية وعشرين قدم مربع، وإيجارها مية وخمسطعش ألف درهم في السنة. تحب نحجز لك viewing؟
Caller:  إيه، أبغي أشوفها باكر العصر
Sara:    تامر أمر، باكر الاثنين فاضي الساعة ثلاث العصر، أو أربع، أو خمس. أي وقت يناسبك؟
```

Tools called: `find_listing(PK-1042)`, `check_availability(tomorrow)`, `book_viewing(... 16:00)`, `save_lead`, `end_call`.

**Phase 0 text rehearsal: 27 of 30 calls right** with `claude-opus-5-5` (low effort), median 1.9 s to 2.3 s per model reply across the last two runs.
Speech (recognition and voice) is not measured yet; see [phase0/README.md](phase0/README.md#results-so-far).

## What's inside

| Area | What it does |
|---|---|
| Business | Demo Dubai real estate office (`agent/prompt.py`, `agent/listings.py`), replaceable with yours |
| Language | English and Arabic, switching with the caller; tuned for Gulf Arabic, other Arabic dialects understood |
| LLM | Claude (`claude-opus-5-5` at low effort by default; OpenAI also selectable) |
| Tools | find listing, check slots, book viewing, save lead, hang up |
| Speech providers | Soniox, Azure (`ar-AE`, UAE region) or ElevenLabs, chosen in `.env` (`agent/providers.py`) |
| Measurement | reply delay per turn logged to `phase0/results/latency.csv`; text simulator; STT benchmark |
| Time zone | Asia/Dubai by default, set in `agent/booking.py` |

## How it works

```mermaid
flowchart LR
    phone(("Caller")) <--> telnyx["Telnyx"]
    telnyx <-->|"audio over WebSocket"| server["FastAPI server"]
    subgraph pipeline ["Pipecat pipeline"]
        stt["Speech-to-text (Soniox, Azure or ElevenLabs)"] --> llm["Claude + tools"]
        llm --> tts["Voice (Soniox, Azure or ElevenLabs)"]
    end
    server <--> stt
    tts --> server
    llm <--> book[("Listings, viewings, leads")]
```

The path of one call:

- **Ring.** Telnyx receives the call and posts to `/texml`. The answer it gets back says: send the audio to `/ws`.
- **Listen.** Voice activity detection notices when the caller stops talking; the speech-to-text provider turns
  their Arabic, English or mix of both into text.
- **Think.** Claude reads it with the conversation so far and either replies or calls a tool: `find_listing`,
  `check_availability`, `book_viewing`, `save_lead` or `end_call`. Prices, listings and free times only ever come
  from those tools.
- **Speak.** The voice provider reads the reply out. If the caller cuts in, Sara stops and listens.

## Setup

Requirements: Python 3.11 or later, a [Claude API](https://platform.claude.com) account (`ant auth login`, or an
`ANTHROPIC_API_KEY`), and one speech provider: [Soniox](https://soniox.com),
[Azure Speech](https://azure.microsoft.com/products/ai-services/ai-speech) or [ElevenLabs](https://elevenlabs.io).
A [Telnyx](https://telnyx.com) account is only needed to take real phone calls.

```bash
git clone https://github.com/Kuraibali/English-Arabic-ai-receptionist.git
cd English-Arabic-ai-receptionist
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env               # add your keys and pick providers
```

### Try it in the browser

```bash
python local.py
```

Go to http://localhost:7860 and press **Call Sara**. It is the same agent as on the phone, with a WebRTC
connection instead of a phone line, and the page shows each line as it is said with the English underneath.

No speech key yet? http://localhost:7860/?replay=ar01 plays back a rehearsal call on the same page.
`python -m phase0.make_replay <scenario>` turns any other rehearsal call into a replay.

### Take phone calls

```bash
python server.py                   # port 8765 by default
cloudflared tunnel --url http://localhost:8765    # or: ngrok http 8765
```

In the Telnyx portal, get a number, create a **TeXML Application** whose voice URL is
`https://<tunnel-host>/texml` (POST), and attach the number to it. Ring the number and Sara answers.

Most businesses keep their own number and forward it to the Telnyx one. In the UAE that is also the practical
route: a new UAE number needs a trade licence and an Emirates ID, and Twilio sells no voice-enabled UAE numbers.

## Customising

| To change | Edit |
|---|---|
| Business name, city, receptionist name, dialect, greeting | `OFFICE` and `GREETING` in `agent/prompt.py` |
| Listings or services the agent can talk about | `agent/listings.py` |
| Opening hours, slot length, days off, bookable services | `OfficeHours` and `SERVICES` in `agent/booking.py` |
| Where bookings and leads are stored | swap `AppointmentBook` / `LeadBook` for your calendar or CRM |
| New actions (reschedule, cancel, WhatsApp confirmation) | add a schema and a method in `agent/tools.py` |
| Speech providers, voice, Claude model | `.env` and `agent/providers.py` |

Bookings and leads are held in memory, so a restart clears them. Connect real storage before customers call.

## Tests

```bash
pytest
```

46 tests for the calendar, the tools, the rehearsal scenarios and the scoring. They need no keys and no network.

## Files

```
server.py            phone server for Telnyx (/texml and the /ws media stream)
local.py             browser demo server (WebRTC)
web/                 call page: transcript, translations, voice meters, booking ticket, replay mode
agent/bot.py         the call pipeline and reply-time logging
agent/prompt.py      the office profile and the receptionist's instructions
agent/tools.py       tool schemas and their handlers
agent/booking.py     office hours, free times, bookings
agent/listings.py    demo listings, area nicknames, leads
agent/captions.py    live captions and English translations for the call page
agent/providers.py   picks the speech, voice and LLM providers from .env
phase0/              rehearsal scenarios, simulator, scorecard, speech benchmark, replay maker
docs/                demo video and GIF, interactive call-flow diagram
skill/               SKILL.md and the build script for the agent-skill package
tests/               pytest suite
```

## License

MIT. See `LICENSE`.
