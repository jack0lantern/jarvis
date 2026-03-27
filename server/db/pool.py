"""PostgreSQL connection pool management."""

import logging
from pathlib import Path

import asyncpg

logger = logging.getLogger("jarvis.db")

MIGRATIONS_DIR = Path(__file__).parent / "migrations"


async def create_pool(database_url: str) -> asyncpg.Pool:
    """Create a connection pool with safe defaults for Railway."""
    pool = await asyncpg.create_pool(
        database_url,
        min_size=2,
        max_size=10,
        max_inactive_connection_lifetime=300,
        command_timeout=10,
    )
    logger.info("Database pool created (min=2, max=10)")
    return pool


async def run_migrations(pool: asyncpg.Pool):
    """Run SQL migration files in order."""
    migration_files = sorted(MIGRATIONS_DIR.glob("*.sql"))
    if not migration_files:
        logger.info("No migration files found")
        return

    async with pool.acquire() as conn:
        # Create migrations tracking table
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS _migrations (
                filename TEXT PRIMARY KEY,
                applied_at TIMESTAMPTZ DEFAULT NOW()
            )
        """)

        for mf in migration_files:
            already = await conn.fetchval(
                "SELECT 1 FROM _migrations WHERE filename = $1",
                mf.name,
            )
            if already:
                continue

            logger.info("Running migration: %s", mf.name)
            sql = mf.read_text()
            await conn.execute(sql)
            await conn.execute(
                "INSERT INTO _migrations (filename) VALUES ($1)",
                mf.name,
            )
            logger.info("Migration complete: %s", mf.name)


async def log_tool_call(
    pool: asyncpg.Pool,
    conversation_id=None,
    tool_name: str = "",
    input_params: dict | None = None,
    output_summary: str | None = None,
    success: bool = True,
    error_message: str | None = None,
    latency_ms: int = 0,
):
    """Log a tool call to the database."""
    import json

    try:
        async with pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO tool_call_log
                    (conversation_id, tool_name, input_params, output_summary, success, error_message, latency_ms)
                VALUES ($1, $2, $3, $4, $5, $6, $7)
                """,
                conversation_id,
                tool_name,
                json.dumps(input_params or {}),
                output_summary,
                success,
                error_message,
                latency_ms,
            )
    except Exception as e:
        logger.error("Failed to log tool call: %s", e)
