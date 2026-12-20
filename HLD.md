# High-Level Design — Agentic CRAG Pipeline

## 1. Overview

A Retrieval-Augmented Generation system built around the **Corrective RAG (CRAG)** pattern. Instead of passing whatever was retrieved to the generator, the pipeline grades each retrieved chunk for relevance, reformulates the query when nothing passes, and answers only when it has sufficient evidence. When retries are exhausted it says so instead of guessing.

The system serves **multiple users** with document isolation: each user's PDFs live in a private vector collection and are never mixed with another user's data.

It is one repository with two services: a **FastAPI backend** that owns the pipeline, and a **Next.js frontend** that is both the UI and a **BFF** (backend-for-frontend). The browser never talks to FastAPI.

---

## 2. System Architecture

```
 Browser
   │  React UI: name gate, PDF upload, question box, Debug / Trace panel
   │  calls only its own origin: /api/health, /api/ingest, /api/query
   ▼
 Next.js (frontend/)  ── BFF route handlers ─────────────────────────────┐
   • validates input and limits        • request id, structured logs     │
   • reshapes responses to view models • safe error mapping, no-store    │
   • holds BACKEND_URL / BACKEND_API_KEY (server-side only)              │
   ▼  X-API-Key, X-Request-ID                                            │
 FastAPI (backend/)                                                      │
   • /healthz (public)  /api/health  /api/ingest  /api/query             │
   • user name → Chroma collection crag_{slug}                           │
   ├── ingest.py ── pypdf → chunks → OpenAI embeddings ─┐                │
   └── LangGraph CRAG graph (per-user, cached) ─────────┤                │
                                                        ▼                │
                                              Chroma (persistent)        │
                                                                         │
   LangChain instrumentation ──OTLP──► Phoenix (standalone server) ◄─────┘ UI link
```

In the compose stack only the frontend and the Phoenix UI are published; the backend is reachable on the internal network only and requires the shared API key.

---

## 3. Components

### 3.1 Frontend and BFF (`frontend/`)

- **UI** (`app/page.tsx`, `components/`): a name gate (`UserGate`, remembered in `localStorage`), drag-and-drop upload with ingested / skipped / failed lists, a question box, the answer, and a collapsible Debug / Trace panel (graded chunks, reformulated query, iteration count).
- **BFF** (`app/api/*/route.ts`): validates the workspace name, question and uploads; calls FastAPI through `lib/server/backend.ts` with a timeout; maps the response to UI view models (`lib/server/views.ts`); converts failures to `{error}` (400/422 pass-through, 502 unreachable or backend fault, 504 timeout) without leaking internals.
- **Configuration**: static values in `lib/config.ts`, validated environment in `lib/server/env.ts`. Production refuses to start without a 16+ character `BACKEND_API_KEY` (`instrumentation.ts`).
- **Security headers** (`security-headers.mjs`): CSP with `connect-src 'self'`, no framing, nosniff, HSTS.

### 3.2 Backend HTTP layer (`backend/api/main.py`)

- Constant-time `X-API-Key` check on every `/api` route; public `/healthz` for probes; `/docs` off in production.
- Request-id middleware (propagated from the BFF), structured logging, 500s return a reference id and log the exception server-side.
- Uploads are streamed, capped at 25 MB, checked for the `%PDF-` signature, stored per user (`UPLOAD_DIR/crag_{slug}/`) with sanitised names and atomic writes.
- Compiled graphs are cached per collection in a bounded LRU.

### 3.3 Configuration (`backend/config.py`)

Static product behaviour (models, 0.7 relevance threshold, 2 reformulations, top-5 retrieval, 1000/200 chunking, LLM timeout and retries, input limits) is code. Deploy-specific values come from `get_settings()`, validated once. In production the process refuses to start without `OPENAI_API_KEY` and a 16+ character `BACKEND_API_KEY`.

### 3.4 Ingestion (`backend/ingest.py`)

`ingest_pdfs(paths, collection_name) -> IngestResult(ingested, skipped, failed)`

1. SHA-256 of the raw bytes; if a chunk with that `doc_hash` already exists in the user's collection the file is **skipped** (content-based, survives renames).
2. `pypdf` page-by-page extraction; blank pages skipped.
3. `RecursiveCharacterTextSplitter` (1000 chars, 200 overlap); chunks carry `source`, `doc_hash`, 0-based `page`.
4. `text-embedding-3-small` embeddings stored in Chroma.

A bad file never aborts the batch: it is reported in `failed` with a reason.

### 3.5 CRAG graph (`backend/graph/`)

`make_nodes(collection_name)` builds the five nodes for one user's collection; `build_graph(collection_name)` compiles them. Resources (Chroma, LLM clients) are created lazily on first use, so compiling a graph touches no external service.

```
retrieve → grade_documents ──route_after_grading──► generate → END
               ▲                     │ no chunk ≥ 0.7, attempts left
               │                     ▼
               └──────── reformulate_query        not_found → END (attempts exhausted)
```

| Node | Model | Behaviour |
|---|---|---|
| `retrieve` | embeddings | top-5 similarity search for the reformulated query if set |
| `grade_documents` | `gpt-4o-mini` | structured score and reason per chunk; `relevant` is computed in Python |
| `reformulate_query` | `gpt-4o-mini` | rewrites using the best failed chunk's reason; increments `iteration_count` |
| `generate` | `gpt-4o` | answers from passing chunks only, citing file and page |
| `not_found` | none | refusal with the best score and reason |

State (`CRAGState`) is a `TypedDict`; nodes return partial dicts. It carries `user_id` for tracing.

### 3.6 Per-user isolation

```
"Alice B." ──slugify──► alice_b ──► collection crag_alice_b
   ├── ingest_pdfs(paths, "crag_alice_b")
   └── build_graph("crag_alice_b") → retrieve() searches only that collection
```

Separate Chroma collections give hard isolation at the storage layer, with no risk of a metadata-filter bug leaking data across users (the alternative, a `user_id` filter on one shared collection, was rejected for that reason). Names are normalised in `backend/workspace.py` (`crag_` + slug, at most 50 slug characters). **Isolation is by namespace, not authentication:** anyone who knows a name can use that workspace. Names that slug alike (`Alice B`, `alice_b`) share a workspace, and names with no ASCII letters or digits are rejected.

### 3.7 Observability (`backend/observability.py`)

Traces are exported over **OTLP** to a **standalone Phoenix server** (`PHOENIX_COLLECTOR_ENDPOINT`, default `http://localhost:{PHOENIX_PORT}/v1/traces`; the `phoenix` service in compose). `LangChainInstrumentor` turns every LLM call, retriever call and LangGraph node into a span. Setup is idempotent and best-effort: if Phoenix is unreachable the app logs a warning and runs untraced. `ENABLE_OBSERVABILITY=false` turns it off.

### 3.8 Evaluation (`backend/eval.py`)

Offline Ragas run against **one user's workspace** (`EVAL_USER`): generate about 50 Q&A pairs from that collection (cached in `data/golden_dataset.json`), run the graph on each, score Faithfulness ≥ 0.85, Context Recall ≥ 0.80, Answer Relevancy ≥ 0.80, Context Precision ≥ 0.75. It is a manual, on-demand script excluded from the coverage gate.

---

## 4. Data flow

**Ingest:** browser → `POST /api/ingest` (BFF validates, forwards multipart + user) → FastAPI validates, streams to disk → `ingest_pdfs` → Chroma → `{ingested, skipped, failed}` → UI lists.

**Query:** browser → `POST /api/query {query, user}` → BFF validates → FastAPI → cached per-user graph: retrieve → grade → (generate | reformulate and loop up to 2 times | not_found) → answer plus graded chunks → BFF view model → UI shows the answer with the Debug / Trace panel collapsed.

---

## 5. Deployment

| Mode | How |
|---|---|
| Local dev | `npm run dev:backend` (:8000) and `npm run dev:frontend` (:3000); start Phoenix separately if you want traces |
| Docker | `docker compose up --build`: `phoenix`, `backend` (internal), `frontend` (:3000); state in named volumes |

Health: `GET /healthz` (backend) and the frontend root are used by container health checks. Terminate TLS in front of the frontend.

---

## 6. Key design decisions

| Decision | Choice | Rationale |
|---|---|---|
| Service split | FastAPI + Next.js BFF | The backend stays private and secret-bearing; the browser sees one origin and a UI-shaped contract |
| State machine | LangGraph with `TypedDict` state | Simple dict-merge contract between nodes |
| Grading model | `gpt-4o-mini` | Cost-optimised for up to 5 calls per attempt |
| Generation model | `gpt-4o` | Quality-optimised; called once per successful query |
| Relevance threshold | 0.7 | Surfaced in the UI so users see why chunks passed or failed |
| Max reformulations | 2 | Bounds cost and latency |
| Chunking | 1000 chars / 200 overlap | Standard baseline; tune with `eval.py` |
| Dedup | SHA-256 of bytes | Content-based, not filename-based |
| Lazy node init | `nonlocal` singletons | Graph compilation never touches external services |
| Isolation | Collection per user | Hard storage-level separation |
| Identity | Name only (no auth) | Lightweight; put real auth in front for untrusted users |
| Config | Static constants in code, env validated once | Product behaviour is reviewed code; deploys only supply secrets and paths |

---

## 7. Repository layout

```
package.json, docker-compose.yml, .env.example     root workspace and stack
backend/   app.py  config.py  workspace.py  ingest.py  observability.py  eval.py
           api/main.py   graph/{state,nodes,graph}.py   tests/   Dockerfile
frontend/  app/{page.tsx,error.tsx,api/*/route.ts}   components/   lib/{config,client,user,types}.ts
           lib/server/{env,backend,http,logger,boot,views}.ts   security-headers.mjs   tests/   Dockerfile
```

---

## 8. Limitations and future work

| Limitation | Potential fix |
|---|---|
| Identity is name-only | Add OAuth/JWT at the BFF and derive the workspace from the session |
| No chat history; each query is stateless | Add `messages` to `CRAGState` |
| Single-node Chroma with one collection per user | A hosted vector DB with native tenancy (Pinecone, Qdrant, Weaviate) |
| Grading calls run sequentially (5 per attempt) | Context-propagating batching so Phoenix spans stay attached |
| Only the latest reformulated query is kept | Add `reformulation_history` to state |
| `GradeResult` score and reason are not explicit span attributes | Attach them in `grade_documents` |
| No rate limiting or per-user budgets | Add at the BFF or a gateway |
| No document management UI | List and delete a user's documents |
| `eval.py` Ragas calls target the 0.2 API while the repo pins 0.1 | Reconcile in the evaluation PR |
