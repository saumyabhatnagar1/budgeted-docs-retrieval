# Budgeted retrieval router

A retrieval pipeline that picks an evidence budget per question: a small hybrid result, a large reranked result, or a long-context read of the top document. A logistic-regression router makes that choice from the first retrieval pass. It does not call the language model to decide.

The design is in [docs/system-design.md](docs/system-design.md). The generator in that doc is Grok. This repo uses the OpenAI Agents SDK instead.

Status: dependencies and package layout are in place. Ingest, retrieval, the router, eval, and the API are not implemented yet. `src/answer/agent.py` is the Agents SDK setup.

## Stack

Python 3.12, FastAPI, PostgreSQL 16 with pgvector, Docling, local `bge-m3` and `bge-reranker-v2-m3`, scikit-learn, and `openai-agents`.

## Setup

```bash
uv sync
```

PostgreSQL 16 with pgvector is separate from the Python install. Put `OPENAI_API_KEY` in the environment. The model is the SDK default (`gpt-5.6-luna`) unless `OPENAI_DEFAULT_MODEL` is set. Do not commit `.env`. Raw PDFs under `data/raw/` stay untracked.

## Layout

```text
config/          budgets and model config
data/            manifest, questions, splits; raw PDFs are gitignored
src/ingest/      parse, chunk, embed, index
src/retrieve/    first-pass hybrid search
src/route/       budget router
src/answer/      generation and quote check
src/eval/        arms, oracle labels, results table
src/api/         /ask and /health
models/          router.joblib
results/         eval output
```
