// Call page for the AI receptionist.
// A live call runs over WebRTC through local.py. With ?replay=<id> the page plays a
// saved rehearsal call (replays/<id>.json) instead: no audio, simulated timing.

import { PipecatClient, SmallWebRTCTransport } from "./vendor/pipecat.js";

const el = (id) => document.getElementById(id);
const dial = el("call");
const dialLabel = el("dial-label");
const statusLine = el("status");
const clock = el("clock");
const feed = el("feed");
const emptyNote = el("empty");
const agentAudio = el("agent-audio");

const STATES = {
  idle: { status: "Ready", button: "Call Sara" },
  connecting: { status: "Connecting…", button: "Connecting…" },
  live: { status: "Listening", button: "End call" },
  ended: { status: "Call ended", button: "Call again" },
  error: { status: "Something went wrong", button: "Try again" },
};

function setState(name, status) {
  document.body.dataset.state = name;
  statusLine.textContent = status ?? STATES[name].status;
  dialLabel.textContent = STATES[name].button;
  dial.disabled = name === "connecting";
}

const hasArabic = (text) => /[؀-ۿ]/.test(text);

// ---------------------------------------------------------------- clock

class Stopwatch {
  start() {
    this.began = performance.now();
    this.timer = setInterval(() => this.render(), 250);
    this.render();
  }
  stop() {
    clearInterval(this.timer);
  }
  render() {
    const s = Math.floor((performance.now() - this.began) / 1000);
    clock.textContent = `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
  }
}

// ---------------------------------------------------------------- voice meters

class Meter {
  constructor(host, bars = 18) {
    this.host = host;
    this.level = 0;
    this.shown = 0;
    this.host.replaceChildren(...Array.from({ length: bars }, () => document.createElement("i")));
  }
  set(value) {
    this.level = Math.max(0, Math.min(1, value));
  }
  draw() {
    // fast attack, slow release, so speech reads as a steady meter rather than flicker
    this.shown = this.level > this.shown ? this.level : this.shown * 0.86;
    const lit = Math.round(this.shown * this.host.children.length);
    [...this.host.children].forEach((bar, i) => bar.classList.toggle("on", i < lit));
    this.host.parentElement.classList.toggle("speaking", this.shown > 0.08);
  }
  reset() {
    this.level = this.shown = 0;
    this.draw();
  }
}

const meters = { agent: new Meter(el("meter-agent")), caller: new Meter(el("meter-caller")) };
let meterLoop = 0;
let agentAnalyser = null;

function runMeters() {
  if (agentAnalyser) meters.agent.set(agentAnalyser.read());
  meters.agent.draw();
  meters.caller.draw();
  meterLoop = requestAnimationFrame(runMeters);
}

function stopMeters() {
  cancelAnimationFrame(meterLoop);
  for (const meter of Object.values(meters)) meter.reset();
}

// Measures how loud the agent's incoming audio is (the transport only reports the caller's level).
class TrackLevel {
  constructor(context, track) {
    this.node = context.createAnalyser();
    this.node.fftSize = 512;
    this.samples = new Float32Array(this.node.fftSize);
    context.createMediaStreamSource(new MediaStream([track])).connect(this.node);
  }
  read() {
    this.node.getFloatTimeDomainData(this.samples);
    let energy = 0;
    for (const v of this.samples) energy += v * v;
    return Math.sqrt(energy / this.samples.length) * 6;
  }
}

// ---------------------------------------------------------------- transcript

class Transcript {
  constructor() {
    this.waiting = new Map(); // line id -> element that will receive the English
  }

  clear() {
    feed.replaceChildren(emptyNote);
    emptyNote.hidden = false;
    this.waiting.clear();
    this.lastCaller = null;
  }

  line({ id, role, text }) {
    emptyNote.hidden = true;
    const who = role === "user" ? "caller" : "agent";

    // The speech-to-text often splits one caller sentence at a pause: join the pieces.
    if (who === "caller" && this.lastCaller && feed.lastElementChild === this.lastCaller) {
      const said = this.lastCaller.querySelector(".bubble__said");
      said.textContent = `${said.textContent} ${text}`;
      this.markScript(said);
      this.waiting.set(id, { target: this.lastCaller.querySelector(".bubble__en"), join: true });
      return;
    }

    const bubble = document.createElement("article");
    bubble.className = `bubble bubble--${who}`;
    bubble.innerHTML = `<p class="bubble__who"></p><p class="bubble__said"></p><p class="bubble__en"></p>`;
    bubble.querySelector(".bubble__who").textContent = who === "caller" ? "You" : "Sara";
    const said = bubble.querySelector(".bubble__said");
    said.textContent = text;
    this.markScript(said);
    feed.append(bubble);
    this.waiting.set(id, { target: bubble.querySelector(".bubble__en"), join: false });
    this.lastCaller = who === "caller" ? bubble : null;
    this.reveal(bubble);
  }

  translation({ id, text }) {
    const slot = this.waiting.get(id);
    if (!slot) return;
    this.waiting.delete(id);
    const original = slot.target.parentElement.querySelector(".bubble__said").textContent;
    if (!hasArabic(original) && original.trim() === text.trim()) return; // was English already
    slot.target.textContent = slot.join && slot.target.textContent ? `${slot.target.textContent} ${text}` : text;
    this.followIfAtEnd();
  }

  booking({ name, service, when, listing_ref }) {
    const ticket = document.createElement("aside");
    ticket.className = "ticket";
    ticket.innerHTML = `
      <p class="ticket__title"><span class="ticket__check" aria-hidden="true"></span>Viewing booked</p>
      <dl>
        <div><dt>Name</dt><dd data-k="name"></dd></div>
        <div><dt>Visit</dt><dd data-k="service"></dd></div>
        <div><dt>When</dt><dd data-k="when"></dd></div>
      </dl>`;
    ticket.querySelector('[data-k="name"]').textContent = name;
    ticket.querySelector('[data-k="service"]').textContent = listing_ref ? `${service}, ${listing_ref}` : service;
    ticket.querySelector('[data-k="when"]').textContent = when;
    feed.append(ticket);
    this.lastCaller = null;
    this.reveal(ticket);
  }

  markScript(node) {
    const arabic = hasArabic(node.textContent);
    node.dir = arabic ? "rtl" : "ltr";
    node.lang = arabic ? "ar" : "en";
  }

  reveal() {
    feed.scrollTo({ top: feed.scrollHeight, behavior: "smooth" });
  }

  // A late translation makes the last bubble taller; keep following unless the user scrolled up.
  followIfAtEnd() {
    const gap = feed.scrollHeight - feed.scrollTop - feed.clientHeight;
    if (gap < 160) this.reveal();
  }
}

const transcript = new Transcript();
const stopwatch = new Stopwatch();

function onServerMessage(message) {
  if (message?.type === "line") transcript.line(message);
  else if (message?.type === "translation") transcript.translation(message);
  else if (message?.type === "booking") transcript.booking(message);
}

// ---------------------------------------------------------------- sessions

let audioContext = null;

class LiveSession {
  async start() {
    audioContext ??= new AudioContext(); // created inside the click, so the browser allows it
    await audioContext.resume().catch(() => {});
    this.client = new PipecatClient({
      transport: new SmallWebRTCTransport(),
      enableMic: true,
      enableCam: false,
      callbacks: {
        onBotReady: () => begin(),
        onTrackStarted: (track, participant) => {
          if (participant?.local || track.kind !== "audio") return;
          agentAudio.srcObject = new MediaStream([track]);
          agentAnalyser = new TrackLevel(audioContext, track);
        },
        onBotStartedSpeaking: () => (statusLine.textContent = "Sara is speaking"),
        onBotStoppedSpeaking: () => (statusLine.textContent = "Listening"),
        onLocalAudioLevel: (value) => meters.caller.set(value * 3),
        onServerMessage,
        onDisconnected: () => finish(),
      },
    });
    await this.client.connect({ webrtcRequestParams: { endpoint: "/api/offer" } });
  }
  async stop() {
    await this.client?.disconnect().catch(() => {});
  }
}

const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

class ReplaySession {
  constructor(id) {
    this.id = id;
    this.stopped = false;
  }
  async start() {
    const response = await fetch(`replays/${encodeURIComponent(this.id)}.json`);
    if (!response.ok) throw new Error(`No replay named ${this.id}`);
    const { turns } = await response.json();
    begin();
    for (const [n, turn] of turns.entries()) {
      if (this.stopped) return;
      await this.play(turn, `replay-${n}`);
    }
    await wait(1500);
    if (!this.stopped) finish();
  }
  async play(turn, id) {
    const who = turn.role === "user" ? "caller" : "agent";
    await wait(who === "agent" ? 650 : 450);
    if (this.stopped) return;
    if (who === "agent") {
      statusLine.textContent = "Sara is speaking";
      transcript.line({ id, role: "assistant", text: turn.text });
    }
    const wobble = setInterval(() => meters[who].set(0.25 + Math.random() * 0.6), 90);
    await wait(turn.seconds * 1000);
    clearInterval(wobble);
    meters[who].set(0);
    if (who === "caller") transcript.line({ id, role: "user", text: turn.text });
    statusLine.textContent = "Listening";
    if (turn.en) setTimeout(() => transcript.translation({ id, text: turn.en }), 350);
    if (turn.booking) {
      await wait(300);
      transcript.booking(turn.booking);
    }
  }
  async stop() {
    this.stopped = true;
  }
}

// ---------------------------------------------------------------- wiring

const replayId = new URLSearchParams(location.search).get("replay");
let session = null;

function begin() {
  setState("live");
  stopwatch.start();
  runMeters();
}

function finish(state = "ended", status) {
  if (!session) return;
  const ending = session;
  session = null;
  ending.stop();
  stopwatch.stop();
  stopMeters();
  agentAnalyser = null;
  setState(state, status);
}

async function toggleCall() {
  if (session) return finish();
  transcript.clear();
  session = replayId ? new ReplaySession(replayId) : new LiveSession();
  setState("connecting");
  try {
    await session.start();
  } catch (problem) {
    console.error(problem);
    finish("error", replayId ? String(problem.message) : "Could not reach the office. Is local.py running?");
  }
}

if (replayId) {
  document.body.classList.add("replay");
  STATES.idle.button = "Play the call";
  STATES.ended.button = "Play again";
  const note = document.createElement("p");
  note.className = "replay-note";
  note.textContent = "Replay of a real text rehearsal call. No audio: timing and voice levels are simulated.";
  statusLine.before(note);
}

setState("idle");
dial.addEventListener("click", toggleCall);
