# Security & Compliance Audit — Jarvis MVP

## 1. Brief Context & Framework Selection

**System type**: Real-time AI voice assistant processing spoken conversation, connecting to external APIs (GitHub, Anthropic, OpenAI, custom enterprise API), with persistent conversation storage. Deployed on Railway (cloud PaaS).

**Risk profile**: Medium-High. Processes user voice data (biometric-adjacent), stores conversation history (potentially sensitive operational data from industrial environments), and connects to enterprise data APIs.

**Relevant frameworks**:
- **SOC 2 Type I** (Trust Services Criteria): Relevant because enterprise customers (Delta, Nucor, DoD) will require it before production deployment. Not needed for MVP but architecture should not create blockers.
- **GDPR basics**: If any EU-based workers use the system, conversation data is personal data. Design for data deletion capability from day one.
- **OWASP Top 10**: Standard web application security baseline.
- **NIST AI RMF (lightweight)**: AI system processing voice + generating responses in safety-critical environments. Relevant for hallucination guardrails and audit trails.

Not applying: HIPAA (no health data), PCI-DSS (no payment data), FedRAMP (too early, though DoD connection means this will come later).

---

## 2. Key Risks & Fixes

### Critical

| Risk | Description | Fix |
|------|------------|-----|
| **Voice data stored unencrypted** | Conversation transcripts contain spoken words from industrial environments — potentially safety-sensitive, proprietary, or personally identifiable. Stored in plaintext in PostgreSQL. | Enable PostgreSQL TLS in transit (Railway provides this). Add a `is_sensitive` flag to messages. Document data retention policy. Encrypt at-rest via Railway's managed encryption. |
| **No authentication on web client** | Anyone with the URL can connect and use the system, incurring API costs and accessing conversation history. | Add at minimum a shared secret / API key for MVP. Pre-shared token in URL param or basic auth. Plan for proper auth (OAuth/SSO) post-MVP. |
| **API keys in environment variables with no rotation plan** | 4+ API keys (Anthropic, OpenAI, Daily, GitHub) stored as env vars. If any leaks, no rotation mechanism. | Use Railway's secret management (env vars are encrypted at rest). Document rotation procedure for each key. Set up API key usage alerts where providers support it (OpenAI, Anthropic both do). |

### High

| Risk | Description | Fix |
|------|------------|-----|
| **No rate limiting** | Voice pipeline triggers multiple paid API calls per utterance. A runaway client or abuse could exhaust API budgets in minutes. | Implement per-session rate limiting: max 30 utterances/minute, max 60 minutes continuous session. Add OpenAI/Anthropic spend alerts. |
| **No input validation on voice-to-tool pipeline** | Claude receives STT transcription and invokes tools (GitHub queries, API data). If STT produces malformed output or adversarial input, tools may receive unsafe parameters. | Validate all tool inputs before execution. GitHub: validate repo URL format. API: whitelist allowed endpoints. Memory: sanitize search queries. Never pass raw STT output directly to SQL or HTTP requests. |
| **Conversation history accessible without user isolation** | MVP is single-user but schema has no access control. If a second user connects, they share memory. | Add `session_token` or `user_id` to all queries. Even for single-user MVP, scope all DB queries to the session. This prevents data leakage if you add users later. |
| **No audit trail for AI actions** | Claude invokes tools (GitHub queries, API calls) with no logging of what was requested, what was returned, or what was said. In industrial environments, audit trails matter. | Log all tool invocations: tool name, input params, output summary, timestamp. Store in a `tool_calls` table or structured log. |

### Medium

| Risk | Description | Fix |
|------|------------|-----|
| **No TLS pinning or origin validation on WebRTC** | Daily.co handles transport security, but the application doesn't validate client origin. | Configure CORS on the Python server. Use Daily room tokens (not open rooms) to restrict access. |
| **GitHub token scope too broad** | A personal access token with broad permissions could be exploited if leaked. | Use fine-grained GitHub PAT with read-only access to repos, PRs, issues. No write permissions for MVP. |
| **No data retention or deletion capability** | Conversations stored indefinitely. No way for user to request deletion. | Add a `/clear-history` endpoint. Implement 90-day auto-purge or configurable retention. Document in privacy notice. |
| **LLM prompt injection via STT** | User could speak adversarial prompts that manipulate Claude's system prompt or tool use. | Use Claude's system prompt + user message separation properly. Never inject STT output into system prompts. Use tool input validation as defense-in-depth. Monitor for anomalous tool call patterns. |

---

## 3. Rewritten Implementation Plan (with Security Hardening)

### Stack

| Layer | Technology | Security Notes |
|-------|-----------|---------------|
| **Server** | Python 3.12+ (asyncio) | Pin dependencies, use `pip-audit` for vulnerability scanning |
| **Voice Framework** | pipecat-ai | Use latest stable version; review changelog for security patches |
| **WebRTC Transport** | Daily.co (Pipecat DailyTransport) | Room tokens (not open rooms), CORS configured |
| **LLM** | Claude (Anthropic API) | API key in Railway secrets, spend alerts enabled |
| **STT** | OpenAI Whisper API | API key in Railway secrets, spend alerts enabled |
| **TTS** | OpenAI TTS API | Shared key with STT |
| **Web Client** | Vanilla HTML/JS + pipecat-js | Served over HTTPS (Railway provides), basic auth gate |
| **Database** | PostgreSQL (Railway addon) | TLS in transit, encrypted at rest (Railway managed), parameterized queries only |
| **Hosting** | Railway | Env vars encrypted, auto-TLS, private networking for DB |

### System Diagram

```
┌──────────────────┐       Daily WebRTC       ┌──────────────────────────────────────┐
│  Browser Client   │◄──────(TLS)────────────►│    Pipecat Server (Python)            │
│  (HTML/JS)        │                          │                                      │
│  - Auth gate      │                          │  ┌─────────────────────────────────┐  │
│  - pipecat-js     │                          │  │ Pipeline:                       │  │
│  - Mic capture    │                          │  │ DailyTransport (room tokens)    │  │
│                   │                          │  │  → STT → LLM (tools) → TTS     │  │
│                   │                          │  └─────────────────────────────────┘  │
└──────────────────┘                          │                                      │
                                               │  ┌─────────────────────────────────┐  │
                                               │  │ Security Layer:                 │  │
                                               │  │ - Rate limiter (per session)    │  │
                                               │  │ - Tool input validation         │  │
                                               │  │ - Audit logger                  │  │
                                               │  └─────────────────────────────────┘  │
                                               └──────────────┬───────────────────────┘
                                                              │ (TLS, parameterized queries)
                                                   ┌──────────┴──────────┐
                                                   │  PostgreSQL          │
                                                   │  - conversations     │
                                                   │  - messages (FTS)    │
                                                   │  - tool_call_log     │
                                                   │  - api_data_cache    │
                                                   └─────────────────────┘
```

### Database Schema (Security-Hardened)

```sql
CREATE TABLE conversations (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  session_token TEXT NOT NULL,  -- scopes data access
  started_at TIMESTAMPTZ DEFAULT NOW(),
  ended_at TIMESTAMPTZ
);

CREATE TABLE messages (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  conversation_id UUID REFERENCES conversations(id) ON DELETE CASCADE,
  role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
  content TEXT NOT NULL,
  created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_messages_fts ON messages USING gin(to_tsvector('english', content));
CREATE INDEX idx_conversations_session ON conversations(session_token);

-- Audit trail for tool invocations
CREATE TABLE tool_call_log (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  conversation_id UUID REFERENCES conversations(id) ON DELETE CASCADE,
  tool_name TEXT NOT NULL,
  input_params JSONB NOT NULL,
  output_summary TEXT,
  success BOOLEAN NOT NULL DEFAULT true,
  error_message TEXT,
  created_at TIMESTAMPTZ DEFAULT NOW()
);

-- Cached API data
CREATE TABLE api_data_cache (
  id TEXT PRIMARY KEY,  -- endpoint identifier
  data JSONB NOT NULL,
  fetched_at TIMESTAMPTZ DEFAULT NOW()
);
```

### Milestones (with Security Tasks Integrated)

#### M0: Pipeline Proof-of-Life (Week 1)
- [ ] Python project setup (pyproject.toml, dependencies)
- [ ] **Security**: Set up Railway project with encrypted env vars for all API keys
- [ ] Pipecat pipeline: DailyTransport → OpenAI Whisper STT → Claude LLM → OpenAI TTS → DailyTransport
- [ ] **Security**: Configure Daily room tokens (not open rooms)
- [ ] Minimal web client with pipecat-js
- [ ] **Security**: Add basic auth gate (shared secret in env var, checked before serving page / issuing room token)
- [ ] Deploy to Railway, verify TLS on all connections
- [ ] Measure baseline latency

**Exit criteria**: Authenticated voice conversation with Claude through the browser, deployed on Railway with TLS.

#### M1: Voice UX Polish (Week 2)
- [ ] VAD-based endpointing (Silero VAD)
- [ ] Barge-in implementation
- [ ] "Quiet/Stop" keyword fast-path
- [ ] Acknowledgment audio cues
- [ ] Claude system prompt tuning (spoken format, zero hallucination rules)
- [ ] **Security**: Implement per-session rate limiter (30 utterances/min, 60 min max session)
- [ ] **Security**: Add structured JSON logging for all pipeline events
- [ ] Latency optimization pass

**Exit criteria**: Natural conversation with <1s perceived latency, rate-limited, logged.

#### M2: Conversation Memory (Week 3)
- [ ] Provision PostgreSQL on Railway (TLS enabled)
- [ ] Create schema (conversations, messages, tool_call_log, api_data_cache)
- [ ] **Security**: All queries parameterized, scoped to session_token
- [ ] Store messages with full-text search index
- [ ] Build `search_memory` tool with input validation
- [ ] Build `save_memory` tool
- [ ] **Security**: Log all tool calls to tool_call_log table
- [ ] Test cross-session recall

**Exit criteria**: Accurate memory recall, all queries session-scoped, tool calls audited.

#### M3: GitHub Integration (Week 3-4)
- [ ] GitHub API client (PyGithub or httpx)
- [ ] **Security**: Use fine-grained PAT with read-only repo/PR/issue permissions only
- [ ] Build `query_github` tool with URL validation (reject non-GitHub URLs, validate owner/repo format)
- [ ] **Security**: Validate all Octokit/API inputs; no raw STT passthrough to API parameters
- [ ] Spoken-friendly response formatting
- [ ] Test with real public repos

**Exit criteria**: Accurate GitHub queries with input validation and read-only access.

#### M4: API Data Integration (Week 4-5)
- [ ] Simple API fetcher for specific API spec
- [ ] 3-minute polling with cache
- [ ] **Security**: Whitelist allowed API endpoints; validate all query parameters
- [ ] **Security**: Don't expose raw API responses to user — Claude summarizes
- [ ] Freshness reporting in responses
- [ ] Error handling for API-down scenarios

**Exit criteria**: Fresh API data accessible by voice, with validated inputs and honest staleness reporting.

#### M5: Guardrails & Polish (Week 5-6)
- [ ] Harden zero-hallucination system prompt
- [ ] Self-awareness responses
- [ ] **Security**: Implement data retention endpoint (clear history per session)
- [ ] **Security**: Add `pip-audit` to dependency check workflow
- [ ] **Security**: Document API key rotation procedures
- [ ] **Security**: Set up spend alerts on OpenAI and Anthropic dashboards
- [ ] Error recovery for all pipeline failure modes
- [ ] Web client polish (status indicators, transcript, mobile responsive)
- [ ] End-to-end test all 5 user journeys
- [ ] Performance budget: p50 <800ms, p95 <1.5s

**Exit criteria**: All PRD journeys work. Zero hallucinations. Rate-limited, audited, authenticated, and documented.

### Environment Variables

```
# Anthropic
ANTHROPIC_API_KEY=

# OpenAI (STT, TTS)
OPENAI_API_KEY=

# Daily.co (WebRTC transport)
DAILY_API_KEY=

# GitHub (read-only fine-grained PAT)
GITHUB_TOKEN=

# External API
API_BASE_URL=
API_AUTH_TOKEN=

# Database (Railway provides)
DATABASE_URL=

# Auth (MVP shared secret)
APP_SECRET=

# Server
PORT=8080
LOG_LEVEL=info
```

### Security Checklist (Pre-Launch)

- [ ] All API keys stored in Railway encrypted env vars (not in code, not in .env committed)
- [ ] Daily rooms use tokens, not open access
- [ ] Web client behind auth gate (shared secret minimum)
- [ ] All DB queries parameterized and session-scoped
- [ ] Tool inputs validated before execution
- [ ] Rate limiting active (per-session)
- [ ] Structured logging for all pipeline events and tool calls
- [ ] TLS on all connections (Railway auto-TLS + PostgreSQL SSL)
- [ ] GitHub PAT is read-only, fine-grained
- [ ] Spend alerts configured on Anthropic and OpenAI
- [ ] Data deletion endpoint functional
- [ ] No secrets in client-side code
- [ ] CORS configured on server
- [ ] Dependencies audited (`pip-audit`)
