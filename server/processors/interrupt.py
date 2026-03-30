"""Keyword interrupt processor: fast-path detection for stop/quiet/wait commands."""

import logging
import re

from pipecat.frames.frames import (
    Frame,
    InterruptionFrame,
    TextFrame,
    TranscriptionFrame,
    TTSSpeakFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

logger = logging.getLogger("jarvis.processors.interrupt")

STOP_PATTERNS = re.compile(
    r"\b(quiet|stop|shut up|be quiet|hush|enough|that'?s enough|"
    r"stop talking|stop stop|silence|shh+|cancel|never\s?mind|"
    r"okay okay|alright alright|I got it|knock it off)\b",
    re.IGNORECASE,
)
PAUSE_PATTERNS = re.compile(
    r"\b(wait|hold on|one moment|pause|hang on|one sec(ond)?)\b",
    re.IGNORECASE,
)
RESUME_PATTERNS = re.compile(
    r"\b(go ahead|continue|carry on|resume|keep going|go on)\b",
    re.IGNORECASE,
)
REPEAT_PATTERNS = re.compile(
    r"\b(say that again|repeat that|what did you say|come again|say it again)\b",
    re.IGNORECASE,
)


class KeywordInterruptProcessor(FrameProcessor):
    """Intercepts transcription frames for quick voice commands.

    Commands bypass the LLM for instant response:
    - "quiet/stop" → cancel current response
    - "wait" → pause (future: implement TTS pause)
    - "continue" → resume
    - "say that again" → replay last response
    """

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._last_response: str = ""
        self._paused = False

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)

        if not isinstance(frame, TranscriptionFrame):
            # Track assistant responses for replay
            if isinstance(frame, TextFrame) and direction == FrameDirection.DOWNSTREAM:
                self._last_response += frame.text
            await self.push_frame(frame, direction)
            return

        text = frame.text.strip().lower()

        if STOP_PATTERNS.search(text):
            logger.info("Stop command detected: %s", text)
            await self.push_frame(InterruptionFrame(), FrameDirection.UPSTREAM)
            self._last_response = ""
            return

        if PAUSE_PATTERNS.search(text):
            logger.info("Pause command detected: %s", text)
            self._paused = True
            # For now, treat pause as stop (full pause/resume requires TTS buffering)
            await self.push_frame(InterruptionFrame(), FrameDirection.UPSTREAM)
            return

        if RESUME_PATTERNS.search(text):
            logger.info("Resume command detected: %s", text)
            self._paused = False
            if self._last_response:
                await self.push_frame(TTSSpeakFrame(text=self._last_response))
            return

        if REPEAT_PATTERNS.search(text):
            logger.info("Repeat command detected: %s", text)
            if self._last_response:
                await self.push_frame(InterruptionFrame(), FrameDirection.UPSTREAM)
                await self.push_frame(TTSSpeakFrame(text=self._last_response))
            else:
                await self.push_frame(TTSSpeakFrame(text="I don't have anything to repeat."))
            return

        # Not a command — reset last response and pass through
        self._last_response = ""
        await self.push_frame(frame, direction)
