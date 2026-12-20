-- Run as the owner of a dedicated COSA database.
CREATE TABLE IF NOT EXISTS memories (
    id BIGSERIAL PRIMARY KEY,
    user_id TEXT NOT NULL CHECK (char_length(user_id) BETWEEN 1 AND 128),
    content TEXT NOT NULL CHECK (char_length(content) BETWEEN 1 AND 4000),
    category TEXT NOT NULL DEFAULT 'general',
    importance SMALLINT NOT NULL DEFAULT 1,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS memories_owner_time ON memories(user_id, created_at DESC, id DESC);
