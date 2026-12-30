-- Policy documents for the assistant. The size 1536 matches text-embedding-3-small.

CREATE TABLE IF NOT EXISTS rag.policy_document (
    policy_id   bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    title       text NOT NULL,
    blob_path   text NOT NULL UNIQUE,
    sha256      char(64) NOT NULL,                         -- changed file = new hash = chunk and embed again
    indexed_at  timestamptz
);

CREATE TABLE IF NOT EXISTS rag.policy_chunk (
    chunk_id    bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    policy_id   bigint NOT NULL REFERENCES rag.policy_document ON DELETE CASCADE,
    chunk_no    int    NOT NULL,
    heading     text,
    page_no     int,
    content     text   NOT NULL,
    embedding   vector(1536),
    content_tsv tsvector GENERATED ALWAYS AS (to_tsvector('english', content)) STORED,
    UNIQUE (policy_id, chunk_no)
);

CREATE INDEX IF NOT EXISTS ix_policy_chunk_vector ON rag.policy_chunk USING hnsw (embedding vector_cosine_ops);
CREATE INDEX IF NOT EXISTS ix_policy_chunk_text   ON rag.policy_chunk USING gin (content_tsv);

CREATE TABLE IF NOT EXISTS rag.question_log (
    question_id   bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    asked_by      text,
    question      text NOT NULL,
    answer        text,
    chunk_ids     bigint[],                                -- the sources shown with the answer
    input_tokens  int,
    output_tokens int,
    was_helpful   boolean,
    asked_at      timestamptz NOT NULL DEFAULT now()
);

-- Keywords are joined with OR, because a question holds many words that the policy does not.
-- Without a query vector (local test without a model) only the keyword part gives results.
-- Hybrid search: vector and keyword results are joined by rank (reciprocal rank fusion).
CREATE OR REPLACE FUNCTION rag.search_policy(query_embedding vector(1536), query_text text, max_rows int DEFAULT 4)
RETURNS TABLE (chunk_id bigint, title text, heading text, page_no int, content text, score double precision)
LANGUAGE sql STABLE AS $$
    WITH by_vector AS (
        SELECT c.chunk_id, row_number() OVER (ORDER BY c.embedding <=> query_embedding) AS r
        FROM rag.policy_chunk c WHERE c.embedding IS NOT NULL AND query_embedding IS NOT NULL
        ORDER BY c.embedding <=> query_embedding LIMIT 20
    ), by_text AS (
        SELECT c.chunk_id, row_number() OVER (ORDER BY ts_rank(c.content_tsv, q) DESC) AS r
        FROM rag.policy_chunk c, (SELECT replace(plainto_tsquery('english', query_text)::text, ' & ', ' | ')::tsquery AS q) k
        WHERE c.content_tsv @@ q
        ORDER BY ts_rank(c.content_tsv, q) DESC LIMIT 20
    ), merged AS (
        SELECT u.chunk_id, sum(1.0 / (60 + u.r))::double precision AS score
        FROM (SELECT * FROM by_vector UNION ALL SELECT * FROM by_text) u
        GROUP BY u.chunk_id
    )
    SELECT c.chunk_id, d.title, c.heading, c.page_no, c.content, m.score
    FROM merged m
    JOIN rag.policy_chunk c    ON c.chunk_id = m.chunk_id
    JOIN rag.policy_document d ON d.policy_id = c.policy_id
    ORDER BY m.score DESC, c.chunk_id
    LIMIT max_rows
$$;
