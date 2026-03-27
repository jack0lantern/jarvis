"""Time agent: returns current timestamp."""

from datetime import datetime, timezone

from server.orchestrator.base import AgentResult, BaseAgent


class TimeAgent(BaseAgent):
    name = "get_current_time"
    description = "Get the current date and time"

    async def execute(self, params: dict) -> AgentResult:
        now = datetime.now(timezone.utc)
        return AgentResult(data=now.strftime("%A, %B %d, %Y at %I:%M %p UTC"))
