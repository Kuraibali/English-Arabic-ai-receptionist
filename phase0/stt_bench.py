"""Speech-to-text benchmark: the same recordings through each provider.

Record each scenario's caller lines as phase0/recordings/<scenario>-<n>.wav
(n starts at 1; mono 16-bit PCM, 8 or 16 kHz; a phone recording is best).
Then:

    python -m phase0.stt_bench --providers soniox azure elevenlabs
    python -m phase0.stt_bench --providers soniox --only ar01 ar02

Audio is streamed in real time through the same Pipecat services the live
agent uses, so the numbers carry over to real calls. For each provider it
reports key terms caught (from the scenario's must_hear list), character error
rate against the script, and how long the final transcript took after the
speaker stopped. Writes phase0/results/stt-<time>.json and a CSV.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import os
import re
import sys
import time
import wave
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
load_dotenv(ROOT / ".env")

from pipecat.frames.frames import (  # noqa: E402
    EndFrame,
    Frame,
    InputAudioRawFrame,
    TranscriptionFrame,
    VADUserStartedSpeakingFrame,
    VADUserStoppedSpeakingFrame,
)
from pipecat.pipeline.pipeline import Pipeline  # noqa: E402
from pipecat.pipeline.runner import PipelineRunner  # noqa: E402
from pipecat.pipeline.task import PipelineParams, PipelineTask  # noqa: E402
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor  # noqa: E402

from phase0.scoring import char_error_rate, key_term_score  # noqa: E402

HERE = Path(__file__).parent
RECORDINGS = HERE / "recordings"
SCENARIOS = {s["id"]: s for s in json.loads((HERE / "scenarios.json").read_text(encoding="utf-8"))}
KEYS = {"soniox": "SONIOX_API_KEY", "azure": "AZURE_SPEECH_KEY", "elevenlabs": "ELEVENLABS_API_KEY"}
CHUNK_MS = 20
TRAILING_SILENCE_S = 1.5
WAIT_FOR_FINAL_S = 4.0


class Collector(FrameProcessor):
    def __init__(self):
        super().__init__()
        self.finals: list[tuple[float, str]] = []

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if isinstance(frame, TranscriptionFrame) and frame.text.strip():
            self.finals.append((time.perf_counter(), frame.text.strip()))
        await self.push_frame(frame, direction)


def read_wav(path: Path) -> tuple[bytes, int]:
    with wave.open(str(path), "rb") as w:
        if w.getnchannels() != 1 or w.getsampwidth() != 2:
            raise ValueError(f"{path.name}: need mono 16-bit PCM WAV")
        return w.readframes(w.getnframes()), w.getframerate()


async def transcribe(provider: str, path: Path) -> dict:
    """Stream one recording through a provider in real time; return text and finalize delay."""
    os.environ["STT_PROVIDER"] = provider
    from agent.providers import build_stt

    audio, rate = read_wav(path)
    stt, collector = build_stt(), Collector()
    task = PipelineTask(
        Pipeline([stt, collector]),
        params=PipelineParams(audio_in_sample_rate=rate, enable_metrics=False),
    )
    bytes_per_chunk = rate * 2 * CHUNK_MS // 1000
    stopped_at = {}

    async def feed():
        await asyncio.sleep(1.0)  # let the provider connect
        await task.queue_frame(VADUserStartedSpeakingFrame())
        for i in range(0, len(audio), bytes_per_chunk):
            await task.queue_frame(InputAudioRawFrame(audio=audio[i : i + bytes_per_chunk], sample_rate=rate, num_channels=1))
            await asyncio.sleep(CHUNK_MS / 1000)
        stopped_at["t"] = time.perf_counter()
        await task.queue_frame(VADUserStoppedSpeakingFrame())
        silence = b"\x00" * bytes_per_chunk
        for _ in range(int(TRAILING_SILENCE_S * 1000 / CHUNK_MS)):
            await task.queue_frame(InputAudioRawFrame(audio=silence, sample_rate=rate, num_channels=1))
            await asyncio.sleep(CHUNK_MS / 1000)
        await asyncio.sleep(WAIT_FOR_FINAL_S - TRAILING_SILENCE_S)
        await task.queue_frame(EndFrame())

    await asyncio.gather(PipelineRunner(handle_sigint=False).run(task), feed())
    text = " ".join(t for _, t in collector.finals)
    last = collector.finals[-1][0] if collector.finals else None
    delay = round(last - stopped_at["t"], 2) if last and "t" in stopped_at and last >= stopped_at["t"] else None
    return {"text": text, "final_after_stop_s": delay}


def recordings_by_scenario(only: list[str]) -> dict[str, list[tuple[int, Path]]]:
    found = defaultdict(list)
    for p in sorted(RECORDINGS.glob("*.wav")):
        m = re.fullmatch(r"([a-z]{2}\d{2})-(\d+)", p.stem)
        if m and m.group(1) in SCENARIOS and (not only or m.group(1) in only):
            found[m.group(1)].append((int(m.group(2)), p))
    return {k: sorted(v) for k, v in found.items()}


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--providers", nargs="+", default=["soniox"], choices=list(KEYS))
    ap.add_argument("--only", nargs="*", default=[])
    args = ap.parse_args()

    missing = [p for p in args.providers if not os.getenv(KEYS[p])]
    if missing:
        sys.exit("Missing keys in .env: " + ", ".join(KEYS[p] for p in missing))
    recs = recordings_by_scenario(args.only)
    if not recs:
        sys.exit(f"No recordings found. Save them as {RECORDINGS}/<scenario>-<line>.wav, e.g. ar01-1.wav")

    rows = []
    for provider in args.providers:
        for sid, files in recs.items():
            s = SCENARIOS[sid]
            texts, refs, delays = [], [], []
            for n, path in files:
                r = await transcribe(provider, path)
                texts.append(r["text"])
                refs.append(s["caller_lines"][n - 1] if n <= len(s["caller_lines"]) else "")
                if r["final_after_stop_s"] is not None:
                    delays.append(r["final_after_stop_s"])
            full = " ".join(texts)
            hits, total, missed = key_term_score(full, s["expect"]["must_hear"])
            row = {
                "provider": provider,
                "scenario": sid,
                "language": s["language"],
                "key_terms": f"{hits}/{total}",
                "missed": missed,
                "cer": round(char_error_rate(" ".join(refs), full), 3),
                "median_final_after_stop_s": sorted(delays)[len(delays) // 2] if delays else None,
                "transcript": texts,
            }
            rows.append(row)
            print(f"{provider:10} {sid:5} terms {row['key_terms']:5} CER {row['cer']:.2f}  {('missed ' + ', '.join(missed)) if missed else ''}")

    print("\nSummary (key terms caught / median CER / median finalize delay)")
    groups = defaultdict(list)
    for r in rows:
        groups[(r["provider"], r["language"])].append(r)
        groups[(r["provider"], "ALL")].append(r)
    for (provider, lang), rs in sorted(groups.items()):
        hit = sum(int(r["key_terms"].split("/")[0]) for r in rs)
        tot = sum(int(r["key_terms"].split("/")[1]) for r in rs)
        cers = sorted(r["cer"] for r in rs)
        ds = sorted(r["median_final_after_stop_s"] for r in rs if r["median_final_after_stop_s"] is not None)
        d = f"{ds[len(ds) // 2]:.2f}s" if ds else "n/a"
        print(f"  {provider:10} {lang:13} {hit}/{tot} ({100 * hit / tot:.0f}%)  CER {cers[len(cers) // 2]:.2f}  {d}")

    out = HERE / "results" / f"stt-{datetime.now():%Y%m%d-%H%M%S}"
    out.parent.mkdir(exist_ok=True)
    out.with_suffix(".json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    with out.with_suffix(".csv").open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=[k for k in rows[0] if k != "transcript"])
        w.writeheader()
        for r in rows:
            w.writerow({k: (", ".join(v) if isinstance(v, list) else v) for k, v in r.items() if k != "transcript"})
    print(f"\nSaved {out}.json and .csv")


if __name__ == "__main__":
    asyncio.run(main())
