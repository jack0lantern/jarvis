"""API data agent: fetches and caches external API data."""

import asyncio
import json
import logging
from datetime import datetime, timezone

import httpx

from server.orchestrator.base import AgentResult, BaseAgent
from server.orchestrator.circuit_breaker import CircuitBreaker

logger = logging.getLogger("jarvis.agents.api_data")


class ApiDataCache:
    """In-memory cache with DB persistence for API data."""

    def __init__(self):
        self._cache: dict[str, dict] = {}  # endpoint -> {data, fetched_at}

    def get(self, endpoint: str) -> dict | None:
        return self._cache.get(endpoint)

    def set(self, endpoint: str, data: dict):
        self._cache[endpoint] = {
            "data": data,
            "fetched_at": datetime.now(timezone.utc),
        }

    def freshness_seconds(self, endpoint: str) -> int | None:
        entry = self._cache.get(endpoint)
        if not entry:
            return None
        delta = datetime.now(timezone.utc) - entry["fetched_at"]
        return int(delta.total_seconds())


class ApiDataPoller:
    """Background poller that refreshes API data every N seconds."""

    def __init__(self, base_url: str, auth_token: str, cache: ApiDataCache, interval: int = 180):
        self.base_url = base_url.rstrip("/")
        self.auth_token = auth_token
        self.cache = cache
        self.interval = interval
        self.cb = CircuitBreaker("external_api", failure_threshold=5, recovery_timeout=60)
        self._task: asyncio.Task | None = None
        self._consecutive_failures = 0

    def start(self):
        self._task = asyncio.create_task(self._poll_loop())

    async def stop(self):
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    async def _poll_loop(self):
        while True:
            try:
                await self._fetch()
                self._consecutive_failures = 0
            except Exception as e:
                self._consecutive_failures += 1
                logger.error(
                    "API poll failure (%d consecutive): %s",
                    self._consecutive_failures, e,
                )
                if self._consecutive_failures >= 10:
                    logger.critical("API poll sustained failure: %d", self._consecutive_failures)

            backoff = self.interval
            if self._consecutive_failures > 0:
                backoff = min(self.interval, int(self.interval * (1.5 ** min(self._consecutive_failures, 5))))

            await asyncio.sleep(backoff)

    async def _fetch(self):
        headers = {}
        if self.auth_token:
            headers["Authorization"] = f"Bearer {self.auth_token}"

        async def _do_fetch():
            async with httpx.AsyncClient(timeout=15) as client:
                resp = await client.get(self.base_url, headers=headers)
                resp.raise_for_status()
                return resp.json()

        data = await self.cb.call(_do_fetch)
        self.cache.set("default", data)
        logger.info("API data refreshed")


class ApiDataAgent(BaseAgent):
    name = "query_api_data"
    description = "Get latest data from the configured API"

    def __init__(self, cache: ApiDataCache):
        self.cache = cache

    async def execute(self, params: dict) -> AgentResult:
        endpoint = params.get("endpoint", "default")
        entry = self.cache.get(endpoint)

        if not entry:
            return AgentResult(error="No API data available yet. The data source may be unavailable.")

        freshness = self.cache.freshness_seconds(endpoint)
        freshness_note = ""
        if freshness is not None:
            if freshness > 300:
                freshness_note = f" WARNING: Data is {freshness // 60} minutes old and may be stale."
            else:
                mins = freshness // 60
                secs = freshness % 60
                freshness_note = f" (as of {mins}m {secs}s ago)"

        data_str = json.dumps(entry["data"], indent=2, default=str)
        if len(data_str) > 2000:
            data_str = data_str[:2000] + "\n... (truncated)"

        return AgentResult(
            data=f"API data{freshness_note}:\n{data_str}",
            metadata={"freshness_seconds": freshness},
        )
