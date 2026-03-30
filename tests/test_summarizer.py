import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from server.db.summarizer import generate_and_store_summary


class AsyncContextManagerMock:
    def __init__(self, conn):
        self.conn = conn
    async def __aenter__(self):
        return self.conn
    async def __aexit__(self, *args):
        pass


@pytest.fixture
def mock_db():
    pool = MagicMock()
    conn = AsyncMock()
    pool.acquire = MagicMock(return_value=AsyncContextManagerMock(conn))
    return pool, conn


class TestGenerateAndStoreSummary:
    @pytest.mark.asyncio
    async def test_skips_short_conversations(self, mock_db):
        pool, conn = mock_db
        conn.fetch = AsyncMock(return_value=[
            {"role": "user", "content": "hi"},
            {"role": "assistant", "content": "hello"},
        ])

        await generate_and_store_summary(pool, "conv-1", "session-1", "fake-key")

        # Should not call Anthropic or insert summary
        conn.execute.assert_not_called()

    @pytest.mark.asyncio
    async def test_generates_and_stores_summary(self, mock_db):
        pool, conn = mock_db
        conn.fetch = AsyncMock(return_value=[
            {"role": "user", "content": "What's the weather?"},
            {"role": "assistant", "content": "It's sunny and 75 degrees."},
            {"role": "user", "content": "Thanks, save that."},
            {"role": "assistant", "content": "Got it."},
        ])

        mock_client = AsyncMock()
        mock_client.messages.create = AsyncMock(return_value=MagicMock(
            content=[MagicMock(text="User asked about weather. It was sunny and 75 degrees.")]
        ))

        with patch("server.db.summarizer.anthropic.AsyncAnthropic", return_value=mock_client):
            await generate_and_store_summary(pool, "conv-1", "session-1", "fake-key")

        conn.execute.assert_called_once()
        call_args = conn.execute.call_args
        assert "INSERT INTO conversation_summaries" in call_args[0][0]
        assert call_args[0][1] == "conv-1"
        assert call_args[0][2] == "session-1"
        assert "weather" in call_args[0][3].lower()
        assert call_args[0][4] == 4  # message_count

    @pytest.mark.asyncio
    async def test_handles_anthropic_failure(self, mock_db):
        pool, conn = mock_db
        conn.fetch = AsyncMock(return_value=[
            {"role": "user", "content": "msg1"},
            {"role": "assistant", "content": "msg2"},
            {"role": "user", "content": "msg3"},
        ])

        mock_client = AsyncMock()
        mock_client.messages.create = AsyncMock(side_effect=Exception("API error"))

        with patch("server.db.summarizer.anthropic.AsyncAnthropic", return_value=mock_client):
            # Should not raise — failures are logged and skipped
            await generate_and_store_summary(pool, "conv-1", "session-1", "fake-key")

        conn.execute.assert_not_called()

    @pytest.mark.asyncio
    async def test_handles_db_fetch_failure(self, mock_db):
        pool, conn = mock_db
        conn.fetch = AsyncMock(side_effect=Exception("DB error"))

        # Should not raise
        await generate_and_store_summary(pool, "conv-1", "session-1", "fake-key")
