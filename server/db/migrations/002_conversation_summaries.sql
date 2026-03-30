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
