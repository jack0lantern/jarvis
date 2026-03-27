"""Auth gate: shared secret authentication for MVP."""

from aiohttp import web


def check_auth(request: web.Request, app_secret: str) -> bool:
    """Check Authorization header or query param for shared secret."""
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        token = auth_header[7:]
        if token == app_secret:
            return True

    # Also check query param for web client convenience
    if request.query.get("token") == app_secret:
        return True

    return False


def require_auth(app_secret: str):
    """Middleware factory for requiring auth on specific routes."""

    @web.middleware
    async def middleware(request: web.Request, handler):
        # Skip auth for health check and static files
        if request.path in ("/health", "/") or request.path.startswith("/static"):
            return await handler(request)

        if not check_auth(request, app_secret):
            return web.json_response({"error": "Unauthorized"}, status=401)

        return await handler(request)

    return middleware
