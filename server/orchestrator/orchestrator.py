"""Orchestrator: dispatches tool calls to agents, runs QA, handles retries."""

import asyncio
import logging
import time

from server.orchestrator.base import AgentResult, BaseAgent, BaseQAValidator

logger = logging.getLogger("jarvis.orchestrator")

MAX_RETRIES = 3


class ToolCall:
    """Represents a single tool call from Claude."""

    def __init__(self, tool_name: str, tool_id: str, params: dict):
        self.tool_name = tool_name
        self.tool_id = tool_id
        self.params = params


class ToolResult:
    """Result returned to Claude."""

    def __init__(self, tool_id: str, content: str, is_error: bool = False):
        self.tool_id = tool_id
        self.content = content
        self.is_error = is_error


class Orchestrator:
    """Dispatches tool calls to agents with QA validation and retries."""

    def __init__(self):
        self.agents: dict[str, BaseAgent] = {}
        self.validators: dict[str, BaseQAValidator] = {}
        self._db_pool = None
        self._log_tool_call = None

    def register(self, agent: BaseAgent, validator: BaseQAValidator | None = None):
        self.agents[agent.name] = agent
        if validator:
            self.validators[agent.name] = validator

    def set_db_pool(self, pool, log_func=None):
        self._db_pool = pool
        self._log_tool_call = log_func

    async def execute_tool_calls(self, tool_calls: list[ToolCall]) -> list[ToolResult]:
        """Execute tool calls in parallel, validate, return results."""
        tasks = [self._execute_single(tc) for tc in tool_calls]
        return await asyncio.gather(*tasks)

    async def _execute_single(self, call: ToolCall) -> ToolResult:
        agent = self.agents.get(call.tool_name)
        if not agent:
            return ToolResult(
                call.tool_id,
                f"Unknown tool: {call.tool_name}",
                is_error=True,
            )

        validator = self.validators.get(call.tool_name)
        start = time.monotonic()
        last_error = ""

        for attempt in range(MAX_RETRIES):
            try:
                result = await agent.execute(call.params)

                if validator and result.success:
                    qa = await validator.validate(call.params, result)
                    if not qa.passed:
                        last_error = "; ".join(qa.issues)
                        logger.warning(
                            "QA failed for %s (attempt %d): %s",
                            call.tool_name, attempt + 1, last_error,
                        )
                        continue

                latency = int((time.monotonic() - start) * 1000)
                await self._log(call, result, latency)

                if result.success:
                    return ToolResult(call.tool_id, str(result.data))
                else:
                    return ToolResult(call.tool_id, result.error or "Unknown error", is_error=True)

            except Exception as e:
                last_error = str(e)
                logger.error("Agent %s error (attempt %d): %s", call.tool_name, attempt + 1, e)

        latency = int((time.monotonic() - start) * 1000)
        error_result = AgentResult(error=last_error)
        await self._log(call, error_result, latency)
        return ToolResult(
            call.tool_id,
            f"I wasn't able to complete that request: {last_error}",
            is_error=True,
        )

    async def _log(self, call: ToolCall, result: AgentResult, latency_ms: int):
        if self._log_tool_call:
            try:
                await self._log_tool_call(
                    tool_name=call.tool_name,
                    input_params=call.params,
                    output_summary=str(result.data)[:500] if result.data else None,
                    success=result.success,
                    error_message=result.error,
                    latency_ms=latency_ms,
                )
            except Exception as e:
                logger.error("Failed to log tool call: %s", e)
