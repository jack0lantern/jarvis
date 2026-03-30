"""Jarvis MVP — main entry point.

Starts an HTTP server that:
- Serves the web client (static files)
- Provides /connect endpoint for creating voice sessions
- Provides /health endpoint
- Spawns Pipecat pipelines for each connected session
"""

import asyncio
import logging
import os
import signal
import uuid
from functools import partial
from pathlib import Path

import aiohttp.web

from server.auth import require_auth
from server.config import Config
from server.health import health_check
from server.logger import log_event, setup_logging
from server.orchestrator.orchestrator import Orchestrator
from server.agents.time_agent import TimeAgent

logger: logging.Logger = None  # type: ignore


def build_orchestrator(config: Config, db_pool=None) -> Orchestrator:
    """Wire up all agents and QA validators into the orchestrator."""
    orch = Orchestrator()

    # Time agent (always available)
    orch.register(TimeAgent())

    # GitHub agent (if token provided)
    if config.has_github:
        from server.agents.github import GitHubAgent
        from server.agents.qa.github_qa import GitHubQA
        orch.register(GitHubAgent(config.github_token), GitHubQA())

    # Memory agents (if database available)
    if db_pool:
        from server.agents.memory_search import MemorySearchAgent
        from server.agents.memory_save import MemorySaveAgent
        from server.agents.qa.memory_qa import MemorySearchQA, MemorySaveQA
        orch.register(MemorySearchAgent(db_pool), MemorySearchQA())
        orch.register(MemorySaveAgent(db_pool), MemorySaveQA())

        from server.db.pool import log_tool_call
        orch.set_db_pool(db_pool, partial(log_tool_call, db_pool))

    # API data agent (if configured)
    if config.has_api:
        from server.agents.api_data import ApiDataAgent, ApiDataCache, ApiDataPoller
        from server.agents.qa.api_data_qa import ApiDataQA
        cache = ApiDataCache()
        orch.register(ApiDataAgent(cache), ApiDataQA())
        # Store poller reference for lifecycle management
        orch._api_poller = ApiDataPoller(  # type: ignore
            config.api_base_url, config.api_auth_token, cache
        )

    # Weather agent (always available — NWS API requires no auth)
    from server.agents.weather import WeatherAgent
    from server.agents.qa.weather_qa import WeatherQA
    orch.register(WeatherAgent(), WeatherQA())

    return orch


# Rate limiter: per-session utterance tracking
_session_utterances: dict[str, list[float]] = {}
RATE_LIMIT_PER_MIN = 30
MAX_SESSION_MINUTES = 60


async def handle_connect(request: aiohttp.web.Request) -> aiohttp.web.Response:
    """Create a Daily room and return connection details for the client."""
    config: Config = request.app["config"]
    orchestrator: Orchestrator = request.app["orchestrator"]

    session_token = request.query.get("session", str(uuid.uuid4()))
    db_pool = request.app.get("db_pool")

    # Create conversation record
    conversation_id = None
    if db_pool:
        try:
            async with db_pool.acquire() as conn:
                conversation_id = await conn.fetchval(
                    "INSERT INTO conversations (session_token) VALUES ($1) RETURNING id",
                    session_token,
                )
            logger.info("Created conversation %s for session %s", conversation_id, session_token)
        except Exception as e:
            logger.warning("Failed to create conversation record: %s", e)

    # Load prior context for returning users
    prior_context = None
    if db_pool:
        try:
            from server.db.pool import load_session_context
            prior_context = await load_session_context(db_pool, session_token)
            if prior_context:
                logger.info("Loaded prior context for session %s", session_token)
        except Exception as e:
            logger.warning("Failed to load prior context: %s", e)

    try:
        import time

        from pipecat.transports.daily.utils import (
            DailyRESTHelper,
            DailyRoomParams,
            DailyRoomProperties,
        )

        daily_helper = DailyRESTHelper(
            daily_api_key=config.daily_api_key,
            daily_api_url="https://api.daily.co/v1",
            aiohttp_session=request.app["http_session"],
        )

        room = await daily_helper.create_room(
            DailyRoomParams(
                properties=DailyRoomProperties(
                    exp=time.time() + MAX_SESSION_MINUTES * 60
                )
            )
        )
        token = await daily_helper.get_token(room.url, expiry_time=MAX_SESSION_MINUTES * 60)

        # Spawn pipeline in background
        asyncio.create_task(
            _run_pipeline_safe(
                room_url=room.url,
                token=token,
                config=config,
                orchestrator=orchestrator,
                session_token=session_token,
                conversation_id=str(conversation_id) if conversation_id else None,
                db_pool=db_pool,
                prior_context=prior_context,
            )
        )

        log_event(logger, "session_created", session_token=session_token, room_url=room.url)

        return aiohttp.web.json_response({
            "room_url": room.url,
            "token": token,
            "session_token": session_token,
        })

    except Exception as e:
        logger.error("Failed to create session: %s", e)
        return aiohttp.web.json_response(
            {"error": f"Failed to create voice session: {e}"},
            status=500,
        )


async def _run_pipeline_safe(
    room_url, token, config, orchestrator, session_token,
    conversation_id=None, db_pool=None, prior_context=None,
):
    """Run pipeline with error handling and conversation lifecycle."""
    try:
        from server.pipeline import create_and_run_pipeline
        await create_and_run_pipeline(
            room_url, token, config, orchestrator, session_token,
            conversation_id=conversation_id,
            db_pool=db_pool,
            prior_context=prior_context,
        )
    except Exception as e:
        logger.error("Pipeline error for session %s: %s", session_token, e, exc_info=True)
    finally:
        # Close conversation record
        if db_pool and conversation_id:
            try:
                async with db_pool.acquire() as conn:
                    await conn.execute(
                        "UPDATE conversations SET ended_at = NOW() WHERE id = $1",
                        conversation_id,
                    )
                logger.info("Closed conversation %s", conversation_id)
            except Exception as e:
                logger.warning("Failed to close conversation: %s", e)

            # Generate summary (runs after user disconnected — no latency impact)
            try:
                from server.db.summarizer import generate_and_store_summary
                await generate_and_store_summary(
                    db_pool, conversation_id, session_token, config.anthropic_api_key,
                )
            except Exception as e:
                logger.warning("Summary generation failed: %s", e)


async def handle_index(request: aiohttp.web.Request) -> aiohttp.web.Response:
    """Serve the web client."""
    client_dir = Path(__file__).parent.parent / "client"
    return aiohttp.web.FileResponse(client_dir / "index.html")


async def on_startup(app: aiohttp.web.Application):
    """Application startup: connect DB, start pollers."""
    config: Config = app["config"]
    app["http_session"] = aiohttp.ClientSession()

    # Database
    db_pool = None
    if config.has_database:
        try:
            from server.db.pool import create_pool, run_migrations
            db_pool = await create_pool(config.database_url)
            await run_migrations(db_pool)
            app["db_pool"] = db_pool
            logger.info("Database connected and migrations applied")
        except Exception as e:
            logger.warning("Database unavailable, running without persistence: %s", e)

    # Build orchestrator with available services
    orchestrator = build_orchestrator(config, db_pool)
    app["orchestrator"] = orchestrator

    # Start API poller if configured
    poller = getattr(orchestrator, "_api_poller", None)
    if poller:
        poller.start()
        logger.info("API data poller started (interval: %ds)", poller.interval)

    logger.info(
        "Jarvis ready — DB: %s, GitHub: %s, API: %s",
        "yes" if db_pool else "no",
        "yes" if config.has_github else "no",
        "yes" if config.has_api else "no",
    )


async def on_shutdown(app: aiohttp.web.Application):
    """Graceful shutdown."""
    logger.info("Shutting down...")

    # Stop API poller
    orchestrator = app.get("orchestrator")
    if orchestrator:
        poller = getattr(orchestrator, "_api_poller", None)
        if poller:
            await poller.stop()

    # Close DB pool
    db_pool = app.get("db_pool")
    if db_pool:
        await db_pool.close()

    # Close HTTP session
    session = app.get("http_session")
    if session:
        await session.close()

    logger.info("Shutdown complete")


def create_app() -> aiohttp.web.Application:
    """Create the aiohttp application."""
    config = Config()

    global logger
    logger = setup_logging(config.log_level)

    app = aiohttp.web.Application(middlewares=[require_auth(config.app_secret)])
    app["config"] = config

    # Routes
    app.router.add_get("/", handle_index)
    app.router.add_get("/health", health_check)
    app.router.add_post("/connect", handle_connect)

    # Static files (web client)
    client_dir = Path(__file__).parent.parent / "client"
    if client_dir.exists():
        app.router.add_static("/static", client_dir)

    # Lifecycle
    app.on_startup.append(on_startup)
    app.on_shutdown.append(on_shutdown)

    return app


def main():
    app = create_app()
    config: Config = app["config"]

    logger.info("Starting Jarvis on port %d", config.port)
    aiohttp.web.run_app(app, host="0.0.0.0", port=config.port, print=None)


if __name__ == "__main__":
    main()
