"""Health check endpoint."""

from aiohttp import web


async def health_check(request: web.Request) -> web.Response:
    """Returns 200 if the service is running. Checks DB if available."""
    status = {"status": "healthy", "service": "jarvis"}

    db_pool = request.app.get("db_pool")
    if db_pool:
        try:
            async with db_pool.acquire() as conn:
                await conn.fetchval("SELECT 1")
            status["database"] = "connected"
        except Exception as e:
            status["database"] = f"error: {e}"
            status["status"] = "degraded"

    code = 200 if status["status"] == "healthy" else 503
    return web.json_response(status, status=code)
