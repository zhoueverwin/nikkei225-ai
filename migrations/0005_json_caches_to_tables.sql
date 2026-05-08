-- Move 3 small JSON caches into proper Postgres tables.
-- Reasons:
--   * `server.py` reads these directly today via Path.read_text() — won't work on a remote deploy
--   * They're tiny (~14KB total) — no point putting them in Storage
--   * Tables are queryable / joinable / indexable
--
-- Loader: migrations/load_json_caches.py

CREATE TABLE jpx_weekly_flows (
    file_id            text PRIMARY KEY,                  -- e.g. 'stock_val_1_260402'
    week_label         text NOT NULL,                     -- e.g. '2026年4月第2週 ...'
    week_start         date,
    week_end           date,
    individual_oku     double precision,                  -- 億円 (hundred million yen)
    corporate_oku      double precision,
    trust_bank_oku     double precision,
    investment_trust_oku double precision,
    foreign_oku        double precision,
    source_url         text,
    fetched_at         timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX idx_jpx_weekly_flows_end ON jpx_weekly_flows(week_end DESC);

CREATE TABLE market_caps (
    company_id      text PRIMARY KEY REFERENCES companies(id) ON DELETE CASCADE,
    market_cap_jpy  bigint NOT NULL,
    fetched_at      timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE gpif_allocations (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    as_of           text NOT NULL,                         -- e.g. '2025-12'
    asset_class     text NOT NULL,                         -- '国内債券' | '外国債券' | '国内株式' | '外国株式'
    aum_oku         double precision,
    aum_trillion    double precision,
    actual_pct      double precision,
    target_pct      double precision,
    deviation_pct   double precision,
    fetched_at      timestamptz NOT NULL DEFAULT now(),
    UNIQUE (as_of, asset_class)
);

CREATE INDEX idx_gpif_allocations_as_of ON gpif_allocations(as_of DESC);

ALTER TABLE jpx_weekly_flows  ENABLE ROW LEVEL SECURITY;
ALTER TABLE market_caps       ENABLE ROW LEVEL SECURITY;
ALTER TABLE gpif_allocations  ENABLE ROW LEVEL SECURITY;
