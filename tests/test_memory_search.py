import pytest
from unittest.mock import AsyncMock, MagicMock
from datetime import datetime, timezone

from server.agents.memory_search import MemorySearchAgent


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


class TestMemorySearchUnion:
    @pytest.mark.asyncio
    async def test_returns_results_from_both_tables(self, mock_db):
        pool, conn = mock_db
        conn.fetch = AsyncMock(return_value=[
            {
                "role": "user",
                "content": "What's the weather in Houston?",
                "created_at": datetime(2026, 3, 29, 15, 0, tzinfo=timezone.utc),
                "source": "message",
            },
            {
                "role": "assistant",
                "content": "User discussed weather in Houston. Temperature was 82 degrees.",
                "created_at": datetime(2026, 3, 28, 10, 0, tzinfo=timezone.utc),
                "source": "summary",
            },
        ])

        agent = MemorySearchAgent(pool)
        result = await agent.execute({"query": "weather Houston", "session_token": "s1"})

        assert result.success
        assert "weather" in result.data.lower()
        # Verify the UNION query was used (both tables referenced)
        query_sql = conn.fetch.call_args[0][0]
        assert "conversation_summaries" in query_sql
        assert "UNION ALL" in query_sql

    @pytest.mark.asyncio
    async def test_no_results(self, mock_db):
        pool, conn = mock_db
        conn.fetch = AsyncMock(return_value=[])

        agent = MemorySearchAgent(pool)
        result = await agent.execute({"query": "nonexistent topic", "session_token": "s1"})

        assert result.success
        assert "No matching" in result.data

    @pytest.mark.asyncio
    async def test_empty_query(self, mock_db):
        pool, conn = mock_db
        agent = MemorySearchAgent(pool)
        result = await agent.execute({"query": "", "session_token": "s1"})

        assert not result.success
        assert "No search query" in result.error

    @pytest.mark.asyncio
    async def test_summary_results_labeled(self, mock_db):
        pool, conn = mock_db
        conn.fetch = AsyncMock(return_value=[
            {
                "role": "assistant",
                "content": "Discussed sensor readings for Line 4.",
                "created_at": datetime(2026, 3, 20, 10, 0, tzinfo=timezone.utc),
                "source": "summary",
            },
        ])

        agent = MemorySearchAgent(pool)
        result = await agent.execute({"query": "sensor Line 4", "session_token": "s1"})

        assert result.success
        assert "session summary" in result.data.lower()
