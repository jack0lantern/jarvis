"""QA validator for memory agents."""

from server.orchestrator.base import AgentResult, BaseQAValidator, QAResult


class MemorySearchQA(BaseQAValidator):
    async def validate(self, input_params: dict, result: AgentResult) -> QAResult:
        if result.error:
            return QAResult(passed=False, issues=[result.error])
        if result.data is None:
            return QAResult(passed=False, issues=["No data returned from memory search"])
        return QAResult(passed=True)


class MemorySaveQA(BaseQAValidator):
    async def validate(self, input_params: dict, result: AgentResult) -> QAResult:
        if result.error:
            return QAResult(passed=False, issues=[result.error])
        if not input_params.get("content", "").strip():
            return QAResult(passed=False, issues=["Empty content"])
        return QAResult(passed=True)
