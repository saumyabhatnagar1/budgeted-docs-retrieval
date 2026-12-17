# Budgeted Retrieval Router

**Project:** `budgeted-docs-retreival`
**Status:** design, not implemented
**Date:** 16 December 2026
**Stack:** Python 3.12, FastAPI, PostgreSQL 16 + pgvector, Docling, `bge-m3`, `bge-reranker-v2-m3`, Grok 4.7 (`xai-sdk`)

A retrieval pipeline that picks an evidence budget per question. The budget is one of three: a small hybrid result, a large reranked result, or a long-context read of the top document. A small classifier makes the choice from the first retrieval pass. It does not call the language model to decide.

The repository is a research system with a runnable pipeline. The README result is a table: citation-supported accuracy, p95 latency, and dollars per query, for the router against fixed budgets.

## 1. Research question

On a mixed set of questions over one public PDF corpus, can a router that makes no extra model call choose the evidence budget so that tail latency and cost fall, while the share of answers supported by a quoted span stays close to the best fixed budget?

## 2. Success criteria

Targets to measure, not claims of results:

| Measure | Target |
|---|---|
| Citation-supported rate | Within 2 points of the best fixed budget on the held-out test split |
| p95 end-to-end latency | At least 25% lower than always using the large budget |
| API dollars per query | At least 30% lower than always using the large budget |
| Quote integrity | 100% of returned quotes are verbatim substrings of the evidence actually passed to the model |
| Reproducibility | One command rebuilds the results table from the frozen corpus, questions, and config |

A miss on a target stays in the report. The decision record says which budget would be shipped given the measured table.

## 3. Scope

**In scope**

- Ingest a frozen public PDF corpus, parse it, chunk it, and index it.
- Four answering arms on the same questions: small, large, long-context, and the router.
- A golden set of about 100 questions with gold passages, written before any model answers are inspected.
- Offline oracle labels and a logistic-regression router.
- Traces, cost, and latency for every question.
- A short results note generated from the eval output.

**Out of scope for v1**

- Access control, multi-tenant serving, and user accounts.
- Reinforcement learning of the retrieval policy.
- Fine-tuning the embedding model.
- Multi-hop agent loops that issue further searches after the first answer.
- A production UI beyond a single `/ask` endpoint and a results page.

## 4. System context

```mermaid
flowchart LR
  subgraph sources [Frozen inputs]
    PDF[Public PDFs]
    Gold[questions.yaml]
  end

  subgraph system [Budgeted retrieval]
    Ingest[Ingest worker]
    DB[(PostgreSQL)]
    API[FastAPI]
    Router[Budget router]
    Grok[Grok 4.7]
  end

  PDF --> Ingest --> DB
  Gold --> API
  API --> DB
  API --> Router
  API --> Grok
  API --> Report[results table]
```

Callers are a CLI and one HTTP endpoint. Grok 4.7 is the only paid model. Embeddings and the reranker run locally. The API key stays in the environment (`XAI_API_KEY`) and is read only on the server.

## 5. Architecture

One process boundary for the API, one for the worker. Both talk only to PostgreSQL.

| Piece | Role |
|---|---|
| `api` | `/ask` and `/health`. Runs first-pass retrieval, the router, evidence selection, generation, and quote checks. |
| `worker` | Claims rows from `jobs` and runs parse, chunk, embed, and index. |
| `eval` | CLI. Runs every arm on the golden set and writes `results/`. |
| `train` | CLI. Builds oracle labels and fits the router. |
| PostgreSQL | Documents, chunks, vectors, full-text, jobs, traces, questions, runs. |

There is no separate vector database and no workflow framework. Retrieval and the answering path are plain Python. Configuration for budgets, model ids, and token caps lives in `config/budgets.yaml` and `config/models.yaml`.

## 6. AI pipeline

Two paths share the index. The **online path** answers one question. The **offline path** builds the index, labels budgets, fits the router, and scores arms. The router is a frozen artifact at serving time. Serving never refits it.

```mermaid
flowchart TB
  subgraph offline [Offline path]
    A[Acquire PDF] --> B[Parse]
    B --> C[Normalize and dedup]
    C --> D[Chunk]
    D --> E[Embed]
    E --> F[Index]
    F --> G[First-pass features on train questions]
    G --> H[Run all three budgets]
    H --> I[Oracle label]
    I --> J[Fit router]
    J --> K[Eval on held-out test]
  end

  subgraph online [Online path]
    Q[Question] --> R[First-pass retrieve]
    R --> S[Router]
    S --> T[Apply budget]
    T --> U[Generate with quotes]
    U --> V[Verify quotes]
    V --> W[Answer and trace]
  end

  F --> R
  J --> S
```

### Stage contracts

Each stage has a typed input and output. A stage either commits its rows or leaves the job failed with an error string. Partial chunks from a failed document are not visible to search.

| Stage | Input | Output | Model or library | When it runs |
|---|---|---|---|---|
| Acquire | URL or local path | `documents` row, raw bytes named by SHA-256 | filesystem | ingest |
| Parse | raw PDF bytes | section tree, tables as Markdown, page spans | Docling | ingest |
| Normalize | section tree | tree with repeated headers, footers, and boilerplate removed | rules | ingest |
| Dedup | normalized text | keep or drop; near-duplicates point at the kept document | MinHash (`datasketch`) | ingest |
| Chunk | section tree | chunks with stable ids | section splitter | ingest |
| Embed | chunk text | dense vector and sparse lexical weights | `BAAI/bge-m3` | ingest |
| Index | chunks and vectors | `pgvector` column and a `tsvector` column | PostgreSQL | ingest |
| First pass | question | top 50 fused candidates and a feature vector | dense + sparse + full-text, reciprocal rank fusion | every ask, and eval |
| Route | feature vector | `small`, `large`, or `long_context` | logistic regression | router arm only |
| Select | candidates and budget | the evidence pack for the model | reranker only on `large` | every ask |
| Generate | question and evidence pack | answer plus claims, each with a verbatim quote and a chunk id | Grok 4.7 | every ask |
| Verify | claims and evidence pack | supported or rejected quotes | exact substring match | every ask |
| Judge | question, answer, quotes, gold span | supported label for the metric | Grok 4.7, eval only | eval |
| Train | features and oracle labels | `router.joblib` | scikit-learn | offline |

### Evidence pack

The object passed to generation:

```text
EvidencePack
  budget: small | large | long_context
  items:
    - chunk_id
    - document_id
    - section_path
    - page_start, page_end
    - text
  token_count
```

Generation sees only this pack. Verification checks quotes against this pack and nothing else in the index. That is what makes quote integrity meaningful.

### Budgets

Defined in `config/budgets.yaml`.

| Budget | What the model sees | Reranker |
|---|---|---|
| `small` | top 5 chunks after fusion | no |
| `large` | top 20 chunks after fusion, reordered by the cross-encoder | yes, `bge-reranker-v2-m3` |
| `long_context` | the single top document, section order, capped at 32,000 tokens. If the document is longer, keep the sections that contain the top fused chunks, then fill in document order. | no |

The first pass always retrieves 50 candidates so the router sees the same features no matter which budget it picks. The budget only changes what is sent to Grok.

The 32,000 token cap is a config value. It keeps the long-context arm as "read the document", not "paste the corpus", and it keeps the cost comparable.

### Generation contract

Grok 4.7 returns JSON:

```json
{
  "answer": "string",
  "claims": [
    {
      "text": "one sentence of the answer",
      "quote": "verbatim span from the evidence",
      "chunk_id": "id from the evidence pack"
    }
  ]
}
```

The prompt instructs the model to use only the evidence pack, to quote verbatim, and to return an empty `claims` array with an answer of "I don't know" when the pack does not support an answer. Reasoning effort stays at the low setting. The eval freezes the prompt file; test questions are not used to edit it.

### Quote verification

A claim is intact when both are true:

- `chunk_id` is in the evidence pack.
- `quote` is a verbatim substring of that chunk after collapsing whitespace.

An answer is quote-intact when every claim is intact. Answers that fail are stored and scored as unsupported. The user-facing body still returns the raw answer and a `quote_intact: false` flag so failures are visible.

The Grok judge does not run on the ask path. It runs in eval, so dollars per query measure retrieval plus one generation, not the metric itself.

## 7. Workflows

### 7.1 Ingest

```mermaid
sequenceDiagram
  participant CLI
  participant Jobs
  participant Worker
  participant DB

  CLI->>Jobs: enqueue document paths
  Worker->>Jobs: claim next job
  Worker->>Worker: hash bytes, skip if unchanged
  Worker->>Worker: Docling parse, normalize, MinHash
  Worker->>DB: upsert document version
  Worker->>Worker: chunk and embed
  Worker->>DB: replace chunks for this version
  Worker->>Jobs: mark succeeded or failed
```

Rules:

- The chunk id is `sha256(document_id, version, section_path, text_hash)`. Re-ingesting the same bytes is a no-op.
- A new version of the same source URL replaces old chunks in one transaction. Search never sees a mix of two versions.
- A failed parse writes the error on the job and indexes nothing for that file.
- Near-duplicates (MinHash Jaccard at or above 0.9) are stored as aliases of the kept document and are not embedded twice.

Operator command: `uv run ingest --manifest data/manifest.yaml`

### 7.2 Ask

```mermaid
sequenceDiagram
  participant Client
  participant API
  participant DB
  participant Router
  participant Grok

  Client->>API: POST /ask {question}
  API->>DB: first-pass top 50
  API->>Router: feature vector
  Router-->>API: budget
  API->>DB: load evidence pack for that budget
  API->>Grok: question plus evidence pack
  Grok-->>API: answer and claims
  API->>API: verify quotes
  API->>DB: write trace
  API-->>Client: answer, citations, budget, latency, usage
```

`POST /ask` body:

```json
{ "question": "string", "arm": "router" }
```

`arm` is `router` by default. Eval sets it to `small`, `large`, or `long_context` to force a budget and skip the router.

Response:

```json
{
  "answer": "string",
  "quote_intact": true,
  "budget": "small",
  "citations": [
    {
      "chunk_id": "…",
      "quote": "…",
      "document_id": "…",
      "section_path": "…",
      "page_start": 4
    }
  ],
  "usage": { "input_tokens": 0, "output_tokens": 0, "usd": 0.0 },
  "latency_ms": 0,
  "trace_id": "…"
}
```

### 7.3 Label and train

This workflow runs after the index and the golden set exist, and before the test eval.

1. Split questions 60 / 20 / 20 into train, dev, and test. The split file is committed. The test ids are not readable by the training command.
2. On train questions only, run `small`, `large`, and `long_context`.
3. Score each arm with quote integrity and the support judge.
4. Oracle label for a question: the cheapest arm that is both quote-intact and judge-supported. Cost is the recorded API dollars for that arm. Ties break toward `small`, then `large`, then `long_context`.
5. If no arm is supported, the label is `large` and the row is flagged `unsatisfiable`. Unsatisfiable rate is reported. Those rows still train the router, because at serve time the system must pick a budget.
6. Fit multinomial logistic regression on first-pass features. Features are standardized from the train split only.
7. On dev, read a confusion matrix and the cost of the router's choices. Dev may change the regularization strength. Dev may not change the prompt or the budget definitions after the test run has started.
8. Write `models/router.joblib` and `models/router_card.md` (features, coefficients, train size, dev cost).

### 7.4 Evaluate

`uv run eval --split test` runs all four arms on the test questions. It writes:

- `results/<date>/items.jsonl` — one row per question per arm
- `results/<date>/summary.md` — the comparison table
- `results/<date>/failures.md` — up to ten traces: three where the router picked a cheaper budget and lost support, three where long context was worse than a small pack, and the remaining unsatisfiable questions

The same command with `--split dev` is allowed during development. The test split is run once for the published table. Later runs stay in the repo as extra dated folders and are labeled as reruns.

### 7.5 Report

`summary.md` is the table a recruiter sees without running the stack:

| Arm | Support rate | Quote-intact rate | Median latency | p95 latency | USD / query |
|---|---|---|---|---|---|
| small | | | | | |
| large | | | | | |
| long_context | | | | | |
| router | | | | | |

Plus the router's mix: the share of test questions sent to each budget.

## 8. Router

### Features

Computed only from the question text and the top 50 fused candidates, before any reranker and before any Grok call:

| Feature | Definition |
|---|---|
| `query_tokens` | token count of the question |
| `top1_score` | fusion score of rank 1 |
| `margin_12` | score gap between rank 1 and rank 2 |
| `margin_15` | score gap between rank 1 and rank 5 |
| `score_std_10` | standard deviation of the top 10 fusion scores |
| `lexical_top1` | fraction of question terms that appear in the top chunk |
| `keyword_hits` | size of the full-text hit list, capped at 50 |
| `unique_docs_10` | distinct documents in the top 10 |
| `top1_doc_tokens` | token count of the top document, capped at the long-context limit |

No feature may include the reranker score, the generated answer, or the gold label.

### Model

Coefficients are the explanation in `router_card.md`. v1 fits multinomial logistic regression. A gradient-boosted tree can be added later as another row in the same eval.

### Leakage rules

- Test question ids never enter training or threshold tuning.
- The judge prompt and the generation prompt are frozen in git before the test command runs.
- Oracle labels use the judge. The router does not see judge text, only the class label.
- First-pass code is shared by all arms, so a retrieval bug hits every row of the table the same way.

## 9. Support metric

Two checks, reported separately.

**Quote integrity.** Deterministic. Defined in section 6. This is a property of the system, not of the dataset.

**Support.** A judge call to Grok 4.7, used only in eval. The judge sees the question, the answer, the quotes, and the gold passage. It returns `supported` or `unsupported`. `supported` requires that the answer is factually carried by the quotes and that the quotes overlap the gold passage. An answer of "I don't know" is supported only when the gold note says the corpus does not contain the answer. v1 questions are written so that the corpus does contain the answer. "I don't know" on those is unsupported.

Gold passages are spans the author marks in `questions.yaml`, with `document_id` and the quote that should have been retrieved. Overlap with that gold span is also stored as a retrieval number (recall of the gold chunk id inside the evidence pack) so a generation failure and a retrieval failure can be told apart.

## 10. Data model

```text
documents
  id, source_url, version, content_hash, title, raw_path, token_count, created_at

chunks
  id, document_id, version, section_path, page_start, page_end,
  text, token_count, text_hash, embedding vector(1024), sparse jsonb, tsv tsvector

jobs
  id, kind, payload jsonb, status, error, started_at, finished_at

questions
  id, split, question, gold_document_id, gold_quote, notes

runs
  id, git_sha, config_hash, split, started_at

run_items
  run_id, question_id, arm, budget, quote_intact, judge_supported,
  gold_hit, latency_ms, input_tokens, output_tokens, usd, trace_id

traces
  id, question, arm, features jsonb, candidate_ids text[],
  evidence_pack jsonb, raw_model_output jsonb, created_at
```

`embedding` uses `pgvector`. `tsv` is maintained in the same row as the chunk. Hybrid search is one SQL statement plus a Python fusion step over the three lists (dense, sparse weights, full-text).

Sparse weights from `bge-m3` stay in `sparse jsonb` for the lexical arm of fusion. Full-text stays as a separate signal so an eval run can turn either one off.

## 11. Corpus

v1 indexes a frozen snapshot of public NIST Special Publications. They are public-domain PDFs with sections, tables, and headers, which is the parsing problem Docling is here to handle.

Bounds, so the project runs on a laptop:

- At most 150 PDFs, chosen in `data/manifest.yaml` and committed.
- Raw files stored by content hash under `data/raw/` and gitignored. The manifest of hashes is committed.
- A document that Docling cannot parse is listed in `data/skipped.md` and left out of the index.

Questions are written against this snapshot. Adding a PDF after the golden set is frozen requires a new manifest version and a note in the results folder.

## 12. Cost and latency

Dollars use the published Grok 4.7 rates recorded in `config/models.yaml` at the time of the run: $2.00 per 1M input tokens and $6.00 per 1M output tokens. `usd` on each run item is `input_tokens * 2e-6 + output_tokens * 6e-6`, taken from the API usage fields, not estimated by a local tokenizer.

Local embedding and rerank time is included in `latency_ms` and excluded from `usd`. The results note says this in one line so the cost column is not mistaken for full infrastructure cost.

Latency is server time from the start of first-pass retrieval to the verified response, measured in-process. p95 is computed on the test split per arm.

## 13. Observability

Every ask writes one `traces` row and a `structlog` line with `trace_id`, `budget`, `latency_ms`, `quote_intact`, and token counts. Eval joins traces to `run_items`.

The failure gallery is a committed Markdown file of real traces. Each entry shows the question, the feature vector, the budget, the quotes, and why the row failed.

## 14. Failure modes

| Failure | What the system does |
|---|---|
| PDF parse error | Job fails, document is absent from search, path listed in `data/skipped.md` |
| Near-duplicate | Alias stored, embeddings not repeated |
| Empty first pass | Answer is "I don't know" and the trace records `no_hits` |
| Quote not in the pack | `quote_intact` is false, answer scored unsupported |
| Router picks `small` and the gold chunk is missing | Counted in the failure gallery; this is the expected error of a cheap budget |
| Long context dilutes the relevant section | Visible when long-context support falls below the large arm; the report discusses those traces |
| Judge call fails during eval | That item is `judge_error`, excluded from the support rate, and listed |
| API rate limit | Ask returns 503 with the trace id. Eval retries that item three times, then marks `gen_error` |

## 15. Repository layout

```text
budgeted-docs-retreival/
  docs/system-design.md
  config/budgets.yaml
  config/models.yaml
  data/manifest.yaml
  data/questions.yaml
  data/splits.json
  src/ingest/
  src/retrieve/
  src/route/
  src/answer/
  src/eval/
  src/api/
  models/router.joblib
  results/
  tests/
```

`tests/` covers fusion ordering, chunk id stability, quote verification, oracle label selection, and the split loader's refusal to train on test ids. Model quality is measured by `eval`, not by unit tests.

## 16. Delivery plan

| Phase | Done when |
|---|---|
| 1. Index | Manifest ingested, chunk count and skipped list committed, one question retrieves a sensible chunk |
| 2. Fixed arms | `/ask` works for all three budgets, quote check is on, ten smoke questions traced |
| 3. Golden set | 100 questions with gold spans, split file committed, prompts frozen |
| 4. Router | Oracle labels, `router.joblib`, dev confusion matrix |
| 5. Report | Test table, failure gallery, and a decision paragraph: which arm to ship and why |

Phase 5 is the GitHub and resume artifact. Earlier phases are not published as the result.

## 17. Related work

The design follows the cost-aware adaptive retrieval setup in SAGE (SLO-aware selection of how many passages to retrieve from first-pass score features, without an extra model call at decision time). The long-context arm is the extra choice this project adds, because a 500k-token model makes "read the document" a real budget.

Agentic multi-step search, where the model retrieves again based on the answer so far, is covered in the late-2026 surveys of agentic RAG. That experiment comes after v1. v1 answers the budget question with a fixed control flow, so the table has a clear cause.

## 18. Decisions already made

| Topic | Decision |
|---|---|
| Generator | Grok 4.7 through `xai-sdk` |
| Embeddings | Local `BAAI/bge-m3` |
| Reranker | Local `BAAI/bge-reranker-v2-m3`, large budget only |
| Store | PostgreSQL 16, `pgvector`, full-text search |
| Router model | Multinomial logistic regression |
| Judge on the ask path | Judge runs in eval only |
| Corpus | Frozen NIST Special Publication PDFs, at most 150 |
| Test protocol | 60/20/20, test scored once for the published table |
