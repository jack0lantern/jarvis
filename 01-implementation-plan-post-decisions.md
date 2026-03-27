# Implementation Plan (Post-Decisions) — Jarvis MVP

## 1. Product Summary

Jarvis is a real-time voice assistant for Frontier Audio's frontline worker platform. It provides natural, low-latency conversational AI with persistent memory, GitHub integration, and live API data querying — all voice-first, with zero hallucination guardrails.

**Target**: Web-based MVP deployed on Railway, validated by daily use within 1 week of onboarding.

---

## 2. Architecture Overview

### Stack

| Layer | Technology | Rationale |
|-------|-----------|-----------|
| **Language / Runtime** | TypeScript (Node.js) | Rich real-time ecosystem, fast iteration, single language across stack |
| **Voice Pipeline** | Pipecat (open-source) | Purpose-built for real-time voice AI; handles STT/LLM/TTS orchestration, WebRTC transport, barge-in detection |
| **LLM** | Claude (Anthropic API) | Strong reasoning, tool use, low hallucination, structured output |
| **STT** | OpenAI Whisper API (streaming) | Reliable, low-latency streaming transcription |
| **TTS** | OpenAI TTS API (streaming) | Low-latency, natural-sounding voice output, single vendor with STT |
| **Database** | PostgreSQL + pgvector | Persistent conversation memory with semantic vector search |
| **Client** | Web app (browser) | Browser microphone API + WebSocket/WebRTC to backend; fastest to build |
| **Hosting** | Railway | Simple deployment, managed PostgreSQL addon, WebSocket support |

### System Diagram

```
┌─────────────────┐     WebRTC/WS      ┌──────────────────────────────────┐
│   Browser Client │◄──────────────────►│         Pipecat Server           │
│   (Web App)      │                    │                                  │
│   - Mic capture  │                    │  ┌──────────┐  ┌─────────────┐  │
│   - Audio output │                    │  │ OpenAI   │  │ Claude API  │  │
│   - Status UI    │                    │  │ Whisper  │  │ (Tool Use)  │  │
│                  │                    │  │ (STT)    │  │             │  │
│                  │                    │  └──────────┘  └──────┬──────┘  │
│                  │                    │                       │         │
│                  │                    │  ┌──────────┐  ┌──────┴──────┐  │
│                  │                    │  │ OpenAI   │  │   Tools     │  │
│                  │                    │  │ TTS      │  │  - GitHub   │  │
│                  │                    │  │          │  │  - API Data │  │
│                  │                    │  └──────────┘  │  - Memory   │  │
│                  │                    │               └─────────────┘  │
└─────────────────┘                    └──────────┬───────────────────────┘
                                                  │
                                       ┌──────────┴──────────┐
                                       │  PostgreSQL + pgvector│
                                       │  (Railway addon)      │
                                       │  - Conversations      │
                                       │  - Memory embeddings  │
                                       │  - API data cache     │
                                       └───────────────────────┘
```

---

## 3. Component Design

### 3.1 Voice Pipeline (Pipecat)

Pipecat orchestrates the real-time audio pipeline:

- **Transport**: WebRTC (browser ↔ server) via Pipecat's built-in transport layer
- **STT Processor**: OpenAI Whisper streaming — transcribes user audio in real time
- **LLM Processor**: Claude API with streaming responses and tool use
- **TTS Processor**: OpenAI TTS streaming — converts LLM output to speech in real time
- **Interruption handling**: Pipecat's built-in VAD (voice activity detection) + barge-in support; when user speaks during response, immediately cancel TTS output and process new input
- **Acknowledgment cues**: Emit audio tone/filler ("Let me check…") when LLM processing exceeds 500ms threshold

**Key Pipecat configuration**:
- Enable VAD for endpointing and barge-in
- Configure TTS to stream chunks as they arrive (don't wait for full response)
- Set up pipeline: Transport → STT → LLM (with tools) → TTS → Transport

### 3.2 Conversation Engine (Claude + Tools)

Claude is invoked via the Anthropic API with tool use for structured data access:

**System prompt** establishes:
- Persona: Jarvis — concise, helpful, honest, spoken-format responses
- Zero hallucination rule: only answer factual queries from tool results; say "I don't know" otherwise
- Brevity-first: short spoken responses, offer to elaborate
- Self-awareness: knows its capabilities and limitations

**Tools available to Claude**:
| Tool | Purpose |
|------|---------|
| `search_memory` | Semantic search over past conversations |
| `save_memory` | Store important facts/exchanges for future recall |
| `query_github` | Fetch PR, issue, comment, merge data from GitHub API |
| `query_api_data` | Fetch latest data from the configured external API |
| `get_current_time` | Provide accurate timestamps |

### 3.3 Memory System

**Storage**: PostgreSQL with pgvector extension on Railway

**Schema**:
```sql
-- Conversations table
CREATE TABLE conversations (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id TEXT NOT NULL,
  started_at TIMESTAMPTZ DEFAULT NOW(),
  ended_at TIMESTAMPTZ
);

-- Messages table
CREATE TABLE messages (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  conversation_id UUID REFERENCES conversations(id),
  role TEXT NOT NULL, -- 'user' | 'assistant'
  content TEXT NOT NULL,
  embedding VECTOR(1536), -- OpenAI embedding for semantic search
  created_at TIMESTAMPTZ DEFAULT NOW()
);

-- Memory summaries (distilled facts for fast retrieval)
CREATE TABLE memory_summaries (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id TEXT NOT NULL,
  summary TEXT NOT NULL,
  embedding VECTOR(1536),
  source_conversation_id UUID REFERENCES conversations(id),
  created_at TIMESTAMPTZ DEFAULT NOW()
);
```

**Retrieval flow**:
1. User says something referencing past conversation
2. Claude invokes `search_memory` tool with query text
3. Backend embeds query → pgvector cosine similarity search → return top-k results
4. Claude uses results to formulate response

**Memory creation**: After each conversation turn, background job embeds and stores the exchange. At conversation end, generate a summary and store in `memory_summaries`.

### 3.4 GitHub Integration

**Implementation**: Use Octokit (GitHub's official JS client)

**Capabilities**:
- Parse GitHub URL → extract owner/repo
- List open PRs with title, author, created date, review status
- Get PR details: description, comments, CI status, files changed
- List open issues with labels and assignees
- Search issues by keyword
- Get recent merges to default branch

**Data format**: Claude receives structured JSON from tools; system prompt instructs it to format for spoken output (e.g., "PR 42 by Sarah, titled Fix Auth Flow, opened 2 days ago, has 3 comments and is awaiting review").

### 3.5 API Data Integration

**Design**: Configurable API connector with polling cache

- **Config**: API base URL, endpoints, auth headers — stored in environment variables
- **Cache layer**: Poll API every 3 minutes, store latest response in PostgreSQL
- **Freshness tracking**: Each cached response has a `fetched_at` timestamp; Claude tool always reports data age
- **Tool interface**: `query_api_data({ endpoint, query })` → returns latest cached data + freshness timestamp

### 3.6 Web Client

**Minimal browser-based UI**:
- Single-page app (vanilla HTML/CSS/JS or lightweight framework like Preact)
- Large central "talk" button (push-to-talk or toggle for continuous listening)
- Visual status indicator: listening / processing / speaking / idle
- Conversation transcript (scrolling text) as secondary display
- WebRTC connection to Pipecat server for bidirectional audio

**UX priorities**:
- Works on mobile browsers (responsive)
- No login required for MVP (single-user)
- Minimal visual chrome — voice is primary interface

### 3.7 Interruption & Status Handling

**Barge-in** (Pipecat-native):
- VAD detects user speech during TTS playback
- Immediately cancel current TTS stream
- Route new utterance through STT → LLM pipeline
- Target: <200ms from user speech onset to TTS cancellation

**Explicit commands**:
- "Quiet, Jarvis" / "Stop" → regex/keyword match on STT output → immediate cancel (bypass LLM)
- "Skip to the summary" → pass to LLM with context of interrupted response

**Audible status cues**:
- Processing tone: soft chime when LLM is thinking (>500ms)
- Error tone: distinct sound for API failures
- Filler phrases: "Let me check on that…", "One moment…" for longer operations (>2s)

---

## 4. Milestones & Build Sequence

### M1: Voice Loop Foundation (Week 1-2)
**Goal**: End-to-end voice conversation with Claude through the browser

- [ ] Set up TypeScript project with Pipecat JS SDK
- [ ] Configure Pipecat pipeline: WebRTC transport → OpenAI Whisper STT → Claude LLM → OpenAI TTS → WebRTC transport
- [ ] Build minimal web client with mic capture and audio playback
- [ ] Implement streaming responses (speak as tokens arrive)
- [ ] Add VAD-based endpointing and barge-in
- [ ] Implement "Quiet/Stop" keyword detection for instant cancellation
- [ ] Add acknowledgment tones and filler phrases for processing delays
- [ ] Deploy to Railway (server + static client)

**Exit criteria**: Can have a natural back-and-forth voice conversation with Claude in the browser with <1s perceived latency and working interruption.

### M2: Conversation Memory (Week 3)
**Goal**: Persistent cross-session memory with semantic recall

- [ ] Provision PostgreSQL + pgvector on Railway
- [ ] Implement conversation and message schema
- [ ] Add embedding generation (OpenAI embeddings API) for each message
- [ ] Build `search_memory` tool for Claude (semantic similarity search)
- [ ] Build `save_memory` tool for Claude (explicit memory creation)
- [ ] Add background job for post-conversation summary generation
- [ ] Wire tools into Claude's tool use configuration
- [ ] Test: "What did I ask about yesterday?" returns accurate results

**Exit criteria**: User can reference past conversations and get accurate recall across sessions.

### M3: GitHub Integration (Week 4)
**Goal**: Voice-queryable GitHub repository data

- [ ] Implement Octokit client with auth token configuration
- [ ] Build `query_github` tool with sub-actions: list PRs, get PR detail, list issues, search issues, recent merges
- [ ] Add GitHub repo URL parsing and validation
- [ ] Wire tool into Claude's configuration
- [ ] Optimize Claude system prompt for spoken-friendly GitHub data formatting
- [ ] Test with real public repositories

**Exit criteria**: Can ask about PRs, issues, and merges on any public GitHub repo and get accurate, spoken-friendly answers.

### M4: API Data Integration (Week 5)
**Goal**: Query live external API data by voice

- [ ] Build configurable API connector (base URL, endpoints, auth from env vars)
- [ ] Implement 3-minute polling cache with PostgreSQL storage
- [ ] Build `query_api_data` tool with freshness reporting
- [ ] Wire tool into Claude's configuration
- [ ] Add data freshness announcements in responses ("As of 2 minutes ago…")
- [ ] Handle API-down and stale-data edge cases

**Exit criteria**: Can query external API data by voice with accurate, fresh responses and appropriate staleness warnings.

### M5: Polish & Guardrails (Week 6)
**Goal**: Production-ready MVP with robust UX

- [ ] Harden zero-hallucination guardrails in system prompt and response validation
- [ ] Implement self-awareness responses ("What can you do, Jarvis?")
- [ ] Add error handling: API failures, GitHub rate limits, DB connection issues
- [ ] Polish audio status cues (processing, error, delay tones)
- [ ] Improve web client: status indicators, conversation transcript, mobile responsiveness
- [ ] End-to-end testing of all user journeys from PRD
- [ ] Performance optimization: target <500ms first acknowledgment, <1s first speech
- [ ] Write deployment documentation and environment variable reference

**Exit criteria**: All 5 core user journeys from PRD work reliably. Zero hallucinations on factual queries. Sub-second perceived latency. Interruptibility works cleanly.

---

## 5. Data & API Touchpoints

| External Service | Purpose | Auth Method | Rate Limits to Consider |
|-----------------|---------|-------------|------------------------|
| **Anthropic Claude API** | LLM reasoning + tool use | API key | Streaming; token-based billing |
| **OpenAI Whisper API** | Speech-to-text | API key | Per-minute audio billing |
| **OpenAI TTS API** | Text-to-speech | API key | Per-character billing |
| **OpenAI Embeddings API** | Memory vector embeddings | API key | Per-token billing |
| **GitHub API (Octokit)** | Repo, PR, issue data | Personal access token or OAuth | 5000 req/hr authenticated |
| **External data API** | Business-specific data | Configurable (env var) | Poll every 3 min; respect rate limits |
| **Railway PostgreSQL** | Persistence | Connection string | Managed; plan-based limits |

---

## 6. Environment Variables

```
# Anthropic
ANTHROPIC_API_KEY=

# OpenAI (STT, TTS, Embeddings)
OPENAI_API_KEY=

# GitHub
GITHUB_TOKEN=

# External API
API_BASE_URL=
API_AUTH_HEADER=
API_POLL_INTERVAL_MS=180000

# Database
DATABASE_URL=  # Railway provides this

# Server
PORT=3000
NODE_ENV=production
```

---

## 7. Risk Assessment

| Risk | Impact | Mitigation |
|------|--------|------------|
| Pipecat JS SDK maturity | High — pipeline depends on it | Evaluate early in M1; fallback to Python Pipecat server with TS web client if JS SDK insufficient |
| Voice latency exceeds targets | High — core UX requirement | Stream everything; measure p50/p95 latency from M1; optimize STT/TTS provider settings |
| Claude hallucination on factual queries | Critical — safety | Strict tool-use-only system prompt; post-response validation; "I don't know" fallback |
| OpenAI STT/TTS latency spikes | Medium — affects UX | Monitor latency; consider Deepgram/ElevenLabs as hot-swap alternatives |
| pgvector semantic search quality | Medium — memory accuracy | Tune embedding model and similarity threshold; test with realistic conversational queries |
| Railway WebRTC support | Medium — transport depends on it | Verify WebRTC/WebSocket support early; fallback to standard WebSocket transport |

---

## 8. Non-Goals (Explicitly Out of Scope)

- Mobile native app (Kotlin/Swift)
- Passive/background always-on listening
- Multi-user support and auth
- User personalization and preferences
- End-to-end agent capabilities (auto-fix issues, open PRs)
- Real-time alerting/monitoring
- On-device/edge processing
- Custom wake word detection
