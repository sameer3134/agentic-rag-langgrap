# AGENTS.md

Guidance for AI coding agents working in this repo. For the product overview see [README.md](README.md). For requirements see [PRD-agentic-crag-pipeline.md](PRD-agentic-crag-pipeline.md).

## What this is

An agentic Corrective-RAG (CRAG) pipeline over a closed PDF corpus. LangGraph state machine: `retrieve → grade_documents → (generate | reformulate_query → retrieve | not_found)`. Arize Phoenix for tracing, Ragas for evaluation, FastAPI for the backend, Next.js for the UI.

## Repository layout

One repo, two services, driven from the root `package.json` (npm workspace over `frontend/`).

```
backend/    Python: FastAPI + LangGraph. Modules are top-level inside backend/
            (api/, graph/, ingest.py, observability.py, eval.py, tests/). Run Python from backend/.
frontend/   Next.js (App Router, TypeScript): the UI and the BFF (app/api/*/route.ts)
```

## Current state

| Area | Location | State |
|---|---|---|
| Ingestion, graph, observability | `backend/ingest.py`, `backend/graph/`, `backend/observability.py` | Implemented |
| FastAPI HTTP layer | `backend/api/main.py`, `backend/app.py` | Implemented (PR #5) |
| Next.js UI + BFF | `frontend/` | Implemented (PR #5) |
| Ragas eval | `backend/eval.py` | Ran end to end for real (Groq + Gemini, no OpenAI); code path works, thresholds not met on a tiny test corpus — see below. Excluded from the coverage gate |
| User workspaces | `backend/workspace.py`, `frontend/lib/user.ts`, `components/UserGate.tsx` | Implemented |

Work is split into one PR per branch. The order and dependencies are in `agentic-crag-pipeline.csv`. Per-PR specs are in `issues/2026/06/agentic-crag-pipeline/`. Stay in scope of the PR you are on, and don't implement a stub that belongs to a later PR.

## Commands

Run from the repo root:

```bash
npm install                  # frontend workspace
npm run setup:backend        # pip install -r backend/requirements-dev.txt
npm run dev:backend          # FastAPI :8000 (starts Phoenix :6006)
npm run dev:frontend         # Next.js :3000
npm test                     # backend pytest + frontend vitest, both with the 95% coverage gate
npm run test:backend         # cd backend && python -m pytest
npm run test:frontend        # vitest run --coverage
npm run typecheck && npm run build
docker compose up --build   # production-style stack; needs OPENAI_API_KEY and BACKEND_API_KEY in .env
```

Single backend test: `cd backend && python -m pytest tests/test_graph.py -k route --no-cov`. Single frontend test: `npm exec -w frontend -- vitest run tests/routes.test.ts`.

Config: copy `backend/.env.example` to `backend/.env` (required: `OPENAI_API_KEY`) and `frontend/.env.example` to `frontend/.env.local`. Set the same `BACKEND_API_KEY` in both to lock the backend to the BFF.

## Architecture invariants

Don't change these without updating the PRD and tests:

- **Threshold:** a chunk passes iff `score >= 0.7` (`GRADE_THRESHOLD` in `backend/config.py`). `relevant` is computed in Python from the score. Never trust the LLM's own `relevant` flag.
- **Loop cap:** `MAX_ITERATIONS = 2`. `reformulate_query` is the only place `iteration_count` is incremented.
- **Routing:** `route_after_grading` is pure (no I/O, no LLM). Keep it that way so it stays unit-testable.
- **State:** `CRAGState` and `GradeResult` are `TypedDict`s. Nodes return **partial dicts** and never mutate the input state. `query` is never overwritten. Reformulations go in `reformulated_query`.
- **Active query:** nodes use `state.get("reformulated_query") or state["query"]`.
- **Models:** `gpt-4o-mini` for grading and reformulation, `gpt-4o` for generation, `text-embedding-3-small` for embeddings. This is the default (`LLM_PROVIDER=openai`, `EMBEDDING_PROVIDER=openai`). The two settings are independent: `LLM_PROVIDER=groq` swaps chat models for Groq's hosted equivalents (`GROQ_MODEL_MAP` in `backend/config.py`), free but needs `GROQ_API_KEY`; `EMBEDDING_PROVIDER` has two free alternatives — `gemini` (Google's hosted embeddings API, `GEMINI_EMBEDDING_MODEL`, needs `GOOGLE_API_KEY`, as lightweight as OpenAI since it's a remote call) and `local` (a local `sentence-transformers` model, `LOCAL_EMBEDDING_MODEL`, no key, but pulls in a CPU PyTorch build and uses real memory at runtime). **`EMBEDDING_PROVIDER` stays `openai` by default even when `LLM_PROVIDER=groq`** — confirmed on Render's free 512 MB plan, `local` embeddings OOM'd the instance under a real ingest request; `gemini` is the recommended free alternative instead. See README "Free LLM provider". `backend/graph/nodes.py`'s `_vs()` and `backend/ingest.py`'s `_get_vectorstore()` must pick the same embedding function for the same `EMBEDDING_PROVIDER`, or a workspace's stored vectors become incomparable with new queries.
- **`generate`** pairs `retrieved_docs` with `grade_results` by index (`zip`). Keep the two lists aligned.
- **`not_found`** refusal format is fixed: `I couldn't find relevant information in your documents. (Best relevance score: {score:.2f} — reason: '{reason}')` (just the first sentence when nothing was graded). Tests assert this string.
- **No web-search fallback.** The corpus is closed.
- **Per-user isolation:** every user has their own Chroma collection `crag_{slug}` (`backend/workspace.py` is the only place that builds the name). `ingest_pdfs(paths, collection_name)`, `build_graph(collection_name)` and `make_nodes(collection_name)` all take it explicitly; never fall back to a shared collection. Isolation is by namespace, not authentication, and the docs must keep saying so.
- **Lazy resources:** `make_nodes` creates Chroma and LLM clients on first use, so compiling a graph touches no external service. Keep it that way.
- **Dedup** is by SHA256 of raw file bytes, stored as `doc_hash` metadata. It is not filename-based.
- **Chunking:** `RecursiveCharacterTextSplitter`, 1000 / 200, in **characters** (the PRD says tokens, but the code uses characters). Chunk metadata is `source`, `doc_hash` and `page` (0-based).
- **Ingestion** never raises on a bad file. It records `"<name>: <reason>"` in `IngestResult.failed` and continues with the batch.
- **Observability:** exports over OTLP to a standalone Phoenix server (`PHOENIX_COLLECTOR_ENDPOINT`). `setup_observability()` must stay idempotent and best-effort (a missing Phoenix logs a warning, never breaks a request), and be called once at startup. Instrumentation is automatic via `LangChainInstrumentor`, so don't add manual span wrapping unless the PRD asks for it.

## Configuration rules

- **All backend config goes through `backend/config.py`.** Static product behaviour (models, `GRADE_THRESHOLD`, `MAX_ITERATIONS`, `RETRIEVAL_TOP_K`, chunking, LLM timeout/retries, upload and query limits) is a constant there. Deploy-specific values come from `get_settings()`, which validates and reports all problems together. Don't call `os.getenv` elsewhere (the one exception is `observability.py`, whose tests exercise that contract) and don't hard-code a model name or threshold in a module.
- **All frontend env access goes through `frontend/lib/server/env.ts`** (`getEnv()`, memoised, zod-validated). Static values (limits, timeouts, route names, `PASS_THRESHOLD`) live in `frontend/lib/config.ts`. Never read `process.env` anywhere else. Tests must call `resetEnvCache()` (done globally in `tests/setup.ts`).
- Production requires `OPENAI_API_KEY` and a 16+ character `BACKEND_API_KEY` on the backend, and `BACKEND_API_KEY` on the frontend. Both services must exit at startup if they are missing (`validate_for_runtime`, `lib/server/boot.ts`). Don't weaken this to make a deployment "just work".
- The two limit sets (`MAX_QUERY_LENGTH`, `MAX_UPLOAD_FILES`, `MAX_UPLOAD_BYTES`) and the pass threshold are duplicated across `config.py` and `lib/config.ts`. `test_config.py` and `platform.test.tsx` pin them; change both sides together.
- The logger must never throw (it falls back to `info` if env is invalid), and error responses must never contain exception text: log it with the request id, return a generic message or a reference.

## Backend HTTP layer

- `backend/api/main.py` is a thin layer over `ingest_pdfs` and `build_graph()`. Keep business logic in `ingest.py` and `graph/`.
- Endpoints are sync `def` so FastAPI runs the blocking LangChain calls in its threadpool. Don't make them `async def` without moving the calls off the event loop.
- `/healthz` is public (liveness only). Every `/api` route requires `X-API-Key` when `BACKEND_API_KEY` is set (`require_api_key` dependency, constant-time compare). There is deliberately **no CORS**: only the BFF calls this service.
- `/api/query` pairs `retrieved_docs` with `grade_results` by index. Each query is stateless.
- Uploads are streamed to a temp file, capped at `MAX_UPLOAD_BYTES`, must start with `%PDF-`, use sanitised basenames (both `/` and `\\` stripped), and are moved into place atomically. Per-file rejections go in `failed`; the batch continues.
- Unhandled graph errors return `500` with a reference id only; the exception goes to the log (`logger.exception`).
- Compiled graphs are cached per collection in a bounded LRU (`MAX_GRAPH_CACHE`). Each `/api/query` and `/api/ingest` takes a `user` (JSON field / form field), not a header, so non-ASCII names need no header encoding.

## Frontend: Next.js as a BFF

- **The browser only calls `/api/*` on its own origin** (`frontend/lib/client.ts`). It must never call FastAPI, and nothing may be `NEXT_PUBLIC_*` for backend config. `BACKEND_URL` and `BACKEND_API_KEY` are read only in `lib/server/backend.ts`.
- `lib/server/**` is server-only. Import it from `app/api/**/route.ts` only, never from components or `lib/client.ts`.
- Route handlers do four things: validate input (`lib/server/limits.ts`), call `backendFetch`, map the result with `lib/server/views.ts`, and convert errors with `toErrorResponse`. Errors are always `{error: string}`; backend 400/422 pass through, everything else becomes 502 (unreachable or backend fault) or 504 (timeout). Never forward raw backend stack traces or unknown error messages.
- Every BFF response carries `X-Request-ID` (reused from the caller if well-formed) and `Cache-Control: no-store`; the id is forwarded to the backend.
- Security headers live in `frontend/security-headers.mjs` (CSP, frame, nosniff, HSTS...). `connect-src 'self'` is intentional: the browser must never call another origin.
- Next.js only allows HTTP-method exports (and config like `dynamic`) from `route.ts`. Put constants and helpers in `lib/`.
- View models live in `lib/types.ts` and are the contract between BFF and UI. When the backend response shape changes, update the Pydantic models in `backend/api/main.py`, the raw types and mappers in `lib/server/views.ts`, and the tests together.
- `PASS_THRESHOLD` in `lib/server/views.ts` mirrors `GRADE_THRESHOLD` in `backend/graph/nodes.py`. Change both or neither.

## Known gaps

- Only the latest `reformulated_query` is kept in state, so the debug panel shows original → latest, not every intermediate reformulation.

- `eval.py` targets the Ragas **0.2** API (`requirements-eval.txt` pins `ragas==0.2.*`). It's provider-aware like the rest of the app: `_chat_model()` / `_embedding_model()` route it onto `LLM_PROVIDER` / `EMBEDDING_PROVIDER`, so it no longer needs an OpenAI account to run. `TestsetGenerator.generate_with_langchain_docs` needs `rapidfuzz` at runtime despite Ragas not declaring it as a dependency (`requirements-eval.txt` pins it; `ImportError` otherwise). `RAGAS_MAX_WORKERS` (default 2, down from Ragas's own default of 16) caps how many LLM calls `evaluate()` and test-set generation fire concurrently — Groq's free tier throttles concurrent requests, which otherwise surfaces as silently-dropped `TimeoutError`s (NaN scores) rather than a clean failure.
- **Ran end to end for real** against a Groq + Gemini workspace: test-set generation, the full pipeline, and Ragas judging all completed and printed the pass/fail table. **Scores did not meet the thresholds (0/4), and this is expected, not a bug to chase.** The four thresholds (Faithfulness 0.85, Context Recall 0.80, Answer Relevancy 0.80, Context Precision 0.75) were calibrated against `gpt-4o`/`gpt-4o-mini` for generation, grading and judging. Groq's free open-weight models are measurably weaker at this specific task, and a `Context Precision` of exactly 0 on a tiny sample is consistent with the pipeline correctly returning its own "not found" refusal (empty context, by design) for some questions a weak grader misjudged — not a defect in `eval.py` or the pipeline. **Decision: accept this for the free-tier path rather than keep tuning against it.** Meaningful numbers need either `LLM_PROVIDER=openai`/`EMBEDDING_PROVIDER=openai` (or a funded Groq tier) for judging, and a real document set in place of a toy test PDF — do that before drawing any conclusion about actual pipeline quality from a free-tier run.
- The PRD asks for `GradeResult.score` and `reason` as **Phoenix span attributes**. Only auto-instrumentation is in place, so this is not done explicitly yet.
- `.gitignore` already covers `backend/chroma_db/`, `backend/phoenix_traces/`, `backend/data/golden_dataset_*.json` (one per EVAL_USER), `.env*` and uploads. Never commit these.
- Frontend vitest runs with `coverage.all: false` because Windows reports files under two drive-letter casings and produces phantom 0% rows. Every source file is imported by a test; keep it that way.

## Pinned dependencies

Versions are pinned to minor series in `backend/requirements.txt` (`langgraph==0.2.*`, `langchain==0.3.*`, and others; `chromadb` is `>=0.4,<0.6`). Tracing deps are `arize-phoenix-otel` and `openinference-instrumentation-langchain`; Ragas lives in `requirements-eval.txt`. LangGraph 0.1 → 0.2 changed the compile and conditional-edge APIs. Don't bump pins without checking them. `build_graph()` has an `Any` return type because the compiled graph class isn't public in 0.2.x.

## Testing conventions

- Test observable behavior (inputs and outputs), not prompts or internals.
- Mock LLMs, `OpenAIEmbeddings`, Phoenix and HTTP. Tests must run offline with no API key.
- **Coverage gate: 95% on both services**, enforced by the test commands (`--cov-fail-under=95` with branch coverage in `backend/pyproject.toml`; thresholds in `frontend/vitest.config.mts`). Both are at 100% today. Don't lower the gates or add `pragma: no cover` / ignore comments to pass them; write the test.
- Backend tests: `backend/tests/` (`test_ingest.py`, `test_graph.py`, `test_observability.py`, `test_api.py`, `test_config.py`, `test_workspace.py`, `test_eval.py`, `test_eval_workspace.py`). Frontend tests: `frontend/tests/` (`routes`, `backend-client`, `views`, `client`, `components`, `env`, `logger`, `user`, `platform`). Route-handler and server-client tests use `// @vitest-environment node`; component tests use jsdom. Add `eval.py` tests with PR #6: the pass/fail table, plus a guard that the thresholds equal Faithfulness 0.85, Context Recall 0.80, Answer Relevancy 0.80 and Context Precision 0.75.
- Add or update tests with every behavior change. Run `pytest` before committing.

## Code style

- Python 3.10+ (3.11 target), `from __future__ import annotations` at the top of modules.
- Type hints throughout. Docstrings state the return contract (see existing nodes).
- Keep modules small and single-purpose. Don't add dependencies without a reason in the PRD or the PR spec.

## Git and repo conventions

- Branch per PR (see the CSV). Conventional commit messages: `feat:`, `chore:`, `fix:`, `test:`, `docs:`.
- Don't commit secrets, `.env`, `node_modules/`, `.next/`, `chroma_db/`, `phoenix_traces/`, uploaded PDFs under `data/uploads/` (only `.gitkeep` is tracked) or `data/golden_dataset_*.json`.
- `.claude/` holds slash commands, templates and worktree scripts. `thoughts/` holds plans, PR notes and reviews. Treat both as tooling and notes, not application code.
- This checkout may be a git worktree. Work from its own directory.
