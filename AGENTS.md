# AGENTS.md

Guidance for AI coding agents working in this repo. For the product overview see [README.md](README.md). For requirements see [PRD-agentic-crag-pipeline.md](PRD-agentic-crag-pipeline.md).

## What this is

An agentic Corrective-RAG (CRAG) pipeline over a closed PDF corpus. LangGraph state machine: `retrieve → grade_documents → (generate | reformulate_query → retrieve | not_found)`. Arize Phoenix for tracing, Ragas for evaluation, FastAPI for the backend, Next.js for the UI.

## Current state

| Area | File(s) | State |
|---|---|---|
| Ingestion | `ingest.py` | Implemented |
| State schema | `graph/state.py` | Implemented |
| Nodes and routing | `graph/nodes.py` | Implemented |
| Graph assembly | `graph/graph.py` | Implemented |
| Observability | `observability.py` | Implemented |
| FastAPI backend | `api/main.py`, `app.py` | Implemented (PR #5, `feat/fastapi-nextjs-ui`) |
| Next.js UI | `frontend/` | Implemented (PR #5) |
| Ragas eval | `eval.py` | **Stub** (PR #6, `feat/ragas-eval`) |

Work is split into one PR per branch. The order and dependencies are in `agentic-crag-pipeline.csv`. Per-PR specs are in `issues/2026/06/agentic-crag-pipeline/`. Stay in scope of the PR you are on, and don't implement a stub that belongs to a later PR.

## Commands

```bash
pip install -r requirements.txt   # Python 3.11
pytest                            # all tests; no network or API key needed
pytest tests/test_graph.py -k route
uvicorn app:app --reload --port 8000   # backend (also starts Phoenix)
cd frontend && npm install && npm run dev   # UI on :3000
cd frontend && npm run typecheck && npm run build
python eval.py                    # not yet functional
```

Copy `.env.example` to `.env`. Required: `OPENAI_API_KEY`. Optional: `CHROMA_PERSIST_DIR`, `PHOENIX_PORT`, `PHOENIX_TRACE_DIR`, `FRONTEND_ORIGINS`, `UPLOAD_DIR`. Frontend: `API_URL` (see `frontend/.env.example`).

## Architecture invariants

Don't change these without updating the PRD and tests:

- **Threshold:** a chunk passes iff `score >= 0.7` (`GRADE_THRESHOLD` in `graph/nodes.py`). `relevant` is computed in Python from the score. Never trust the LLM's own `relevant` flag.
- **Loop cap:** `MAX_ITERATIONS = 2`. `reformulate_query` is the only place `iteration_count` is incremented.
- **Routing:** `route_after_grading` is pure (no I/O, no LLM). Keep it that way so it stays unit-testable.
- **State:** `CRAGState` and `GradeResult` are `TypedDict`s. Nodes return **partial dicts** and never mutate the input state. `query` is never overwritten. Reformulations go in `reformulated_query`.
- **Active query:** nodes use `state.get("reformulated_query") or state["query"]`.
- **Models:** `gpt-4o-mini` for grading and reformulation, `gpt-4o` for generation, `text-embedding-3-small` for embeddings.
- **`generate`** pairs `retrieved_docs` with `grade_results` by index (`zip`). Keep the two lists aligned.
- **`not_found`** refusal format is fixed: `I couldn't find relevant information in the knowledge base. (Best relevance score: {score:.2f} — reason: '{reason}')`. Tests assert this string.
- **No web-search fallback.** The corpus is closed.
- **Chroma collection** is `crag_corpus`. It is defined separately in `ingest.py` and `graph/nodes.py`, so change both together.
- **Dedup** is by SHA256 of raw file bytes, stored as `doc_hash` metadata. It is not filename-based.
- **Chunking:** `RecursiveCharacterTextSplitter`, 1000 / 200, in **characters** (the PRD says tokens, but the code uses characters). Chunk metadata is `source`, `doc_hash` and `page` (0-based).
- **Ingestion** never raises on a bad file. It records `"<name>: <reason>"` in `IngestResult.failed` and continues with the batch.
- **Observability:** `setup_observability()` must stay idempotent and be called once at app startup. Instrumentation is automatic via `LangChainInstrumentor`, so don't add manual span wrapping unless the PRD asks for it. Phoenix uses `notebook_environment="streamlit"` (a leftover from the Streamlit design; a test asserts it, so change both together if you revisit it). `api/main.py` calls `setup_observability()` in the FastAPI lifespan.

## API and frontend

- `api/main.py` is a thin layer over `ingest_pdfs` and `build_graph()`. Keep business logic in `ingest.py` and `graph/`.
- Endpoints are sync `def` so FastAPI runs the blocking LangChain calls in its threadpool. Don't make them `async def` without moving the calls off the event loop.
- `/api/query` pairs `retrieved_docs` with `grade_results` by index, then returns them as `documents`. Each query is stateless.
- Uploaded filenames are reduced to their basename and only `.pdf` is accepted.
- The frontend (`frontend/`, Next.js App Router, TypeScript) proxies `/api/*` to FastAPI via `rewrites` in `next.config.mjs`. API types are in `frontend/lib/api.ts`; keep them in sync with the Pydantic models in `api/main.py`.
- API tests (`tests/test_api.py`) use `TestClient` without the lifespan, so Phoenix isn't started.

## Known gaps

- Only the latest `reformulated_query` is kept in state, so the debug panel shows original → latest, not every intermediate reformulation.

- The PRD asks for `GradeResult.score` and `reason` as **Phoenix span attributes**. Only auto-instrumentation is in place, so this is not done explicitly yet.
- `.env.example` and `.gitignore` already cover `chroma_db/`, `phoenix_traces/` and `data/golden_dataset.json`. Never commit these or `.env`.

## Pinned dependencies

Versions are pinned to minor series in `requirements.txt` (`langgraph==0.2.*`, `chromadb==0.5.*`, `arize-phoenix==4.*`, `ragas==0.1.*`, and others). LangGraph 0.1 → 0.2 changed the compile and conditional-edge APIs. Don't bump pins without checking them. `build_graph()` has an `Any` return type because the compiled graph class isn't public in 0.2.x.

## Testing conventions

- Test observable behavior (inputs and outputs), not prompts or internals.
- Mock LLMs, `OpenAIEmbeddings` and Phoenix. Tests must run offline with no API key.
- Tests live in `tests/`: `test_ingest.py`, `test_graph.py`, `test_observability.py`, `test_api.py`. Add `eval.py` tests with PR #6: the pass/fail table, plus a guard that the thresholds equal Faithfulness 0.85, Context Recall 0.80, Answer Relevancy 0.80 and Context Precision 0.75.
- Add or update tests with every behavior change. Run `pytest` before committing.

## Code style

- Python 3.11, `from __future__ import annotations` at the top of modules.
- Type hints throughout. Docstrings state the return contract (see existing nodes).
- Keep modules small and single-purpose. Don't add dependencies without a reason in the PRD or the PR spec.

## Git and repo conventions

- Branch per PR (see the CSV). Conventional commit messages: `feat:`, `chore:`, `fix:`, `test:`, `docs:`.
- Don't commit secrets, `.env`, `node_modules/`, `.next/`, `chroma_db/`, `phoenix_traces/`, uploaded PDFs under `data/uploads/` (only `.gitkeep` is tracked) or `data/golden_dataset.json`.
- `.claude/` holds slash commands, templates and worktree scripts. `thoughts/` holds plans, PR notes and reviews. Treat both as tooling and notes, not application code.
- This checkout may be a git worktree. Work from its own directory.
