# Final Engineering Review — Jarvis MVP

## Review Summary

After passing through architect, security audit, engineering, SRE, and UX reviews, the plan has evolved significantly from the original. This final review consolidates all improvements, resolves remaining conflicts between review stages, and produces the definitive build plan.

### Key Changes Through the Chain

| Stage | Major Change | Impact |
|-------|-------------|--------|
| **Architect** | Corrected Pipecat architecture: Python server + JS client (not TypeScript-only) | Prevented a critical week-1 blocker |
| **Architect** | Replaced pgvector with PostgreSQL full-text search for memory | Reduced complexity, removed OpenAI embeddings dependency |
| **Audit** | Added auth gate, rate limiting, tool input validation, audit logging | Security baseline for pilot customers |
| **Engineering** | Added orchestrator + agent + QA validator pattern | Clean separation of concerns, parallel tool execution, retry logic |
| **SRE** | Added circuit breakers, graceful shutdown, Railway MCP deployment plan | Production resilience for a voice-critical system |
| **UX** | Added first-run experience, push-to-talk default, live STT display, error messages, interaction commands | Transformed from a tech demo to a usable product |

### Conflicts Resolved

1. **Architect said "vanilla HTML/JS, no build step" vs UX defined a complex client with multiple states**: Resolved — the UX design is achievable with vanilla JS. State machine, transcript, and push-to-talk button don't require a framework. Keep it vanilla.

2. **SRE recommended external uptime monitoring (UptimeRobot) vs MVP simplicity**: Resolved — UptimeRobot free tier is zero-effort. Add it in M0 when the health endpoint is deployed.

3. **Engineering defined Phase 3 (Orchestrator + Memory) as a single phase vs UX wants return-user greeting in M2**: Resolved — the greeting is a system prompt addition + localStorage session token check. It rides on the memory milestone naturally.

4. **Multiple definitions of "what the web client looks like"**: Resolved — the UX review's client design is definitive. It supersedes earlier sketches.

---

## Definitive Architecture

### Stack

| Layer | Technology |
|-------|-----------|
| **Server** | Python 3.12+ (asyncio) |
| **Voice Pipeline** | pipecat-ai (DailyTransport → OpenAI STT → Claude LLM → OpenAI TTS) |
| **WebRTC** | Daily.co (free tier) |
| **LLM** | Claude via Anthropic API (tool use for all data access) |
| **STT** | OpenAI Whisper API (streaming) |
| **TTS** | OpenAI TTS API (streaming, `alloy` voice, `tts-1` model) |
| **Database** | PostgreSQL (Railway addon, full-text search) |
| **Web Client** | Vanilla HTML/CSS/JS + pipecat-js |
| **Hosting** | Railway |

### Project Structure

```
jarvis/
├── server/
│   ├── __init__.py
│   ├── main.py                    # Entry point: config, DB, pipeline, HTTP server
│   ├── config.py                  # Env var loading + validation
│   ├── pipeline.py                # Pipecat pipeline construction
│   ├── processors/
│   │   ├── __init__.py
│   │   ├── llm.py                 # JarvisLLMProcessor (Claude + orchestrator)
│   │   ├── interrupt.py           # Keyword detection (quiet/stop/wait/continue)
│   │   └── acknowledgment.py      # Timed audio cues (500ms/2s/5s/10s)
│   ├── orchestrator/
│   │   ├── __init__.py
│   │   ├── orchestrator.py        # Tool dispatch, parallel execution, QA loop
│   │   ├── base.py                # BaseAgent, BaseQAValidator interfaces
│   │   └── circuit_breaker.py     # Circuit breaker for external APIs
│   ├── agents/
│   │   ├── __init__.py
│   │   ├── memory_search.py       # FTS query, session-scoped
│   │   ├── memory_save.py         # Store messages/facts
│   │   ├── github.py              # GitHub REST API client
│   │   ├── api_data.py            # External API fetcher + cache
│   │   ├── time.py                # Current timestamp
│   │   └── qa/
│   │       ├── __init__.py
│   │       ├── memory_qa.py
│   │       ├── github_qa.py
│   │       └── api_data_qa.py
│   ├── db/
│   │   ├── __init__.py
│   │   ├── pool.py                # asyncpg connection pool
│   │   └── migrations/
│   │       └── 001_initial.sql
│   ├── auth.py                    # Shared secret auth gate
│   ├── health.py                  # /health endpoint
│   └── logging.py                 # Structured JSON logger
├── client/
│   ├── index.html                 # Single-page web client
│   ├── app.js                     # pipecat-js, state machine, push-to-talk, transcript
│   └── style.css                  # Minimal responsive styling
├── prompts/
│   └── system.md                  # Claude system prompt (voice persona, tools, guardrails)
├── Makefile                       # setup, run, migrate, lint, audit, test
├── Dockerfile                     # Python 3.12, install deps, expose port
├── pyproject.toml                 # Dependencies
├── .env.example                   # Template with all required vars
└── .gitignore
```

### Database Schema (Final)

```sql
-- 001_initial.sql

CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

CREATE TABLE conversations (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    session_token TEXT NOT NULL,
    started_at TIMESTAMPTZ DEFAULT NOW(),
    ended_at TIMESTAMPTZ
);
CREATE INDEX idx_conversations_session ON conversations(session_token);

CREATE TABLE messages (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    conversation_id UUID REFERENCES conversations(id) ON DELETE CASCADE,
    role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    content TEXT NOT NULL,
    created_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX idx_messages_fts ON messages USING gin(to_tsvector('english', content));
CREATE INDEX idx_messages_conversation ON messages(conversation_id);
CREATE INDEX idx_messages_created ON messages(created_at DESC);

CREATE TABLE tool_call_log (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    conversation_id UUID REFERENCES conversations(id) ON DELETE CASCADE,
    tool_name TEXT NOT NULL,
    input_params JSONB NOT NULL,
    output_summary TEXT,
    success BOOLEAN NOT NULL DEFAULT true,
    error_message TEXT,
    latency_ms INTEGER,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE api_data_cache (
    id TEXT PRIMARY KEY,
    data JSONB NOT NULL,
    fetched_at TIMESTAMPTZ DEFAULT NOW()
);
```

### Claude System Prompt (Final)

```markdown
You are Jarvis, a voice assistant for frontline workers. You are professional, direct, and approachable — like a competent colleague who respects the user's time.

## Voice Style
- Lead with the answer, then context
- Use contractions ("I'll", "can't", "here's")
- Keep responses under 30 seconds unless asked for more
- Summarize data for the ear — never read raw JSON or tables
- Use brief confirmations: "Got it", "On it", "Here's what I found"

## Rules
1. For ANY factual claim about GitHub repos, API data, or past conversations, you MUST use a tool. Never guess or infer.
2. If you don't have information, say so honestly and suggest what you CAN do: "I don't have data on that. I can check GitHub repos, pull API data, or look through our past conversations — would any of those help?"
3. Never apologize excessively. "I can't do that" is fine. "I'm so sorry, I'm unable to help with that" is not.
4. After giving data, offer a next step: "Want details on any of these?" or "Should I check anything else?"
5. When reporting API data, always state freshness: "As of 2 minutes ago..."

## Tools Available
- search_memory: Search past conversations by topic. Use when user references something we discussed before.
- save_memory: Store an important fact for later recall. Use when user says "remember this" or similar.
- query_github: Query a GitHub repository for PRs, issues, comments, merges. Use when user asks about a repo.
- query_api_data: Get latest data from the configured API. Use when user asks about operational data.
- get_current_time: Get the current timestamp.

## Self-Awareness
When asked "What can you do?", respond naturally:
"I can help you with a few things: I can look up GitHub repos — open PRs, issues, recent merges. I can pull live data from your API. And I remember our past conversations, so you can ask me about things we discussed before. I can't browse the web, send messages, or make changes to repos. What would you like to know?"
```

### Environment Variables (Final)

```bash
# Required
ANTHROPIC_API_KEY=       # Claude LLM
OPENAI_API_KEY=          # Whisper STT + TTS
DAILY_API_KEY=           # WebRTC transport
GITHUB_TOKEN=            # Read-only fine-grained PAT
APP_SECRET=              # Auth gate shared secret
DATABASE_URL=            # PostgreSQL (Railway provides)

# External API (required for M4)
API_BASE_URL=
API_AUTH_TOKEN=

# Optional
PORT=8080                # Railway injects this
LOG_LEVEL=info           # debug | info | warn | error
TTS_VOICE=alloy          # OpenAI TTS voice
```

---

## Definitive Build Plan

### Phase 0: Foundation (Week 1)
**Goal**: Speak to Claude through a browser and hear a response, deployed on Railway.

| Task | Details |
|------|---------|
| Project scaffolding | `pyproject.toml`, directory structure, `Dockerfile`, `Makefile`, `.env.example` |
| Config module | `config.py`: load + validate all required env vars on startup, fail fast if missing |
| Basic Pipecat pipeline | `pipeline.py`: DailyTransport → OpenAI STT → Claude LLM (no tools) → OpenAI TTS → DailyTransport |
| Web client v1 | `index.html` + `app.js`: connect to Daily room, push-to-talk button, audio playback |
| Auth gate | `auth.py`: HTTP endpoint for room token creation, requires `APP_SECRET` header |
| Health endpoint | `health.py`: GET `/health` → 200 if process running |
| Railway deployment | Create project, set env vars, deploy, verify voice works end-to-end |
| Uptime monitor | UptimeRobot free tier pinging `/health` every 60s |
| Latency baseline | Log timestamps at each pipeline stage, measure p50 utterance-to-audio |

**Exit criteria**: Authenticated voice conversation with Claude in browser, deployed on Railway, latency measured.

### Phase 1: Voice UX (Week 2)
**Goal**: Natural conversation feel — no dead air, interruptible, progressive feedback.

| Task | Details |
|------|---------|
| VAD + endpointing | Silero VAD via Pipecat for speech detection and endpointing |
| Barge-in | Cancel TTS on user speech detection |
| Keyword commands | `interrupt.py`: "quiet/stop" → cancel, "wait" → pause, "continue" → resume, "say that again" → replay |
| Progressive acknowledgment | `acknowledgment.py`: 500ms chime → 2s filler → 5s "still working" → 10s "want me to keep trying?" |
| Live STT display | Send STT partial transcripts to client via data channel; show as gray italic text |
| Visual state machine | Client states: idle → listening → processing → speaking → error → disconnected |
| System prompt | `prompts/system.md`: Jarvis persona, voice style, rules (no tools wired yet) |
| First-run introduction | On first connection (no session token): Jarvis introduces itself + suggested questions |
| Human error messages | Map all backend errors to spoken + visual messages (see UX error table) |
| Structured logging | `logging.py`: JSON logs for every pipeline event with session_id, latency_ms |
| Rate limiter | Per-session: 30 utterances/min, 60 min max |

**Exit criteria**: Natural voice conversation, <1s perceived latency, barge-in works, no dead air, errors handled gracefully.

### Phase 2: Memory (Week 3)
**Goal**: Persistent conversation memory with cross-session recall.

| Task | Details |
|------|---------|
| PostgreSQL setup | Provision on Railway, configure connection pool (min=2, max=10), run migrations |
| Message persistence | Auto-save every user/assistant message to DB (background, non-blocking) |
| search_memory agent | `memory_search.py`: FTS query + recency weighting, session-scoped |
| search_memory QA | Validate: results correct session, ordered by relevance, explicit "no results" if empty |
| save_memory agent | `memory_save.py`: explicit fact storage on user request |
| save_memory QA | Validate: non-empty content, correct session, DB write confirmed |
| Orchestrator | `orchestrator.py`: tool dispatch, parallel execution, QA loop (3 attempts), audit logging |
| Circuit breakers | `circuit_breaker.py`: wrap all external API calls |
| Wire tools into Claude | Define tools, connect orchestrator to JarvisLLMProcessor |
| tool_call_log | Log all tool invocations to DB |
| Session persistence | localStorage session token; return-user greeting ("Welcome back, we were discussing...") |
| Transcript persistence | Session storage for conversation history; reload on refresh |
| "Forget that" command | Delete last exchange from memory on user request |

**Exit criteria**: "What did I ask yesterday?" returns accurate results. Session persists across reloads. Tool calls logged.

### Phase 3: GitHub Integration (Week 3-4)
**Goal**: Query any public GitHub repo by voice.

| Task | Details |
|------|---------|
| GitHub agent | `github.py`: httpx client, actions: list_prs, get_pr, list_issues, search_issues, recent_merges |
| Input validation | Validate GitHub URL format, reject non-GitHub URLs, validate owner/repo |
| GitHub QA | Validate: response matches action schema, no API errors as data, repo accessible |
| Claude tool definition | `query_github(action, repo, params)` |
| Spoken formatting | System prompt guidance for PR/issue summaries optimized for speech |
| Error handling | Rate limit → "GitHub is throttling, I'll try in a moment"; private repo → "I can't access that repo" |

**Exit criteria**: "What are the open PRs on facebook/react?" → accurate, spoken-friendly answer.

### Phase 4: API Data (Week 4-5)
**Goal**: Live external API data queryable by voice.

| Task | Details |
|------|---------|
| API fetcher | `api_data.py`: fetch specific API (hardcoded to spec), 3-min polling background task |
| Cache | In-memory + DB row, with `fetched_at` timestamp |
| Polling resilience | Exponential backoff on failures, sustained failure logging |
| API data QA | Validate: data present, freshness < 5min, expected schema |
| Claude tool | `query_api_data(endpoint, query)` with freshness in result |
| Stale data handling | > 5min: warn user; API down: offer last cached data with timestamp |

**Exit criteria**: Voice query returns fresh API data with staleness reporting. Graceful degradation when API is down.

### Phase 5: Hardening (Week 5-6)
**Goal**: Production-ready for pilot users.

| Task | Details |
|------|---------|
| Zero-hallucination enforcement | System prompt + post-response audit (log when Claude makes claims without tool calls) |
| Self-awareness | "What can you do?" response per system prompt |
| Text input | Add text field to web client; route typed messages through same LLM pipeline (skip STT) |
| Graceful shutdown | Signal handler: stop new rooms, drain active pipeline (10s timeout), close DB pool |
| Daily room cleanup | Cleanup background task: delete rooms older than 2 hours |
| Connection pool tuning | Verify pool limits, add connection timeout |
| Mobile responsiveness | CSS media queries for mobile browser viewport |
| Transcript search | Ctrl+F works natively; add timestamps to each message |
| Dependency audit | `pip-audit` run, pin all dependencies |
| API key docs | Document rotation procedure for each key in `planning/runbooks/` |
| Spend alerts | Configure on Anthropic and OpenAI dashboards |
| End-to-end test | All 5 PRD user journeys manually tested and verified |
| Performance budget | Enforce: p50 <800ms (no tools), p50 <1300ms (with tools), p95 <2500ms |

**Exit criteria**: All PRD journeys work. Zero hallucinations on factual queries. Authenticated, rate-limited, audited, logged, and documented. Ready for pilot users.

---

## SLOs (Inherited from SRE)

| SLO | Target |
|-----|--------|
| Availability | 95% (allows deploys + brief outages) |
| Voice latency (no tools) | p50 < 800ms, p95 < 1500ms |
| Voice latency (with tools) | p50 < 1300ms, p95 < 2500ms |
| Factual accuracy | 0 hallucinations on tool-grounded queries |
| Interruption latency | < 200ms |

---

## Risk Register (Final)

| Risk | Severity | Mitigation | Owner |
|------|----------|-----------|-------|
| Railway doesn't support long-lived WebSocket/WebRTC | High | Test in Phase 0 day 1; fallback to self-hosted or Fly.io | Eng |
| OpenAI STT+TTS combined latency >800ms | High | Measure in Phase 0; fallback to Deepgram (STT) + ElevenLabs (TTS) | Eng |
| Pipecat Anthropic processor doesn't support tool use | Medium | Custom LLM processor wrapping Anthropic SDK; Pipecat examples show this pattern | Eng |
| Daily.co free tier insufficient for pilot | Low | Upgrade to paid ($0.004/min); budget ~$50/month for pilot | PM |
| External API spec not available for Phase 4 | Medium | Stub with mock API; build real integration when spec arrives | PM/Eng |
| Single process can't handle concurrent pilot users | Medium | Acceptable for MVP (1-3 users); horizontal scaling via Railway service replicas post-MVP | Eng |

---

## What the Final Plan Is For

This document is the **definitive implementation specification** for the Jarvis MVP. It incorporates architectural review, security hardening, engineering design (orchestrator + agents), SRE resilience patterns, and UX optimization.

An engineering team should be able to take this document, the project structure, and the database schema, and begin building Phase 0 immediately. Each phase has clear exit criteria. The system prompt, error messages, and interaction commands are specified — not left to implementation-time decisions.

The `projects/jarvis/` folder contains the full decision trail from PRD → refined PRD → implementation plan → architect → audit → engineering → SRE → UX → this final check.
