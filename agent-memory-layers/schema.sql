CREATE SCHEMA IF NOT EXISTS app;

-- Semantic preference memory.
CREATE TABLE IF NOT EXISTS app.memory_items (
    tenant_id text NOT NULL,
    account_id text NOT NULL,
    memory_key text NOT NULL CHECK (memory_key = 'response_style'),
    value text NOT NULL CHECK (value IN ('concise', 'detailed')),
    revision integer NOT NULL DEFAULT 1 CHECK (revision > 0),
    source_ref text NOT NULL,
    approved_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL,
    PRIMARY KEY (tenant_id, account_id, memory_key)
);

-- Episodic memory: past workflow outcomes for a case.
CREATE TABLE IF NOT EXISTS app.episodes (
    tenant_id text NOT NULL,
    account_id text NOT NULL,
    event_id text NOT NULL,
    case_id text NOT NULL,
    outcome text NOT NULL CHECK (outcome IN ('review_drafted', 'preference_approved')),
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL DEFAULT now() + interval '30 days',
    PRIMARY KEY (tenant_id, account_id, event_id)
);

CREATE INDEX IF NOT EXISTS episodes_recent
    ON app.episodes (tenant_id, account_id, created_at DESC);

-- Procedural memory: approved how-to playbooks.
CREATE TABLE IF NOT EXISTS app.procedures (
    tenant_id text NOT NULL,
    account_id text NOT NULL,
    procedure_key text NOT NULL CHECK (procedure_key = 'billing_review'),
    steps jsonb NOT NULL,
    revision integer NOT NULL DEFAULT 1 CHECK (revision > 0),
    source_ref text NOT NULL,
    expires_at timestamptz NOT NULL,
    PRIMARY KEY (tenant_id, account_id, procedure_key)
);

-- Conversation turns used as input to durable summaries.
CREATE TABLE IF NOT EXISTS app.conversation_turns (
    tenant_id text NOT NULL,
    account_id text NOT NULL,
    thread_id text NOT NULL,
    turn_index integer NOT NULL CHECK (turn_index > 0),
    role text NOT NULL CHECK (role IN ('user', 'assistant')),
    content text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, account_id, thread_id, turn_index)
);

-- Conversation summary memory in shared storage.
CREATE TABLE IF NOT EXISTS app.conversation_summaries (
    tenant_id text NOT NULL,
    account_id text NOT NULL,
    thread_id text NOT NULL,
    summary_text text NOT NULL,
    source_turn_count integer NOT NULL CHECK (source_turn_count > 0),
    revision integer NOT NULL DEFAULT 1 CHECK (revision > 0),
    updated_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL,
    PRIMARY KEY (tenant_id, account_id, thread_id)
);
