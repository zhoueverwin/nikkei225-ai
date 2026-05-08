-- Phase 1.5 — Japanese full-text search for agent_memos
-- Uses pg_bigm (bigram-based tokenization, Japanese-friendly, Supabase-supported).
-- Replaces the rank_bm25 Python library used in agents/data_layer/memo_store.py.

CREATE EXTENSION IF NOT EXISTS pg_bigm;

-- GIN index on the staging search_text column populated by app code at write time.
-- We do not use tsvector + Japanese dictionary because Postgres lacks a built-in
-- one. pg_bigm provides language-agnostic similarity search via 2-char shingles.

CREATE INDEX idx_agent_memos_search_bigm
    ON agent_memos
    USING gin (search_text gin_bigm_ops);

-- Helper function: search agent memos by similarity to a query string.
-- Returns memos ranked by bigram overlap (rough BM25 substitute).
CREATE OR REPLACE FUNCTION search_agent_memos(
    query_text   text,
    company_filter text DEFAULT NULL,
    limit_count  integer DEFAULT 10
) RETURNS TABLE (
    id            text,
    memo_type     text,
    company_id    text,
    content       jsonb,
    similarity    real,
    created_at    timestamptz
) AS $$
    SELECT
        m.id,
        m.memo_type,
        m.company_id,
        m.content,
        bigm_similarity(m.search_text, query_text) AS similarity,
        m.created_at
    FROM agent_memos m
    WHERE m.search_text =% query_text
      AND (company_filter IS NULL OR m.company_id = company_filter)
    ORDER BY similarity DESC, m.created_at DESC
    LIMIT limit_count;
$$ LANGUAGE sql STABLE;
