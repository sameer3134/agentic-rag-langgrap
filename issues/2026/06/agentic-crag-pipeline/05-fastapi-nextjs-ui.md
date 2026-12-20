# feat: FastAPI backend and Next.js UI for ingestion and querying

> Issue #5 | Branch `feat/fastapi-nextjs-ui` | Type AFK
> Depends on: #2, #3, #4
> Source PRD: PRD-agentic-crag-pipeline.md
> Supersedes the original Streamlit design.

## What to build

A FastAPI backend (`api/main.py`, exposed via `app.py`) wrapping ingestion and the CRAG graph, and a Next.js frontend (`frontend/`) with a PDF upload section and a query section with a collapsible debug panel. Runs locally with `uvicorn app:app --port 8000` and `npm run dev` in `frontend/`. No authentication.

## Resolved decisions

**Startup (FastAPI lifespan):** `setup_observability()` once, then compile the graph once via `build_graph()` and reuse it.

**Endpoints** (sync `def`, so blocking LangChain calls run in the threadpool):
- `GET /api/health` returns `{status, phoenix_url}`.
- `POST /api/ingest`: multipart `files[]`. Save each to `data/uploads/{basename}` (only `.pdf`, path components stripped), call `ingest_pdfs`, return `{ingested, skipped, failed}`. Non-PDFs are added to `failed`.
- `POST /api/query`: `{"query": str}`, blank rejected with 422. Invokes the graph with the standard initial state. Returns `{final_answer, original_query, reformulated_query, iteration_count, documents[]}` where each document has `source, page, content, score, relevant, reason`. Graph exceptions return 500 with the message.

**Frontend (Next.js App Router, TypeScript):**
- `/api/*` is proxied to FastAPI through `rewrites` (`API_URL`, default `http://localhost:8000`).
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
- [ ] `pytest` (including `tests/test_api.py`), `npm run typecheck` and `npm run build` pass

## Out of scope

- Multi-turn chat history; each query is stateless
- Authentication or user accounts
- Cloud deployment
- Any UI for triggering `eval.py` (issue #6)
- Showing every intermediate reformulation (state keeps only the latest)
