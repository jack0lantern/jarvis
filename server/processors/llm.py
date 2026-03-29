"""Jarvis LLM service: wraps Anthropic Claude with tool use via orchestrator."""

import logging
from pathlib import Path

from pipecat.adapters.schemas.function_schema import FunctionSchema
from pipecat.adapters.schemas.tools_schema import ToolsSchema
from pipecat.services.anthropic import AnthropicLLMService

from server.orchestrator.orchestrator import Orchestrator

logger = logging.getLogger("jarvis.processors.llm")

SYSTEM_PROMPT = (Path(__file__).parent.parent.parent / "prompts" / "system.md").read_text()

# Tool schemas for Claude
TOOL_SCHEMAS = ToolsSchema(
    standard_tools=[
        FunctionSchema(
            name="search_memory",
            description="Search past conversations by topic. Use when user references something discussed before.",
            properties={
                "query": {
                    "type": "string",
                    "description": "What to search for in past conversations",
                },
            },
            required=["query"],
        ),
        FunctionSchema(
            name="save_memory",
            description="Store an important fact for later recall. Use when user says 'remember this' or similar.",
            properties={
                "content": {
                    "type": "string",
                    "description": "The fact or information to remember",
                },
            },
            required=["content"],
        ),
        FunctionSchema(
            name="query_github",
            description="Query a GitHub repository for PRs, issues, comments, merges.",
            properties={
                "action": {
                    "type": "string",
                    "enum": ["list_prs", "get_pr", "list_issues", "search_issues", "recent_merges"],
                    "description": "The type of query to perform",
                },
                "repo": {
                    "type": "string",
                    "description": "Repository in 'owner/name' format or full GitHub URL",
                },
                "number": {
                    "type": "integer",
                    "description": "PR or issue number (for get_pr action)",
                },
                "query": {
                    "type": "string",
                    "description": "Search query (for search_issues action)",
                },
                "state": {
                    "type": "string",
                    "enum": ["open", "closed", "all"],
                    "description": "Filter by state (default: open)",
                },
            },
            required=["action", "repo"],
        ),
        FunctionSchema(
            name="query_api_data",
            description="Get latest data from the configured external API.",
            properties={
                "endpoint": {
                    "type": "string",
                    "description": "API endpoint to query (default: 'default')",
                },
            },
            required=[],
        ),
        FunctionSchema(
            name="get_current_time",
            description="Get the current date and time.",
            properties={},
            required=[],
        ),
        FunctionSchema(
            name="query_weather",
            description="Get current conditions, forecasts, or severe weather alerts for a US location.",
            properties={
                "action": {
                    "type": "string",
                    "enum": ["current_conditions", "forecast", "alerts"],
                    "description": "The type of weather query to perform",
                },
                "location": {
                    "type": "string",
                    "description": "US city, address, or place name (e.g. 'Houston TX', 'Chicago')",
                },
            },
            required=["action", "location"],
        ),
    ]
)


def create_llm_service(
    api_key: str,
    orchestrator: Orchestrator,
    session_token: str = "",
    conversation_id: str | None = None,
) -> AnthropicLLMService:
    """Create the Anthropic LLM service with tool handlers wired to the orchestrator."""

    llm = AnthropicLLMService(
        api_key=api_key,
        settings=AnthropicLLMService.Settings(
            model="claude-haiku-4-5-20251001",
            max_tokens=1024,
            temperature=0.7,
            enable_prompt_caching=True,
        ),
    )

    # Register tool handlers — each calls the orchestrator
    async def handle_search_memory(params):
        args = params.arguments
        args["session_token"] = session_token
        from server.orchestrator.orchestrator import ToolCall
        results = await orchestrator.execute_tool_calls([
            ToolCall("search_memory", "search_memory", args)
        ])
        await params.result_callback(results[0].content)

    async def handle_save_memory(params):
        args = params.arguments
        args["session_token"] = session_token
        args["conversation_id"] = conversation_id
        from server.orchestrator.orchestrator import ToolCall
        results = await orchestrator.execute_tool_calls([
            ToolCall("save_memory", "save_memory", args)
        ])
        await params.result_callback(results[0].content)

    async def handle_query_github(params):
        from server.orchestrator.orchestrator import ToolCall
        results = await orchestrator.execute_tool_calls([
            ToolCall("query_github", "query_github", params.arguments)
        ])
        await params.result_callback(results[0].content)

    async def handle_query_api_data(params):
        from server.orchestrator.orchestrator import ToolCall
        results = await orchestrator.execute_tool_calls([
            ToolCall("query_api_data", "query_api_data", params.arguments)
        ])
        await params.result_callback(results[0].content)

    async def handle_get_current_time(params):
        from server.orchestrator.orchestrator import ToolCall
        results = await orchestrator.execute_tool_calls([
            ToolCall("get_current_time", "get_current_time", {})
        ])
        await params.result_callback(results[0].content)

    async def handle_query_weather(params):
        from server.orchestrator.orchestrator import ToolCall
        results = await orchestrator.execute_tool_calls([
            ToolCall("query_weather", "query_weather", params.arguments)
        ])
        await params.result_callback(results[0].content)

    llm.register_function("search_memory", handle_search_memory)
    llm.register_function("save_memory", handle_save_memory)
    llm.register_function("query_github", handle_query_github)
    llm.register_function("query_api_data", handle_query_api_data)
    llm.register_function("get_current_time", handle_get_current_time)
    llm.register_function("query_weather", handle_query_weather)

    return llm
