"""The call pipeline: audio in, speech-to-text, Claude with tools, voice out.

`run_call` doesn't care where the audio comes from. `answer_phone` wraps it for
Telnyx phone calls; local.py wraps it for the browser.
"""

from __future__ import annotations

import csv
import os
from datetime import datetime
from pathlib import Path

from loguru import logger
from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.frames.frames import LLMRunFrame
from pipecat.observers.user_bot_latency_observer import UserBotLatencyObserver
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.runner import PipelineRunner
from pipecat.pipeline.task import PipelineParams, PipelineTask
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.aggregators.llm_response_universal import LLMContextAggregatorPair, LLMUserAggregatorParams
from pipecat.serializers.telnyx import TelnyxFrameSerializer
from pipecat.transports.websocket.fastapi import FastAPIWebsocketParams, FastAPIWebsocketTransport

from .booking import AppointmentBook
from .captions import caption_taps
from .listings import LeadBook
from .prompt import GREETING, system_prompt
from .providers import build_llm, build_stt, build_tts, llm_model, stt_provider, tts_provider
from .tools import TOOLS, register_tools

# One calendar and lead list for the whole server, so a slot booked on one call is gone for the next.
CALENDAR = AppointmentBook()
LEADS = LeadBook()

PHONE_SAMPLE_RATE = 8000
LATENCY_CSV = Path(__file__).resolve().parent.parent / "phase0" / "results" / "latency.csv"


class ReplyTimer:
    """Writes one CSV row per turn: seconds from the caller going quiet to the agent starting to speak."""

    COLUMNS = ["call_id", "caller", "stack", "reply_delay_s", "at"]

    def __init__(self, caller: str, path: Path = LATENCY_CSV):
        self.caller = caller
        self.path = path
        self.call_id = datetime.now().strftime("%Y%m%d-%H%M%S")
        self.stack = f"{stt_provider()}+{llm_model()}+{tts_provider()}"

    def record(self, seconds: float) -> None:
        logger.info(f"Reply delay {seconds:.2f}s on {self.stack}")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        first_row = not self.path.exists()
        with self.path.open("a", newline="", encoding="utf-8") as f:
            out = csv.writer(f)
            if first_row:
                out.writerow(self.COLUMNS)
            out.writerow([self.call_id, self.caller, self.stack, f"{seconds:.3f}", datetime.now().isoformat(timespec="seconds")])


def _opening_context() -> LLMContext:
    return LLMContext(
        messages=[
            {"role": "system", "content": system_prompt()},
            {"role": "system", "content": f'Open the call with exactly this sentence: "{GREETING}"'},
        ],
        tools=TOOLS,
    )


async def run_call(transport, caller: str, sample_rate: int | None = None, captions: bool = False) -> None:
    """Hold one conversation over `transport` until either side hangs up.

    captions=True adds the caption taps that feed the browser call page.
    """
    llm = build_llm()
    register_tools(llm, CALENDAR, caller_phone=caller, leads=LEADS)
    context = _opening_context()
    memory = LLMContextAggregatorPair(context, user_params=LLMUserAggregatorParams(vad_analyzer=SileroVADAnalyzer()))

    heard, said = caption_taps() if captions else (None, None)
    stages = [
        transport.input(),
        build_stt(),
        heard,
        memory.user(),
        llm,
        said,
        build_tts(),
        transport.output(),
        memory.assistant(),
    ]
    pipeline = Pipeline([stage for stage in stages if stage is not None])

    rate = {"audio_in_sample_rate": sample_rate, "audio_out_sample_rate": sample_rate} if sample_rate else {}
    latency = UserBotLatencyObserver()
    task = PipelineTask(pipeline, params=PipelineParams(enable_metrics=True, **rate), observers=[latency])
    timer = ReplyTimer(caller)

    @latency.event_handler("on_latency_measured")
    async def _measured(_observer, seconds: float):
        timer.record(seconds)

    @transport.event_handler("on_client_connected")
    async def _connected(_transport, _client):
        await task.queue_frames([LLMRunFrame()])  # the agent speaks first

    @transport.event_handler("on_client_disconnected")
    async def _disconnected(_transport, _client):
        logger.info(f"Call with {caller} finished")
        await task.cancel()

    await PipelineRunner(handle_sigint=False).run(task)


async def answer_phone(websocket, call_data: dict) -> None:
    """A Telnyx call: 8 kHz mu-law audio both ways over the WebSocket."""
    caller = call_data.get("from") or "unknown"
    logger.info(f"Incoming call {call_data['call_id']} from {caller}")
    serializer = TelnyxFrameSerializer(
        stream_id=call_data["stream_id"],
        call_control_id=call_data["call_id"],
        outbound_encoding=call_data["outbound_encoding"],
        inbound_encoding="PCMU",
        api_key=os.getenv("TELNYX_API_KEY", ""),
    )
    transport = FastAPIWebsocketTransport(
        websocket=websocket,
        params=FastAPIWebsocketParams(
            audio_in_enabled=True, audio_out_enabled=True, add_wav_header=False, serializer=serializer
        ),
    )
    await run_call(transport, caller, sample_rate=PHONE_SAMPLE_RATE)
