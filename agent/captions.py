"""Live captions for the browser call page.

Two taps sit in the pipeline: one reads what the speech-to-text heard from the
caller, the other collects each reply the model writes. Both hand finished lines
to a CaptionChannel, which sends them to the page at once and follows up with an
English translation when Claude returns it. Booking results become a card.
Phone calls skip all of this.
"""

from __future__ import annotations

import asyncio
import os
from itertools import count

from anthropic import AsyncAnthropic
from loguru import logger
from pipecat.frames.frames import (
    Frame,
    FunctionCallResultFrame,
    InterruptionFrame,
    LLMFullResponseEndFrame,
    LLMFullResponseStartFrame,
    LLMTextFrame,
    TranscriptionFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.processors.frameworks.rtvi import RTVIServerMessageFrame

TRANSLATE_INSTRUCTION = (
    "You translate single lines from a phone call into plain, natural English. "
    "If the line is already English, return it as it is. Output the translation and nothing else."
)


class Translator:
    """Turns a caption line into English with Claude (low effort, it is a short job)."""

    def __init__(self, model: str | None = None):
        self._claude = AsyncAnthropic()
        self._model = model or os.getenv("ANTHROPIC_MODEL", "claude-opus-5-5")

    async def to_english(self, line: str) -> str:
        reply = await self._claude.messages.create(
            model=self._model,
            max_tokens=1024,
            output_config={"effort": "low"},
            system=TRANSLATE_INSTRUCTION,
            messages=[{"role": "user", "content": line}],
        )
        if reply.stop_reason == "refusal":
            return line
        return "".join(block.text for block in reply.content if block.type == "text").strip()


class CaptionChannel:
    """Numbers each line, sends it to the page, and translates it in the background."""

    def __init__(self, translator: Translator):
        self._translator = translator
        self._ids = count(1)
        self._jobs: set[asyncio.Task] = set()

    async def say(self, tap: FrameProcessor, role: str, text: str) -> None:
        line_id = f"l{next(self._ids)}"
        await tap.push_frame(RTVIServerMessageFrame(data={"type": "line", "id": line_id, "role": role, "text": text}))
        job = asyncio.create_task(self._english(tap, line_id, text))
        self._jobs.add(job)
        job.add_done_callback(self._jobs.discard)

    async def _english(self, tap: FrameProcessor, line_id: str, text: str) -> None:
        try:
            english = await self._translator.to_english(text)
        except Exception as problem:  # a missing caption must never interrupt the call
            logger.warning(f"Caption translation failed: {problem}")
            return
        await tap.push_frame(RTVIServerMessageFrame(data={"type": "translation", "id": line_id, "text": english}))

    async def card(self, tap: FrameProcessor, booking: dict) -> None:
        await tap.push_frame(RTVIServerMessageFrame(data={"type": "booking", **booking}))


class CallerTap(FrameProcessor):
    """Goes right after speech-to-text."""

    def __init__(self, channel: CaptionChannel):
        super().__init__()
        self._channel = channel

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if isinstance(frame, TranscriptionFrame) and frame.text.strip():
            await self._channel.say(self, "user", frame.text.strip())
        await self.push_frame(frame, direction)


class AgentTap(FrameProcessor):
    """Goes right after the LLM. Collects streamed text into whole replies."""

    def __init__(self, channel: CaptionChannel):
        super().__init__()
        self._channel = channel
        self._reply: list[str] = []

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if isinstance(frame, LLMFullResponseStartFrame):
            self._reply.clear()
        elif isinstance(frame, LLMTextFrame):
            self._reply.append(frame.text)
        elif isinstance(frame, (LLMFullResponseEndFrame, InterruptionFrame)):
            text, self._reply = "".join(self._reply).strip(), []
            if text:
                await self._channel.say(self, "assistant", text)
        elif isinstance(frame, FunctionCallResultFrame) and frame.function_name == "book_viewing":
            result = frame.result if isinstance(frame.result, dict) else {}
            if result.get("booked"):
                await self._channel.card(self, result)
        await self.push_frame(frame, direction)


def caption_taps(translator: Translator | None = None) -> tuple[CallerTap, AgentTap]:
    channel = CaptionChannel(translator or Translator())
    return CallerTap(channel), AgentTap(channel)
