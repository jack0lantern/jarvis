# Conversation Memory Persistence Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Enable automatic cross-session conversation continuity and within-session context window management for the Jarvis voice assistant.

**Architecture:** Pre-compute conversation summaries at session end, hydrate context at session start with cached summary + recent messages, monitor context window size during sessions and compact when needed. Enhance `search_memory` to also search summaries.

**Tech Stack:** Python 3, asyncpg (PostgreSQL), Pipecat frame processors, Anthropic Claude API (Haiku for summarization)

---

### Task 1: Database Migration — `conversation_summaries` Table

**Files:**
- Create: `server/db/migrations/002_conversation_summaries.sql`

- [ ] **Step 1: Write the migration SQL**

Create `server/db/migrations/002_conversation_summaries.sql`:

```sql
-- 002_conversation_summaries.sql
-- Stores per-conversation summaries for cross-session context hydration.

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

- [ ] **Step 2: Verify migration runs**

If you have a local PostgreSQL database configured via `DATABASE_URL`, run:

```bash
python -c "
import asyncio
from server.db.pool import create_pool, run_migrations
import os
async def main():
    pool = await create_pool(os.environ['DATABASE_URL'])
    await run_migrations(pool)
    # Verify table exists
    async with pool.acquire() as conn:
        exists = await conn.fetchval(\"\"\"
            SELECT EXISTS (SELECT 1 FROM information_schema.tables WHERE table_name = 'conversation_summaries')
        \"\"\")
        print(f'conversation_summaries table exists: {exists}')
    await pool.close()
asyncio.run(main())
"
```

Expected: `conversation_summaries table exists: True`

If no local database, verify the SQL is valid by visual inspection and move on — the existing `run_migrations` function in `server/db/pool.py` will run it automatically on next startup.

- [ ] **Step 3: Commit**

```bash
git add server/db/migrations/002_conversation_summaries.sql
git commit -m "feat(db): add conversation_summaries table for cross-session memory"
```

---

### Task 2: Message Persistence — `MessagePersister` Frame Processor

**Files:**
- Create: `tests/test_message_persister.py`
- Create: `server/processors/message_persister.py`
- Modify: `server/pipeline.py:119-140`

**Context:** Currently no messages are auto-persisted during a session. The `save_memory` tool only fires when the LLM explicitly calls it. We need every user utterance and assistant response written to the `messages` table automatically.

The `MessagePersister` is a Pipecat `FrameProcessor`. It sits at the end of the pipeline (after `context_aggregator.assistant()`) and observes frames flowing through. It catches:
- `TranscriptionFrame` — final user speech transcriptions (these flow upstream through the pipeline before being consumed by the context aggregator, but by placing the persister after the assistant aggregator, we need a different approach)

**Important pipeline detail:** `TranscriptionFrame` frames are consumed by `context_aggregator.user()` and never reach processors after the LLM. So we need to place the user-message persistence *before* the context aggregator, or use a different approach.

**Revised approach:** The `MessagePersister` will be split into two observation points:
1. A user-side persister placed between `user_transcript_notifier` and `context_aggregator.user()` that catches `TranscriptionFrame`
2. An assistant-side persister placed after `context_aggregator.assistant()` that catches `TextFrame` and batches on `LLMFullResponseEndFrame`

To keep it simple, we'll make `MessagePersister` a single class that can be instantiated twice with different modes: `mode="user"` and `mode="assistant"`.

- [ ] **Step 1: Write failing tests**

Create `tests/test_message_persister.py`:

```python
import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from pipecat.frames.frames import (
    Frame,
    LLMFullResponseEndFrame,
    TextFrame,
    TranscriptionFrame,
)
from pipecat.processors.frame_processor import FrameDirection

from server.processors.message_persister import MessagePersister


@pytest.fixture
def mock_db_pool():
    pool = MagicMock()
    conn = AsyncMock()
    conn.execute = AsyncMock()
    pool.acquire = MagicMock(return_value=AsyncContextManagerMock(conn))
    return pool, conn


class AsyncContextManagerMock:
    """Helper to mock async with pool.acquire() as conn."""
    def __init__(self, conn):
        self.conn = conn
    async def __aenter__(self):
        return self.conn
    async def __aexit__(self, *args):
        pass


class TestUserModePersister:
    @pytest.mark.asyncio
    async def test_persists_user_transcription(self, mock_db_pool):
        pool, conn = mock_db_pool
        persister = MessagePersister(
            db_pool=pool,
            conversation_id="conv-123",
            mode="user",
        )
        persister.push_frame = AsyncMock()

        frame = TranscriptionFrame(text="What's the weather?", user_id="u1", timestamp="t1")
        await persister.process_frame(frame, FrameDirection.DOWNSTREAM)

        conn.execute.assert_called_once()
        call_args = conn.execute.call_args
        assert "INSERT INTO messages" in call_args[0][0]
        assert call_args[0][1] == "conv-123"
        assert call_args[0][2] == "user"
        assert call_args[0][3] == "What's the weather?"
        persister.push_frame.assert_called()

    @pytest.mark.asyncio
    async def test_ignores_non_transcription_frames(self, mock_db_pool):
        pool, conn = mock_db_pool
        persister = MessagePersister(
            db_pool=pool,
            conversation_id="conv-123",
            mode="user",
        )
        persister.push_frame = AsyncMock()

        frame = TextFrame(text="some text")
        await persister.process_frame(frame, FrameDirection.DOWNSTREAM)

        conn.execute.assert_not_called()
        persister.push_frame.assert_called()

    @pytest.mark.asyncio
    async def test_db_failure_does_not_block(self, mock_db_pool):
        pool, conn = mock_db_pool
        conn.execute.side_effect = Exception("DB down")
        persister = MessagePersister(
            db_pool=pool,
            conversation_id="conv-123",
            mode="user",
        )
        persister.push_frame = AsyncMock()

        frame = TranscriptionFrame(text="Hello", user_id="u1", timestamp="t1")
        await persister.process_frame(frame, FrameDirection.DOWNSTREAM)

        # Frame still passed through despite DB error
        persister.push_frame.assert_called()


class TestAssistantModePersister:
    @pytest.mark.asyncio
    async def test_batches_assistant_response(self, mock_db_pool):
        pool, conn = mock_db_pool
        persister = MessagePersister(
            db_pool=pool,
            conversation_id="conv-123",
            mode="assistant",
        )
        persister.push_frame = AsyncMock()

        # Send text chunks
        await persister.process_frame(TextFrame(text="The weather "), FrameDirection.DOWNSTREAM)
        await persister.process_frame(TextFrame(text="is sunny."), FrameDirection.DOWNSTREAM)

        # Not persisted yet
        conn.execute.assert_not_called()

        # Flush on response end
        await persister.process_frame(LLMFullResponseEndFrame(), FrameDirection.DOWNSTREAM)

        conn.execute.assert_called_once()
        call_args = conn.execute.call_args
        assert call_args[0][2] == "assistant"
        assert call_args[0][3] == "The weather is sunny."

    @pytest.mark.asyncio
    async def test_skips_empty_response(self, mock_db_pool):
        pool, conn = mock_db_pool
        persister = MessagePersister(
            db_pool=pool,
            conversation_id="conv-123",
            mode="assistant",
        )
        persister.push_frame = AsyncMock()

        # Flush with no accumulated text
        await persister.process_frame(LLMFullResponseEndFrame(), FrameDirection.DOWNSTREAM)

        conn.execute.assert_not_called()
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
pytest tests/test_message_persister.py -v
```

Expected: `ModuleNotFoundError: No module named 'server.processors.message_persister'`

- [ ] **Step 3: Write the implementation**

Create `server/processors/message_persister.py`:

```python
"""Auto-persist user and assistant messages to PostgreSQL during a session.

Instantiate twice in the pipeline:
  - mode="user" before context_aggregator.user() — catches TranscriptionFrame
  - mode="assistant" after context_aggregator.assistant() — batches TextFrame,
    flushes on LLMFullResponseEndFrame
"""

import logging

from pipecat.frames.frames import (
    Frame,
    LLMFullResponseEndFrame,
    TextFrame,
    TranscriptionFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

logger = logging.getLogger("jarvis.processors.message_persister")


class MessagePersister(FrameProcessor):
    """Persist conversation messages to the database without blocking the pipeline."""

    def __init__(self, db_pool, conversation_id: str, mode: str = "user", **kwargs):
        super().__init__(**kwargs)
        self._db_pool = db_pool
        self._conversation_id = conversation_id
        self._mode = mode
        self._assistant_buffer = ""

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)

        if self._mode == "user" and isinstance(frame, TranscriptionFrame):
            await self._persist("user", frame.text)
        elif self._mode == "assistant":
            if isinstance(frame, TextFrame):
                self._assistant_buffer += frame.text
            elif isinstance(frame, LLMFullResponseEndFrame):
                if self._assistant_buffer.strip():
                    await self._persist("assistant", self._assistant_buffer)
                self._assistant_buffer = ""

        await self.push_frame(frame, direction)

    async def _persist(self, role: str, content: str):
        try:
            async with self._db_pool.acquire() as conn:
                await conn.execute(
                    """
                    INSERT INTO messages (conversation_id, role, content)
                    VALUES ($1, $2, $3)
                    """,
                    self._conversation_id,
                    role,
                    content,
                )
        except Exception as e:
            logger.error("Failed to persist %s message: %s", role, e)
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
pytest tests/test_message_persister.py -v
```

Expected: All 5 tests pass.

- [ ] **Step 5: Wire into the pipeline**

Modify `server/pipeline.py`. Add the import at the top:

```python
from server.processors.message_persister import MessagePersister
```

Update `create_and_run_pipeline` to accept `db_pool` parameter and add persisters to the pipeline:

Change the function signature from:
```python
async def create_and_run_pipeline(
    room_url: str,
    token: str,
    config: Config,
    orchestrator: Orchestrator,
    session_token: str,
    conversation_id: str | None = None,
):
```

To:
```python
async def create_and_run_pipeline(
    room_url: str,
    token: str,
    config: Config,
    orchestrator: Orchestrator,
    session_token: str,
    conversation_id: str | None = None,
    db_pool=None,
):
```

After the `sentence_aggregator = FlushingSentenceAggregator()` line, add:

```python
    # Message persistence (if database available)
    user_persister = None
    assistant_persister = None
    if db_pool and conversation_id:
        user_persister = MessagePersister(db_pool, conversation_id, mode="user")
        assistant_persister = MessagePersister(db_pool, conversation_id, mode="assistant")
```

Update the pipeline list to insert the persisters. Change:
```python
    pipeline = Pipeline([
        transport.input(),
        stt,
        keyword_interrupt,
        user_transcript_notifier,
        context_aggregator.user(),
        llm,
        bot_notifier,
        sentence_aggregator,
        tts,
        transport.output(),
        context_aggregator.assistant(),
    ])
```

To:
```python
    pipeline_processors = [
        transport.input(),
        stt,
        keyword_interrupt,
        user_transcript_notifier,
    ]
    if user_persister:
        pipeline_processors.append(user_persister)
    pipeline_processors += [
        context_aggregator.user(),
        llm,
        bot_notifier,
        sentence_aggregator,
        tts,
        transport.output(),
        context_aggregator.assistant(),
    ]
    if assistant_persister:
        pipeline_processors.append(assistant_persister)

    pipeline = Pipeline(pipeline_processors)
```

- [ ] **Step 6: Commit**

```bash
git add server/processors/message_persister.py tests/test_message_persister.py server/pipeline.py
git commit -m "feat(memory): auto-persist user and assistant messages during session"
```

---

### Task 3: Conversation Lifecycle — Create at Connect, Close on Exit

**Files:**
- Modify: `server/main.py:79-137`
- Modify: `server/pipeline.py:58-65` (pass db_pool through)

**Context:** Currently there's no conversation row created at session start, and no cleanup at session end. We need to:
1. Create a `conversations` row in `handle_connect` and pass its ID to the pipeline
2. Set `ended_at` after the pipeline exits

- [ ] **Step 1: Modify `handle_connect` to create a conversation row**

In `server/main.py`, update the `handle_connect` function. After `session_token = request.query.get(...)`, add conversation creation:

```python
async def handle_connect(request: aiohttp.web.Request) -> aiohttp.web.Response:
    """Create a Daily room and return connection details for the client."""
    config: Config = request.app["config"]
    orchestrator: Orchestrator = request.app["orchestrator"]
    db_pool = request.app.get("db_pool")

    session_token = request.query.get("session", str(uuid.uuid4()))

    # Create conversation record
    conversation_id = None
    if db_pool:
        try:
            async with db_pool.acquire() as conn:
                conversation_id = await conn.fetchval(
                    "INSERT INTO conversations (session_token) VALUES ($1) RETURNING id",
                    session_token,
                )
            logger.info("Created conversation %s for session %s", conversation_id, session_token)
        except Exception as e:
            logger.warning("Failed to create conversation record: %s", e)

    try:
        import time
        # ... (existing Daily room creation code unchanged) ...

        # Spawn pipeline in background
        asyncio.create_task(
            _run_pipeline_safe(
                room_url=room.url,
                token=token,
                config=config,
                orchestrator=orchestrator,
                session_token=session_token,
                conversation_id=str(conversation_id) if conversation_id else None,
                db_pool=db_pool,
            )
        )

        # ... (rest unchanged) ...
```

- [ ] **Step 2: Update `_run_pipeline_safe` to pass db_pool and close conversation**

Replace the existing `_run_pipeline_safe` function:

```python
async def _run_pipeline_safe(
    room_url, token, config, orchestrator, session_token,
    conversation_id=None, db_pool=None,
):
    """Run pipeline with error handling and conversation lifecycle."""
    try:
        from server.pipeline import create_and_run_pipeline
        await create_and_run_pipeline(
            room_url, token, config, orchestrator, session_token,
            conversation_id=conversation_id,
            db_pool=db_pool,
        )
    except Exception as e:
        logger.error("Pipeline error for session %s: %s", session_token, e, exc_info=True)
    finally:
        # Close conversation record
        if db_pool and conversation_id:
            try:
                async with db_pool.acquire() as conn:
                    await conn.execute(
                        "UPDATE conversations SET ended_at = NOW() WHERE id = $1",
                        conversation_id,
                    )
                logger.info("Closed conversation %s", conversation_id)
            except Exception as e:
                logger.warning("Failed to close conversation: %s", e)
```

- [ ] **Step 3: Commit**

```bash
git add server/main.py server/pipeline.py
git commit -m "feat(memory): create conversation on connect, close on pipeline exit"
```

---

### Task 4: End-of-Session Summary Generation

**Files:**
- Create: `tests/test_summarizer.py`
- Create: `server/db/summarizer.py`
- Modify: `server/main.py` (`_run_pipeline_safe` — add summary call in `finally` block)

**Context:** After the pipeline exits (user disconnects), we fetch all messages for the conversation from the DB, send them to Claude Haiku for summarization, and store the result in `conversation_summaries`. This runs after the user is gone — zero latency impact.

- [ ] **Step 1: Write failing tests**

Create `tests/test_summarizer.py`:

```python
import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from server.db.summarizer import generate_and_store_summary


class AsyncContextManagerMock:
    def __init__(self, conn):
        self.conn = conn
    async def __aenter__(self):
        return self.conn
    async def __aexit__(self, *args):
        pass


@pytest.fixture
def mock_db():
    pool = MagicMock()
    conn = AsyncMock()
    pool.acquire = MagicMock(return_value=AsyncContextManagerMock(conn))
    return pool, conn


class TestGenerateAndStoreSummary:
    @pytest.mark.asyncio
    async def test_skips_short_conversations(self, mock_db):
        pool, conn = mock_db
        conn.fetch = AsyncMock(return_value=[
            {"role": "user", "content": "hi"},
            {"role": "assistant", "content": "hello"},
        ])

        await generate_and_store_summary(pool, "conv-1", "session-1", "fake-key")

        # Should not call Anthropic or insert summary
        conn.execute.assert_not_called()

    @pytest.mark.asyncio
    async def test_generates_and_stores_summary(self, mock_db):
        pool, conn = mock_db
        conn.fetch = AsyncMock(return_value=[
            {"role": "user", "content": "What's the weather?"},
            {"role": "assistant", "content": "It's sunny and 75 degrees."},
            {"role": "user", "content": "Thanks, save that."},
            {"role": "assistant", "content": "Got it."},
        ])

        mock_client = AsyncMock()
        mock_client.messages.create = AsyncMock(return_value=MagicMock(
            content=[MagicMock(text="User asked about weather. It was sunny and 75 degrees.")]
        ))

        with patch("server.db.summarizer.anthropic.AsyncAnthropic", return_value=mock_client):
            await generate_and_store_summary(pool, "conv-1", "session-1", "fake-key")

        conn.execute.assert_called_once()
        call_args = conn.execute.call_args
        assert "INSERT INTO conversation_summaries" in call_args[0][0]
        assert call_args[0][1] == "conv-1"
        assert call_args[0][2] == "session-1"
        assert "weather" in call_args[0][3].lower()
        assert call_args[0][4] == 4  # message_count

    @pytest.mark.asyncio
    async def test_handles_anthropic_failure(self, mock_db):
        pool, conn = mock_db
        conn.fetch = AsyncMock(return_value=[
            {"role": "user", "content": "msg1"},
            {"role": "assistant", "content": "msg2"},
            {"role": "user", "content": "msg3"},
        ])

        mock_client = AsyncMock()
        mock_client.messages.create = AsyncMock(side_effect=Exception("API error"))

        with patch("server.db.summarizer.anthropic.AsyncAnthropic", return_value=mock_client):
            # Should not raise — failures are logged and skipped
            await generate_and_store_summary(pool, "conv-1", "session-1", "fake-key")

        conn.execute.assert_not_called()

    @pytest.mark.asyncio
    async def test_handles_db_fetch_failure(self, mock_db):
        pool, conn = mock_db
        conn.fetch = AsyncMock(side_effect=Exception("DB error"))

        # Should not raise
        await generate_and_store_summary(pool, "conv-1", "session-1", "fake-key")
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
pytest tests/test_summarizer.py -v
```

Expected: `ModuleNotFoundError: No module named 'server.db.summarizer'`

- [ ] **Step 3: Write the implementation**

Create `server/db/summarizer.py`:

```python
"""End-of-session conversation summarizer.

After a session ends, fetches all messages and generates a compact summary
using Claude Haiku. The summary is stored in conversation_summaries for
context hydration in future sessions.
"""

import asyncio
import logging

import anthropic

logger = logging.getLogger("jarvis.db.summarizer")

MIN_MESSAGES = 3
SUMMARY_MAX_TOKENS = 300
SUMMARY_TIMEOUT = 10

SUMMARY_PROMPT = (
    "Summarize this conversation in 3-5 sentences. "
    "Focus on topics discussed, decisions made, and any facts "
    "the user asked you to remember. Be factual and concise."
)


async def generate_and_store_summary(
    db_pool,
    conversation_id: str,
    session_token: str,
    anthropic_api_key: str,
) -> None:
    """Generate a summary for a completed conversation and store it.

    Skips conversations with fewer than MIN_MESSAGES messages.
    Failures are logged but never raised — raw messages remain
    available via search_memory regardless.
    """
    try:
        async with db_pool.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT role, content FROM messages
                WHERE conversation_id = $1
                ORDER BY created_at ASC
                """,
                conversation_id,
            )
    except Exception as e:
        logger.error("Failed to fetch messages for summary: %s", e)
        return

    if len(rows) < MIN_MESSAGES:
        logger.info(
            "Skipping summary for conversation %s (%d messages < %d)",
            conversation_id, len(rows), MIN_MESSAGES,
        )
        return

    # Build transcript for summarization
    transcript = "\n".join(f"{row['role']}: {row['content']}" for row in rows)

    try:
        client = anthropic.AsyncAnthropic(api_key=anthropic_api_key)
        response = await asyncio.wait_for(
            client.messages.create(
                model="claude-haiku-4-5-20251001",
                max_tokens=SUMMARY_MAX_TOKENS,
                messages=[
                    {"role": "user", "content": f"{SUMMARY_PROMPT}\n\n{transcript}"}
                ],
            ),
            timeout=SUMMARY_TIMEOUT,
        )
        summary = response.content[0].text
    except Exception as e:
        logger.error("Failed to generate summary for conversation %s: %s", conversation_id, e)
        return

    try:
        async with db_pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO conversation_summaries
                    (conversation_id, session_token, summary, message_count)
                VALUES ($1, $2, $3, $4)
                """,
                conversation_id,
                session_token,
                summary,
                len(rows),
            )
        logger.info("Stored summary for conversation %s (%d messages)", conversation_id, len(rows))
    except Exception as e:
        logger.error("Failed to store summary for conversation %s: %s", conversation_id, e)
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
pytest tests/test_summarizer.py -v
```

Expected: All 4 tests pass.

- [ ] **Step 5: Wire into `_run_pipeline_safe`**

In `server/main.py`, update the `finally` block in `_run_pipeline_safe` to also generate the summary. Add the import at the top of the function and extend the finally block:

```python
async def _run_pipeline_safe(
    room_url, token, config, orchestrator, session_token,
    conversation_id=None, db_pool=None,
):
    """Run pipeline with error handling and conversation lifecycle."""
    try:
        from server.pipeline import create_and_run_pipeline
        await create_and_run_pipeline(
            room_url, token, config, orchestrator, session_token,
            conversation_id=conversation_id,
            db_pool=db_pool,
        )
    except Exception as e:
        logger.error("Pipeline error for session %s: %s", session_token, e, exc_info=True)
    finally:
        if db_pool and conversation_id:
            try:
                async with db_pool.acquire() as conn:
                    await conn.execute(
                        "UPDATE conversations SET ended_at = NOW() WHERE id = $1",
                        conversation_id,
                    )
                logger.info("Closed conversation %s", conversation_id)
            except Exception as e:
                logger.warning("Failed to close conversation: %s", e)

            # Generate summary (runs after user disconnected — no latency impact)
            try:
                from server.db.summarizer import generate_and_store_summary
                await generate_and_store_summary(
                    db_pool, conversation_id, session_token, config.anthropic_api_key,
                )
            except Exception as e:
                logger.warning("Summary generation failed: %s", e)
```

- [ ] **Step 6: Commit**

```bash
git add server/db/summarizer.py tests/test_summarizer.py server/main.py
git commit -m "feat(memory): generate conversation summary after session ends"
```

---

### Task 5: Context Hydration — Load Prior Context at Session Start

**Files:**
- Create: `tests/test_context_hydration.py`
- Modify: `server/db/pool.py` (add `load_session_context`)
- Modify: `server/pipeline.py:119` (inject context into system prompt)

**Context:** When a returning user connects, we load their most recent conversation summary + last 10 messages and prepend it to the system prompt. This gives Claude awareness of prior interactions without an extra LLM call.

- [ ] **Step 1: Write failing tests**

Create `tests/test_context_hydration.py`:

```python
import pytest
from unittest.mock import AsyncMock, MagicMock
from datetime import datetime, timezone

from server.db.pool import load_session_context


class AsyncContextManagerMock:
    def __init__(self, conn):
        self.conn = conn
    async def __aenter__(self):
        return self.conn
    async def __aexit__(self, *args):
        pass


@pytest.fixture
def mock_db():
    pool = MagicMock()
    conn = AsyncMock()
    pool.acquire = MagicMock(return_value=AsyncContextManagerMock(conn))
    return pool, conn


class TestLoadSessionContext:
    @pytest.mark.asyncio
    async def test_returns_none_for_new_user(self, mock_db):
        pool, conn = mock_db
        conn.fetchrow = AsyncMock(return_value=None)

        result = await load_session_context(pool, "new-session")
        assert result is None

    @pytest.mark.asyncio
    async def test_returns_summary_and_recent_messages(self, mock_db):
        pool, conn = mock_db

        # Mock summary query
        conn.fetchrow = AsyncMock(return_value={
            "summary": "User asked about weather in Houston. It was sunny.",
            "created_at": datetime(2026, 3, 29, 15, 0, tzinfo=timezone.utc),
            "conversation_id": "conv-old",
        })

        # Mock recent messages query
        conn.fetch = AsyncMock(return_value=[
            {"role": "user", "content": "What's the weather?", "created_at": datetime(2026, 3, 29, 15, 1, tzinfo=timezone.utc)},
            {"role": "assistant", "content": "It's sunny and 82 degrees in Houston.", "created_at": datetime(2026, 3, 29, 15, 1, tzinfo=timezone.utc)},
        ])

        result = await load_session_context(pool, "session-123")

        assert result is not None
        assert "Prior Context" in result
        assert "weather" in result.lower()
        assert "sunny" in result.lower()
        assert "What's the weather?" in result

    @pytest.mark.asyncio
    async def test_summary_only_no_messages(self, mock_db):
        pool, conn = mock_db
        conn.fetchrow = AsyncMock(return_value={
            "summary": "Discussed production metrics.",
            "created_at": datetime(2026, 3, 29, 15, 0, tzinfo=timezone.utc),
            "conversation_id": "conv-old",
        })
        conn.fetch = AsyncMock(return_value=[])

        result = await load_session_context(pool, "session-123")

        assert result is not None
        assert "production metrics" in result.lower()

    @pytest.mark.asyncio
    async def test_truncates_long_messages(self, mock_db):
        pool, conn = mock_db
        conn.fetchrow = AsyncMock(return_value={
            "summary": "Short summary.",
            "created_at": datetime(2026, 3, 29, 15, 0, tzinfo=timezone.utc),
            "conversation_id": "conv-old",
        })
        conn.fetch = AsyncMock(return_value=[
            {"role": "user", "content": "x" * 1000, "created_at": datetime(2026, 3, 29, 15, 1, tzinfo=timezone.utc)},
        ])

        result = await load_session_context(pool, "session-123")

        # Individual messages should be truncated to keep total budget reasonable
        assert len(result) < 2500  # ~800 tokens * 3 chars/token, with margin

    @pytest.mark.asyncio
    async def test_db_failure_returns_none(self, mock_db):
        pool, conn = mock_db
        conn.fetchrow = AsyncMock(side_effect=Exception("DB error"))

        result = await load_session_context(pool, "session-123")
        assert result is None
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
pytest tests/test_context_hydration.py -v
```

Expected: `ImportError: cannot import name 'load_session_context' from 'server.db.pool'`

- [ ] **Step 3: Write the implementation**

Add the following function to the end of `server/db/pool.py`:

```python
MAX_MESSAGE_CHARS = 300
MAX_RECENT_MESSAGES = 10


async def load_session_context(pool, session_token: str) -> str | None:
    """Load prior conversation context for a returning user.

    Returns a formatted string to prepend to the system prompt, or None
    if no prior history exists.
    """
    try:
        async with pool.acquire() as conn:
            # Get most recent summary
            summary_row = await conn.fetchrow(
                """
                SELECT summary, created_at, conversation_id
                FROM conversation_summaries
                WHERE session_token = $1
                ORDER BY created_at DESC
                LIMIT 1
                """,
                session_token,
            )

            if not summary_row:
                return None

            # Get recent messages from that conversation
            messages = await conn.fetch(
                """
                SELECT role, content, created_at
                FROM messages
                WHERE conversation_id = $1
                ORDER BY created_at DESC
                LIMIT $2
                """,
                summary_row["conversation_id"],
                MAX_RECENT_MESSAGES,
            )
            # Reverse to chronological order
            messages = list(reversed(messages))

    except Exception as e:
        logger.error("Failed to load session context: %s", e)
        return None

    # Build context string
    date_str = summary_row["created_at"].strftime("%B %d")
    parts = [
        "## Prior Context",
        f"Summary of your last conversation with this user (from {date_str}):",
        summary_row["summary"],
    ]

    if messages:
        parts.append("\nRecent messages:")
        for msg in messages:
            content = msg["content"]
            if len(content) > MAX_MESSAGE_CHARS:
                content = content[:MAX_MESSAGE_CHARS] + "..."
            role_label = "User" if msg["role"] == "user" else "Assistant"
            parts.append(f"- {role_label}: {content}")

    return "\n".join(parts)
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
pytest tests/test_context_hydration.py -v
```

Expected: All 5 tests pass.

- [ ] **Step 5: Wire context hydration into the pipeline**

In `server/pipeline.py`, update `create_and_run_pipeline` to accept and use `prior_context`:

Change the function signature to add `prior_context: str | None = None`:

```python
async def create_and_run_pipeline(
    room_url: str,
    token: str,
    config: Config,
    orchestrator: Orchestrator,
    session_token: str,
    conversation_id: str | None = None,
    db_pool=None,
    prior_context: str | None = None,
):
```

Change line 119 from:
```python
    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
```

To:
```python
    system_content = SYSTEM_PROMPT
    if prior_context:
        system_content = prior_context + "\n\n" + SYSTEM_PROMPT
    messages = [{"role": "system", "content": system_content}]
```

- [ ] **Step 6: Load context in `handle_connect` and pass to pipeline**

In `server/main.py`, after the conversation creation block and before spawning the pipeline, add:

```python
    # Load prior context for returning users
    prior_context = None
    if db_pool:
        try:
            from server.db.pool import load_session_context
            prior_context = await load_session_context(db_pool, session_token)
            if prior_context:
                logger.info("Loaded prior context for session %s", session_token)
        except Exception as e:
            logger.warning("Failed to load prior context: %s", e)
```

And pass it to `_run_pipeline_safe`:

```python
        asyncio.create_task(
            _run_pipeline_safe(
                room_url=room.url,
                token=token,
                config=config,
                orchestrator=orchestrator,
                session_token=session_token,
                conversation_id=str(conversation_id) if conversation_id else None,
                db_pool=db_pool,
                prior_context=prior_context,
            )
        )
```

Update `_run_pipeline_safe` signature to accept and forward `prior_context`:

```python
async def _run_pipeline_safe(
    room_url, token, config, orchestrator, session_token,
    conversation_id=None, db_pool=None, prior_context=None,
):
```

And pass it through to `create_and_run_pipeline`:

```python
        await create_and_run_pipeline(
            room_url, token, config, orchestrator, session_token,
            conversation_id=conversation_id,
            db_pool=db_pool,
            prior_context=prior_context,
        )
```

- [ ] **Step 7: Commit**

```bash
git add server/db/pool.py tests/test_context_hydration.py server/pipeline.py server/main.py
git commit -m "feat(memory): hydrate context with prior session summary at connect"
```

---

### Task 6: Context Window Manager — Within-Session Compaction

**Files:**
- Create: `tests/test_context_manager.py`
- Create: `server/processors/context_manager.py`
- Modify: `server/pipeline.py` (add to pipeline)

**Context:** During long sessions, messages accumulate in `OpenAILLMContext`. We need to monitor estimated token usage and compact older messages by summarizing them when approaching the limit. The manager observes `LLMFullResponseEndFrame` to check after each response.

- [ ] **Step 1: Write failing tests**

Create `tests/test_context_manager.py`:

```python
import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from pipecat.frames.frames import (
    Frame,
    LLMFullResponseEndFrame,
    TextFrame,
)
from pipecat.processors.frame_processor import FrameDirection

from server.processors.context_manager import ContextWindowManager, estimate_tokens


class TestEstimateTokens:
    def test_empty_messages(self):
        assert estimate_tokens([]) == 0

    def test_estimates_by_char_count(self):
        messages = [
            {"role": "system", "content": "a" * 400},  # ~100 tokens
            {"role": "user", "content": "b" * 200},      # ~50 tokens
        ]
        result = estimate_tokens(messages)
        assert result == 150

    def test_handles_non_string_content(self):
        messages = [
            {"role": "system", "content": "hello"},
            {"role": "user", "content": 123},  # non-string
        ]
        # Should not raise
        result = estimate_tokens(messages)
        assert result > 0


class TestContextWindowManager:
    @pytest.mark.asyncio
    async def test_no_compaction_under_threshold(self):
        context = MagicMock()
        context.get_messages.return_value = [
            {"role": "system", "content": "You are Jarvis."},
            {"role": "user", "content": "Hello"},
            {"role": "assistant", "content": "Hi there!"},
        ]

        manager = ContextWindowManager(
            context=context,
            anthropic_api_key="fake-key",
            max_tokens=1000,
        )
        manager.push_frame = AsyncMock()

        await manager.process_frame(LLMFullResponseEndFrame(), FrameDirection.DOWNSTREAM)

        # Context should not be modified
        context.set_messages.assert_not_called()
        manager.push_frame.assert_called()

    @pytest.mark.asyncio
    async def test_compaction_over_threshold(self):
        # System prompt + many messages to exceed threshold
        messages = [{"role": "system", "content": "You are Jarvis."}]
        for i in range(20):
            messages.append({"role": "user", "content": f"Question {i} " + "x" * 200})
            messages.append({"role": "assistant", "content": f"Answer {i} " + "y" * 200})

        context = MagicMock()
        context.get_messages.return_value = list(messages)

        mock_client = AsyncMock()
        mock_client.messages.create = AsyncMock(return_value=MagicMock(
            content=[MagicMock(text="Summary of older conversation.")]
        ))

        manager = ContextWindowManager(
            context=context,
            anthropic_api_key="fake-key",
            max_tokens=500,  # Low threshold to trigger compaction
        )
        manager.push_frame = AsyncMock()

        with patch("server.processors.context_manager.anthropic.AsyncAnthropic", return_value=mock_client):
            await manager.process_frame(LLMFullResponseEndFrame(), FrameDirection.DOWNSTREAM)

        context.set_messages.assert_called_once()
        new_messages = context.set_messages.call_args[0][0]
        # Should have: system prompt + summary message + recent messages
        assert new_messages[0]["role"] == "system"
        assert any("Summary of older conversation" in m.get("content", "") for m in new_messages)
        # Should be shorter than original
        assert len(new_messages) < len(messages)

    @pytest.mark.asyncio
    async def test_preserves_recent_turn(self):
        messages = [
            {"role": "system", "content": "You are Jarvis."},
        ]
        # Add enough old messages to exceed threshold
        for i in range(15):
            messages.append({"role": "user", "content": f"Old question {i} " + "x" * 200})
            messages.append({"role": "assistant", "content": f"Old answer {i} " + "y" * 200})
        # Most recent turn
        messages.append({"role": "user", "content": "Latest question"})
        messages.append({"role": "assistant", "content": "Latest answer"})

        context = MagicMock()
        context.get_messages.return_value = list(messages)

        mock_client = AsyncMock()
        mock_client.messages.create = AsyncMock(return_value=MagicMock(
            content=[MagicMock(text="Summary")]
        ))

        manager = ContextWindowManager(
            context=context,
            anthropic_api_key="fake-key",
            max_tokens=500,
        )
        manager.push_frame = AsyncMock()

        with patch("server.processors.context_manager.anthropic.AsyncAnthropic", return_value=mock_client):
            await manager.process_frame(LLMFullResponseEndFrame(), FrameDirection.DOWNSTREAM)

        new_messages = context.set_messages.call_args[0][0]
        # Last two messages (current turn) must be preserved
        assert new_messages[-1]["content"] == "Latest answer"
        assert new_messages[-2]["content"] == "Latest question"

    @pytest.mark.asyncio
    async def test_compaction_failure_passes_through(self):
        messages = [{"role": "system", "content": "x" * 4000}]
        for i in range(10):
            messages.append({"role": "user", "content": "q" * 200})
            messages.append({"role": "assistant", "content": "a" * 200})

        context = MagicMock()
        context.get_messages.return_value = list(messages)

        mock_client = AsyncMock()
        mock_client.messages.create = AsyncMock(side_effect=Exception("API error"))

        manager = ContextWindowManager(
            context=context,
            anthropic_api_key="fake-key",
            max_tokens=500,
        )
        manager.push_frame = AsyncMock()

        with patch("server.processors.context_manager.anthropic.AsyncAnthropic", return_value=mock_client):
            # Should not raise
            await manager.process_frame(LLMFullResponseEndFrame(), FrameDirection.DOWNSTREAM)

        # Context left unchanged
        context.set_messages.assert_not_called()
        # Frame still passed through
        manager.push_frame.assert_called()

    @pytest.mark.asyncio
    async def test_ignores_non_response_end_frames(self):
        context = MagicMock()
        manager = ContextWindowManager(
            context=context,
            anthropic_api_key="fake-key",
            max_tokens=1000,
        )
        manager.push_frame = AsyncMock()

        await manager.process_frame(TextFrame(text="hello"), FrameDirection.DOWNSTREAM)

        context.get_messages.assert_not_called()
        manager.push_frame.assert_called()
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
pytest tests/test_context_manager.py -v
```

Expected: `ModuleNotFoundError: No module named 'server.processors.context_manager'`

- [ ] **Step 3: Write the implementation**

Create `server/processors/context_manager.py`:

```python
"""Context window manager: compacts old messages when approaching token limit.

Monitors the OpenAILLMContext after each LLM response. When estimated token
usage exceeds the configured threshold, summarizes the oldest messages and
replaces them with a compact summary, preserving the system prompt and
recent turn.
"""

import asyncio
import logging

import anthropic

from pipecat.frames.frames import Frame, LLMFullResponseEndFrame
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

logger = logging.getLogger("jarvis.processors.context_manager")

COMPACTION_RATIO = 0.8  # Trigger at 80% of max_tokens
KEEP_RECENT = 4  # Keep last N messages (2 turns) untouched
SUMMARY_MAX_TOKENS = 200


def estimate_tokens(messages: list[dict]) -> int:
    """Estimate token count from messages using chars/4 heuristic."""
    total_chars = 0
    for msg in messages:
        content = msg.get("content", "")
        if isinstance(content, str):
            total_chars += len(content)
        else:
            total_chars += len(str(content))
    return total_chars // 4


class ContextWindowManager(FrameProcessor):
    """Monitor context size and compact when approaching the token limit."""

    def __init__(self, context, anthropic_api_key: str, max_tokens: int = 160000, **kwargs):
        super().__init__(**kwargs)
        self._context = context
        self._api_key = anthropic_api_key
        self._max_tokens = max_tokens
        self._threshold = int(max_tokens * COMPACTION_RATIO)

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)

        if isinstance(frame, LLMFullResponseEndFrame):
            await self._check_and_compact()

        await self.push_frame(frame, direction)

    async def _check_and_compact(self):
        messages = self._context.get_messages()
        estimated = estimate_tokens(messages)

        if estimated <= self._threshold:
            return

        logger.info(
            "Context at ~%d tokens (threshold %d), compacting...",
            estimated, self._threshold,
        )

        # Split: system prompt | old messages to summarize | recent messages to keep
        system_msg = messages[0]  # Always system prompt
        keep_recent = messages[-KEEP_RECENT:] if len(messages) > KEEP_RECENT + 1 else []
        to_summarize = messages[1:-KEEP_RECENT] if keep_recent else messages[1:]

        if len(to_summarize) < 2:
            return  # Not enough to summarize

        # Build transcript for summarization
        transcript = "\n".join(
            f"{m['role']}: {m['content']}" for m in to_summarize
            if isinstance(m.get("content"), str)
        )

        try:
            client = anthropic.AsyncAnthropic(api_key=self._api_key)
            response = await asyncio.wait_for(
                client.messages.create(
                    model="claude-haiku-4-5-20251001",
                    max_tokens=SUMMARY_MAX_TOKENS,
                    messages=[{
                        "role": "user",
                        "content": (
                            "Summarize this conversation segment in 2-3 sentences. "
                            "Preserve key facts, decisions, and any data the user referenced.\n\n"
                            f"{transcript}"
                        ),
                    }],
                ),
                timeout=10,
            )
            summary = response.content[0].text
        except Exception as e:
            logger.error("Context compaction summarization failed: %s", e)
            return  # Leave context unchanged

        # Rebuild context: system + summary + recent
        new_messages = [
            system_msg,
            {"role": "assistant", "content": f"[Earlier conversation summary] {summary}"},
            *keep_recent,
        ]

        self._context.set_messages(new_messages)
        logger.info(
            "Compacted context: %d messages -> %d messages (~%d tokens -> ~%d tokens)",
            len(messages), len(new_messages), estimated, estimate_tokens(new_messages),
        )
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
pytest tests/test_context_manager.py -v
```

Expected: All 6 tests pass.

- [ ] **Step 5: Wire into the pipeline**

In `server/pipeline.py`, add the import:

```python
from server.processors.context_manager import ContextWindowManager
```

After the message persister setup (the `if db_pool and conversation_id:` block), add:

```python
    # Context window manager
    context_window_manager = ContextWindowManager(
        context=context,
        anthropic_api_key=config.anthropic_api_key,
    )
```

Add it to the pipeline list, after `context_aggregator.assistant()` (and after the assistant persister if present):

```python
    if assistant_persister:
        pipeline_processors.append(assistant_persister)
    pipeline_processors.append(context_window_manager)
```

- [ ] **Step 6: Commit**

```bash
git add server/processors/context_manager.py tests/test_context_manager.py server/pipeline.py
git commit -m "feat(memory): add context window manager for within-session compaction"
```

---

### Task 7: Enhanced `search_memory` — UNION over Messages and Summaries

**Files:**
- Create: `tests/test_memory_search.py`
- Modify: `server/agents/memory_search.py`

**Context:** The existing `MemorySearchAgent` only searches the `messages` table. We need to also search `conversation_summaries` so that older sessions are findable by topic even if specific keyword matches are sparse in individual messages.

- [ ] **Step 1: Write failing tests**

Create `tests/test_memory_search.py`:

```python
import pytest
from unittest.mock import AsyncMock, MagicMock
from datetime import datetime, timezone

from server.agents.memory_search import MemorySearchAgent


class AsyncContextManagerMock:
    def __init__(self, conn):
        self.conn = conn
    async def __aenter__(self):
        return self.conn
    async def __aexit__(self, *args):
        pass


@pytest.fixture
def mock_db():
    pool = MagicMock()
    conn = AsyncMock()
    pool.acquire = MagicMock(return_value=AsyncContextManagerMock(conn))
    return pool, conn


class TestMemorySearchUnion:
    @pytest.mark.asyncio
    async def test_returns_results_from_both_tables(self, mock_db):
        pool, conn = mock_db
        conn.fetch = AsyncMock(return_value=[
            {
                "role": "user",
                "content": "What's the weather in Houston?",
                "created_at": datetime(2026, 3, 29, 15, 0, tzinfo=timezone.utc),
                "source": "message",
            },
            {
                "role": "assistant",
                "content": "User discussed weather in Houston. Temperature was 82 degrees.",
                "created_at": datetime(2026, 3, 28, 10, 0, tzinfo=timezone.utc),
                "source": "summary",
            },
        ])

        agent = MemorySearchAgent(pool)
        result = await agent.execute({"query": "weather Houston", "session_token": "s1"})

        assert result.success
        assert "weather" in result.data.lower()
        # Verify the UNION query was used (both tables referenced)
        query_sql = conn.fetch.call_args[0][0]
        assert "conversation_summaries" in query_sql
        assert "UNION ALL" in query_sql

    @pytest.mark.asyncio
    async def test_no_results(self, mock_db):
        pool, conn = mock_db
        conn.fetch = AsyncMock(return_value=[])

        agent = MemorySearchAgent(pool)
        result = await agent.execute({"query": "nonexistent topic", "session_token": "s1"})

        assert result.success
        assert "No matching" in result.data

    @pytest.mark.asyncio
    async def test_empty_query(self, mock_db):
        pool, conn = mock_db
        agent = MemorySearchAgent(pool)
        result = await agent.execute({"query": "", "session_token": "s1"})

        assert not result.success
        assert "No search query" in result.error

    @pytest.mark.asyncio
    async def test_summary_results_labeled(self, mock_db):
        pool, conn = mock_db
        conn.fetch = AsyncMock(return_value=[
            {
                "role": "assistant",
                "content": "Discussed sensor readings for Line 4.",
                "created_at": datetime(2026, 3, 20, 10, 0, tzinfo=timezone.utc),
                "source": "summary",
            },
        ])

        agent = MemorySearchAgent(pool)
        result = await agent.execute({"query": "sensor Line 4", "session_token": "s1"})

        assert result.success
        assert "session summary" in result.data.lower()
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
pytest tests/test_memory_search.py -v
```

Expected: Failures — the current `MemorySearchAgent` doesn't use a UNION query or return `source` field.

- [ ] **Step 3: Update the implementation**

Replace the contents of `server/agents/memory_search.py`:

```python
"""Memory search agent: full-text search over past conversations and summaries."""

import logging

from server.orchestrator.base import AgentResult, BaseAgent

logger = logging.getLogger("jarvis.agents.memory_search")


class MemorySearchAgent(BaseAgent):
    name = "search_memory"
    description = "Search past conversations by topic"

    def __init__(self, db_pool):
        self.db_pool = db_pool

    async def execute(self, params: dict) -> AgentResult:
        query = params.get("query", "").strip()
        session_token = params.get("session_token", "")

        if not query:
            return AgentResult(error="No search query provided")

        try:
            async with self.db_pool.acquire() as conn:
                rows = await conn.fetch(
                    """
                    SELECT role, content, created_at, source FROM (
                        SELECT m.role, m.content, m.created_at, 'message' as source
                        FROM messages m
                        JOIN conversations c ON c.id = m.conversation_id
                        WHERE c.session_token = $1
                          AND to_tsvector('english', m.content) @@ plainto_tsquery('english', $2)

                        UNION ALL

                        SELECT 'assistant' as role, summary as content, created_at, 'summary' as source
                        FROM conversation_summaries
                        WHERE session_token = $1
                          AND to_tsvector('english', summary) @@ plainto_tsquery('english', $2)
                    ) combined
                    ORDER BY created_at DESC
                    LIMIT 10
                    """,
                    session_token,
                    query,
                )

                if not rows:
                    return AgentResult(data="No matching conversations found.")

                results = []
                for row in rows:
                    ts = row["created_at"].strftime("%Y-%m-%d %H:%M")
                    if row["source"] == "summary":
                        results.append(f"[{ts}] (session summary): {row['content']}")
                    else:
                        results.append(f"[{ts}] {row['role']}: {row['content']}")

                return AgentResult(data="\n".join(results))

        except Exception as e:
            logger.error("Memory search failed: %s", e)
            return AgentResult(error=f"Memory search unavailable: {e}")
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
pytest tests/test_memory_search.py -v
```

Expected: All 4 tests pass.

- [ ] **Step 5: Run all existing tests to ensure no regressions**

```bash
pytest tests/ -v --ignore=tests/e2e.spec.js --ignore=tests/e2e_stop.spec.js
```

Expected: All tests pass (weather tests + new memory tests).

- [ ] **Step 6: Commit**

```bash
git add server/agents/memory_search.py tests/test_memory_search.py
git commit -m "feat(memory): enhance search_memory to include conversation summaries"
```

---

### Task 8: Final Integration Verification

**Files:**
- All files from Tasks 1-7

This task verifies everything works together.

- [ ] **Step 1: Run the full test suite**

```bash
pytest tests/ -v --ignore=tests/e2e.spec.js --ignore=tests/e2e_stop.spec.js
```

Expected: All tests pass.

- [ ] **Step 2: Verify imports and wiring**

```bash
python -c "
from server.processors.message_persister import MessagePersister
from server.processors.context_manager import ContextWindowManager
from server.db.summarizer import generate_and_store_summary
from server.db.pool import load_session_context
from server.agents.memory_search import MemorySearchAgent
print('All imports successful')
"
```

Expected: `All imports successful`

- [ ] **Step 3: Verify pipeline construction doesn't crash (without DB)**

```bash
python -c "
import os
os.environ.setdefault('ANTHROPIC_API_KEY', 'test')
os.environ.setdefault('OPENAI_API_KEY', 'test')
os.environ.setdefault('DAILY_API_KEY', 'test')
os.environ.setdefault('APP_SECRET', 'test')
from server.config import Config
config = Config()
from server.main import build_orchestrator
orch = build_orchestrator(config, db_pool=None)
print(f'Orchestrator built with agents: {list(orch.agents.keys())}')
"
```

Expected: Orchestrator builds without error (memory agents excluded since no db_pool).

- [ ] **Step 4: Commit any final fixes**

If any issues were found, fix and commit:

```bash
git add -A
git commit -m "fix(memory): integration fixes for conversation memory persistence"
```

Only commit if there are actual changes. If everything passed, skip this step.
