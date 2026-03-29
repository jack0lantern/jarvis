"""QA validator for weather agent."""

from server.orchestrator.base import AgentResult, BaseQAValidator, QAResult


class WeatherQA(BaseQAValidator):
    async def validate(self, input_params: dict, result: AgentResult) -> QAResult:
        if result.error:
            return QAResult(passed=False, issues=[result.error])
        if result.data is None:
            return QAResult(passed=False, issues=["No data returned from weather service"])

        data_str = str(result.data)

        error_patterns = [
            "503 Service Unavailable",
            "500 Internal Server Error",
            "API rate limit",
            "Unexpected Problem",
        ]
        for pattern in error_patterns:
            if pattern in data_str:
                return QAResult(passed=False, issues=[f"Weather API error in response: {pattern}"])

        return QAResult(passed=True)
