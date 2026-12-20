"""API tests: LLMs, Chroma and Phoenix are mocked; no network needed."""
from __future__ import annotations

import io
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from langchain_core.documents import Document

import api.main as api_main
from config import MAX_UPLOAD_BYTES, MAX_UPLOAD_FILES

PDF = b"%PDF-1.4 minimal"
USER = "Alice B"  # -> collection crag_alice_b


class FakeGraph:
    def __init__(self, state):
        self.state = state
        self.seen = None

    def invoke(self, initial):
        self.seen = initial
        return self.state


@pytest.fixture(autouse=True)
def clean_env(monkeypatch, tmp_path):
    for name in ("BACKEND_API_KEY", "APP_ENV", "PHOENIX_PORT", "PHOENIX_PUBLIC_URL", "ENABLE_OBSERVABILITY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path / "uploads"))


@pytest.fixture
def client():
    return TestClient(api_main.app)  # no `with`: lifespan (Phoenix) not run


def pdf_file(name="a.pdf", data=PDF):
    return ("files", (name, data, "application/pdf"))


def ingest(client, files, user=USER, **kw):
    return client.post("/api/ingest", files=files, data={"user": user} if user is not None else {}, **kw)


def ask(client, query="q", user=USER, **kw):
    body = {"query": query}
    if user is not None:
        body["user"] = user
    return client.post("/api/query", json=body, **kw)


# ------------------------------- health ---------------------------------- #
def test_healthz_is_public_even_when_key_configured(client, monkeypatch):
    monkeypatch.setenv("BACKEND_API_KEY", "k" * 16)
    assert client.get("/healthz").json() == {"status": "ok"}


def test_health_reports_phoenix_url(client, monkeypatch):
    assert client.get("/api/health").json() == {"status": "ok", "phoenix_url": "http://localhost:6006"}
    monkeypatch.setenv("PHOENIX_PUBLIC_URL", "https://traces.example.com/")
    assert client.get("/api/health").json()["phoenix_url"] == "https://traces.example.com"


# -------------------------------- auth ----------------------------------- #
def test_api_key_not_required_when_unset(client):
    assert client.get("/api/health").status_code == 200


def test_api_key_required_when_configured(client, monkeypatch):
    monkeypatch.setenv("BACKEND_API_KEY", "s3cret")
    assert client.get("/api/health").status_code == 401
    assert client.get("/api/health", headers={"X-API-Key": "wrong"}).status_code == 401
    assert client.get("/api/health", headers={"X-API-Key": "s3cret"}).status_code == 200


def test_api_key_protects_query_and_ingest(client, monkeypatch):
    monkeypatch.setenv("BACKEND_API_KEY", "s3cret")
    assert ask(client).status_code == 401
    assert ingest(client, [pdf_file()]).status_code == 401


def test_docs_are_disabled_in_production(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    import importlib

    reloaded = importlib.reload(api_main)
    try:
        c = TestClient(reloaded.app)
        assert c.get("/docs").status_code == 404
        assert c.get("/openapi.json").status_code == 404
    finally:
        monkeypatch.delenv("APP_ENV")
        importlib.reload(api_main)


# ------------------------------ request id ------------------------------- #
def test_request_id_is_echoed_when_valid(client):
    r = client.get("/healthz", headers={"X-Request-ID": "abc-123"})
    assert r.headers["X-Request-ID"] == "abc-123"


def test_request_id_is_minted_when_missing_or_invalid(client):
    minted = client.get("/healthz").headers["X-Request-ID"]
    assert len(minted) == 32
    bad = client.get("/healthz", headers={"X-Request-ID": "bad id with spaces!"}).headers["X-Request-ID"]
    assert bad != "bad id with spaces!" and len(bad) == 32


# -------------------------------- query ---------------------------------- #
@pytest.fixture
def graphs(monkeypatch):
    """Replace graph construction; records which collection each graph was built for."""
    built = {}

    def factory(collection):
        built.setdefault(collection, FakeGraph(built.get("_state", {})))
        return built[collection]

    monkeypatch.setattr(api_main, "build_graph", factory)
    api_main._graphs.clear()
    yield built
    api_main._graphs.clear()


def test_query_returns_answer_and_graded_documents(client, graphs):
    docs = [
        Document(page_content="good", metadata={"source": "a.pdf", "page": 2}),
        Document(page_content="bad", metadata={"source": "b.pdf", "page": 0}),
    ]
    grades = [
        {"doc_id": "a_0", "score": 0.9, "relevant": True, "reason": "on topic"},
        {"doc_id": "b_1", "score": 0.1, "relevant": False, "reason": "off topic"},
    ]
    graphs["_state"] = {
        "retrieved_docs": docs, "grade_results": grades, "final_answer": "42",
        "reformulated_query": "better q", "iteration_count": 1,
    }

    body = ask(client, "  what? ").json()
    graph = graphs["crag_alice_b"]

    assert graph.seen["query"] == "what?"
    assert graph.seen["iteration_count"] == 0
    assert graph.seen["user_id"] == "Alice B"
    assert body["final_answer"] == "42"
    assert body["reformulated_query"] == "better q"
    assert body["iteration_count"] == 1
    assert [(d["source"], d["page"], d["score"], d["relevant"]) for d in body["documents"]] == [
        ("a.pdf", 2, 0.9, True), ("b.pdf", 0, 0.1, False),
    ]


def test_each_user_gets_their_own_graph_and_graphs_are_reused(client, graphs):
    graphs["_state"] = {"final_answer": "x"}
    ask(client, user="Alice")
    ask(client, user="alice!")  # same slug -> same workspace
    ask(client, user="Bob")

    assert sorted(k for k in graphs if k != "_state") == ["crag_alice", "crag_bob"]


def test_query_rejects_missing_or_invalid_user(client, graphs):
    assert ask(client, user=None).status_code == 422
    assert ask(client, user="").status_code == 422
    assert ask(client, user="x" * 65).status_code == 422
    r = ask(client, user="!!!")
    assert r.status_code == 422 and "letter or digit" in r.json()["detail"]


def test_query_blank_or_oversized_rejected(client, graphs):
    assert ask(client, "   ").status_code == 422
    assert ask(client, "").status_code == 422
    assert ask(client, "x" * 2001).status_code == 422


def test_query_graph_error_hides_internals_and_returns_reference(client, graphs, caplog):
    class Boom:
        def invoke(self, _):
            raise RuntimeError("sk-secret-internal-detail")

    graphs["crag_alice_b"] = Boom()
    with caplog.at_level("ERROR", logger="crag.api"):
        r = ask(client, headers={"X-Request-ID": "req-1"})

    assert r.status_code == 500
    assert "sk-secret-internal-detail" not in r.text
    assert "ref req-1" in r.json()["detail"]
    assert "sk-secret-internal-detail" in caplog.text  # full detail is logged server-side


def test_query_tolerates_missing_grade_and_null_answer(client, graphs):
    graphs["_state"] = {
        "retrieved_docs": [Document(page_content="x", metadata={})],
        "grade_results": [],
        "final_answer": None,
    }
    body = ask(client).json()

    assert body["final_answer"] == ""
    assert body["iteration_count"] == 0
    assert body["documents"] == [{
        "source": "unknown", "page": None, "content": "x",
        "score": None, "relevant": False, "reason": "",
    }]


# ------------------------------ graph cache ------------------------------ #
def test_get_graph_builds_once_per_collection(monkeypatch):
    api_main._graphs.clear()
    builder = MagicMock(side_effect=lambda c: f"graph-{c}")
    monkeypatch.setattr(api_main, "build_graph", builder)

    assert api_main.get_graph("crag_a") == "graph-crag_a"
    assert api_main.get_graph("crag_a") == "graph-crag_a"
    assert api_main.get_graph("crag_b") == "graph-crag_b"
    assert builder.call_count == 2
    api_main._graphs.clear()


def test_graph_cache_is_a_bounded_lru(monkeypatch):
    api_main._graphs.clear()
    monkeypatch.setattr(api_main, "MAX_GRAPH_CACHE", 2)
    monkeypatch.setattr(api_main, "build_graph", lambda c: c)

    api_main.get_graph("a")
    api_main.get_graph("b")
    api_main.get_graph("a")  # refresh a: b is now least recently used
    api_main.get_graph("c")

    assert list(api_main._graphs) == ["a", "c"]
    api_main._graphs.clear()


# -------------------------------- ingest --------------------------------- #
def fake_ingest(captured=None):
    def _ingest(paths, collection):
        if captured is not None:
            captured["paths"], captured["collection"] = paths, collection
        return SimpleNamespace(ingested=[p.name for p in paths], skipped=[], failed=[])
    return _ingest


def test_ingest_saves_into_the_users_directory_and_collection(client, monkeypatch, tmp_path):
    captured = {}
    monkeypatch.setattr(api_main, "ingest_pdfs", lambda paths, collection: (
        captured.update(paths=paths, collection=collection),
        SimpleNamespace(ingested=["a.pdf"], skipped=["b.pdf"], failed=["c.pdf: bad"]),
    )[1])
    body = ingest(client, [pdf_file(n) for n in ("a.pdf", "b.pdf", "c.pdf")]).json()

    assert body == {"ingested": ["a.pdf"], "skipped": ["b.pdf"], "failed": ["c.pdf: bad"]}
    assert captured["collection"] == "crag_alice_b"
    assert all(p.parent == tmp_path / "uploads" / "crag_alice_b" for p in captured["paths"])
    assert all(p.read_bytes() == PDF for p in captured["paths"])
    assert not list(captured["paths"][0].parent.glob("*.tmp"))  # temp files cleaned up


def test_same_filename_from_different_users_does_not_collide(client, monkeypatch, tmp_path):
    monkeypatch.setattr(api_main, "ingest_pdfs", fake_ingest())
    ingest(client, [pdf_file("a.pdf", b"%PDF-1 alice")], user="Alice")
    ingest(client, [pdf_file("a.pdf", b"%PDF-2 bob")], user="Bob")

    assert (tmp_path / "uploads" / "crag_alice" / "a.pdf").read_bytes() == b"%PDF-1 alice"
    assert (tmp_path / "uploads" / "crag_bob" / "a.pdf").read_bytes() == b"%PDF-2 bob"


def test_ingest_requires_a_valid_user(client, monkeypatch):
    monkeypatch.setattr(api_main, "ingest_pdfs", MagicMock(side_effect=AssertionError("not called")))
    assert ingest(client, [pdf_file()], user=None).status_code == 422
    r = ingest(client, [pdf_file()], user="???")
    assert r.status_code == 422 and "letter or digit" in r.json()["detail"]


def test_ingest_rejects_non_pdf_and_strips_paths(client, monkeypatch, tmp_path):
    captured = {}
    monkeypatch.setattr(api_main, "ingest_pdfs", fake_ingest(captured))
    files = [
        ("files", ("notes.txt", b"hi", "text/plain")),
        pdf_file("../../evil.pdf"),
        pdf_file("..\\..\\win.pdf"),
    ]
    body = ingest(client, files).json()

    assert body["failed"] == ["notes.txt: not a PDF"]
    assert body["ingested"] == ["evil.pdf", "win.pdf"]
    assert all(p.parent == tmp_path / "uploads" / "crag_alice_b" for p in captured["paths"])


def test_ingest_rejects_files_without_pdf_magic_bytes(client, monkeypatch):
    monkeypatch.setattr(api_main, "ingest_pdfs", fake_ingest())
    body = ingest(client, [pdf_file("fake.pdf", b"<html>not a pdf</html>"), pdf_file("empty.pdf", b"")]).json()

    assert body["ingested"] == []
    assert body["failed"] == ["fake.pdf: not a valid PDF", "empty.pdf: not a valid PDF"]


def test_ingest_rejects_oversized_files_and_cleans_up(client, monkeypatch, tmp_path):
    monkeypatch.setattr(api_main, "MAX_UPLOAD_BYTES", 1024 * 1024)
    monkeypatch.setattr(api_main, "ingest_pdfs", fake_ingest())
    body = ingest(client, [pdf_file("big.pdf", b"%PDF-" + b"x" * (1024 * 1024))]).json()

    assert body["failed"] == ["big.pdf: larger than 1 MB"]
    assert list((tmp_path / "uploads" / "crag_alice_b").iterdir()) == []


def test_ingest_streams_multi_chunk_files(client, monkeypatch, tmp_path):
    monkeypatch.setattr(api_main, "_CHUNK", 8)  # force several read() calls
    monkeypatch.setattr(api_main, "ingest_pdfs", fake_ingest())
    data = b"%PDF-" + b"0123456789" * 10
    body = ingest(client, [pdf_file("multi.pdf", data)]).json()

    assert body["ingested"] == ["multi.pdf"]
    assert (tmp_path / "uploads" / "crag_alice_b" / "multi.pdf").read_bytes() == data


def test_ingest_overwrites_same_name_atomically(client, monkeypatch, tmp_path):
    monkeypatch.setattr(api_main, "ingest_pdfs", fake_ingest())
    ingest(client, [pdf_file("a.pdf", b"%PDF-1 first")])
    ingest(client, [pdf_file("a.pdf", b"%PDF-2 second")])

    assert (tmp_path / "uploads" / "crag_alice_b" / "a.pdf").read_bytes() == b"%PDF-2 second"


def test_ingest_with_no_valid_files_skips_ingestion(client, monkeypatch):
    monkeypatch.setattr(api_main, "ingest_pdfs", MagicMock(side_effect=AssertionError("not called")))
    body = ingest(client, [("files", ("a.txt", b"x", "text/plain"))]).json()

    assert body == {"ingested": [], "skipped": [], "failed": ["a.txt: not a PDF"]}


def test_ingest_rejects_too_many_files(client, monkeypatch):
    monkeypatch.setattr(api_main, "ingest_pdfs", MagicMock(side_effect=AssertionError("not called")))
    r = ingest(client, [pdf_file(f"{i}.pdf") for i in range(MAX_UPLOAD_FILES + 1)])
    assert r.status_code == 400


def test_safe_filename_normalises_names():
    assert api_main._safe_filename(None) == ""
    assert api_main._safe_filename("a/b\\c.pdf") == "c.pdf"
    assert api_main._safe_filename("we\x00ird\x1b.pdf") == "weird.pdf"
    assert len(api_main._safe_filename("x" * 500 + ".pdf")) == 200


# ------------------------- lifespan, graph cache ------------------------- #
def test_lifespan_sets_up_observability(monkeypatch):
    fake_obs = MagicMock()
    monkeypatch.setitem(sys.modules, "observability", fake_obs)

    with TestClient(api_main.app) as c:
        assert c.get("/healthz").status_code == 200

    fake_obs.setup_observability.assert_called_once_with()


def test_lifespan_skips_observability_when_disabled(monkeypatch):
    fake_obs = MagicMock()
    monkeypatch.setitem(sys.modules, "observability", fake_obs)
    monkeypatch.setenv("ENABLE_OBSERVABILITY", "false")

    with TestClient(api_main.app):
        pass

    fake_obs.setup_observability.assert_not_called()


def test_lifespan_refuses_to_start_with_bad_production_config(monkeypatch):
    from config import ConfigError

    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(ConfigError, match="BACKEND_API_KEY is required"):
        with TestClient(api_main.app):
            pass


def test_asgi_entry_point_exposes_the_fastapi_app():
    import app as entry

    assert entry.app is api_main.app
