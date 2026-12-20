"""FastAPI backend for the agentic CRAG pipeline.

This service is internal: only the Next.js BFF calls it. If BACKEND_API_KEY is
set, every /api request must carry a matching X-API-Key header (required in
production, see config.validate_for_runtime).

Endpoints:
    GET  /healthz      public liveness probe (no auth; for orchestrators)
    GET  /api/health   authenticated health + Phoenix URL
    POST /api/ingest   multipart PDFs + `user` -> IngestResult
    POST /api/query    {"query": str, "user": str} -> answer + debug trace

Each user name maps to its own Chroma collection (see workspace.py): documents
are isolated by namespace, not by authentication.

Run:  uvicorn app:app --port 8000
"""
from __future__ import annotations

import hmac
import logging
import os
import re
import threading
import uuid
from collections import OrderedDict
from contextlib import asynccontextmanager
from pathlib import Path, PureWindowsPath
from typing import Any

from fastapi import APIRouter, Depends, FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field

from config import (
    MAX_FILENAME_LENGTH,
    MAX_GRAPH_CACHE,
    MAX_QUERY_LENGTH,
    MAX_UPLOAD_BYTES,
    MAX_UPLOAD_FILES,
    MAX_USER_NAME_LENGTH,
    get_settings,
    validate_for_runtime,
)
from graph.graph import build_graph
from ingest import ingest_pdfs
from workspace import InvalidUserName, collection_name_for, normalize_user_name

logger = logging.getLogger("crag.api")

_graphs: "OrderedDict[str, Any]" = OrderedDict()  # collection -> compiled graph (LRU)
_graphs_lock = threading.Lock()
_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_CHUNK = 1024 * 1024


def get_graph(collection_name: str) -> Any:
    """Compiled CRAG graph for one workspace, cached (bounded LRU) and shared across requests."""
    with _graphs_lock:
        graph = _graphs.get(collection_name)
        if graph is None:
            graph = build_graph(collection_name)
            _graphs[collection_name] = graph
            while len(_graphs) > MAX_GRAPH_CACHE:
                _graphs.popitem(last=False)
        else:
            _graphs.move_to_end(collection_name)
        return graph


@asynccontextmanager
async def lifespan(_: FastAPI):
    settings = get_settings()
    logging.basicConfig(
        level=settings.log_level,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    validate_for_runtime(settings)  # fail fast on a misconfigured production deploy
    if settings.enable_observability:
        # Imported lazily so importing this module doesn't pull in Phoenix.
        from observability import setup_observability

        setup_observability()
    logger.info("backend ready (env=%s)", settings.environment)
    yield


def require_api_key(x_api_key: str | None = Header(default=None)) -> None:
    """Reject requests lacking the BFF shared secret. No-op if none is configured."""
    expected = get_settings().backend_api_key
    if expected and not hmac.compare_digest(x_api_key or "", expected):
        raise HTTPException(status_code=401, detail="invalid or missing API key")


_docs_enabled = not get_settings().is_production
app = FastAPI(
    title="Agentic CRAG Pipeline",
    lifespan=lifespan,
    docs_url="/docs" if _docs_enabled else None,
    redoc_url=None,
    openapi_url="/openapi.json" if _docs_enabled else None,
)
api = APIRouter(prefix="/api", dependencies=[Depends(require_api_key)])


@app.middleware("http")
async def request_id_middleware(request: Request, call_next):
    """Propagate the BFF's X-Request-ID (or mint one) and echo it on the response."""
    incoming = request.headers.get("x-request-id", "")
    request_id = incoming if _REQUEST_ID_RE.match(incoming) else uuid.uuid4().hex
    request.state.request_id = request_id
    response = await call_next(request)
    response.headers["X-Request-ID"] = request_id
    return response


# --------------------------------------------------------------------------- #
# Models
# --------------------------------------------------------------------------- #
class QueryRequest(BaseModel):
    query: str = Field(min_length=1, max_length=MAX_QUERY_LENGTH)
    user: str = Field(min_length=1, max_length=MAX_USER_NAME_LENGTH)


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


# --------------------------------------------------------------------------- #
# Upload helpers
# --------------------------------------------------------------------------- #
class _Rejected(Exception):
    """A single file was refused; reported in `failed`, the batch continues."""


def _safe_filename(raw: str | None) -> str:
    """Basename only (either path separator), no control characters, bounded length."""
    name = PureWindowsPath(raw or "").name
    name = "".join(ch for ch in name if ch.isprintable()).strip()
    return name[:MAX_FILENAME_LENGTH]


def _save_upload(upload: UploadFile, dest: Path) -> None:
    """Stream to a temp file, enforce size and PDF magic bytes, then atomically move."""
    tmp = dest.with_name(f"{dest.name}.{uuid.uuid4().hex}.tmp")
    size = 0
    head = b""
    try:
        with tmp.open("wb") as out:
            while chunk := upload.file.read(_CHUNK):
                size += len(chunk)
                if size > MAX_UPLOAD_BYTES:
                    raise _Rejected(f"larger than {MAX_UPLOAD_BYTES / (1024 * 1024):g} MB")
                if len(head) < 5:
                    head = (head + chunk)[:5]
                out.write(chunk)
        if head != b"%PDF-":
            raise _Rejected("not a valid PDF")
        os.replace(tmp, dest)
    finally:
        tmp.unlink(missing_ok=True)


# --------------------------------------------------------------------------- #
# Routes
# --------------------------------------------------------------------------- #
@app.get("/healthz", include_in_schema=False)
def healthz() -> dict:
    """Liveness only: no auth, no dependencies, safe for container probes."""
    return {"status": "ok"}


@api.get("/health")
def health() -> dict:
    return {"status": "ok", "phoenix_url": get_settings().phoenix_public_url}


@api.post("/ingest", response_model=IngestResponse)
def ingest(files: list[UploadFile] = File(...), user: str = Form(...)) -> IngestResponse:
    """Persist the user's uploaded PDFs, then ingest them into their workspace."""
    try:
        collection = collection_name_for(user)
    except InvalidUserName as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if len(files) > MAX_UPLOAD_FILES:
        raise HTTPException(status_code=400, detail=f"at most {MAX_UPLOAD_FILES} files per request")

    upload_dir = get_settings().upload_dir / collection  # per-user dir: same filenames can't collide
    upload_dir.mkdir(parents=True, exist_ok=True)

    saved: list[Path] = []
    rejected: list[str] = []
    for upload in files:
        name = _safe_filename(upload.filename)
        label = name or "(unnamed)"
        if not name.lower().endswith(".pdf"):
            rejected.append(f"{label}: not a PDF")
            continue
        try:
            _save_upload(upload, upload_dir / name)
        except _Rejected as exc:
            rejected.append(f"{name}: {exc}")
            continue
        saved.append(upload_dir / name)

    result = ingest_pdfs(saved, collection) if saved else None
    return IngestResponse(
        ingested=result.ingested if result else [],
        skipped=result.skipped if result else [],
        failed=(result.failed if result else []) + rejected,
    )


@api.post("/query", response_model=QueryResponse)
def query(body: QueryRequest, request: Request) -> QueryResponse:
    """Run the CRAG graph. Each call is stateless."""
    text = body.query.strip()
    if not text:
        raise HTTPException(status_code=422, detail="query must not be blank")
    try:
        user = normalize_user_name(body.user)
        collection = collection_name_for(user)
    except InvalidUserName as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    try:
        state = get_graph(collection).invoke(
            {
                "query": text,
                "reformulated_query": None,
                "retrieved_docs": [],
                "grade_results": [],
                "final_answer": None,
                "iteration_count": 0,
                "user_id": user,
            }
        )
    except Exception as exc:
        request_id = request.state.request_id
        # Full detail goes to the logs only; clients get a reference, never internals.
        logger.exception("query failed request_id=%s", request_id)
        raise HTTPException(
            status_code=500, detail=f"The query could not be completed (ref {request_id})."
        ) from exc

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


app.include_router(api)
