"""Circuit breaker for external API calls."""

import time
from typing import Any, Callable, Coroutine


class CircuitOpenError(Exception):
    """Raised when the circuit breaker is open."""

    def __init__(self, service: str, retry_after: float):
        self.service = service
        self.retry_after = retry_after
        super().__init__(f"Circuit open for {service}, retry after {retry_after:.0f}s")


class CircuitBreaker:
    """Simple three-state circuit breaker: closed, open, half-open."""

    def __init__(self, service: str, failure_threshold: int = 3, recovery_timeout: float = 30.0):
        self.service = service
        self.failure_threshold = failure_threshold
        self.recovery_timeout = recovery_timeout
        self.failures = 0
        self.state = "closed"
        self.last_failure_time: float = 0

    async def call(self, func: Callable[..., Coroutine], *args: Any, **kwargs: Any) -> Any:
        if self.state == "open":
            elapsed = time.monotonic() - self.last_failure_time
            if elapsed > self.recovery_timeout:
                self.state = "half-open"
            else:
                raise CircuitOpenError(self.service, self.recovery_timeout - elapsed)

        try:
            result = await func(*args, **kwargs)
            if self.state == "half-open":
                self.state = "closed"
            self.failures = 0
            return result
        except Exception:
            self.failures += 1
            self.last_failure_time = time.monotonic()
            if self.failures >= self.failure_threshold:
                self.state = "open"
            raise

    @property
    def is_open(self) -> bool:
        return self.state == "open"
