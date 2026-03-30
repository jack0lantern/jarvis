"""Forward user STT transcriptions to the Daily client for the chat transcript.

Transcription frames are consumed by the LLM context aggregator and never reach
processors after the LLM, so BotNotifier cannot see them. This processor sits
upstream of the user context aggregator and mirrors partial/final text to the
client as app messages (types ``transcription`` and ``transcription_final``).
"""

from pipecat.frames.frames import (
    Frame,
    InterimTranscriptionFrame,
    TranscriptionFrame,
    UserStartedSpeakingFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.transports.daily.transport import DailyOutputTransportMessageFrame


class UserTranscriptNotifier(FrameProcessor):
    """Push user speech transcripts to the web client before the context aggregator."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._interim_text: str = ""

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)

        if isinstance(frame, UserStartedSpeakingFrame):
            self._interim_text = ""
        elif isinstance(frame, InterimTranscriptionFrame):
            self._interim_text += frame.text
            await self.push_frame(
                DailyOutputTransportMessageFrame(
                    message={"type": "transcription", "text": self._interim_text}
                ),
                direction,
            )
        elif isinstance(frame, TranscriptionFrame):
            self._interim_text = ""
            await self.push_frame(
                DailyOutputTransportMessageFrame(
                    message={"type": "transcription_final", "text": frame.text}
                ),
                direction,
            )

        await self.push_frame(frame, direction)
