"""Acknowledgment processor: audio cues when processing takes time.

Place between the LLM and TTS in the pipeline.  Starts a timer when the user
finishes speaking (TranscriptionFrame) or sends text (TextInputFrame).  If the
LLM hasn't produced output within the deadline, a short filler phrase is spoken
so the user knows we're still working.
"""

import asyncio
import logging
import random

from pipecat.frames.frames import (
    Frame,
    StartInterruptionFrame,
    SystemFrame,
    TextFrame,
    TranscriptionFrame,
    TTSSpeakFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

logger = logging.getLogger("jarvis.processors.acknowledgment")


class TextInputFrame(SystemFrame):
    """Signal frame queued when the user sends text input via app message."""
    pass


FILLER_PHRASES_1S = [
    "On it.",
    "One moment.",
    "Let me check.",
]

FILLER_PHRASES_5S = [
    "Still working on it.",
    "This is taking a bit longer than usual.",
    "Almost there.",
]

FILLER_PHRASES_10S = [
    "This is taking longer than expected. Want me to keep trying, or move on?",
]


class AcknowledgmentProcessor(FrameProcessor):
    """Emits filler phrases when the LLM is taking too long to respond.

    Timeline:
    - 1s:  Short filler ("On it.")
    - 5s:  Medium filler ("Still working on it.")
    - 10s: Long filler with offer to bail out
    """

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._waiting = False
        self._timer_task: asyncio.Task | None = None

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        if isinstance(frame, (TranscriptionFrame, TextInputFrame)):
            # User finished speaking or sent text — start wait timer
            self._start_timer()
            await self.push_frame(frame, direction)
            return

        if isinstance(frame, (TextFrame, TTSSpeakFrame)):
            # LLM started responding — cancel timer
            self._cancel_timer()
            await self.push_frame(frame, direction)
            return

        if isinstance(frame, StartInterruptionFrame):
            self._cancel_timer()
            await self.push_frame(frame, direction)
            return

        await self.push_frame(frame, direction)

    def _start_timer(self):
        self._cancel_timer()
        self._waiting = True
        self._timer_task = asyncio.create_task(self._timer_loop())

    def _cancel_timer(self):
        self._waiting = False
        if self._timer_task and not self._timer_task.done():
            self._timer_task.cancel()
        self._timer_task = None

    async def _timer_loop(self):
        try:
            await asyncio.sleep(1.0)
            if self._waiting:
                phrase = random.choice(FILLER_PHRASES_1S)
                logger.debug("Ack after 1s: %s", phrase)
                await self.push_frame(TTSSpeakFrame(text=phrase))

            await asyncio.sleep(4.0)  # 5s total
            if self._waiting:
                phrase = random.choice(FILLER_PHRASES_5S)
                await self.push_frame(TTSSpeakFrame(text=phrase))

            await asyncio.sleep(5.0)  # 10s total
            if self._waiting:
                phrase = random.choice(FILLER_PHRASES_10S)
                await self.push_frame(TTSSpeakFrame(text=phrase))

        except asyncio.CancelledError:
            pass
