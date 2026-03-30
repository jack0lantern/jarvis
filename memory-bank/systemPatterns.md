# System patterns

## Voice pipeline

- **Pipecat**: Daily transport → OpenAI STT → **Claude** (tool use) → OpenAI TTS.
- **Processors**: LLM processor talks to orchestrator; interrupt processor for keywords; acknowledgment processor for timed cues.

## Tool execution

- **Orchestrator** dispatches tool calls, supports **parallel** execution where appropriate, retries, and **circuit breakers** for external APIs.
- **Agents** (`server/agents/`): one concern per tool (e.g. `memory_search`, `save_memory`, GitHub, API data, time).
- **QA validators** (`server/agents/qa/`): validate agent outputs before results go back to the model.

## Memory

- Stored as **conversations** + **messages** in PostgreSQL.
- **Recall**: `search_memory` — session-scoped **FTS** (`tsvector` / `plainto_tsquery`), recency-aware.
- **Explicit save**: `save_memory` — stores marked content (e.g. `[SAVED MEMORY] …`) tied to session/conversation.

## Security baseline

- Auth gate, rate limiting, tool input validation, audit logging (per security/engineering reviews).

## Client

- **Vanilla** SPA under `client/` — state machine, push-to-talk, live STT display, transcript.
