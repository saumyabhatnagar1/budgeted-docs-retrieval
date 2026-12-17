CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS documents (
  id text PRIMARY KEY,
  source_url text,
  version integer NOT NULL,
  content_hash text NOT NULL,
  title text,
  raw_path text,
  token_count integer,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS chunks (
  id text PRIMARY KEY,
  document_id text NOT NULL REFERENCES documents (id),
  version integer NOT NULL,
  section_path text NOT NULL,
  page_start integer,
  page_end integer,
  text text NOT NULL,
  token_count integer,
  text_hash text NOT NULL,
  embedding vector(1024),
  sparse jsonb,
  tsv tsvector GENERATED ALWAYS AS (to_tsvector('english', text)) STORED
);

CREATE INDEX IF NOT EXISTS chunks_embedding_hnsw ON chunks USING hnsw (embedding vector_cosine_ops);
CREATE INDEX IF NOT EXISTS chunks_tsv_gin ON chunks USING gin (tsv);
CREATE INDEX IF NOT EXISTS chunks_document_version ON chunks (document_id, version);

CREATE TABLE IF NOT EXISTS jobs (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  kind text NOT NULL,
  payload jsonb NOT NULL DEFAULT '{}',
  status text NOT NULL,
  error text,
  started_at timestamptz,
  finished_at timestamptz
);

CREATE TABLE IF NOT EXISTS questions (
  id text PRIMARY KEY,
  split text NOT NULL CHECK (split IN ('train', 'dev', 'test')),
  question text NOT NULL,
  gold_document_id text,
  gold_quote text,
  notes text
);

CREATE TABLE IF NOT EXISTS runs (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  git_sha text,
  config_hash text,
  split text,
  started_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS run_items (
  run_id uuid NOT NULL REFERENCES runs (id),
  question_id text NOT NULL REFERENCES questions (id),
  arm text NOT NULL,
  budget text,
  quote_intact boolean,
  judge_supported boolean,
  gold_hit boolean,
  latency_ms integer,
  input_tokens integer,
  output_tokens integer,
  usd numeric,
  trace_id text,
  PRIMARY KEY (run_id, question_id, arm)
);

CREATE TABLE IF NOT EXISTS traces (
  id text PRIMARY KEY,
  question text NOT NULL,
  arm text,
  features jsonb,
  candidate_ids text[],
  evidence_pack jsonb,
  raw_model_output jsonb,
  created_at timestamptz NOT NULL DEFAULT now()
);
