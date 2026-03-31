"""GitHub agent: queries repos, PRs, issues, merges."""

import logging
import re

import httpx

from server.orchestrator.base import AgentResult, BaseAgent
from server.orchestrator.circuit_breaker import CircuitBreaker
from server.processors.stt_vocab import SttVocabulary

logger = logging.getLogger("jarvis.agents.github")

GITHUB_URL_RE = re.compile(r"(?:https?://github\.com/)?([^/\s]+)/([^/\s]+)/?")


def parse_repo(repo: str) -> tuple[str, str] | None:
    """Extract owner/name from a GitHub URL or 'owner/name' string."""
    m = GITHUB_URL_RE.match(repo.strip())
    if m:
        return m.group(1), m.group(2).rstrip(".git")
    return None


class GitHubAgent(BaseAgent):
    name = "query_github"
    description = "Query a GitHub repository for PRs, issues, comments, merges"

    def __init__(self, token: str):
        self.token = token
        self.cb = CircuitBreaker("github", failure_threshold=3, recovery_timeout=60)
        self.headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }

    async def execute(self, params: dict) -> AgentResult:
        action = params.get("action", "")
        repo = params.get("repo", "")

        parsed = parse_repo(repo)
        if not parsed:
            return AgentResult(error=f"Invalid repository: '{repo}'. Use 'owner/repo' format.")

        owner, name = parsed

        try:
            if action == "list_prs":
                result = await self._list_prs(owner, name, params)
            elif action == "get_pr":
                result = await self._get_pr(owner, name, params)
            elif action == "list_issues":
                result = await self._list_issues(owner, name, params)
            elif action == "search_issues":
                result = await self._search_issues(owner, name, params)
            elif action == "recent_merges":
                result = await self._recent_merges(owner, name, params)
            else:
                return AgentResult(
                    error=f"Unknown action '{action}'. Available: list_prs, get_pr, list_issues, search_issues, recent_merges"
                )

            if result.success:
                SttVocabulary.notify(name)
            return result
        except Exception as e:
            logger.error("GitHub agent error: %s", e)
            return AgentResult(error=f"GitHub request failed: {e}")

    async def _api(self, path: str) -> dict | list:
        async def _fetch():
            async with httpx.AsyncClient(timeout=10) as client:
                resp = await client.get(
                    f"https://api.github.com{path}",
                    headers=self.headers,
                )
                resp.raise_for_status()
                return resp.json()

        return await self.cb.call(_fetch)

    async def _list_prs(self, owner: str, name: str, params: dict) -> AgentResult:
        state = params.get("state", "open")
        data = await self._api(f"/repos/{owner}/{name}/pulls?state={state}&per_page=10")
        if not data:
            return AgentResult(data=f"No {state} pull requests on {owner}/{name}.")

        lines = [f"{len(data)} {state} PR(s) on {owner}/{name}:"]
        for pr in data:
            age = pr.get("created_at", "")[:10]
            lines.append(f"  #{pr['number']} — {pr['title']} (by {pr['user']['login']}, opened {age})")
        return AgentResult(data="\n".join(lines))

    async def _get_pr(self, owner: str, name: str, params: dict) -> AgentResult:
        pr_number = params.get("number")
        if not pr_number:
            return AgentResult(error="PR number is required")
        pr = await self._api(f"/repos/{owner}/{name}/pulls/{pr_number}")
        comments = await self._api(f"/repos/{owner}/{name}/pulls/{pr_number}/comments")

        lines = [
            f"PR #{pr['number']}: {pr['title']}",
            f"Author: {pr['user']['login']}",
            f"State: {pr['state']}",
            f"Created: {pr['created_at'][:10]}",
            f"Description: {(pr.get('body') or 'No description')[:200]}",
            f"Comments: {len(comments)}",
        ]
        if pr.get("requested_reviewers"):
            reviewers = ", ".join(r["login"] for r in pr["requested_reviewers"])
            lines.append(f"Reviewers: {reviewers}")
        return AgentResult(data="\n".join(lines))

    async def _list_issues(self, owner: str, name: str, params: dict) -> AgentResult:
        state = params.get("state", "open")
        repo_q = f"repo:{owner}/{name}"
        if state == "open":
            q = f"is:issue is:open {repo_q}"
        elif state == "closed":
            q = f"is:issue is:closed {repo_q}"
        elif state == "all":
            q = f"is:issue {repo_q}"
        else:
            return AgentResult(error=f"Invalid state '{state}'. Use open, closed, or all.")

        async def _fetch():
            async with httpx.AsyncClient(timeout=10) as client:
                resp = await client.get(
                    "https://api.github.com/search/issues",
                    params={
                        "q": q,
                        "per_page": 10,
                        "sort": "created",
                        "order": "desc",
                    },
                    headers=self.headers,
                )
                resp.raise_for_status()
                return resp.json()

        data = await self.cb.call(_fetch)
        total = int(data.get("total_count", 0))
        issues = data.get("items", [])
        if not issues:
            label = "issues" if state == "all" else f"{state} issues"
            return AgentResult(data=f"No {label} on {owner}/{name}.")

        showing = len(issues)
        if state == "all":
            summary = f"{total} issue(s) on {owner}/{name} (showing {showing} most recent):"
        else:
            summary = f"{total} {state} issue(s) on {owner}/{name} (showing {showing} most recent):"
        lines = [summary]
        for issue in issues:
            labels = ", ".join(l["name"] for l in issue.get("labels", []))
            label_str = f" [{labels}]" if labels else ""
            lines.append(f"  #{issue['number']} — {issue['title']}{label_str}")
        return AgentResult(data="\n".join(lines))

    async def _search_issues(self, owner: str, name: str, params: dict) -> AgentResult:
        query = params.get("query", "")
        if not query:
            return AgentResult(error="Search query is required")

        search_q = f"{query} repo:{owner}/{name}"
        async def _fetch():
            async with httpx.AsyncClient(timeout=10) as client:
                resp = await client.get(
                    "https://api.github.com/search/issues",
                    params={"q": search_q, "per_page": 10},
                    headers=self.headers,
                )
                resp.raise_for_status()
                return resp.json()

        data = await self.cb.call(_fetch)
        items = data.get("items", [])
        if not items:
            return AgentResult(data=f"No issues matching '{query}' in {owner}/{name}.")

        lines = [f"{len(items)} result(s) for '{query}' in {owner}/{name}:"]
        for item in items:
            kind = "PR" if "pull_request" in item else "Issue"
            lines.append(f"  #{item['number']} ({kind}) — {item['title']}")
        return AgentResult(data="\n".join(lines))

    async def _recent_merges(self, owner: str, name: str, params: dict) -> AgentResult:
        data = await self._api(f"/repos/{owner}/{name}/pulls?state=closed&sort=updated&direction=desc&per_page=10")
        merged = [pr for pr in data if pr.get("merged_at")][:5]
        if not merged:
            return AgentResult(data=f"No recent merges on {owner}/{name}.")

        lines = [f"{len(merged)} recent merge(s) on {owner}/{name}:"]
        for pr in merged:
            lines.append(f"  #{pr['number']} — {pr['title']} (merged {pr['merged_at'][:10]})")
        return AgentResult(data="\n".join(lines))
