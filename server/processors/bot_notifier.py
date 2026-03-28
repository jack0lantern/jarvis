"""Sends bot status app-messages back to the Daily client.

The web client relies on app-messages (bot_text, bot_speaking_start,
bot_speaking_end) to update the transcript and UI state.  Pipecat does not
send these automatically, so this processor intercepts the relevant frames
and pushes DailyOutputTransportMessageFrame with the expected payloads.
"""

import logging

from pipecat.frames.frames import (
    BotStartedSpeakingFrame,
    BotStoppedSpeakingFrame,
    Frame,
    TextFrame,
    TranscriptionFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.transports.daily.transport import DailyOutputTransportMessageFrame

logger = logging.getLogger("jarvis.processors.bot_notifier")


class BotNotifier(FrameProcessor):
    """Forward LLM text and speaking status to the Daily client as app-messages."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._bot_text_buffer: str = ""

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)

        # LLM text chunks → accumulate and forward as bot_text
        if isinstance(frame, TextFrame) and direction == FrameDirection.DOWNSTREAM:
            self._bot_text_buffer += frame.text
            await self.push_frame(
                DailyOutputTransportMessageFrame(
                    message={"type": "bot_text", "text": frame.text}
                ),
                direction,
            )

        # User transcription → forward partial to client
        elif isinstance(frame, TranscriptionFrame):
            await self.push_frame(
                DailyOutputTransportMessageFrame(
                    message={"type": "transcription", "text": frame.text}
                ),
                direction,
            )

        # Bot started speaking
        elif isinstance(frame, BotStartedSpeakingFrame):
            await self.push_frame(
                DailyOutputTransportMessageFrame(
                    message={"type": "bot_speaking_start"}
                ),
                FrameDirection.DOWNSTREAM,
            )

        # Bot stopped speaking
        elif isinstance(frame, BotStoppedSpeakingFrame):
            if self._bot_text_buffer:
                self._bot_text_buffer = ""
            await self.push_frame(
                DailyOutputTransportMessageFrame(
                    message={"type": "bot_speaking_end"}
                ),
                FrameDirection.DOWNSTREAM,
            )

        # Always pass the original frame through
        await self.push_frame(frame, direction)
