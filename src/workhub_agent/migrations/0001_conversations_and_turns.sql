-- Conversations and turns, as first created by ConversationStore.ensure_schema.
-- Uses IF NOT EXISTS so databases set up before versioned migrations adopt it as a no-op.

CREATE TABLE IF NOT EXISTS agent.conversations (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id         bigint NOT NULL,
    company_id      bigint NOT NULL,
    title           text,
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now(),
    deleted_at      timestamptz
);

CREATE INDEX IF NOT EXISTS conversations_by_user
    ON agent.conversations (user_id, updated_at DESC) WHERE deleted_at IS NULL;

CREATE TABLE IF NOT EXISTS agent.turns (
    id                  bigserial PRIMARY KEY,
    conversation_id     uuid NOT NULL REFERENCES agent.conversations(id),
    run_id              text NOT NULL UNIQUE,
    user_id             bigint NOT NULL,
    permission          smallint NOT NULL,
    question            text NOT NULL,
    answer              text,
    outcome             text NOT NULL CHECK (outcome IN ('completed', 'failed', 'cancelled')),
    error               text,
    tools_used          text[] NOT NULL DEFAULT '{}',
    model_calls         int NOT NULL,
    input_tokens        int NOT NULL,
    output_tokens       int NOT NULL,
    duration_ms         int NOT NULL,
    worker_pid          int NOT NULL,
    created_at          timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS turns_by_conversation ON agent.turns (conversation_id, id);
