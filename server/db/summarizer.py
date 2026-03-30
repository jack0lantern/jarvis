"""End-of-session conversation summarizer.

After a session ends, fetches all messages and generates a compact summary
using Claude Haiku. The summary is stored in conversation_summaries for
context hydration in future sessions.
"""

import asyncio
import logging

import anthropic

logger = logging.getLogger("jarvis.db.summarizer")

MIN_MESSAGES = 3
SUMMARY_MAX_TOKENS = 300
SUMMARY_TIMEOUT = 10

SUMMARY_PROMPT = (
    "Summarize this conversation in 3-5 sentences. "
    "Focus on topics discussed, decisions made, and any facts "
    "the user asked you to remember. Be factual and concise."
)


async def generate_and_store_summary(
    db_pool,
    conversation_id: str,
    session_token: str,
    anthropic_api_key: str,
) -> None:
    """Generate a summary for a completed conversation and store it.

    Skips conversations with fewer than MIN_MESSAGES messages.
    Failures are logged but never raised — raw messages remain
    available via search_memory regardless.
    """
    try:
        async with db_pool.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT role, content FROM messages
                WHERE conversation_id = $1
                ORDER BY created_at ASC
                """,
                conversation_id,
            )
    except Exception as e:
        logger.error("Failed to fetch messages for summary: %s", e)
        return

    if len(rows) < MIN_MESSAGES:
        logger.info(
            "Skipping summary for conversation %s (%d messages < %d)",
            conversation_id, len(rows), MIN_MESSAGES,
        )
        return

    # Build transcript for summarization
    transcript = "\n".join(f"{row['role']}: {row['content']}" for row in rows)

    try:
        client = anthropic.AsyncAnthropic(api_key=anthropic_api_key)
        response = await asyncio.wait_for(
            client.messages.create(
                model="claude-haiku-4-5-20251001",
                max_tokens=SUMMARY_MAX_TOKENS,
                messages=[
                    {"role": "user", "content": f"{SUMMARY_PROMPT}\n\n{transcript}"}
                ],
            ),
            timeout=SUMMARY_TIMEOUT,
        )
        summary = response.content[0].text
    except Exception as e:
        logger.error("Failed to generate summary for conversation %s: %s", conversation_id, e)
        return

    try:
        async with db_pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO conversation_summaries
                    (conversation_id, session_token, summary, message_count)
                VALUES ($1, $2, $3, $4)
                """,
                conversation_id,
                session_token,
                summary,
                len(rows),
            )
        logger.info("Stored summary for conversation %s (%d messages)", conversation_id, len(rows))
    except Exception as e:
        logger.error("Failed to store summary for conversation %s: %s", conversation_id, e)
