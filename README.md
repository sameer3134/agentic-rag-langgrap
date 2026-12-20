# Agentic CRAG Pipeline

A self-correcting RAG pipeline over a closed corpus of PDFs, built on the **Corrective RAG (CRAG)** pattern with LangGraph. Retrieved chunks are graded for relevance *before* generation. If nothing passes, the query is reformulated and retried (up to 2 times). If that fails too, the pipeline returns an honest "not found" instead of hallucinating. Every node, LLM call and retrieval is traced in Arize Phoenix.

The repo is one package with two services: a **FastAPI backend** that owns the pipeline, and a **Next.js frontend** that acts as a **BFF** (backend-for-frontend), so the browser never talks to FastAPI directly.

> **Status:** ingestion, the CRAG graph, per-user workspaces, observability, the API and the UI are implemented. `backend/eval.py` (Ragas) exists but needs live OpenAI and has not been run end to end; it is excluded from the coverage gate.

## Architecture

```
 Browser ──► Next.js (frontend/) ──────────────► FastAPI (backend/) ──► Chroma, OpenAI
            React UI + BFF route handlers        LangGraph CRAG          │
            /api/health /api/ingest /api/query   /api/* + X-API-Key      └─OTLP─► Phoenix :6006 (separate server)
```

**Why a BFF?** The browser only sees `/api/*` on the Next.js origin. The BFF:

- keeps the backend URL and the `BACKEND_API_KEY` secret server-side, so FastAPI needs no CORS and is not reachable by browsers;
- validates input (workspace name, blank or over-long questions, non-PDFs, file count and size) before it reaches the backend;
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

### Free LLM provider

`LLM_PROVIDER` and `EMBEDDING_PROVIDER` default to `openai` (the table above) and need `OPENAI_API_KEY`. They're independent settings:

- **`LLM_PROVIDER=groq`** runs chat (grading, reformulation, generation) on [Groq](https://console.groq.com)'s free tier instead: `openai/gpt-oss-20b` in place of `gpt-4o-mini`, `openai/gpt-oss-120b` in place of `gpt-4o`. Set `GROQ_API_KEY` instead of (or alongside) `OPENAI_API_KEY`. (Groq's free-tier model lineup changes over time — if either model stops working, check `GET https://api.groq.com/openai/v1/models` with your key and update `GROQ_GRADER_MODEL`/`GROQ_GENERATOR_MODEL` in `backend/config.py`.)
- **`EMBEDDING_PROVIDER=gemini`** runs embeddings on [Google's Gemini API](https://aistudio.google.com/apikey) (`models/gemini-embedding-001`) instead of OpenAI — a remote call, so as lightweight as `openai` (no local model, no torch). Needs `GOOGLE_API_KEY`. Combined with `LLM_PROVIDER=groq`, this needs **no OpenAI account at all**. (Same caveat as Groq's models: check `GET https://generativelanguage.googleapis.com/v1beta/models?key=YOUR_KEY` and update `GEMINI_EMBEDDING_MODEL` in `backend/config.py` if it stops working.)
- **`EMBEDDING_PROVIDER=local`** runs embeddings locally via `sentence-transformers/all-MiniLM-L6-v2` instead — no key or network call needed after the model is first downloaded, but it pulls in a CPU build of PyTorch (~1 GB) and uses real memory at runtime. **Confirmed on Render's free 512 MB plan: an ingest request with `EMBEDDING_PROVIDER=local` ran the instance out of memory and crashed it.** Prefer `gemini` unless you've checked `local` actually fits your instance.
- `EMBEDDING_PROVIDER` stays `openai` by default even when `LLM_PROVIDER=groq` — the two are independent, pick each explicitly.
- Install the extra dependency for whichever you use: `pip install -r backend/requirements-groq.txt` and/or `backend/requirements-gemini.txt` (both lightweight). `backend/requirements-local-embeddings.txt` is the heavy one — see its header before using it.
- A Chroma collection's vectors are tied to the embedding model that created them. **Don't switch `EMBEDDING_PROVIDER` on a workspace that already has ingested documents** — re-ingest them, or similarity search returns nonsense.
- Answer and embedding quality with free providers is lower than OpenAI's: this is for getting the pipeline running at low or zero cost, not a drop-in replacement.

### Workspaces (per-user isolation)

The UI asks for a name on first visit (remembered in the browser). Each name maps to its own Chroma collection (`Alice B.` → `crag_alice_b`), so one user's PDFs are never retrieved for another. **This is isolation by namespace, not authentication**: anyone who knows a name can open that workspace, and names that slug alike share one. Put real authentication in front before exposing the app to untrusted users.

## Repository layout

```
package.json            Root: npm workspace + scripts that drive both services
backend/                Python service (FastAPI + LangGraph)
  app.py                ASGI entry point (uvicorn app:app)
  config.py             ALL configuration: static constants + validated env settings
  workspace.py          User name → Chroma collection (crag_{slug})
  api/main.py           HTTP layer: /healthz, /api/health, /api/ingest, /api/query, API-key check
  graph/                state.py, nodes.py, graph.py (the CRAG state machine)
  ingest.py             PDF ingestion: hash, dedup, chunk, embed, store
  observability.py      Phoenix launch + LangChain auto-instrumentation
  eval.py               Ragas evaluation of one workspace (EVAL_USER); on-demand
  tests/                pytest suites (coverage gate: 95%)
  data/uploads/         Uploaded PDFs (contents git-ignored)
  pyproject.toml        pytest + coverage config
  requirements*.txt     Runtime and dev dependencies
  Dockerfile            Non-root image with health check
frontend/               Next.js service (UI + BFF)
  app/page.tsx          The page
  app/api/*/route.ts    BFF route handlers: health, ingest, query
  components/           UploadSection, QuerySection, DebugPanel, StatusList
  lib/config.ts         Static config: limits, timeouts, routes, pass threshold (no secrets)
  lib/client.ts         Browser → BFF client
  lib/server/           Server-only: env.ts (validated env), backend client, logger, boot check, view mappers
  lib/types.ts          View-model types shared by BFF and UI
  security-headers.mjs  CSP and other headers applied to every response
  instrumentation.ts    Validates env at boot (production exits on bad config)
  Dockerfile            Multi-stage standalone image (build context = repo root)
docker-compose.yml      Production-style stack: only the BFF is exposed
  tests/                Vitest suites (coverage gate: 95%)
HLD.md                         High-level design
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
cp frontend/.env.example frontend/.env.local   # NODE_ENV, BACKEND_URL, BACKEND_API_KEY
```

No OpenAI account? Run on [free providers](#free-llm-provider) instead: `pip install -r backend/requirements-groq.txt -r backend/requirements-gemini.txt` on top of the above, then set `LLM_PROVIDER=groq` + `GROQ_API_KEY` and `EMBEDDING_PROVIDER=gemini` + `GOOGLE_API_KEY` in `backend/.env`. No `OPENAI_API_KEY` needed at all.

### Configuration

Configuration is deliberately split in two:

- **Static config** (product behaviour: models, thresholds, chunking, limits, timeouts, route names) lives in code: `backend/config.py` and `frontend/lib/config.ts`. Changing it is a reviewed code change with tests, never a deploy toggle. The shared limits and the pass threshold are mirrored in both files, and tests pin them.
- **Environment config** (secrets, URLs, paths, ports) is read and **validated once**, in `backend/config.py::get_settings()` and `frontend/lib/server/env.ts`. All problems are reported together. In production both services **refuse to start** if required secrets are missing or too short.

| Service | Variable | Default | Purpose |
|---|---|---|---|
| backend | `APP_ENV` | `development` | `production` enforces secrets and disables `/docs` |
| backend | `LLM_PROVIDER` | `openai` | `openai` or `groq` (chat only) — see [Free LLM provider](#free-llm-provider) |
| backend | `EMBEDDING_PROVIDER` | `openai` | `openai`, `gemini`, or `local` (sentence-transformers). Independent of `LLM_PROVIDER` |
| backend | `OPENAI_API_KEY` | none | Grader, generator (if `LLM_PROVIDER=openai`); embeddings (if `EMBEDDING_PROVIDER=openai`, the default) |
| backend | `GROQ_API_KEY` | none | Grader, generator. Required in production when `LLM_PROVIDER=groq` |
| backend | `GOOGLE_API_KEY` | none | Embeddings. Required in production when `EMBEDDING_PROVIDER=gemini` |
| backend | `BACKEND_API_KEY` | empty | Shared secret; every `/api` call needs a matching `X-API-Key`. Required, 16+ chars, in production |
| backend | `CHROMA_PERSIST_DIR` | `./chroma_db` | Chroma persistence |
| backend | `UPLOAD_DIR` | `data/uploads` | Uploaded PDFs |
| backend | `ENABLE_OBSERVABILITY` | `true` | Export traces to Phoenix (best-effort: logs a warning if unreachable) |
| backend | `PHOENIX_PORT` | `6006` | Phoenix port, used for the default endpoint and public URL |
| backend | `PHOENIX_COLLECTOR_ENDPOINT` | `http://localhost:{PHOENIX_PORT}/v1/traces` | OTLP endpoint of the Phoenix server |
| backend | `PHOENIX_PUBLIC_URL` | `http://localhost:{PHOENIX_PORT}` | Link shown in the UI (set this behind a proxy or in Docker) |
| backend | `LOG_LEVEL` | `INFO` | Python log level |
| backend | `EVAL_USER` | empty | Workspace evaluated by `python eval.py` |
| frontend | `NODE_ENV` | `development` | `production` enforces the API key |
| frontend | `BACKEND_URL` | `http://localhost:8000` | Where the BFF reaches FastAPI (http/https URL, server-side only) |
| frontend | `BACKEND_API_KEY` | empty | Sent as `X-API-Key`; must equal the backend's. Required in production |
| frontend | `LOG_LEVEL` | `info` | `debug` / `info` / `warn` / `error` |

Nothing in the frontend is `NEXT_PUBLIC_*`, so no backend detail reaches the browser. Generate the shared key with `python -c "import secrets; print(secrets.token_urlsafe(32))"`.

## Run

```bash
npm run dev:backend      # FastAPI on :8000
npm run dev:frontend     # Next.js on :3000
# optional tracing: run a Phoenix server on :6006, e.g.  pip install arize-phoenix && phoenix serve
```

Open http://localhost:3000, enter a workspace name, upload PDFs, ask a question, and expand **Debug / Trace** to see each retrieved chunk with its grade, the reformulated query and the iteration count. FastAPI's interactive docs are at http://localhost:8000/docs in development only.

### HTTP API

Browser-facing (BFF, `frontend/app/api/*`):

| Endpoint | Description |
|---|---|
| `GET /api/health` | `{status, phoenixUrl}` |
| `POST /api/ingest` | Multipart `files[]` + `user`: PDFs only, max 20 files of 25 MB. Returns `{ingested, skipped, failed}` |
| `POST /api/query` | `{"query": "...", "user": "..."}`, query 1–2000 chars, user 1–64 chars with a letter or digit. Returns `{answer, originalQuery, reformulatedQuery, iterations, chunks[]}`. Errors are `{error}` |

Internal (FastAPI, `backend/api/main.py`): `GET /api/health`, `POST /api/ingest`, `POST /api/query` (all need `X-API-Key` when configured), plus the public `GET /healthz` liveness probe.

### Ingestion behaviour

- Each file is hashed (SHA256 of raw bytes). Re-ingesting identical bytes into the same workspace is a no-op reported as `skipped`, even if renamed.
- Uploads are stored under `UPLOAD_DIR/crag_{slug}/`, so two users can upload the same filename.
- Text is split with `RecursiveCharacterTextSplitter` (1000 characters, 200 overlap) page by page. Chunks carry `source`, `doc_hash` and `page` (0-based).
- Corrupt, password-protected and scanned PDFs land in `failed` with a reason; the rest of the batch continues.

## Production

```bash
cp .env.example .env        # set OPENAI_API_KEY and BACKEND_API_KEY (16+ chars)
docker compose up --build
```

The compose stack runs three services: `phoenix` (UI on `127.0.0.1:6006`), `backend` and `frontend` (:3000). Only the frontend and Phoenix are published; the backend is reachable solely on the internal network and only with the shared key. State lives in the `crag_state` (Chroma, uploads) and `phoenix_data` volumes.

`backend/Dockerfile` only installs `requirements.txt` (OpenAI). Using [`LLM_PROVIDER=groq`](#free-llm-provider) in Docker needs `RUN pip install -r requirements-groq.txt` added there too — it isn't on by default because it adds a ~1 GB CPU-torch install to the image.

Hardening in place:

- **Fail fast:** invalid or missing production config stops both services at boot with a clear message.
- **Backend:** constant-time API-key check; public `/healthz` for probes; `/docs` and OpenAPI off in production; uploads streamed with a 25 MB cap, `%PDF-` signature check, sanitised names and atomic writes; 500s return a reference id, never exception text; LLM calls have timeouts and bounded retries; vector store is created once per process; request ids propagate BFF → backend and appear in logs.
- **Frontend/BFF:** validated env; request-size guard before buffering; per-route input limits; safe error mapping with structured JSON logs; `Cache-Control: no-store` on API responses; CSP, `X-Frame-Options: DENY`, `nosniff`, HSTS and other headers on every response; `poweredByHeader` off; error boundary; keyboard-accessible upload and `role=alert` errors.
- **Containers:** non-root users, health checks, multi-stage frontend image with Next.js standalone output.

Operational notes:

- Chroma is a local persistent store, so run **one backend container** (or move to a hosted vector DB before scaling out). Compiled graphs are cached per workspace in a bounded LRU.
- The `arizephoenix/phoenix:latest` image tag is unpinned; pin a version for reproducible deploys.
- Terminate TLS in front of the frontend (the HSTS header assumes HTTPS).
- The images were built and run locally and browser-tested (see `QA-REPORT.md`) but are not built in CI yet.
- `PHOENIX_ENABLE_AUTH=false` is set in compose (current Phoenix images enable auth by default and reject the backend's unauthenticated trace export). Keep the Phoenix UI off the public internet while auth is off.

### Free deploy on Render

`render.yaml` is a Blueprint that deploys three services on Render's free plan.

| Service | URL | Purpose |
|---|---|---|
| `crag-frontend` | https://crag-frontend.onrender.com | The UI and the BFF. This is the only URL users need. |
| `crag-backend` | https://crag-backend-n060.onrender.com | FastAPI + LangGraph. Every `/api` call needs the shared `X-API-Key`, and `/docs` is off. |
| `crag-phoenix` | https://crag-phoenix.onrender.com | Phoenix trace UI (pinned image `arizephoenix/phoenix:version-23.2.0`). The "Phoenix traces" link in the app opens it. |

The backend URL has a random suffix because Render adds one when the plain name is taken. Yours may differ, so read it from the service page.

**Deploy steps**

1. Render dashboard → New → Blueprint → select this repo and branch.
2. Enter `OPENAI_API_KEY` on the backend and the backend's public URL as `BACKEND_URL` on the frontend. The generated `BACKEND_API_KEY` is shared with the frontend automatically.
3. After the first deploy, open the backend's Environment settings and add `PHOENIX_COLLECTOR_ENDPOINT` = `https://<phoenix host>/v1/traces` and `PHOENIX_PUBLIC_URL` = `https://<phoenix host>`.

**Phoenix on the free tier: what happens on restart**

- **Traces are not kept.** The free plan has no disk, so Phoenix stores its data in `/tmp`. Every restart, redeploy and idle spin-down starts it empty. Render spins free services down after about 15 minutes without traffic, so expect to lose traces often. Export anything you need to keep first.
- **Cold starts.** After a spin-down the first request takes about 50 seconds for each service.
- **Trace endpoint is unauthenticated, and the UI is public.** Phoenix auth is off (`PHOENIX_ENABLE_AUTH=false`) because current Phoenix images enable auth by default and reject the backend's unauthenticated trace export. Anyone with the URL can read traces, which include users' questions and document excerpts. Treat this as a demo setup. Do not use real or sensitive documents.
- **Health checks add noise.** Render's probes of `/healthz` show up as spans in the `crag-pipeline` project.
- **Tight memory.** Each free service has 512 MB of RAM. If Phoenix restarts on its own, check its logs for out-of-memory kills.
- **Phoenix Cloud no longer exists.** It was retired, so there is no free hosted option. Arize AX would need different credentials and a code change.

**Other free-tier limits.** The backend also has no disk, so uploaded PDFs and the Chroma index are lost on restart, redeploy and idle spin-down, and users must re-upload. For anything durable, use a paid plan with a disk (`/app/state` for the backend, a disk for Phoenix) and turn Phoenix auth on. Vercel and Netlify cannot host the backend (no persistent disk), and Vercel's ~4.5 MB request-body limit conflicts with the 25 MB upload limit.

## Testing

Both services enforce a **95% coverage gate**: the test command fails below it. Current coverage is 100% on both (backend 117 tests, frontend 102). `backend/eval.py` is excluded from the backend gate (see below). Tests mock LLMs, embeddings, Phoenix and HTTP, so no API key or network is needed.

```bash
npm test                  # backend (pytest + coverage) then frontend (vitest + coverage)
npm run test:backend      # cd backend && python -m pytest        (branch coverage >= 95%)
npm run test:frontend     # vitest run --coverage                 (lines/branches/functions/statements >= 95%)
npm run typecheck         # tsc --noEmit
npm run build             # next build
```

- **Backend:** settings parsing and production validation, workspace naming, ingestion (per-collection dedup, chunking, errors, hash metadata), graph (per-user collections, lazy clients, grading, routing, `not_found`, `generate` filtering, 2-iteration cap, LLM timeouts, an end-to-end run through the compiled graph), observability (idempotent, best-effort), the `eval.py` workspace wiring, and the API (auth, request ids, validation, per-user uploads and graph cache, upload limits and signature checks, error redaction, lifespan, docs gating).
- **Frontend:** env validation and boot fail-fast, BFF route handlers (validation, limits, request ids, error redaction, no-backend short-circuits), the server-side backend client, logger, view mappers, security headers, static config contract, the error boundary, the browser client, and component behaviour including the workspace gate, keyboard and screen-reader paths.

## Known limitations

- Identity is a name, not a login (see Workspaces).
- `eval.py` is excluded from the coverage gate and its Ragas calls have not been run: it targets the Ragas 0.2 API (`SingleTurnSample`) while `requirements-eval.txt` is unpinned and the environment tested here had 0.1.
- Grading calls run sequentially (5 LLM calls per attempt). Parallelising them needs context-propagating batching to keep Phoenix spans attached, so it was left out.
- Only the latest reformulated query is kept in state, so the debug panel shows original → latest.
- `GradeResult.score`/`reason` are not yet explicit Phoenix span attributes (PRD).
- No rate limiting or user authentication (single-tenant, behind your own gateway).
- Backend dependencies are pinned to minor series, not hash-locked.

## Roadmap

| PR | Branch | Scope | Status |
|---|---|---|---|
| 1 | `chore/project-scaffold` | Scaffold and environment | Done |
| 2 | `feat/pdf-ingestion` | PDF ingestion with dedup | Done |
| 3 | `feat/crag-graph` | CRAG nodes, routing, assembly | Done |
| 4 | `feat/observability` | Phoenix observability | Done |
| 5 | `feat/fastapi-nextjs-ui` | FastAPI backend, Next.js BFF and UI, monorepo layout, hardening | This PR |
| 6 | `feat/ragas-eval` | Ragas evaluation and golden dataset | Script on master; needs an end-to-end run |

## Out of scope

Web-search fallback, OCR for scanned PDFs, multi-turn chat, user authentication, cloud deployment, CI evaluation gates, hybrid BM25 search and non-PDF formats. See the [PRD](PRD-agentic-crag-pipeline.md).
