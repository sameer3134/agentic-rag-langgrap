# Agentic CRAG Pipeline

A self-correcting RAG pipeline over a closed corpus of PDFs, built on the **Corrective RAG (CRAG)** pattern with LangGraph. Retrieved chunks are graded for relevance *before* generation. If nothing passes, the query is reformulated and retried (up to 2 times). If that fails too, the pipeline returns an honest "not found" instead of hallucinating. Every node, LLM call and retrieval is traced in Arize Phoenix. A FastAPI backend and a Next.js frontend sit on top.

> **Status:** work in progress, delivered as a stack of PRs (see [Roadmap](#roadmap)). Ingestion, the CRAG graph and observability are implemented. The FastAPI backend and Next.js UI are implemented. Ragas evaluation (`eval.py`) is still a stub.

## How it works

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
| `grade_documents` | Scores each chunk 0.0–1.0 via structured output (`relevant`, `score`, `reason`). `relevant` is recomputed in Python as `score >= 0.7`; the LLM's own flag is not trusted | `gpt-4o-mini` |
| `reformulate_query` | Rewrites the query using the `reason` from the best-scoring failed chunk; increments `iteration_count` | `gpt-4o-mini` |
| `generate` | Answers using **only** chunks scoring ≥ 0.7 | `gpt-4o` |
| `not_found` | Returns a refusal containing the best score and the judge's reason | none |

**Routing** (`route_after_grading`, a pure function):

- any chunk ≥ 0.7 → `generate`
- none pass and `iteration_count < 2` → `reformulate_query`
- none pass and `iteration_count >= 2` → `not_found`

There is no web-search fallback. Answers come from the ingested PDFs only.

## Project layout

```
app.py              ASGI entry point (re-exports the FastAPI app)
api/main.py         FastAPI app: /api/health, /api/ingest, /api/query
frontend/           Next.js UI: upload, ask, debug/trace panel
ingest.py           PDF ingestion: hash, dedup, chunk, embed, store
eval.py             Ragas evaluation script (stub, PR #6)
observability.py    Phoenix launch + LangChain auto-instrumentation
graph/
  state.py          CRAGState and GradeResult TypedDicts
  nodes.py          Node functions and route_after_grading
  graph.py          build_graph(): StateGraph assembly
tests/              pytest suites for ingest, graph, observability and API
data/uploads/       Uploaded PDFs (contents git-ignored)
PRD-agentic-crag-pipeline.md   Full product requirements
issues/                        Per-PR implementation specs
agentic-crag-pipeline.csv      PR map and dependency order
```

## Setup

Requires Python 3.11 and an OpenAI API key.

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env             # then set OPENAI_API_KEY

cd frontend && npm install       # Node 18.18+ (tested on 22)
```

### Environment variables

| Variable | Default | Purpose |
|---|---|---|
| `OPENAI_API_KEY` | none (required) | Embeddings, grader and generator |
| `CHROMA_PERSIST_DIR` | `./chroma_db` | Chroma persistence directory |
| `PHOENIX_PORT` | `6006` | Phoenix UI port |
| `PHOENIX_TRACE_DIR` | `./phoenix_traces` | Trace persistence directory |
| `FRONTEND_ORIGINS` | `http://localhost:3000` | Comma-separated CORS origins for the API |
| `UPLOAD_DIR` | `data/uploads` | Where uploaded PDFs are saved |

The frontend reads `API_URL` (default `http://localhost:8000`, see `frontend/.env.example`) and proxies `/api/*` to it.

## Usage

### Ingest PDFs

```python
from pathlib import Path
from ingest import ingest_pdfs

result = ingest_pdfs([Path("data/uploads/paper.pdf")])
print(result.ingested, result.skipped, result.failed)
```

- Each file is hashed (SHA256 of the raw bytes). Re-ingesting identical bytes is a no-op and the file is reported in `skipped`, even if it was renamed.
- Text is split with `RecursiveCharacterTextSplitter` (1000 characters, 200 overlap) page by page. Chunks carry `source`, `doc_hash` and `page` (0-based) metadata.
- Corrupt, password-protected and scanned (no extractable text) PDFs go in `failed` with a reason. The rest of the batch continues.

### Query the graph

```python
from observability import setup_observability
from graph.graph import build_graph

setup_observability()            # Phoenix UI at http://localhost:6006
graph = build_graph()

state = graph.invoke({
    "query": "What chunk size works best?",
    "reformulated_query": None,
    "retrieved_docs": [],
    "grade_results": [],
    "final_answer": None,
    "iteration_count": 0,
})
print(state["final_answer"])
```

Each invocation is stateless. There is no chat history.

### Observability

`setup_observability()` is idempotent. It launches Phoenix in-process and calls `LangChainInstrumentor().instrument()`, so LangGraph nodes, LLM calls and Chroma retrievals appear as spans without manual wrapping. Traces persist to `PHOENIX_TRACE_DIR`.

### Run the app

```bash
# terminal 1: API on :8000 (also starts Phoenix on :6006)
uvicorn app:app --reload --port 8000

# terminal 2: UI on :3000
cd frontend && npm run dev
```

Open http://localhost:3000. Upload PDFs, ask a question, and expand **Debug / Trace** to see each retrieved chunk with its grade, the reformulated query and the iteration count. Interactive API docs are at http://localhost:8000/docs.

| Endpoint | Description |
|---|---|
| `GET /api/health` | Liveness and Phoenix URL |
| `POST /api/ingest` | Multipart `files[]` (PDFs). Returns `{ingested, skipped, failed}` |
| `POST /api/query` | `{"query": "..."}`. Returns the answer plus `documents` (source, page, score, reason), `reformulated_query` and `iteration_count` |

### Evaluation (planned)

```bash
python eval.py           # PR #6: not yet implemented
```

The evaluation plan: ~50 synthetic Q&A pairs from Ragas `TestsetGenerator` (cached in `data/golden_dataset.json`), scored against these thresholds:

| Metric | Threshold |
|---|---|
| Faithfulness | ≥ 0.85 |
| Context Recall | ≥ 0.80 |
| Answer Relevancy | ≥ 0.80 |
| Context Precision | ≥ 0.75 |

## Testing

```bash
pytest
cd frontend && npm run typecheck && npm run build
```

The tests mock LLMs, embeddings and Phoenix, so no API key or network access is needed. They cover dedup, chunking, error handling and hash metadata for ingestion. They also cover grading, routing, `not_found` and `generate` filtering, graph compilation and the 2-iteration cap, plus observability idempotency and environment handling.

## Roadmap

| PR | Branch | Scope | Status |
|---|---|---|---|
| 1 | `chore/project-scaffold` | Scaffold and environment | Done |
| 2 | `feat/pdf-ingestion` | PDF ingestion with dedup | Done |
| 3 | `feat/crag-graph` | CRAG nodes, routing, assembly | Done |
| 4 | `feat/observability` | Phoenix observability | Done |
| 5 | `feat/fastapi-nextjs-ui` | FastAPI backend and Next.js UI | Implemented (pending PR) |
| 6 | `feat/ragas-eval` | Ragas evaluation and golden dataset | Planned |

## Out of scope

Web-search fallback, OCR for scanned PDFs, multi-turn chat, authentication, cloud deployment, CI evaluation gates, hybrid BM25 search and non-PDF formats. See the [PRD](PRD-agentic-crag-pipeline.md) for the reasoning.
