# PR5 — feat: FastAPI backend and Next.js UI for ingestion and querying

**Branch:** `feat/fastapi-nextjs-ui`
**PR ID:** PR-5
**Depends on:** PR-2 (ingestion), PR-3 (CRAG graph), PR-4 (observability)
**Spec:** `issues/2026/06/agentic-crag-pipeline/05-fastapi-nextjs-ui.md` (supersedes the original Streamlit design)

---

## Amendment (monorepo + BFF + coverage gate)

This amendment **supersedes** the file paths, Assumption 3 and the CORS and proxy details below. Everything else stands.

| Change | Detail |
|---|---|
| Two-service layout | The Python code moved into `backend/` (modules stay top-level there: `api/`, `graph/`, `ingest.py`, `observability.py`, `eval.py`, `tests/`, `data/`). `frontend/` is unchanged in location. A root `package.json` (npm workspace over `frontend/`) provides `dev:backend`, `dev:frontend`, `test`, `typecheck`, `build`. Files were moved with `git mv`, so history follows. |
| True BFF | The browser calls only Next.js route handlers (`frontend/app/api/{health,ingest,query}/route.ts`). The `next.config` rewrite proxy is removed. Handlers validate input, call FastAPI through `lib/server/backend.ts`, map responses to view models (`lib/server/views.ts`, `lib/types.ts`) and map errors to `{error}` with 400/422 pass-through, 502 and 504. |
| Backend locked to the BFF | CORS and `FRONTEND_ORIGINS` are removed. If `BACKEND_API_KEY` is set, FastAPI requires a matching `X-API-Key` on every route (constant-time compare). The BFF sends it from a server-only env var. |
| BFF limits | Question 1–2000 characters; at most 20 files of 25 MB each; PDFs only (rejected files are reported in `failed` without calling the backend). |
| Response contract | Browser-facing shape is camelCase view models (`answer`, `chunks[].pageLabel`, `chunks[].passed`, ...), not the raw backend shape. |
| 95% coverage gate | Backend: `pytest-cov` with branch coverage, `--cov-fail-under=95` (`backend/pyproject.toml`). Frontend: Vitest + v8 coverage with 95% thresholds on lines, statements, functions and branches. Both currently at 100%. |
| Frontend test stack | Vitest 3, Testing Library, jsdom (components) and node environment (route handlers). Vitest is pinned to 3.x because Vitest 5 pulls in a native bundler that failed to install on Windows. |

### Amendment 2: production readiness

Adds `backend/config.py` (static constants plus validated settings with production fail-fast), `frontend/lib/config.ts` and `frontend/lib/server/env.ts` (zod-validated, memoised), a structured logger, request ids end to end, error redaction, a streaming upload path with size and `%PDF-` checks, a request-size guard in the BFF, security headers, `/healthz`, `/docs` off in production, `error.tsx`, accessibility fixes, boot-time validation that exits in production, Dockerfiles and a compose file. A review pass fixed: the logger throwing when env was invalid; exception text leaking via the 500 handler; unbounded in-memory uploads; non-atomic writes; per-query vector-store construction; missing LLM timeouts; duplicate React keys. Tests: backend 96, frontend 84, both at 100% with the 95% gate. Production smoke test confirmed headers, auth, request-id echo, the 413 guard, and that the server exits when the key is missing. **Docker images were not built** (daemon unavailable).

### Amendment 3: reconciled with master

`origin/master` had moved 25 commits (Streamlit deploy fixes, per-user isolation, a rewritten observability module, a Ragas `eval.py`). This branch merged it. Decisions:

- **Master's domain code is the base**: `make_nodes(collection_name)` / `build_graph(collection_name)`, `ingest_pdfs(paths, collection_name)`, `langchain_chroma`, standalone Phoenix over OTLP, `user_id` in state. It was moved into `backend/` and wired to `backend/config.py` (constants, bounded LLM calls).
- **Streamlit is removed** (`app.py`, `tests/test_app.py`, the Streamlit devcontainer); the FastAPI + Next.js stack replaces it. This retires master's Streamlit Cloud deployment path.
- **Workspaces carry through the stack**: a name gate in the UI (`localStorage`), `user` in the BFF and API contracts, `workspace.py` for `name → crag_{slug}`, per-user upload directories, a bounded per-collection graph cache. Isolation is by namespace, not authentication.
- **Observability** is now a separate Phoenix server (a compose service); the old in-process Phoenix and single-worker caveat are gone. `PHOENIX_COLLECTOR_ENDPOINT` was added to settings.
- **Master's tests for graph, ingest and observability were stale** (they tested the pre-refactor API and failed on master itself); they were rewritten for the factory design. `eval.py` was fixed to build a per-user graph (`EVAL_USER`) and is excluded from the coverage gate because it needs live OpenAI and Ragas, whose 0.2-style calls were not verified.
- `HLD.md` was rewritten for the new architecture.
- Final counts: backend 116 tests, frontend 102, both 100% with the 95% gate.

New tasks added by the amendment: **T9** move to `backend/` and add root workspace; **T10** BFF route handlers and server modules; **T11** frontend tests and coverage gate; **T12** backend coverage additions (auth, lifespan, ingest/graph edge cases).

Verified by a live smoke test: the real FastAPI app (graph and Phoenix stubbed) with `BACKEND_API_KEY` set, plus the real `next start`. A direct backend call without the key returned 401; BFF health, query, blank-query (400) and mixed PDF/non-PDF ingest all behaved as specified.

---

## What This PR Does

This PR replaces the `app.py` stub with a FastAPI backend and adds a Next.js frontend. The backend (`api/main.py`) is a thin HTTP layer over `ingest_pdfs()` and `build_graph()`. It exposes `GET /api/health`, `POST /api/ingest` and `POST /api/query`, and starts Phoenix and compiles the graph once in the FastAPI lifespan. The frontend (`frontend/`) provides drag-and-drop PDF upload with green/yellow/red per-file results, a question box, the final answer, and a collapsible Debug / Trace panel. The panel shows each retrieved chunk's source, page, score and reason, the reformulated query, and the iteration count.

After this PR the whole product is usable locally with `uvicorn app:app --port 8000` and `npm run dev` in `frontend/`. `eval.py` (PR-6) stays a stub.

---

## Assumptions

| # | Decision | Default applied | Reason | Revisit when |
|---|----------|----------------|--------|--------------|
| 1 | Replace Streamlit rather than run alongside it | Streamlit is removed from `requirements.txt` and from all docs | `app.py` was only a stub, so nothing is lost; two UIs would double the surface to maintain | Never |
| 2 | Frontend stack | Next.js 15 App Router, React 19, TypeScript, plain CSS, no UI library | User chose FastAPI + Next.js; the UI is one page, so a component library or state library isn't justified | If the UI grows past one page |
| 3 | How the browser reaches the API | Next.js `rewrites` proxy `/api/*` to `API_URL` (default `http://localhost:8000`) | Keeps the browser same-origin, so dev needs no CORS. CORS is still enabled on FastAPI (`FRONTEND_ORIGINS`) for direct calls | If the frontend is ever served from a different host than the proxy can reach |
| 4 | Endpoint style | Sync `def` handlers, not `async def` | `ingest_pdfs` and `graph.invoke` are blocking; FastAPI runs sync handlers in its threadpool, so the event loop stays free | If the pipeline gets async entry points |
| 5 | Graph lifecycle | Compiled once (`get_graph()`, module-level cache) and reused | Compilation is cheap but pointless to repeat; each `invoke` is stateless, so sharing is safe | If checkpointing or per-user state is added |
| 6 | Phoenix startup | `setup_observability()` runs in the lifespan, imported lazily | Idempotent by PR-4 design. The lazy import keeps `import api.main` light, and tests don't launch Phoenix | Never |
| 7 | Upload handling | Basename only, `.pdf` only, saved to `UPLOAD_DIR` (default `data/uploads`) before ingestion | Prevents path traversal (`../../x.pdf`); satisfies "uploaded PDFs persisted to disk" (PRD story 6). Non-PDFs are reported in `failed` instead of failing the whole request | If a different storage backend is needed |
| 8 | Same-name uploads | A new upload with an existing filename overwrites the file on disk | Ingestion dedups by content hash, not name, so the vector store is unaffected | If versioned uploads are needed |
| 9 | Chunk/grade pairing | `documents[i]` pairs `retrieved_docs[i]` with `grade_results[i]` by index | Same index-alignment contract `generate` already relies on | If grading is ever batched or reordered |
| 10 | Reformulation history | Return `original_query` and the latest `reformulated_query` only | `CRAGState` stores a single `reformulated_query`; keeping every step needs a state change, which is out of scope for a UI PR | Follow-up: add `reformulation_history` to state |
| 11 | Error mapping | Graph exceptions return HTTP 500 with the message as `detail`; blank query returns 422 | The UI shows `detail` inline instead of crashing | If error codes need to be distinguished (e.g. missing API key) |
| 12 | `notebook_environment="streamlit"` in `observability.py` | Left unchanged | A PR-4 test asserts it and it works; it is only a naming leftover | Follow-up: change the value and the test together |
| 13 | Python and Node versions | Python 3.11 (local env is 3.10 and works); Node ≥ 18.18, verified on 22 | Next.js 15 requirement | When pins move |
| 14 | `fastapi` / `uvicorn` pins | Lower bounds (`>=0.115`, `>=0.32`), not minor pins | The existing environment already has newer releases; the API surface used is stable | If a breaking release appears |

---

## Task Table

| Task ID | What it builds | Files |
|---------|---------------|-------|
| T1 | Dependency and ignore-file changes | `requirements.txt`, `.gitignore` |
| T2 | FastAPI app: models, lifespan, `/api/health`, `/api/ingest`, `/api/query` | `api/__init__.py`, `api/main.py` |
| T3 | ASGI entry point | `app.py` |
| T4 | API unit tests | `tests/test_api.py` |
| T5 | Next.js scaffold and API proxy | `frontend/package.json`, `tsconfig.json`, `next.config.mjs`, `.env.example`, `app/layout.tsx`, `app/globals.css` |
| T6 | Typed API client | `frontend/lib/api.ts` |
| T7 | Page: upload section, query section, debug panel | `frontend/app/page.tsx` |
| T8 | Docs and spec updates | `README.md`, `AGENTS.md`, `PRD-agentic-crag-pipeline.md`, `agentic-crag-pipeline.csv`, issue spec |

T1 → T2 → T3 → T4 is the backend chain. T5 → T6 → T7 is the frontend chain. The two chains share only the response shape, so they can proceed in parallel after T2's models are fixed. T8 comes last.

---

## Architecture Constraints

| Constraint | Source | Consequence if violated |
|-----------|--------|------------------------|
| `api/main.py` contains no pipeline logic; it calls `ingest_pdfs` and `build_graph()` only | PRD §Dependencies (UI is a presentation layer) | Logic duplicated outside the tested modules drifts from `ingest.py` and `graph/` |
| Initial graph state is exactly `{query, reformulated_query: None, retrieved_docs: [], grade_results: [], final_answer: None, iteration_count: 0}` | PRD §LangGraph State | Missing keys raise `KeyError` inside nodes |
| Each query is stateless: no history, no per-session state | PRD §Out of scope | Prior queries would influence later answers (PRD story 8) |
| Handlers stay sync `def` | Assumption 4 | Blocking LLM calls inside `async def` freeze the whole server |
| `setup_observability()` is called once at startup, never per request | PR-4 | Redundant calls are safe but pointless; omitting it means no traces |
| Pass threshold shown in the UI matches `GRADE_THRESHOLD = 0.7` | PRD §Relevance Grading | The UI would colour chunks differently from how the graph treated them. The UI also checks the server-computed `relevant` flag |
| Uploaded filenames reduced to basename; only `.pdf` accepted | Security (path traversal) | Arbitrary file write under or outside `data/uploads/` |
| Pydantic response models and `frontend/lib/api.ts` types stay in sync | Contract between the two chains | Silent UI breakage, such as `undefined` fields |
| Tests must not need `OPENAI_API_KEY`, network, or a live Phoenix | Established convention | Tests break offline |
| No eval UI and no auth | Spec §Out of scope | Scope creep |
| `.env`, `node_modules/`, `.next/`, `data/uploads/*` never committed | `.gitignore` | Secrets or large artefacts in git |

---

## T1 — Dependencies and ignore files

### What it builds

- `requirements.txt`: remove `streamlit`; add `fastapi>=0.115`, `uvicorn[standard]>=0.32`, `python-multipart` (required by FastAPI for form/file uploads) and `httpx` (required by `TestClient`).
- `.gitignore`: **remove** the existing `package.json` and `package-lock.json` entries (they would keep the frontend manifest out of git) and **add** `.next/`, `out/`, `*.tsbuildinfo`, `next-env.d.ts`. `node_modules/` is already ignored.

### Verifiable acceptance criteria

- [ ] `pip install -r requirements.txt` resolves with no Streamlit
- [ ] `git status` shows `frontend/package.json` as untracked, and `node_modules/` and `.next/` do not appear

---

## T2 — FastAPI app (`api/main.py`)

### What it builds

| Piece | Behaviour |
|---|---|
| `lifespan` | `setup_observability()` (lazy import), then `get_graph()` |
| `CORSMiddleware` | Origins from `FRONTEND_ORIGINS` (default `http://localhost:3000`) |
| `GET /api/health` | `{"status": "ok", "phoenix_url": "http://localhost:{PHOENIX_PORT}"}` |
| `POST /api/ingest` | Multipart `files[]`. For each file: take the basename, reject non-`.pdf` into `failed` as `"<name>: not a PDF"`, otherwise write to `UPLOAD_DIR`. Call `ingest_pdfs(saved)` and return `{ingested, skipped, failed}` (rejections are appended to `failed`). If nothing was saved, `ingest_pdfs` is not called |
| `POST /api/query` | Body `{"query": str}` (min length 1). Strip it; 422 if blank. Invoke the graph with the standard initial state. On exception return 500 with `detail=str(exc)`. Return `QueryResponse` |

Response models:

```
IngestResponse  { ingested: str[], skipped: str[], failed: str[] }
GradedDocument  { source, page|null, content, score|null, relevant, reason }
QueryResponse   { final_answer, original_query, reformulated_query|null,
                  iteration_count, documents: GradedDocument[] }
```

### Design decisions

| Decision | Choice | Reason |
|----------|--------|--------|
| Missing grade for a doc | `score=None`, `relevant=False`, `reason=""` | Avoids an `IndexError` if the lists ever differ in length |
| `final_answer` null | Return `""` | Keeps the response type a plain `str` |
| `page` | Pass through the 0-based value from metadata; the UI displays `page + 1` | Matches the ingestion contract |
| Module-level `_graph` | Plain global | Single-process local app; tests monkeypatch it |

### Layer compliance checklist

- [ ] Imports only `graph.graph.build_graph`, `ingest.ingest_pdfs`, and `observability` (lazily)
- [ ] No prompt, threshold or chunking logic in `api/`
- [ ] Handlers are `def`, not `async def`
- [ ] Env vars read with `os.getenv()` and defaults

### Known limitations

- Concurrent uploads of the same filename can race on the file write. Acceptable for a single local user.
- Ingestion is synchronous. A large batch holds the request open, and the UI shows "Ingesting…" until it finishes.
- No request size limit. Add one if the app is ever exposed beyond localhost.

### Verifiable acceptance criteria

- [ ] `uvicorn app:app` starts, Phoenix is reachable on `PHOENIX_PORT`, and `/docs` renders
- [ ] A multi-file upload containing a valid, a duplicate and a corrupt PDF returns them in `ingested`, `skipped` and `failed` respectively
- [ ] `../../evil.pdf` is saved as `data/uploads/evil.pdf`
- [ ] A blank query returns 422; a forced graph exception returns 500 with the message

---

## T3 — ASGI entry point (`app.py`)

Replace the stub with `from api.main import app`, so `uvicorn app:app` works. The file keeps its name, so `app.py` remains the single entry point.

- [ ] `python -c "import app; print(app.app.title)"` prints the title without starting Phoenix

---

## T4 — API tests (`tests/test_api.py`)

`TestClient` is used **without** the context manager, so the lifespan (Phoenix) never runs. `UPLOAD_DIR` is redirected to `tmp_path`. The graph and `ingest_pdfs` are replaced with fakes.

| Test | Asserts |
|---|---|
| `test_health` | Status `ok` |
| `test_query_returns_answer_and_graded_documents` | Query is stripped and passed with `iteration_count=0`; answer, reformulated query, iteration count, and per-document source, page, score and relevant flag are returned in order |
| `test_query_blank_rejected` | `""` and `"   "` return 422 |
| `test_query_graph_error_returns_500` | Status 500 and the message is in `detail` |
| `test_ingest_saves_files_and_reports_result` | Files exist on disk; response mirrors `IngestResult` |
| `test_ingest_rejects_non_pdf_and_strips_paths` | `.txt` goes to `failed`; `../../evil.pdf` is saved under `UPLOAD_DIR` as `evil.pdf` |

Per the PRD testing philosophy, the tests assert request/response behaviour only, not internal calls beyond the boundary fakes.

- [ ] `pytest` passes (50 tests at time of writing), offline and with no API key

---

## T5 — Next.js scaffold and proxy

### What it builds

- `package.json` (scripts: `dev`, `build`, `start`, `typecheck`), `tsconfig.json` (strict), `next.config.mjs` with the `/api/:path*` rewrite to `API_URL`.
- `.env.example` documenting `API_URL`.
- `app/layout.tsx` (metadata, global CSS) and `app/globals.css` (light/dark via `color-scheme`; green/yellow/red status colours).

### Design decisions

| Decision | Choice | Reason |
|----------|--------|--------|
| Files created by hand | Not `create-next-app` | The scaffold is non-interactive and minimal; no Tailwind, ESLint or telemetry prompts |
| Styling | One CSS file | One page; no build-time dependencies |
| Port | 3000 | Matches the default `FRONTEND_ORIGINS` |

### Verifiable acceptance criteria

- [ ] `npm install` succeeds
- [ ] `npm run typecheck` and `npm run build` pass

---

## T6 — Typed API client (`frontend/lib/api.ts`)

Types mirroring the Pydantic models, plus `getHealth()`, `ingestFiles(files)` and `runQuery(query)`. One shared `parse()` turns non-2xx responses into `Error(detail)`, reading FastAPI's `detail` field and falling back to the status text.

- [ ] A 500 from `/api/query` surfaces the server's message in the UI rather than "Failed to fetch"

---

## T7 — Page (`frontend/app/page.tsx`)

| Section | Behaviour |
|---|---|
| Header | Title; Phoenix link from `/api/health`. If health fails, a banner says the API is unreachable and shows the start command |
| Upload | Drag-and-drop zone that also opens a file picker (`multiple`, `application/pdf`). Shows "Ingesting…" while busy. Result lists: green *Ingested*, yellow *Skipped (already in knowledge base)*, red *Failed* (with reason). Empty lists are hidden. The input is reset after each upload so the same file can be re-selected |
| Query | Text input and Ask button, disabled while loading or blank. Button reads "Thinking…" while running. The previous result is cleared on a new submit |
| Answer | Rendered above the debug panel with `white-space: pre-wrap` |
| Debug / Trace | `<details>`, collapsed by default. Iteration count. Original → Reformulated, shown only when reformulation happened. Chunk cards (source, page+1, score to 2 decimals, reason, scrollable content), green when `relevant` and `score >= 0.7`, red otherwise |
| Errors | Inline red text for upload or query failures |

### Design decisions

| Decision | Choice | Reason |
|----------|--------|--------|
| Rendering the answer | Plain text, not markdown | No markdown dependency and no HTML-injection surface; the generator prompt doesn't require markdown |
| Client component | Single `"use client"` page | All state is local to interactions; nothing to server-render |
| Pass colouring | `relevant && score >= 0.7` | Server flag plus a defensive threshold check (see Architecture Constraints) |

### Verifiable acceptance criteria

- [ ] Drag-and-drop and click-to-browse both upload
- [ ] The loading state is visible during a query
- [ ] The answer is above the debug panel, and the panel is collapsed by default
- [ ] Passing and failing chunks are visually distinct
- [ ] A reformulated query appears under Original/Reformulated only when `reformulated_query` is non-null

---

## T8 — Docs and spec updates

- `README.md`: new architecture/run instructions, endpoint table, env vars, roadmap row for PR-5.
- `AGENTS.md`: current state table, commands, API and frontend rules, known gaps.
- `PRD-agentic-crag-pipeline.md`: Streamlit references replaced.
- `agentic-crag-pipeline.csv`: branch `feat/fastapi-nextjs-ui` and new title.
- Issue spec renamed to `05-fastapi-nextjs-ui.md` and rewritten.

Historical plans and reviews for PR-1 to PR-4 are **not** edited: they record decisions as made at the time.

- [ ] `README.md`, `requirements.txt`, `app.py`, `api/` and `frontend/` contain no Streamlit references. Remaining mentions are deliberate: `notebook_environment` (`observability.py`, its test, the PRD and `AGENTS.md`) and the issue specs for PRs 1–4 and 6, which are not rewritten here

---

## Manual end-to-end verification (needs `OPENAI_API_KEY`)

1. `uvicorn app:app --port 8000` and `cd frontend && npm run dev`.
2. Upload two PDFs. Both appear in green. Re-upload one. It appears in yellow.
3. Upload a renamed `.txt` or corrupt PDF alongside a good one. The bad file is red and the good one is green.
4. Ask a question the PDFs answer. The answer appears, and the debug panel shows green chunks with scores of 0.7 or more.
5. Ask an unrelated question. Expect `iteration_count` of 2, a reformulated query, and the "couldn't find relevant information… (Best relevance score…)" message.
6. Open the Phoenix link and confirm spans for retrieve, grade, reformulate and generate nodes plus the LLM calls.
7. Stop the API and reload the page. The "can't reach the API" banner appears.

---

## Out of scope / follow-ups

- Show every intermediate reformulation (needs `reformulation_history` in `CRAGState`).
- Attach `GradeResult.score` and `reason` as explicit Phoenix span attributes (PRD §Observability; not yet done).
- Rename `notebook_environment="streamlit"` and update its test.
- Streaming answers, upload progress, ingestion in a background task.
- Frontend tests (Playwright or Vitest) and CI.
- Authentication, deployment, multi-turn chat, an eval UI.
