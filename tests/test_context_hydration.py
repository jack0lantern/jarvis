import pytest
from unittest.mock import AsyncMock, MagicMock
from datetime import datetime, timezone

from server.db.pool import load_session_context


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


class TestLoadSessionContext:
    @pytest.mark.asyncio
    async def test_returns_none_for_new_user(self, mock_db):
        pool, conn = mock_db
        conn.fetchrow = AsyncMock(return_value=None)

        result = await load_session_context(pool, "new-session")
        assert result is None

    @pytest.mark.asyncio
    async def test_returns_summary_and_recent_messages(self, mock_db):
        pool, conn = mock_db

        # Mock summary query
        conn.fetchrow = AsyncMock(return_value={
            "summary": "User asked about weather in Houston. It was sunny.",
            "created_at": datetime(2026, 3, 29, 15, 0, tzinfo=timezone.utc),
            "conversation_id": "conv-old",
        })

        # Mock recent messages query
        conn.fetch = AsyncMock(return_value=[
            {"role": "user", "content": "What's the weather?", "created_at": datetime(2026, 3, 29, 15, 1, tzinfo=timezone.utc)},
            {"role": "assistant", "content": "It's sunny and 82 degrees in Houston.", "created_at": datetime(2026, 3, 29, 15, 1, tzinfo=timezone.utc)},
        ])

        result = await load_session_context(pool, "session-123")

        assert result is not None
        assert "Prior Context" in result
        assert "weather" in result.lower()
        assert "sunny" in result.lower()
        assert "What's the weather?" in result

    @pytest.mark.asyncio
    async def test_summary_only_no_messages(self, mock_db):
        pool, conn = mock_db
        conn.fetchrow = AsyncMock(return_value={
            "summary": "Discussed production metrics.",
            "created_at": datetime(2026, 3, 29, 15, 0, tzinfo=timezone.utc),
            "conversation_id": "conv-old",
        })
        conn.fetch = AsyncMock(return_value=[])

        result = await load_session_context(pool, "session-123")

        assert result is not None
        assert "production metrics" in result.lower()

    @pytest.mark.asyncio
    async def test_truncates_long_messages(self, mock_db):
        pool, conn = mock_db
        conn.fetchrow = AsyncMock(return_value={
            "summary": "Short summary.",
            "created_at": datetime(2026, 3, 29, 15, 0, tzinfo=timezone.utc),
            "conversation_id": "conv-old",
        })
        conn.fetch = AsyncMock(return_value=[
            {"role": "user", "content": "x" * 1000, "created_at": datetime(2026, 3, 29, 15, 1, tzinfo=timezone.utc)},
        ])

        result = await load_session_context(pool, "session-123")

        # Individual messages should be truncated to keep total budget reasonable
        assert len(result) < 2500  # ~800 tokens * 3 chars/token, with margin

    @pytest.mark.asyncio
    async def test_db_failure_returns_none(self, mock_db):
        pool, conn = mock_db
        conn.fetchrow = AsyncMock(side_effect=Exception("DB error"))

        result = await load_session_context(pool, "session-123")
        assert result is None
