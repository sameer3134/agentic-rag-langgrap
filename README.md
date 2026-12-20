# Agentic CRAG Pipeline

A self-correcting RAG pipeline over a closed corpus of PDFs, built on the **Corrective RAG (CRAG)** pattern with LangGraph. Retrieved chunks are graded for relevance *before* generation. If nothing passes, the query is reformulated and retried (up to 2 times). If that fails too, the pipeline returns an honest "not found" instead of hallucinating. Every node, LLM call and retrieval is traced in Arize Phoenix.

The repo is one package with two services: a **FastAPI backend** that owns the pipeline, and a **Next.js frontend** that acts as a **BFF** (backend-for-frontend), so the browser never talks to FastAPI directly.

> **Status:** ingestion, the CRAG graph, observability, the API and the UI are implemented. Ragas evaluation (`backend/eval.py`) is still a stub (PR #6).

## Architecture

```
 Browser ──► Next.js (frontend/) ──────────────► FastAPI (backend/) ──► Chroma, OpenAI
            React UI + BFF route handlers        LangGraph CRAG          │
            /api/health /api/ingest /api/query   /api/* + X-API-Key      └──► Phoenix :6006
```

**Why a BFF?** The browser only sees `/api/*` on the Next.js origin. The BFF:

- keeps the backend URL and the `BACKEND_API_KEY` secret server-side, so FastAPI needs no CORS and is not reachable by browsers;
- validates input (blank or over-long questions, non-PDFs, file count and size) before it reaches the backend;
- reshapes backend responses into UI view models (`answer`, `chunks[].pageLabel`, `chunks[].passed`, ...);
- maps failures to safe messages: backend down → 502, timeout → 504, backend internals are never leaked.

## How the pipeline works

```
                 ┌──────────┐     ┌─────────────────┐
   query ──────► │ retrieve │ ──► │ grade_documents │
                 └──────────┘     └────────┬────────┘
                      ▲                    │ route_after_grading
                      │        ┌───────────┼──────────────┐
                      │        ▼           ▼              ▼
               ┌──────┴────────────┐  ┌──────────┐  ┌───────────┐
               │ reformulate_query │  │ generate │  │ not_found │
               └───────────────────┘  └────┬─────┘  └─────┬─────┘
                (iteration_count + 1)      ▼              ▼
                                          END            END
```

| Node | What it does | Model |
|---|---|---|
| `retrieve` | Top-5 similarity search in Chroma, using the reformulated query if set | `text-embedding-3-small` |
| `grade_documents` | Scores each chunk 0.0–1.0 via structured output. `relevant` is recomputed in Python as `score >= 0.7`; the LLM's own flag is not trusted | `gpt-4o-mini` |
| `reformulate_query` | Rewrites the query using the `reason` from the best-scoring failed chunk; increments `iteration_count` | `gpt-4o-mini` |
| `generate` | Answers using **only** chunks scoring ≥ 0.7 | `gpt-4o` |
| `not_found` | Returns a refusal containing the best score and the judge's reason | none |

Routing (`route_after_grading`, a pure function): any chunk ≥ 0.7 → `generate`; none pass and `iteration_count < 2` → `reformulate_query`; otherwise → `not_found`. There is no web-search fallback.

## Repository layout

```
package.json            Root: npm workspace + scripts that drive both services
backend/                Python service (FastAPI + LangGraph)
  app.py                ASGI entry point (uvicorn app:app)
  api/main.py           HTTP layer: /api/health, /api/ingest, /api/query, API-key check
  graph/                state.py, nodes.py, graph.py (the CRAG state machine)
  ingest.py             PDF ingestion: hash, dedup, chunk, embed, store
  observability.py      Phoenix launch + LangChain auto-instrumentation
  eval.py               Ragas evaluation (stub, PR #6)
  tests/                pytest suites (coverage gate: 95%)
  data/uploads/         Uploaded PDFs (contents git-ignored)
  pyproject.toml        pytest + coverage config
  requirements*.txt     Runtime and dev dependencies
frontend/               Next.js service (UI + BFF)
  app/page.tsx          The page
  app/api/*/route.ts    BFF route handlers: health, ingest, query
  components/           UploadSection, QuerySection, DebugPanel, StatusList
  lib/client.ts         Browser → BFF client
  lib/server/           Server-only: backend client, view mappers, limits, error helpers
  lib/types.ts          View-model types shared by BFF and UI
  tests/                Vitest suites (coverage gate: 95%)
PRD-agentic-crag-pipeline.md   Product requirements
issues/                        Per-PR implementation specs
thoughts/                      Plans, PR notes, reviews
```

## Setup

Requires Python 3.10+ (3.11 recommended), Node 18.18+ (tested on 22) and an OpenAI API key.

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
npm install                    # installs the frontend workspace
npm run setup:backend          # pip install -r backend/requirements-dev.txt

cp backend/.env.example backend/.env       # set OPENAI_API_KEY
cp frontend/.env.example frontend/.env.local
```

### Configuration

| Service | Variable | Default | Purpose |
|---|---|---|---|
| backend | `OPENAI_API_KEY` | none (required) | Embeddings, grader, generator |
| backend | `CHROMA_PERSIST_DIR` | `./chroma_db` | Chroma persistence (relative to `backend/`) |
| backend | `PHOENIX_PORT` | `6006` | Phoenix UI port |
| backend | `PHOENIX_TRACE_DIR` | `./phoenix_traces` | Trace persistence |
| backend | `UPLOAD_DIR` | `data/uploads` | Where uploaded PDFs are saved |
| backend | `BACKEND_API_KEY` | empty | If set, every `/api` request needs a matching `X-API-Key` |
| frontend | `BACKEND_URL` | `http://localhost:8000` | Where the BFF reaches FastAPI (server-side only) |
| frontend | `BACKEND_API_KEY` | empty | Sent by the BFF as `X-API-Key`; must match the backend |

Nothing in the frontend is `NEXT_PUBLIC_*`, so no backend detail reaches the browser. Set the same random `BACKEND_API_KEY` on both sides to lock the backend to the BFF.

## Run

```bash
npm run dev:backend      # FastAPI on :8000, also starts Phoenix on :6006
npm run dev:frontend     # Next.js on :3000
```

Open http://localhost:3000. Upload PDFs, ask a question, and expand **Debug / Trace** to see each retrieved chunk with its grade, the reformulated query and the iteration count. FastAPI's own docs are at http://localhost:8000/docs (they require the API key if one is configured).

### HTTP API

Browser-facing (BFF, `frontend/app/api/*`):

| Endpoint | Description |
|---|---|
| `GET /api/health` | `{status, phoenixUrl}` |
| `POST /api/ingest` | Multipart `files[]`: PDFs only, max 20 files of 25 MB. Returns `{ingested, skipped, failed}` |
| `POST /api/query` | `{"query": "..."}`, 1–2000 chars. Returns `{answer, originalQuery, reformulatedQuery, iterations, chunks[]}`. Errors are `{error}` |

Internal (FastAPI, `backend/api/main.py`): `GET /api/health`, `POST /api/ingest`, `POST /api/query`, called only by the BFF.

### Ingestion behaviour

- Each file is hashed (SHA256 of raw bytes). Re-ingesting identical bytes is a no-op reported as `skipped`, even if renamed.
- Text is split with `RecursiveCharacterTextSplitter` (1000 characters, 200 overlap) page by page. Chunks carry `source`, `doc_hash` and `page` (0-based).
- Corrupt, password-protected and scanned PDFs land in `failed` with a reason; the rest of the batch continues.

## Testing

Both services enforce a **95% coverage gate**: the test command fails below it. Current coverage is 100% on both. Tests mock LLMs, embeddings, Phoenix and HTTP, so no API key or network is needed.

```bash
npm test                  # backend (pytest + coverage) then frontend (vitest + coverage)
npm run test:backend      # cd backend && python -m pytest        (branch coverage >= 95%)
npm run test:frontend     # vitest run --coverage                 (lines/branches/functions/statements >= 95%)
npm run typecheck         # tsc --noEmit
npm run build             # next build
```

- **Backend:** ingestion (dedup, chunking, errors, hash metadata), graph (grading, routing, `not_found`, `generate` filtering, 2-iteration cap), observability idempotency, and the API (auth, validation, lifespan, upload sanitising).
- **Frontend:** BFF route handlers (validation, limits, error mapping, no-backend short-circuits), the server-side backend client (timeouts, auth header, error mapping), view mappers, the browser client, and component behaviour (upload, loading, answer-above-debug, chunk colouring).

## Roadmap

| PR | Branch | Scope | Status |
|---|---|---|---|
| 1 | `chore/project-scaffold` | Scaffold and environment | Done |
| 2 | `feat/pdf-ingestion` | PDF ingestion with dedup | Done |
| 3 | `feat/crag-graph` | CRAG nodes, routing, assembly | Done |
| 4 | `feat/observability` | Phoenix observability | Done |
| 5 | `feat/fastapi-nextjs-ui` | FastAPI backend, Next.js BFF and UI, monorepo layout | Implemented (pending PR) |
| 6 | `feat/ragas-eval` | Ragas evaluation and golden dataset | Planned |

## Out of scope

Web-search fallback, OCR for scanned PDFs, multi-turn chat, user authentication, cloud deployment, CI evaluation gates, hybrid BM25 search and non-PDF formats. See the [PRD](PRD-agentic-crag-pipeline.md).
