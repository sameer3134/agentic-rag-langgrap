"""FastAPI backend for the agentic CRAG pipeline.

This service is internal: only the Next.js BFF calls it. If BACKEND_API_KEY is
set, every /api request must carry a matching X-API-Key header.

Endpoints:
    GET  /api/health   liveness + Phoenix URL
    POST /api/ingest   multipart PDF upload -> IngestResult
    POST /api/query    {"query": str} -> answer + debug trace

Run:  uvicorn app:app --reload --port 8000
"""
from __future__ import annotations

import hmac
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, File, Header, HTTPException, UploadFile
from pydantic import BaseModel, Field

from graph.graph import build_graph
from ingest import ingest_pdfs

load_dotenv()

UPLOAD_DIR = Path(os.getenv("UPLOAD_DIR", "data/uploads"))
PHOENIX_PORT = int(os.getenv("PHOENIX_PORT", "6006"))

_graph: Any = None


def get_graph() -> Any:
    """Compile the CRAG graph once and reuse it."""
    global _graph
    if _graph is None:
        _graph = build_graph()
    return _graph


@asynccontextmanager
async def lifespan(_: FastAPI):
    # Imported lazily so importing this module doesn't pull in Phoenix.
    from observability import setup_observability

    setup_observability()
    get_graph()
    yield


def require_api_key(x_api_key: str | None = Header(default=None)) -> None:
    """Reject requests lacking the BFF shared secret. No-op if none is configured."""
    expected = os.getenv("BACKEND_API_KEY")
    if expected and not hmac.compare_digest(x_api_key or "", expected):
        raise HTTPException(status_code=401, detail="invalid or missing API key")


app = FastAPI(
    title="Agentic CRAG Pipeline",
    lifespan=lifespan,
    dependencies=[Depends(require_api_key)],
)


class QueryRequest(BaseModel):
    query: str = Field(min_length=1)


class IngestResponse(BaseModel):
    ingested: list[str]
    skipped: list[str]
    failed: list[str]


class GradedDocument(BaseModel):
    source: str
    page: int | None
    content: str
    score: float | None
    relevant: bool
    reason: str


class QueryResponse(BaseModel):
    final_answer: str
    original_query: str
    reformulated_query: str | None
    iteration_count: int
    documents: list[GradedDocument]


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok", "phoenix_url": f"http://localhost:{PHOENIX_PORT}"}


@app.post("/api/ingest", response_model=IngestResponse)
def ingest(files: list[UploadFile] = File(...)) -> IngestResponse:
    """Persist uploaded PDFs to data/uploads/ then ingest them."""
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

    saved: list[Path] = []
    rejected: list[str] = []
    for upload in files:
        name = Path(upload.filename or "").name  # strip any client-supplied path
        if not name.lower().endswith(".pdf"):
            rejected.append(f"{name or '(unnamed)'}: not a PDF")
            continue
        dest = UPLOAD_DIR / name
        dest.write_bytes(upload.file.read())
        saved.append(dest)

    result = ingest_pdfs(saved) if saved else None
    return IngestResponse(
        ingested=result.ingested if result else [],
        skipped=result.skipped if result else [],
        failed=(result.failed if result else []) + rejected,
    )


@app.post("/api/query", response_model=QueryResponse)
def query(body: QueryRequest) -> QueryResponse:
    """Run the CRAG graph. Each call is stateless."""
    text = body.query.strip()
    if not text:
        raise HTTPException(status_code=422, detail="query must not be blank")

    try:
        state = get_graph().invoke(
            {
                "query": text,
                "reformulated_query": None,
                "retrieved_docs": [],
                "grade_results": [],
                "final_answer": None,
                "iteration_count": 0,
            }
        )
    except Exception as exc:  # surface pipeline failures to the client
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    grades = state.get("grade_results", [])
    documents: list[GradedDocument] = []
    for i, doc in enumerate(state.get("retrieved_docs", [])):
        grade = grades[i] if i < len(grades) else None  # index-aligned
        documents.append(
            GradedDocument(
                source=doc.metadata.get("source", "unknown"),
                page=doc.metadata.get("page"),
                content=doc.page_content,
                score=grade["score"] if grade else None,
                relevant=grade["relevant"] if grade else False,
                reason=grade["reason"] if grade else "",
            )
        )

    return QueryResponse(
        final_answer=state.get("final_answer") or "",
        original_query=text,
        reformulated_query=state.get("reformulated_query"),
        iteration_count=state.get("iteration_count", 0),
        documents=documents,
    )
