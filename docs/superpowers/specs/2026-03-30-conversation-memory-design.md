# Conversation Memory Persistence — Design Spec

## Problem

The PRD requires "conversation continuity" — users referencing prior sessions and getting accurate recall. Currently:

- Each session starts with a fresh LLM context (only system prompt)
- Messages are only persisted when `save_memory` is explicitly invoked by the LLM
- No guard against context window overflow during long sessions
- `search_memory` only searches raw messages via full-text search, missing broader session context

## Approach

**Hybrid: Cached Summary + Raw Recents + Sliding Window** (Approach C with enhanced search)

- Pre-compute conversation summaries at session end (no startup LLM call)
- Load cached summary + recent messages at session start
- Monitor and compact context window during long sessions
- Enhance `search_memory` to also search summaries for better long-term recall

## Design

### 1. Database Schema

New migration `002_conversation_summaries.sql`:

```sql
CREATE TABLE conversation_summaries (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    conversation_id UUID UNIQUE REFERENCES conversations(id) ON DELETE CASCADE,
    session_token TEXT NOT NULL,
    summary TEXT NOT NULL,
    message_count INTEGER NOT NULL,
    created_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX idx_summaries_session ON conversation_summaries(session_token);
CREATE INDEX idx_summaries_fts ON conversation_summaries USING gin(to_tsvector('english', summary));
```

- One summary per conversation (enforced by `UNIQUE` on `conversation_id`)
- `session_token` indexed for fast lookup at session start
- FTS index so `search_memory` can query summaries alongside raw messages
- `message_count` stored to skip trivially short sessions (< 3 messages)

### 2. Conversation Lifecycle

**Start** = when `/connect` is called:
- Create a `conversations` row with the `session_token`
- Pass `conversation_id` into the pipeline

**End** = when the pipeline exits (participant leaves, room expires, or crash):
- `_run_pipeline_safe` regains control after `create_and_run_pipeline` returns
- Set `conversations.ended_at = NOW()`
- If `message_count >= 3`: generate summary and store in `conversation_summaries`

Summary generation runs after the user disconnects — zero impact on voice experience.

### 3. Message Persistence During Session

New `MessagePersister` frame processor auto-persists all user/assistant messages.

- Listens for `TranscriptionFrame` (user utterances) and `TextFrame` (LLM output)
- Batches assistant responses — accumulates full response, writes one row on `LLMFullResponseEndFrame`
- Uses `conversation_id` created at session start
- Inserted after `context_aggregator.assistant()` in the pipeline
- Only persists natural language messages, not tool call/result frames (those are already in `tool_call_log`)
- DB write failures are logged but never block the pipeline

**New file:** `server/processors/message_persister.py`

### 4. Context Hydration at Session Start

When `/connect` is called, before the pipeline starts:

1. Query `conversation_summaries` for the most recent summary for this `session_token`
2. Query `messages` for the last 10 messages from the most recent conversation
3. Inject both into the system prompt as a prefix block:

```
## Prior Context
Summary of your last conversation with this user (from March 29):
<summary text here>

Recent messages:
- User: ...
- Assistant: ...
```

Prepended to `SYSTEM_PROMPT` before passing to `OpenAILLMContext`.

**Bounds:**
- Summary: ~200-300 tokens (controlled at generation time)
- Last 10 messages: capped at ~500 tokens (truncate individual messages if needed)
- Total budget: ~800 tokens max added to system prompt
- If no prior history exists (new user), skip entirely

**New function:** `load_session_context(pool, session_token) -> str | None` in `server/db/pool.py`

### 5. Context Window Management (Within-Session)

New `ContextWindowManager` frame processor monitors and compacts context during long sessions.

- **Token counting:** estimate via chars / 4 heuristic (avoids tokenizer dependency)
- **Threshold:** trigger compaction at 80% of model context limit (configurable, default ~160k for Haiku)
- **Compaction:** take oldest N messages (excluding system prompt), call Claude to summarize in 2-3 sentences, replace with single summary message
- **Check frequency:** after every `LLMFullResponseEndFrame`, not every frame
- **Safety:** never compact messages from current turn (last user message + assistant response)
- **Failure handling:** if summarization call fails, skip and retry next cycle

The summarization LLM call is a separate short Anthropic call — does not go through the pipeline or TTS.

**New file:** `server/processors/context_manager.py`

### 6. End-of-Session Summary Generation

Triggered in `_run_pipeline_safe` after `create_and_run_pipeline` returns.

**Flow:**
1. Fetch all messages for this `conversation_id` from DB
2. Skip if `message_count < 3`
3. Call Claude Haiku with: "Summarize this conversation in 3-5 sentences. Focus on topics discussed, decisions made, and any facts the user asked you to remember."
4. Insert into `conversation_summaries`
5. Set `conversations.ended_at = NOW()`

**Constraints:**
- Max 300 tokens in generation call
- 10 second timeout; failures logged and skipped (raw messages still available via `search_memory`)
- Uses `anthropic.AsyncAnthropic` directly — no pipeline involvement

**New file:** `server/db/summarizer.py`

### 7. Enhanced `search_memory`

Update `MemorySearchAgent` query to UNION over both `messages` and `conversation_summaries`:

```sql
SELECT role, content, created_at, 'message' as source
FROM messages m
JOIN conversations c ON c.id = m.conversation_id
WHERE c.session_token = $1
  AND to_tsvector('english', m.content) @@ plainto_tsquery('english', $2)

UNION ALL

SELECT 'assistant' as role, summary as content, created_at, 'summary' as source
FROM conversation_summaries
WHERE session_token = $1
  AND to_tsvector('english', summary) @@ plainto_tsquery('english', $2)

ORDER BY created_at DESC
LIMIT 10
```

A summary captures all topics from a session, so keyword searches match more broadly than individual messages alone. No changes to the agent interface, QA validator, or tool schema.

**Modified file:** `server/agents/memory_search.py`

## File Changes Summary

**New files:**
- `server/db/migrations/002_conversation_summaries.sql`
- `server/db/summarizer.py`
- `server/processors/context_manager.py`
- `server/processors/message_persister.py`

**Modified files:**
- `server/main.py` — conversation lifecycle, context hydration call, summary trigger in `_run_pipeline_safe`
- `server/pipeline.py` — accept and inject prior context, add `MessagePersister` and `ContextWindowManager` to pipeline
- `server/agents/memory_search.py` — UNION query over messages + summaries
- `server/db/pool.py` — add `load_session_context()` function

## Testing Strategy

**Unit tests:**
- `test_context_hydration` — `load_session_context` returns formatted context with summary + recent messages; returns `None` for new users
- `test_context_window_manager` — compaction triggers at threshold, preserves recent messages, handles summarization failure
- `test_summary_generation` — `generate_and_store_summary` skips short conversations, stores correct output, handles LLM failure
- `test_memory_search_union` — `search_memory` returns results from both tables
- `test_message_persister` — user/assistant messages batched and written correctly

**Integration tests:**
- Full lifecycle: connect → exchange messages → disconnect → verify summary → reconnect → verify context loaded
- Long conversation: verify context window compaction triggers and conversation continues coherently

## Non-Goals

- Vector/semantic search (post-MVP — add pgvector if keyword + summary search proves insufficient)
- LangChain integration (unnecessary overhead given existing Pipecat architecture)
- Multi-user memory isolation (MVP is single-user per session token)
