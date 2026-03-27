"""QA validator for API data agent."""

from server.orchestrator.base import AgentResult, BaseQAValidator, QAResult


class ApiDataQA(BaseQAValidator):
    async def validate(self, input_params: dict, result: AgentResult) -> QAResult:
        if result.error:
            return QAResult(passed=False, issues=[result.error])
        if result.data is None:
            return QAResult(passed=False, issues=["No data returned"])

        freshness = result.metadata.get("freshness_seconds")
        if freshness is not None and freshness > 600:
            return QAResult(
                passed=False,
                issues=[f"Data is {freshness // 60} minutes old — too stale"],
            )

        return QAResult(passed=True)
