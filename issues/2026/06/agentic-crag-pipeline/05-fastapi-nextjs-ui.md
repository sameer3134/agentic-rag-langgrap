# feat: FastAPI backend and Next.js UI for ingestion and querying

> Issue #5 | Branch `feat/fastapi-nextjs-ui` | Type AFK
> Depends on: #2, #3, #4
> Source PRD: PRD-agentic-crag-pipeline.md
> Supersedes the original Streamlit design.

## What to build

A monorepo with two services: a FastAPI backend (`backend/`, entry `backend/app.py`) wrapping ingestion and the CRAG graph, and a Next.js frontend (`frontend/`) that is both the UI and a BFF. The browser only calls Next.js route handlers under `/api/*`; those call FastAPI server-side. Runs locally with `npm run dev:backend` and `npm run dev:frontend`. No user authentication; FastAPI is protected by a shared `BACKEND_API_KEY` between BFF and backend.

## Resolved decisions

**Workspaces:** every request carries a `user` name (JSON field for `/api/query`, form field for `/api/ingest`; 1–64 chars with at least one ASCII letter or digit). The backend maps it to the Chroma collection `crag_{slug}` (`backend/workspace.py`) and stores uploads under `UPLOAD_DIR/crag_{slug}/`. The UI asks for the name once (kept in `localStorage`) with a Switch user action. This is namespace isolation, not authentication.

**Startup (FastAPI lifespan):** `setup_observability()` once, then compile the graph once via `build_graph()` and reuse it.

**Endpoints** (sync `def`, so blocking LangChain calls run in the threadpool):
- `GET /api/health` returns `{status, phoenix_url}`.
- `POST /api/ingest`: multipart `files[]`. Save each to `data/uploads/{basename}` (only `.pdf`, path components stripped), call `ingest_pdfs`, return `{ingested, skipped, failed}`. Non-PDFs are added to `failed`.
- `POST /api/query`: `{"query": str}`, blank rejected with 422. Invokes the user's cached graph with the standard initial state plus `user_id`. Returns `{final_answer, original_query, reformulated_query, iteration_count, documents[]}` where each document has `source, page, content, score, relevant, reason`. Graph exceptions return 500 with the message.

**BFF (Next.js route handlers):** `GET /api/health`, `POST /api/ingest`, `POST /api/query`. They validate input (question 1–2000 chars; ≤20 PDFs of ≤25 MB), call FastAPI with `BACKEND_URL` and `X-API-Key` (server-side env only), return camelCase view models, and map failures to `{error}` (400/422 pass-through, 502 unreachable or backend fault, 504 timeout).

**Frontend (Next.js App Router, TypeScript):**
- The browser calls only its own `/api/*`; there are no CORS settings and nothing backend-related is `NEXT_PUBLIC_*`.
- Drag-and-drop upload; results as green (ingested), yellow (skipped), red (failed) lists.
- Question input, loading state while the graph runs, final answer displayed prominently above a `<details>` "Debug / Trace" panel (collapsed by default).
- Debug panel: each chunk's source, page, score and reason, green if `score >= 0.7` and red otherwise; original → reformulated query when reformulation happened; iteration count.
- Header link to the Phoenix UI from `/api/health`. A banner is shown if the API is unreachable.

## Acceptance criteria

- [ ] `uvicorn app:app` starts, launches Phoenix, and `/docs` loads
- [ ] `npm run dev` serves the UI on :3000 and the Phoenix link points to the correct port
- [ ] Uploading a valid PDF lists it as ingested; re-uploading lists it as skipped
- [ ] A corrupted PDF is listed as failed while other files in the batch are still ingested
- [ ] A loading state shows while a query runs
- [ ] The final answer appears above the debug panel, which is collapsed by default
- [ ] The debug panel shows each chunk's source, page, score and reason, with passing and failing chunks visually distinct
- [ ] When reformulation occurred, both the original and reformulated query are shown
- [ ] When no relevant documents are found, the "not found" message (with best score and reason) is the final answer
- [ ] Direct calls to FastAPI without `X-API-Key` return 401 when `BACKEND_API_KEY` is set
- [ ] `npm test` passes with the 95% coverage gate on both services (`pytest --cov-fail-under=95`, Vitest thresholds), plus `npm run typecheck` and `npm run build`

## Out of scope

- Multi-turn chat history; each query is stateless
- Authentication or user accounts
- Cloud deployment
- Any UI for triggering `eval.py` (issue #6)
- Showing every intermediate reformulation (state keeps only the latest)
