"""Auto-persist user and assistant messages to PostgreSQL during a session.

Instantiate twice in the pipeline:
  - mode="user" before context_aggregator.user() — catches TranscriptionFrame
  - mode="assistant" after context_aggregator.assistant() — batches TextFrame,
    flushes on LLMFullResponseEndFrame
"""

import asyncio
import logging

from pipecat.frames.frames import (
    Frame,
    LLMFullResponseEndFrame,
    TextFrame,
    TranscriptionFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

logger = logging.getLogger("jarvis.processors.message_persister")


class MessagePersister(FrameProcessor):
    """Persist conversation messages to the database without blocking the pipeline."""

    def __init__(self, db_pool, conversation_id: str, mode: str = "user", **kwargs):
        super().__init__(**kwargs)
        self._db_pool = db_pool
        self._conversation_id = conversation_id
        self._mode = mode
        self._assistant_buffer = ""

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)

        if self._mode == "user" and isinstance(frame, TranscriptionFrame):
            asyncio.create_task(self._persist("user", frame.text))
        elif self._mode == "assistant":
            if isinstance(frame, TextFrame):
                self._assistant_buffer += frame.text
            elif isinstance(frame, LLMFullResponseEndFrame):
                if self._assistant_buffer.strip():
                    asyncio.create_task(self._persist("assistant", self._assistant_buffer))
                self._assistant_buffer = ""

        await self.push_frame(frame, direction)

    async def _persist(self, role: str, content: str):
        try:
            async with self._db_pool.acquire() as conn:
                await conn.execute(
                    """
                    INSERT INTO messages (conversation_id, role, content)
                    VALUES ($1, $2, $3)
                    """,
                    self._conversation_id,
                    role,
                    content,
                )
        except Exception as e:
            logger.error("Failed to persist %s message: %s", role, e)
