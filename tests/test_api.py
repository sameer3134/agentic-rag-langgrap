"""API tests: LLMs, Chroma and Phoenix are mocked; no network needed."""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from langchain_core.documents import Document

import api.main as api_main


class FakeGraph:
    def __init__(self, state):
        self.state = state
        self.seen = None

    def invoke(self, initial):
        self.seen = initial
        return self.state


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(api_main, "UPLOAD_DIR", tmp_path / "uploads")
    return TestClient(api_main.app)  # no `with`: lifespan (Phoenix) not run


def test_health(client):
    assert client.get("/api/health").json()["status"] == "ok"


def test_query_returns_answer_and_graded_documents(client, monkeypatch):
    docs = [
        Document(page_content="good", metadata={"source": "a.pdf", "page": 2}),
        Document(page_content="bad", metadata={"source": "b.pdf", "page": 0}),
    ]
    grades = [
        {"doc_id": "a_0", "score": 0.9, "relevant": True, "reason": "on topic"},
        {"doc_id": "b_1", "score": 0.1, "relevant": False, "reason": "off topic"},
    ]
    graph = FakeGraph({
        "retrieved_docs": docs, "grade_results": grades, "final_answer": "42",
        "reformulated_query": "better q", "iteration_count": 1,
    })
    monkeypatch.setattr(api_main, "_graph", graph)

    body = client.post("/api/query", json={"query": "  what? "}).json()

    assert graph.seen["query"] == "what?"
    assert graph.seen["iteration_count"] == 0
    assert body["final_answer"] == "42"
    assert body["reformulated_query"] == "better q"
    assert body["iteration_count"] == 1
    assert [(d["source"], d["page"], d["score"], d["relevant"]) for d in body["documents"]] == [
        ("a.pdf", 2, 0.9, True), ("b.pdf", 0, 0.1, False),
    ]


def test_query_blank_rejected(client):
    assert client.post("/api/query", json={"query": "   "}).status_code == 422
    assert client.post("/api/query", json={"query": ""}).status_code == 422


def test_query_graph_error_returns_500(client, monkeypatch):
    class Boom:
        def invoke(self, _):
            raise RuntimeError("openai down")

    monkeypatch.setattr(api_main, "_graph", Boom())
    r = client.post("/api/query", json={"query": "q"})
    assert r.status_code == 500
    assert "openai down" in r.json()["detail"]


def test_ingest_saves_files_and_reports_result(client, monkeypatch, tmp_path):
    captured = {}

    def fake_ingest(paths):
        captured["paths"] = paths
        return SimpleNamespace(ingested=["a.pdf"], skipped=["b.pdf"], failed=["c.pdf: bad"])

    monkeypatch.setattr(api_main, "ingest_pdfs", fake_ingest)
    files = [("files", (n, b"%PDF-x", "application/pdf")) for n in ("a.pdf", "b.pdf", "c.pdf")]
    body = client.post("/api/ingest", files=files).json()

    assert body == {"ingested": ["a.pdf"], "skipped": ["b.pdf"], "failed": ["c.pdf: bad"]}
    assert all(p.exists() for p in captured["paths"])


def test_ingest_rejects_non_pdf_and_strips_paths(client, monkeypatch):
    captured = {}
    monkeypatch.setattr(
        api_main, "ingest_pdfs",
        lambda paths: captured.setdefault("paths", paths) and SimpleNamespace(ingested=[p.name for p in paths], skipped=[], failed=[]),
    )
    files = [
        ("files", ("notes.txt", b"hi", "text/plain")),
        ("files", ("../../evil.pdf", b"%PDF-x", "application/pdf")),
    ]
    body = client.post("/api/ingest", files=files).json()

    assert body["failed"] == ["notes.txt: not a PDF"]
    assert body["ingested"] == ["evil.pdf"]
    assert captured["paths"][0].parent == api_main.UPLOAD_DIR
