-- State and log of the agent runs. Used only when AGENTS_ENABLED=true; the rest of the app never touches it.
CREATE SCHEMA IF NOT EXISTS agent;

CREATE TABLE IF NOT EXISTS agent.run (
    run_id      bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    question    text        NOT NULL,
    invoice_id  bigint,                                    -- optional: the invoice the question is about
    asked_by    text        NOT NULL,
    status      text        NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'running', 'done', 'failed')),
    answer      text,
    error       text,
    model       text,                                      -- 'none' = collected without a language model
    cost_eur    numeric(10, 5),                            -- estimate from the tokens
    created_at  timestamptz NOT NULL DEFAULT now(),
    updated_at  timestamptz NOT NULL DEFAULT now(),        -- moves with every step
    finished_at timestamptz
);

-- One row per step, written when the step starts and completed when it ends. The UI reads it while the run is going.
CREATE TABLE IF NOT EXISTS agent.step (
    step_id       bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id        bigint      NOT NULL REFERENCES agent.run ON DELETE CASCADE,
    agent         text        NOT NULL,                    -- supervisor, sap, invoice, policy, review
    kind          text        NOT NULL CHECK (kind IN ('decision', 'agent', 'tool', 'answer')),
    name          text        NOT NULL,
    input         text,                                    -- shortened, IBANs are masked
    output        text,
    status        text        NOT NULL DEFAULT 'running' CHECK (status IN ('running', 'ok', 'error')),
    error         text,
    input_tokens  int         NOT NULL DEFAULT 0,
    output_tokens int         NOT NULL DEFAULT 0,
    started_at    timestamptz NOT NULL DEFAULT now(),
    duration_ms   int
);
CREATE INDEX IF NOT EXISTS ix_step_run ON agent.step (run_id, step_id);

-- LangGraph saves the state of a run here after every step, so a stopped run can go on where it was.
-- These are the tables of langgraph-checkpoint-postgres 3.x (migrations 0 to 9). They are created here and not by the
-- library, because then the agent needs no right to create tables. agents/tests checks that the versions still match.
CREATE TABLE IF NOT EXISTS agent.checkpoint_migrations (v int PRIMARY KEY);
CREATE TABLE IF NOT EXISTS agent.checkpoints (
    thread_id            text  NOT NULL,
    checkpoint_ns        text  NOT NULL DEFAULT '',
    checkpoint_id        text  NOT NULL,
    parent_checkpoint_id text,
    type                 text,
    checkpoint           jsonb NOT NULL,
    metadata             jsonb NOT NULL DEFAULT '{}',
    PRIMARY KEY (thread_id, checkpoint_ns, checkpoint_id)
);
CREATE TABLE IF NOT EXISTS agent.checkpoint_blobs (
    thread_id     text NOT NULL,
    checkpoint_ns text NOT NULL DEFAULT '',
    channel       text NOT NULL,
    version       text NOT NULL,
    type          text NOT NULL,
    blob          bytea,
    PRIMARY KEY (thread_id, checkpoint_ns, channel, version)
);
CREATE TABLE IF NOT EXISTS agent.checkpoint_writes (
    thread_id     text  NOT NULL,
    checkpoint_ns text  NOT NULL DEFAULT '',
    checkpoint_id text  NOT NULL,
    task_id       text  NOT NULL,
    idx           int   NOT NULL,
    channel       text  NOT NULL,
    type          text,
    blob          bytea NOT NULL,
    task_path     text  NOT NULL DEFAULT '',
    PRIMARY KEY (thread_id, checkpoint_ns, checkpoint_id, task_id, idx)
);
INSERT INTO agent.checkpoint_migrations SELECT generate_series(0, 9) ON CONFLICT DO NOTHING;
