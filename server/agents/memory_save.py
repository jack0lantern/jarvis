"""Memory save agent: stores facts for later recall."""

import logging

from server.orchestrator.base import AgentResult, BaseAgent

logger = logging.getLogger("jarvis.agents.memory_save")


class MemorySaveAgent(BaseAgent):
    name = "save_memory"
    description = "Store an important fact for later recall"

    def __init__(self, db_pool):
        self.db_pool = db_pool

    async def execute(self, params: dict) -> AgentResult:
        content = params.get("content", "").strip()
        session_token = params.get("session_token", "")
        conversation_id = params.get("conversation_id")

        if not content:
            return AgentResult(error="No content to save")

        try:
            async with self.db_pool.acquire() as conn:
                if not conversation_id:
                    conversation_id = await conn.fetchval(
                        """
                        SELECT id FROM conversations
                        WHERE session_token = $1
                        ORDER BY started_at DESC LIMIT 1
                        """,
                        session_token,
                    )

                if not conversation_id:
                    conversation_id = await conn.fetchval(
                        """
                        INSERT INTO conversations (session_token)
                        VALUES ($1) RETURNING id
                        """,
                        session_token,
                    )

                await conn.execute(
                    """
                    INSERT INTO messages (conversation_id, role, content)
                    VALUES ($1, 'assistant', $2)
                    """,
                    conversation_id,
                    f"[SAVED MEMORY] {content}",
                )

            return AgentResult(data="Got it, I'll remember that.")

        except Exception as e:
            logger.error("Memory save failed: %s", e)
            return AgentResult(error=f"Couldn't save that: {e}")
