# Architect Review — Jarvis MVP

## 1. Executive Summary

**Overall assessment**: The plan is solid for an MVP — clear milestones, well-scoped features, and sensible technology choices. However, there are several areas of unnecessary complexity and one critical risk around Pipecat's JS SDK maturity that needs resolution before writing a line of code.

**Top 3 risks**:
1. **Pipecat JS/TS SDK maturity**: Pipecat is Python-native. The JS SDK is experimental and may not support all needed features (WebRTC transport, barge-in, OpenAI STT/TTS processors). If it doesn't work, the entire voice pipeline needs to be rewritten in Python, invalidating the TypeScript-only decision.
2. **WebRTC on Railway**: Railway supports WebSockets but WebRTC requires STUN/TURN infrastructure and UDP connectivity. This may not work on Railway's proxy layer. Needs validation in week 1.
3. **Voice latency stacking**: OpenAI Whisper API + Claude API + OpenAI TTS API = three sequential network round-trips. Meeting <1s perceived latency with three hosted APIs is aggressive.

**Top 3 simplifications**:
1. **Use Python for the Pipecat server, TypeScript only for the web client** — Pipecat's Python SDK is mature, battle-tested, and has native processors for all chosen services. Don't fight the framework.
2. **Drop pgvector for MVP; use simple keyword + timestamp-based memory search** — Semantic vector search is overkill for "what did I ask yesterday." Full-text search with recency weighting is simpler, cheaper, and sufficient for MVP.
3. **Use Daily as the WebRTC transport** — Pipecat has first-class Daily.co integration for WebRTC. Avoid rolling your own STUN/TURN. Daily has a free tier sufficient for MVP.

---

## 2. High-Level Architectural Critique

### What is overbuilt

- **pgvector semantic search for memory**: MVP conversations will be low-volume. PostgreSQL full-text search (`tsvector`) + recency sorting is sufficient. Vector embeddings add a dependency on OpenAI embeddings API, increase storage costs, and add latency to every memory operation. Add vector search when you have thousands of conversations and keyword search fails.

- **Memory summaries table**: Generating post-conversation summaries is a nice-to-have, not an MVP requirement. The PRD asks for recalling prior Q&A, not summarized insights. Store raw messages, search them. Add summaries later.

- **Configurable API connector with polling cache**: For MVP, hardcode the API integration. You have one API. A "configurable connector" is abstraction for a future that may never arrive. Poll it, cache the response in-memory or a simple DB row, done.

### What is under-specified or risky

- **Pipecat JS SDK**: The plan assumes Pipecat works in TypeScript. Pipecat's core is Python. The JS SDK (pipecat-js) is a client-side library for connecting to a Pipecat Python server, not a server-side pipeline framework. **This is a fundamental misunderstanding** — you cannot run the Pipecat pipeline in Node.js. The server must be Python.

- **No audio processing details**: No mention of audio format, sample rate, chunking strategy, or how browser MediaStream is connected to the transport. These details matter for latency.

- **No error recovery in voice pipeline**: What happens when STT returns empty? When Claude tool call fails mid-stream? When TTS connection drops? Voice pipelines need graceful degradation — the user is listening.

- **No rate limiting or cost controls**: Claude + OpenAI STT + OpenAI TTS + OpenAI Embeddings = 4 paid APIs running on every utterance. A stuck loop or misbehaving client could burn through API credits fast. Need basic request throttling.

### Key tradeoff mistakes

- **TypeScript-only for a Python-native framework**: Pipecat's value is its Python pipeline — processors, transports, and integrations. Trying to use it from TypeScript means either (a) using the thin JS client and writing all pipeline logic yourself, or (b) fighting the framework. The correct tradeoff: Python server (Pipecat), TypeScript client (web app).

- **OpenAI for both STT and TTS**: While single-vendor simplifies auth, OpenAI's Whisper API has higher latency than Deepgram for streaming use cases. The plan identified this risk but chose convenience over latency. For a product where sub-second latency is the #1 UX requirement, this is the wrong tradeoff. **However**, respecting the user's decision — mitigate by measuring latency in M1 and having Deepgram as a documented fallback.

---

## 3. Detailed Critique (Section-by-Section)

### Section: Architecture Overview — Stack Table

**Original**: "Language / Runtime: TypeScript (Node.js) — Rich real-time ecosystem, fast iteration, single language across stack"

**Issue**: Pipecat is a Python framework. The JS SDK (`pipecat-js`) is a browser client library, not a server-side pipeline runtime. You cannot build the voice pipeline in Node.js using Pipecat.

**Impact**: Critical — the entire voice pipeline architecture is based on a false assumption. If discovered in week 2, it means rewriting the server.

**Recommendation**: Split the stack: Python (FastAPI or plain asyncio) for the Pipecat voice server, TypeScript for the web client. This is a standard pattern — Pipecat's own examples use this architecture.

---

### Section: Voice Pipeline (Pipecat)

**Original**: "Set up TypeScript project with Pipecat JS SDK"

**Issue**: Same as above. Pipecat JS SDK is the client-side WebRTC connector, not the server framework.

**Impact**: M1 will fail on day 1 if this isn't corrected.

**Recommendation**:
- Server: Python with `pipecat-ai` package. Use `DailyTransport` for WebRTC.
- Client: TypeScript/JS using `pipecat-js` (Daily's client SDK) to connect to the Pipecat server.
- This is Pipecat's intended architecture and has working examples.

---

### Section: Memory System — pgvector

**Original**: Full pgvector schema with embeddings on every message, separate memory_summaries table, OpenAI embeddings API integration.

**Issue**: Over-engineered for MVP scale. Adds complexity (embedding pipeline, vector index tuning, additional API costs) for a problem that doesn't yet exist at scale.

**Impact**: Slows M2 by 2-3 days; adds ongoing API cost; introduces another failure point (embedding API down = memory broken).

**Recommendation**:
```sql
CREATE TABLE conversations (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  started_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE messages (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  conversation_id UUID REFERENCES conversations(id),
  role TEXT NOT NULL,
  content TEXT NOT NULL,
  created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_messages_content_search ON messages USING gin(to_tsvector('english', content));
```
Search with: `SELECT * FROM messages WHERE to_tsvector('english', content) @@ plainto_tsquery('english', $query) ORDER BY created_at DESC LIMIT 10;`

Add vector search in a future iteration when this stops being sufficient.

---

### Section: Web Client

**Original**: "Single-page app (vanilla HTML/CSS/JS or lightweight framework like Preact)"

**Issue**: No issue — this is appropriately scoped.

**Recommendation**: Use vanilla HTML/JS for MVP. No build step, no bundler, no framework. Serve static files from the Python server. Add a framework only when the UI outgrows a single file.

---

### Section: API Data Integration

**Original**: "Configurable API connector (base URL, endpoints, auth from env vars)" with polling cache in PostgreSQL.

**Issue**: Over-abstracted. For MVP, you have one API with a known spec. A "configurable connector" is YAGNI.

**Impact**: Adds design and implementation time for flexibility you don't need yet.

**Recommendation**: Write a single module that fetches the specific API, caches the response in-memory (or a single DB row), and exposes a function. When you add a second API, then abstract.

---

### Section: Environment Variables

**Original**: Lists OpenAI, Anthropic, GitHub, database, and API config vars.

**Issue**: Missing `DAILY_API_KEY` for the WebRTC transport (Daily.co). Also missing any error reporting / observability config.

**Recommendation**: Add:
```
DAILY_API_KEY=        # WebRTC transport
LOG_LEVEL=info        # Observability
```

---

### Section: Risk Assessment

**Original**: "Pipecat JS SDK maturity — High — Evaluate early in M1; fallback to Python Pipecat server with TS web client if JS SDK insufficient"

**Issue**: This shouldn't be a "fallback" — it should be the primary plan. The JS SDK is not a server framework.

**Recommendation**: Make Python server the plan, not the fallback. Remove this risk entirely.

---

### Section: Milestones

**Original**: 6-week timeline, M1-M5.

**Issue**: M1 is overloaded — it includes project setup, Pipecat pipeline, web client, streaming, VAD, barge-in, keyword detection, acknowledgment cues, AND Railway deployment. That's too much for week 1-2.

**Recommendation**: Split M1:
- **M0 (Week 1)**: Project scaffolding, Pipecat "hello world" (mic → STT → Claude → TTS → speaker), deploy to Railway. Prove the pipeline works.
- **M1 (Week 2)**: Add barge-in, interruption handling, acknowledgment cues, polish voice loop latency.

---

## 4. Revised Implementation Plan

### Stack (Revised)

| Layer | Technology | Notes |
|-------|-----------|-------|
| **Server** | Python 3.12+ (asyncio) | Pipecat voice pipeline server |
| **Voice Framework** | pipecat-ai | Pipeline orchestration, processors, transport |
| **WebRTC Transport** | Daily.co (via Pipecat DailyTransport) | Free tier for MVP; managed STUN/TURN |
| **LLM** | Claude (Anthropic API) | Via Pipecat's Anthropic processor |
| **STT** | OpenAI Whisper API | Via Pipecat's OpenAI STT processor |
| **TTS** | OpenAI TTS API | Via Pipecat's OpenAI TTS processor |
| **Web Client** | Vanilla HTML/JS + pipecat-js | Static files, browser mic API, Daily WebRTC client |
| **Database** | PostgreSQL (Railway addon) | Full-text search for memory, raw message storage |
| **Hosting** | Railway | Python server + PostgreSQL + static file serving |

### System Diagram (Revised)

```
┌──────────────────┐       Daily WebRTC       ┌────────────────────────────────┐
│  Browser Client   │◄───────────────────────►│    Pipecat Server (Python)      │
│  (HTML/JS)        │                          │                                │
│  - pipecat-js     │                          │  Pipeline:                     │
│  - Mic capture    │                          │  DailyTransport                │
│  - Audio playback │                          │    → OpenAI STT Processor      │
│  - Status UI      │                          │    → Claude LLM Processor      │
│                   │                          │      (with tools)              │
│                   │                          │    → OpenAI TTS Processor      │
│                   │                          │    → DailyTransport            │
└──────────────────┘                          │                                │
                                               │  Tools:                        │
                                               │  - memory (PG full-text)       │
                                               │  - github (Octokit/PyGithub)   │
                                               │  - api_data (simple fetcher)   │
                                               └──────────────┬─────────────────┘
                                                              │
                                                   ┌──────────┴──────────┐
                                                   │  PostgreSQL          │
                                                   │  (Railway addon)     │
                                                   │  - conversations     │
                                                   │  - messages (FTS)    │
                                                   │  - api_data_cache    │
                                                   └─────────────────────┘
```

### Milestones (Revised)

#### M0: Pipeline Proof-of-Life (Week 1)
- [ ] Python project setup (pyproject.toml, dependencies: pipecat-ai, anthropic, openai)
- [ ] Pipecat pipeline: DailyTransport → OpenAI Whisper STT → Claude LLM → OpenAI TTS → DailyTransport
- [ ] Minimal web client: HTML page with pipecat-js connecting to Daily room
- [ ] Prove end-to-end: speak → hear Claude's response
- [ ] Deploy to Railway (Python server + static client serving)
- [ ] Measure baseline latency (utterance end → first audio response)

**Exit criteria**: Can speak to Claude through the browser and hear a response. Deployed on Railway.

#### M1: Voice UX Polish (Week 2)
- [ ] Enable VAD-based endpointing (Pipecat's Silero VAD)
- [ ] Implement barge-in (cancel TTS on user speech)
- [ ] Add "Quiet/Stop" keyword detection (fast-path regex on STT output, bypass LLM)
- [ ] Add acknowledgment audio cues: processing chime at 500ms, filler phrases at 2s
- [ ] Tune Claude system prompt for spoken-format responses (concise, natural, contractions)
- [ ] Optimize latency: measure and reduce each pipeline stage

**Exit criteria**: Natural conversation with <1s perceived latency, working barge-in, no dead air.

#### M2: Conversation Memory (Week 3)
- [ ] Provision PostgreSQL on Railway
- [ ] Create schema: conversations, messages tables with full-text search index
- [ ] Store every user/assistant message with timestamp
- [ ] Build `search_memory` Claude tool: full-text search + recency weighting
- [ ] Build `save_memory` Claude tool: explicit fact storage
- [ ] Wire tools into Claude's tool use configuration
- [ ] Test cross-session recall: "What did I ask about yesterday?"

**Exit criteria**: Accurate recall of prior conversations by topic and time reference.

#### M3: GitHub Integration (Week 3-4)
- [ ] Implement GitHub API client (PyGithub or httpx + GitHub REST API)
- [ ] Build `query_github` tool: list PRs, PR details, list issues, search issues, recent merges
- [ ] GitHub URL parsing and validation
- [ ] Claude system prompt tuning for spoken-friendly GitHub data
- [ ] Test with real public repositories

**Exit criteria**: Accurate voice queries about any public GitHub repo's PRs, issues, and merges.

#### M4: API Data Integration (Week 4-5)
- [ ] Build simple API fetcher module (hardcoded to specific API spec)
- [ ] 3-minute polling with in-memory + DB cache
- [ ] Build `query_api_data` tool with freshness reporting
- [ ] Handle API-down and stale-data edge cases with honest messaging

**Exit criteria**: Voice queries return fresh API data with accurate staleness reporting.

#### M5: Guardrails & Polish (Week 5-6)
- [ ] Harden zero-hallucination system prompt (tool-use-only for factual queries)
- [ ] Self-awareness responses ("What can you do?")
- [ ] Error recovery: STT empty → prompt retry, tool failure → inform user, TTS drop → reconnect
- [ ] Basic rate limiting / cost controls (max requests per minute per session)
- [ ] Polish web client: status indicators, transcript view, mobile responsive
- [ ] Add basic logging (structured JSON logs) and error reporting
- [ ] End-to-end test all 5 user journeys from PRD
- [ ] Performance budget enforcement: p50 <800ms, p95 <1.5s first audio

**Exit criteria**: All PRD user journeys work reliably. Zero hallucinations on factual queries. Production-ready for pilot users.

### Environment Variables (Revised)

```
# Anthropic
ANTHROPIC_API_KEY=

# OpenAI (STT, TTS)
OPENAI_API_KEY=

# Daily.co (WebRTC transport)
DAILY_API_KEY=

# GitHub
GITHUB_TOKEN=

# External API
API_BASE_URL=
API_AUTH_TOKEN=

# Database
DATABASE_URL=  # Railway provides

# Server
PORT=8080
LOG_LEVEL=info
```

### Key Architectural Decisions (Revised)

1. **Python server, JS client**: Pipecat is Python-native. Don't fight the framework. The web client is thin (HTML + pipecat-js) and doesn't need a Node.js backend.
2. **Daily.co for WebRTC**: Pipecat has first-class Daily integration. Daily handles STUN/TURN, room management, and client SDKs. Free tier is sufficient for MVP.
3. **Full-text search over vector search**: PostgreSQL `tsvector` for memory retrieval. Simpler, no embedding API dependency, sufficient for MVP conversation volumes. Upgrade to pgvector when needed.
4. **No abstractions for single-use integrations**: One GitHub client, one API fetcher. No "connector framework." Abstract when the second use case arrives.
5. **Monolith**: Single Python process handles Pipecat pipeline, tool execution, DB access, and static file serving. No microservices.

---

## 5. Open Questions & Risks

| # | Question / Risk | Severity | Action |
|---|----------------|----------|--------|
| 1 | Does Railway support long-lived WebSocket connections required by Daily/Pipecat? | High | Test in M0 before building anything else |
| 2 | What is the actual API spec for the external data source? | Medium | Need spec to implement M4; can stub until then |
| 3 | What OpenAI TTS voice/model should be used? | Low | Default to `alloy` voice, `tts-1` model (lowest latency); user can pick later |
| 4 | Single-user for MVP — but is there a user identifier for memory isolation? | Medium | Use a hardcoded user ID or session-based ID for now; add auth post-MVP |
| 5 | Pipecat's Anthropic processor: does it support Claude's tool use natively? | Medium | Verify in M0; may need custom LLM processor that wraps Anthropic SDK |
| 6 | Daily.co free tier limits (room duration, participants) — sufficient for pilot? | Low | Check Daily pricing; likely fine for single-user MVP testing |
