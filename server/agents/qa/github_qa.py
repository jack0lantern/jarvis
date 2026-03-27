"""QA validator for GitHub agent."""

from server.orchestrator.base import AgentResult, BaseQAValidator, QAResult


class GitHubQA(BaseQAValidator):
    async def validate(self, input_params: dict, result: AgentResult) -> QAResult:
        if result.error:
            return QAResult(passed=False, issues=[result.error])
        if result.data is None:
            return QAResult(passed=False, issues=["No data returned from GitHub"])

        data_str = str(result.data)

        # Check for common API error patterns leaked into data
        error_patterns = ["Bad credentials", "Not Found", "API rate limit"]
        for pattern in error_patterns:
            if pattern in data_str:
                return QAResult(passed=False, issues=[f"GitHub API error in response: {pattern}"])

        return QAResult(passed=True)
