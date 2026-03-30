"""Memory search agent: full-text search over past conversations and summaries."""

import logging

from server.orchestrator.base import AgentResult, BaseAgent

logger = logging.getLogger("jarvis.agents.memory_search")


class MemorySearchAgent(BaseAgent):
    name = "search_memory"
    description = "Search past conversations by topic"

    def __init__(self, db_pool):
        self.db_pool = db_pool

    async def execute(self, params: dict) -> AgentResult:
        query = params.get("query", "").strip()
        session_token = params.get("session_token", "")

        if not query:
            return AgentResult(error="No search query provided")

        try:
            async with self.db_pool.acquire() as conn:
                rows = await conn.fetch(
                    """
                    SELECT role, content, created_at, source FROM (
                        SELECT m.role, m.content, m.created_at, 'message' as source
                        FROM messages m
                        JOIN conversations c ON c.id = m.conversation_id
                        WHERE c.session_token = $1
                          AND to_tsvector('english', m.content) @@ plainto_tsquery('english', $2)

                        UNION ALL

                        SELECT 'assistant' as role, summary as content, created_at, 'summary' as source
                        FROM conversation_summaries
                        WHERE session_token = $1
                          AND to_tsvector('english', summary) @@ plainto_tsquery('english', $2)
                    ) combined
                    ORDER BY created_at DESC
                    LIMIT 10
                    """,
                    session_token,
                    query,
                )

                if not rows:
                    return AgentResult(data="No matching conversations found.")

                results = []
                for row in rows:
                    ts = row["created_at"].strftime("%Y-%m-%d %H:%M")
                    if row["source"] == "summary":
                        results.append(f"[{ts}] (session summary): {row['content']}")
                    else:
                        results.append(f"[{ts}] {row['role']}: {row['content']}")

                return AgentResult(data="\n".join(results))

        except Exception as e:
            logger.error("Memory search failed: %s", e)
            return AgentResult(error=f"Memory search unavailable: {e}")
