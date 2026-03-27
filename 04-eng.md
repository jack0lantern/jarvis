# Engineering Architecture — Jarvis MVP

## A. Issues in Original Plan

1. **No orchestrator / agent separation**: The plan treats the Pipecat pipeline as a monolithic flow (STT → LLM → TTS). In reality, the LLM step orchestrates multiple tool calls that should be treated as independent agents with validation. A GitHub query and a memory search are fundamentally different workloads with different failure modes.

2. **No QA/validation layer**: Tool results go directly into Claude's response with no intermediate validation. GitHub API could return malformed data, memory search could return irrelevant results, API data could be stale beyond threshold — none of this is validated before Claude speaks it.

3. **No parallel tool execution**: Claude may need to search memory AND query GitHub in a single turn. The plan implies sequential tool execution. Claude's tool use supports parallel tool calls — the tool execution layer should too.

4. **Missing error recovery detail**: "Error recovery for all pipeline failure modes" is listed as a M5 task but not designed. Voice pipeline errors (STT timeout, TTS drop, tool failure mid-response) need specific recovery paths designed upfront.

5. **No task decomposition for complex queries**: When a user asks "What's the status of PR 42 and has anyone mentioned it in our conversations?", this is two independent lookups. The plan doesn't describe how compound queries are decomposed.

6. **Logging strategy is an afterthought**: Structured logging is in M1 but the schema (what to log, where, how to query) isn't defined. For a voice system, logging is critical for debugging latency, understanding failures, and auditing.

7. **No health checks or readiness probes**: Railway needs to know if the service is healthy. No `/health` endpoint or liveness check is defined.

8. **Database migration strategy missing**: Schema is defined but there's no plan for how migrations run (on deploy? manual? migration tool?).

---

## B. Improved System Architecture Overview

The architecture separates concerns into three layers:

1. **Pipeline Layer** (Pipecat): Handles real-time audio transport, STT, TTS, and conversation flow. This is the "hot path" — latency-critical.

2. **Orchestrator Layer**: Sits between the LLM and tool execution. Receives Claude's tool call requests, validates inputs, dispatches to agents (possibly in parallel), validates outputs, and returns results to Claude.

3. **Agent Layer**: Individual tool agents that perform specific work (memory search, GitHub query, API data fetch). Each agent has a paired QA validator.

```
Audio In → STT → [Orchestrator ↔ Claude LLM ↔ Tool Agents (with QA)] → TTS → Audio Out
```

### Key Principle
The Pipecat pipeline handles audio. The orchestrator handles intelligence. Agents handle data. QA validates everything. Each layer can evolve independently.

---

## C. Agent Design

### Orchestrator Agent

**Role**: Receives tool call requests from Claude, manages execution, validates results, returns to Claude.

**Responsibilities**:
- Parse Claude's tool use requests (may be single or parallel)
- Validate tool inputs against schemas before dispatching
- Dispatch to appropriate implementing agents
- Run parallel tool calls concurrently (asyncio.gather)
- Pass each agent's result through its QA validator
- Handle retries on QA failure (max 2 retries per tool call)
- Aggregate results and return to Claude
- Log all orchestration events (dispatch, result, QA pass/fail, retries)

**Interface**:
```python
class Orchestrator:
    async def execute_tool_calls(
        self, tool_calls: list[ToolCall]
    ) -> list[ToolResult]:
        """Execute tool calls (possibly parallel), validate, return results."""
        ...
```

**Control Flow**:
```
Claude requests tool_calls[]
  → Orchestrator validates inputs (schema check)
  → Dispatch to agents (parallel where independent)
  → Each agent returns result
  → QA validator checks each result
    → Pass: return to orchestrator
    → Fail: retry agent (up to 2x), then return error result
  → Orchestrator aggregates results
  → Return to Claude
```

### Implementing Agents

Each agent is a self-contained async module with a defined interface:

| Agent | Input | Output | External Dependency |
|-------|-------|--------|-------------------|
| **MemorySearchAgent** | query: str, session_token: str | list[Message] | PostgreSQL (FTS) |
| **MemorySaveAgent** | content: str, session_token: str | confirmation | PostgreSQL |
| **GitHubAgent** | action: str, params: dict | structured data | GitHub API |
| **ApiDataAgent** | endpoint: str, query: str | data + freshness | External API / cache |
| **TimeAgent** | — | current timestamp | System clock |

**Agent interface**:
```python
class BaseAgent:
    name: str
    input_schema: dict  # JSON Schema for input validation

    async def execute(self, params: dict) -> AgentResult:
        """Execute the agent's task. Returns structured result."""
        ...
```

### QA Agents (Validators)

Each implementing agent has a paired QA validator. Validators are lightweight — they check structural correctness and business rules, not semantic quality (Claude handles that).

| QA Validator | Checks |
|-------------|--------|
| **MemorySearchQA** | Results are non-empty OR explicit "no results" is returned; results belong to correct session_token; results are ordered by relevance/recency |
| **MemorySaveQA** | Content is non-empty; session_token is valid; DB write confirmed |
| **GitHubQA** | Response matches expected schema for the action type; no error responses passed as data; repo exists and is accessible |
| **ApiDataQA** | Data is present; freshness timestamp is within acceptable range (< 5 min); data matches expected schema |
| **TimeQA** | Timestamp is within 5 seconds of current time (sanity check) |

**QA interface**:
```python
class BaseQAValidator:
    async def validate(self, input_params: dict, result: AgentResult) -> QAResult:
        """Returns QAResult(passed=bool, issues=list[str])"""
        ...
```

**QA failure handling**:
1. First failure: Log issue, retry agent execution
2. Second failure: Log issue, retry with modified params if applicable
3. Third failure: Return error result to Claude with description ("I wasn't able to retrieve GitHub data — the API may be temporarily unavailable")

---

## D. Execution Model (Parallel + QA Flow)

### Parallel Execution

Claude's tool use API supports requesting multiple tool calls in a single response. The orchestrator handles these concurrently:

```python
async def execute_tool_calls(self, tool_calls: list[ToolCall]) -> list[ToolResult]:
    # Validate all inputs first (fast, synchronous)
    for call in tool_calls:
        validate_input(call)

    # Execute all agents in parallel
    tasks = [self._execute_single(call) for call in tool_calls]
    results = await asyncio.gather(*tasks, return_exceptions=True)

    # Handle exceptions as error results
    return [self._to_result(r) for r in results]

async def _execute_single(self, call: ToolCall) -> ToolResult:
    agent = self.agents[call.tool_name]
    qa = self.validators[call.tool_name]

    for attempt in range(3):
        result = await agent.execute(call.params)
        qa_result = await qa.validate(call.params, result)

        if qa_result.passed:
            self.logger.info("tool_call_success", tool=call.tool_name, attempt=attempt)
            return result

        self.logger.warn("qa_failure", tool=call.tool_name, attempt=attempt, issues=qa_result.issues)

    # All retries exhausted
    return AgentResult(error=f"Unable to complete {call.tool_name}: {qa_result.issues}")
```

### Data Flow

```
User speaks: "What are the open PRs on repo X, and did I ask about this yesterday?"
  ↓
STT: transcribes to text
  ↓
Claude LLM: analyzes, decides to call two tools:
  - query_github(action="list_prs", repo="owner/repo-x")
  - search_memory(query="repo X PRs", session_token="abc123")
  ↓
Orchestrator: validates inputs, dispatches both in parallel
  ↓
  ├─ GitHubAgent → fetches PRs → GitHubQA validates → ✓
  └─ MemorySearchAgent → FTS search → MemorySearchQA validates → ✓
  ↓
Orchestrator: aggregates results, returns to Claude
  ↓
Claude: composes spoken response using both results
  ↓
TTS: speaks response to user
```

### Pipeline Integration with Pipecat

Pipecat uses a processor-based pipeline. The orchestrator integrates as a custom LLM processor:

```python
class JarvisLLMProcessor(FrameProcessor):
    """Custom Pipecat processor that wraps Claude + Orchestrator."""

    def __init__(self, anthropic_client, orchestrator):
        self.client = anthropic_client
        self.orchestrator = orchestrator

    async def process_frame(self, frame):
        if isinstance(frame, TranscriptionFrame):
            # Send to Claude with tool definitions
            response = await self.client.messages.create(
                model="claude-sonnet-4-20250514",
                system=SYSTEM_PROMPT,
                messages=self.conversation_history,
                tools=TOOL_DEFINITIONS,
                stream=True
            )

            # Handle streaming response
            async for event in response:
                if event.type == "content_block_start" and event.content_block.type == "tool_use":
                    # Collect tool calls, execute via orchestrator
                    tool_results = await self.orchestrator.execute_tool_calls(tool_calls)
                    # Send tool results back to Claude for final response
                    ...
                elif event.type == "content_block_delta" and event.delta.type == "text_delta":
                    # Stream text to TTS immediately
                    await self.push_frame(TextFrame(event.delta.text))
```

---

## E. Step-by-Step Build Plan

### Phase 1: Foundation (Week 1)
**Goal**: End-to-end voice pipeline with Claude, deployed on Railway.

**Build order**:
1. **Project scaffolding**
   - `pyproject.toml` with dependencies: `pipecat-ai[daily,openai,anthropic]`, `asyncpg`, `httpx`
   - Directory structure:
     ```
     jarvis/
     ├── server/
     │   ├── main.py              # Entry point, Pipecat pipeline setup
     │   ├── config.py            # Environment variable loading + validation
     │   ├── pipeline.py          # Pipecat pipeline construction
     │   └── processors/
     │       └── llm.py           # JarvisLLMProcessor (Claude wrapper)
     ├── client/
     │   ├── index.html           # Single-page web client
     │   ├── app.js               # pipecat-js integration
     │   └── style.css            # Minimal styling
     ├── pyproject.toml
     ├── Dockerfile               # For Railway deployment
     └── .env.example
     ```

2. **Basic Pipecat pipeline** (`pipeline.py`)
   - DailyTransport (input/output)
   - OpenAI STT processor
   - Claude LLM processor (basic, no tools yet)
   - OpenAI TTS processor
   - Wire together: Transport → STT → LLM → TTS → Transport

3. **Web client** (`client/`)
   - HTML page with "Connect" button
   - pipecat-js to join Daily room
   - Browser mic → Daily → Pipecat server

4. **Auth gate**
   - HTTP endpoint to create Daily room + issue room token
   - Requires `APP_SECRET` header
   - Client sends secret to get room token

5. **Railway deployment**
   - Dockerfile (Python 3.12, install deps, expose port)
   - Railway project with env vars configured
   - Verify: speak → hear Claude response

### Phase 2: Voice UX (Week 2)
**Goal**: Natural conversation feel with interruption and status cues.

1. **VAD integration**
   - Add Silero VAD processor to pipeline (Pipecat built-in)
   - Configure endpointing sensitivity

2. **Barge-in**
   - Enable Pipecat's interruption handling (cancel TTS on VAD trigger)
   - Test: speak while Jarvis is responding → immediate stop

3. **Keyword fast-path**
   - Post-STT processor that checks for "quiet", "stop", "shut up"
   - If matched: cancel current response, emit confirmation tone
   - Bypass LLM for these commands

4. **Acknowledgment system**
   - Timer starts when STT endpoints (user stops speaking)
   - 500ms: emit soft processing chime
   - 2000ms: emit filler phrase ("Let me look into that…")
   - Cancelled when LLM starts producing output

5. **System prompt tuning**
   - Concise, spoken-format responses
   - Contractions, natural phrasing
   - "I don't know" over fabrication
   - Offer to elaborate, don't info-dump

6. **Latency measurement**
   - Log timestamps at each pipeline stage
   - Calculate: utterance_end → stt_complete → llm_first_token → tts_first_audio
   - Target: total <1000ms p50

### Phase 3: Orchestrator + Memory (Week 3)
**Goal**: Tool execution framework with memory as first agent.

1. **Orchestrator framework**
   - `server/orchestrator/orchestrator.py`: core dispatch + parallel execution
   - `server/orchestrator/base.py`: BaseAgent + BaseQAValidator interfaces
   - `server/orchestrator/schemas.py`: Tool call / result types

2. **Database setup**
   - PostgreSQL on Railway
   - Migration runner (simple: `server/db/migrations/001_initial.sql`, applied on startup)
   - Connection pool (asyncpg)
   - Schema: conversations, messages (with FTS index), tool_call_log

3. **Memory agents**
   - `server/agents/memory_search.py`: FTS query, recency-weighted, session-scoped
   - `server/agents/memory_save.py`: Store message/fact
   - `server/agents/qa/memory_qa.py`: Validate results (non-empty or explicit no-results, correct session)

4. **Wire into LLM processor**
   - Define Claude tools: `search_memory`, `save_memory`
   - JarvisLLMProcessor calls orchestrator on tool_use events
   - Tool results sent back to Claude for final response

5. **Conversation persistence**
   - Auto-save every user/assistant message to DB
   - Background task (don't block voice pipeline)

6. **Test**: "What did I ask about yesterday?" → accurate recall

### Phase 4: GitHub Agent (Week 3-4)
**Goal**: Voice-queryable GitHub data.

1. **GitHub agent**
   - `server/agents/github.py`: Wraps httpx calls to GitHub REST API
   - Actions: list_prs, get_pr, list_issues, search_issues, recent_merges
   - Read-only fine-grained PAT

2. **GitHub QA validator**
   - `server/agents/qa/github_qa.py`
   - Validates: response schema matches action, no API errors passed as data, repo exists

3. **URL parser**
   - Extract owner/repo from GitHub URL
   - Validate format, reject non-GitHub URLs

4. **Claude tool definition**
   - `query_github(action, repo, params)`
   - System prompt guidance for spoken-friendly formatting

5. **Test**: "What are the open PRs on facebook/react?" → accurate, spoken-friendly response

### Phase 5: API Data Agent (Week 4-5)
**Goal**: Live external data queryable by voice.

1. **API data agent**
   - `server/agents/api_data.py`: Fetches from configured API
   - 3-minute polling loop (asyncio background task)
   - In-memory cache + DB persistence for durability

2. **API data QA validator**
   - `server/agents/qa/api_data_qa.py`
   - Validates: data present, freshness within threshold, schema matches

3. **Freshness reporting**
   - Tool result includes `fetched_at` timestamp
   - Claude instructed to always report data age

4. **Error handling**
   - API down: return last cached data with warning + timestamp
   - Stale beyond 5 min: explicit staleness warning

5. **Test**: Query live data → get accurate response with freshness

### Phase 6: Hardening & Polish (Week 5-6)
**Goal**: Production-ready MVP.

1. **Rate limiting**
   - Per-session: 30 utterances/min, 60 min max session
   - Middleware in pipeline (pre-STT check)

2. **Zero-hallucination hardening**
   - System prompt: "For any factual claim about GitHub, API data, or past conversations, you MUST use a tool. Never guess."
   - Post-response check: if Claude didn't use tools for a factual claim, flag in logs

3. **Self-awareness module**
   - System prompt section defining capabilities and limitations
   - "What can you do?" → structured capability list

4. **Error recovery**
   - STT returns empty → prompt user: "I didn't catch that, could you repeat?"
   - Tool failure → Claude receives error, explains to user gracefully
   - TTS connection drop → reconnect, emit status tone
   - Daily room disconnect → client auto-reconnect with backoff

5. **Health checks**
   - `/health` endpoint: returns 200 if pipeline is running, DB is connected
   - Railway health check configured

6. **Logging & observability**
   - Structured JSON logs for every pipeline event
   - Log fields: timestamp, event_type, session_id, latency_ms, tool_name, success
   - Railway log drain to view in dashboard

7. **Web client polish**
   - Status indicator: idle / listening / processing / speaking / error
   - Scrolling transcript of conversation
   - Mobile-responsive layout
   - Connection status and reconnect UI

8. **End-to-end testing**
   - Script all 5 PRD user journeys
   - Measure latency budgets (p50, p95)
   - Verify zero hallucinations on factual queries
   - Test barge-in, memory recall, GitHub queries, API data, self-awareness

---

## F. Local Setup Command

```bash
# One-command local setup
make setup
```

**Makefile target**:
```makefile
setup:
	@echo "Setting up Jarvis development environment..."
	python -m venv .venv
	. .venv/bin/activate && pip install -e ".[dev]"
	cp .env.example .env
	@echo ""
	@echo "Setup complete. Edit .env with your API keys:"
	@echo "  ANTHROPIC_API_KEY, OPENAI_API_KEY, DAILY_API_KEY, GITHUB_TOKEN"
	@echo ""
	@echo "For local PostgreSQL, set DATABASE_URL in .env"
	@echo "Or run: make db-up (requires Docker)"

db-up:
	docker run -d --name jarvis-pg \
		-e POSTGRES_DB=jarvis \
		-e POSTGRES_PASSWORD=localdev \
		-p 5432:5432 \
		pgvector/pgvector:pg16
	@echo "DATABASE_URL=postgresql://postgres:localdev@localhost:5432/jarvis"
```

**Dependencies** (`pyproject.toml`):
```toml
[project]
name = "jarvis"
version = "0.1.0"
requires-python = ">=3.12"
dependencies = [
    "pipecat-ai[daily,openai,anthropic]",
    "asyncpg",
    "httpx",
    "python-dotenv",
]

[project.optional-dependencies]
dev = [
    "pytest",
    "pytest-asyncio",
    "pip-audit",
    "ruff",
]
```

---

## G. Local Run Command

```bash
# One-command local run
make run
```

**Makefile target**:
```makefile
run:
	. .venv/bin/activate && python -m jarvis.server.main

run-dev:
	. .venv/bin/activate && LOG_LEVEL=debug python -m jarvis.server.main

migrate:
	. .venv/bin/activate && python -m jarvis.server.db.migrate

lint:
	. .venv/bin/activate && ruff check .

audit:
	. .venv/bin/activate && pip-audit

test:
	. .venv/bin/activate && pytest
```

**Startup sequence** (`main.py`):
1. Load config from environment
2. Validate all required env vars present
3. Connect to PostgreSQL, run pending migrations
4. Initialize agents (Memory, GitHub, ApiData, Time)
5. Initialize QA validators
6. Initialize orchestrator with agents + validators
7. Start API data polling background task
8. Build Pipecat pipeline (Transport → STT → LLM+Orchestrator → TTS → Transport)
9. Start HTTP server (serves web client static files + room token endpoint + health check)
10. Log "Jarvis is ready" with config summary (no secrets)

---

## H. Key Design Decisions & Tradeoffs

| Decision | Rationale | Tradeoff |
|----------|-----------|----------|
| **Python server (not TypeScript)** | Pipecat is Python-native; fighting the framework would cost weeks | Team may prefer TS; mitigated by keeping client in JS |
| **Orchestrator pattern over direct tool calls** | Enables parallel execution, QA validation, retry logic, and clean separation of concerns | Adds ~50ms overhead per tool call; acceptable for the reliability gained |
| **Full-text search over vector search for memory** | Simpler, no embedding API dependency, sufficient for MVP conversation volumes | Less semantic; "what did I discuss about the auth problem" might miss results that vector search would catch. Upgrade path is clear: add pgvector column + embedding pipeline later |
| **Daily.co for WebRTC** | Managed STUN/TURN, Pipecat native integration, free tier sufficient | Vendor dependency; mitigated by Pipecat's transport abstraction (can swap to WebSocket transport) |
| **Monolith (single Python process)** | Simplest deployment, lowest latency (no network hops between components), sufficient for single-user MVP | Won't scale to 10+ concurrent users; when needed, split into pipeline server + agent worker processes |
| **QA validators as lightweight checks, not LLM-based** | Fast (<5ms per validation), deterministic, no additional API costs | Can't catch semantic errors (e.g., GitHub returned data for wrong repo); Claude handles semantic validation |
| **Structured logging from day 1** | Voice pipelines are hard to debug; latency issues are invisible without instrumentation | Slightly more setup in Phase 1; pays for itself immediately |
| **No ORM, raw SQL with asyncpg** | Fastest PostgreSQL driver for Python; schema is simple enough that an ORM adds overhead without value | Migrations are manual SQL files; acceptable for 4 tables |

### Assumptions
- Daily.co free tier provides sufficient room-minutes for MVP testing (100 minutes/month)
- Railway supports long-lived WebSocket connections (verify in Phase 1)
- OpenAI Whisper + TTS API combined latency is <800ms for streaming (verify in Phase 1)
- Pipecat's Anthropic processor supports Claude tool use (verify in Phase 1; custom processor ready as fallback)
- Single-user MVP — no concurrent session handling needed
- External API spec will be provided before Phase 5 (stub until then)
