import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from pipecat.frames.frames import (
    Frame,
    LLMFullResponseEndFrame,
    TextFrame,
    TranscriptionFrame,
)
from pipecat.processors.frame_processor import FrameDirection

from server.processors.message_persister import MessagePersister


@pytest.fixture
def mock_db_pool():
    pool = MagicMock()
    conn = AsyncMock()
    conn.execute = AsyncMock()
    pool.acquire = MagicMock(return_value=AsyncContextManagerMock(conn))
    return pool, conn


class AsyncContextManagerMock:
    """Helper to mock async with pool.acquire() as conn."""
    def __init__(self, conn):
        self.conn = conn
    async def __aenter__(self):
        return self.conn
    async def __aexit__(self, *args):
        pass


class TestUserModePersister:
    @pytest.mark.asyncio
    async def test_persists_user_transcription(self, mock_db_pool):
        pool, conn = mock_db_pool
        persister = MessagePersister(
            db_pool=pool,
            conversation_id="conv-123",
            mode="user",
        )
        persister.push_frame = AsyncMock()

        frame = TranscriptionFrame(text="What's the weather?", user_id="u1", timestamp="t1")
        await persister.process_frame(frame, FrameDirection.DOWNSTREAM)

        conn.execute.assert_called_once()
        call_args = conn.execute.call_args
        assert "INSERT INTO messages" in call_args[0][0]
        assert call_args[0][1] == "conv-123"
        assert call_args[0][2] == "user"
        assert call_args[0][3] == "What's the weather?"
        persister.push_frame.assert_called()

    @pytest.mark.asyncio
    async def test_ignores_non_transcription_frames(self, mock_db_pool):
        pool, conn = mock_db_pool
        persister = MessagePersister(
            db_pool=pool,
            conversation_id="conv-123",
            mode="user",
        )
        persister.push_frame = AsyncMock()

        frame = TextFrame(text="some text")
        await persister.process_frame(frame, FrameDirection.DOWNSTREAM)

        conn.execute.assert_not_called()
        persister.push_frame.assert_called()

    @pytest.mark.asyncio
    async def test_db_failure_does_not_block(self, mock_db_pool):
        pool, conn = mock_db_pool
        conn.execute.side_effect = Exception("DB down")
        persister = MessagePersister(
            db_pool=pool,
            conversation_id="conv-123",
            mode="user",
        )
        persister.push_frame = AsyncMock()

        frame = TranscriptionFrame(text="Hello", user_id="u1", timestamp="t1")
        await persister.process_frame(frame, FrameDirection.DOWNSTREAM)

        # Frame still passed through despite DB error
        persister.push_frame.assert_called()


class TestAssistantModePersister:
    @pytest.mark.asyncio
    async def test_batches_assistant_response(self, mock_db_pool):
        pool, conn = mock_db_pool
        persister = MessagePersister(
            db_pool=pool,
            conversation_id="conv-123",
            mode="assistant",
        )
        persister.push_frame = AsyncMock()

        # Send text chunks
        await persister.process_frame(TextFrame(text="The weather "), FrameDirection.DOWNSTREAM)
        await persister.process_frame(TextFrame(text="is sunny."), FrameDirection.DOWNSTREAM)

        # Not persisted yet
        conn.execute.assert_not_called()

        # Flush on response end
        await persister.process_frame(LLMFullResponseEndFrame(), FrameDirection.DOWNSTREAM)

        conn.execute.assert_called_once()
        call_args = conn.execute.call_args
        assert call_args[0][2] == "assistant"
        assert call_args[0][3] == "The weather is sunny."

    @pytest.mark.asyncio
    async def test_skips_empty_response(self, mock_db_pool):
        pool, conn = mock_db_pool
        persister = MessagePersister(
            db_pool=pool,
            conversation_id="conv-123",
            mode="assistant",
        )
        persister.push_frame = AsyncMock()

        # Flush with no accumulated text
        await persister.process_frame(LLMFullResponseEndFrame(), FrameDirection.DOWNSTREAM)

        conn.execute.assert_not_called()
