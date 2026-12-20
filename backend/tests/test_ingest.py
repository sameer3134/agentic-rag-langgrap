"""Tests for ingest.py (per-user collection ingestion). No OPENAI_API_KEY needed."""
from __future__ import annotations

import hashlib
import sys
import types
from unittest.mock import MagicMock, patch

import pytest

import ingest
from config import CHUNK_OVERLAP, CHUNK_SIZE, EMBEDDING_MODEL, GEMINI_EMBEDDING_MODEL, LOCAL_EMBEDDING_MODEL


def _build_pdf(text: str) -> bytes:
    """Create a minimal valid PDF with extractable text using correct xref offsets."""
    parts: list[bytes] = []
    offsets: list[int] = []

    header = b"%PDF-1.4\n"
    parts.append(header)

    def _add_obj(obj_bytes: bytes) -> None:
        offsets.append(sum(len(p) for p in parts))
        parts.append(obj_bytes)

    _add_obj(b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n")
    _add_obj(b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n")
    _add_obj(
        b"3 0 obj\n"
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792]"
        b" /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>\n"
        b"endobj\n"
    )
    safe = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = f"BT /F1 12 Tf 50 750 Td ({safe}) Tj ET".encode()
    _add_obj(
        b"4 0 obj\n<< /Length " + str(len(stream)).encode() + b" >>\nstream\n"
        + stream + b"\nendstream\nendobj\n"
    )
    _add_obj(b"5 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n")

    xref_pos = sum(len(p) for p in parts)
    xref = b"xref\n0 6\n"
    xref += b"0000000000 65535 f \r\n"
    for off in offsets:
        xref += f"{off:010d} 00000 n \r\n".encode()

    trailer = (
        b"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n"
        + str(xref_pos).encode()
        + b"\n%%EOF\n"
    )
    return b"".join(parts) + xref + trailer


class FakeStore:
    """Minimal in-memory stand-in for a Chroma collection."""

    def __init__(self):
        self.docs = []

    def get(self, where, limit):
        wanted = where["doc_hash"]
        ids = [str(i) for i, d in enumerate(self.docs) if d.metadata["doc_hash"] == wanted][:limit]
        return {"ids": ids}

    def add_documents(self, docs):
        self.docs.extend(docs)


@pytest.fixture
def store():
    s = FakeStore()
    with patch.object(ingest, "_get_vectorstore", return_value=s) as getter:
        s.getter = getter
        yield s


def write_pdf(tmp_path, name, text="CRAG grades retrieved documents before generation."):
    path = tmp_path / name
    path.write_bytes(_build_pdf(text))
    return path


class TestIngestPdfs:
    def test_ingests_into_the_given_collection(self, tmp_path, store):
        pdf = write_pdf(tmp_path, "a.pdf")
        result = ingest.ingest_pdfs([pdf], "crag_alice")

        assert (result.ingested, result.skipped, result.failed) == (["a.pdf"], [], [])
        store.getter.assert_called_once_with("crag_alice")
        assert store.docs

    def test_chunk_metadata_matches_the_file(self, tmp_path, store):
        pdf = write_pdf(tmp_path, "a.pdf")
        ingest.ingest_pdfs([pdf], "c")

        expected_hash = hashlib.sha256(pdf.read_bytes()).hexdigest()
        for d in store.docs:
            assert d.metadata == {"source": "a.pdf", "doc_hash": expected_hash, "page": 0}

    def test_reingesting_identical_bytes_is_skipped_even_if_renamed(self, tmp_path, store):
        first = write_pdf(tmp_path, "a.pdf")
        renamed = tmp_path / "copy.pdf"
        renamed.write_bytes(first.read_bytes())

        ingest.ingest_pdfs([first], "c")
        count = len(store.docs)
        result = ingest.ingest_pdfs([renamed], "c")

        assert result.skipped == ["copy.pdf"] and result.ingested == []
        assert len(store.docs) == count

    def test_accepts_string_paths(self, tmp_path, store):
        pdf = write_pdf(tmp_path, "a.pdf")
        assert ingest.ingest_pdfs([str(pdf)], "c").ingested == ["a.pdf"]

    def test_unreadable_file_is_reported_and_batch_continues(self, tmp_path, store, capsys):
        good = write_pdf(tmp_path, "good.pdf")
        bad = tmp_path / "bad.pdf"
        bad.write_bytes(b"this is not a pdf")
        also_good = write_pdf(tmp_path, "good2.pdf", "A different document about retrieval.")

        result = ingest.ingest_pdfs([good, bad, also_good], "c")

        assert result.ingested == ["good.pdf", "good2.pdf"]
        assert len(result.failed) == 1 and result.failed[0].startswith("bad.pdf: ")
        assert "[ingest] SKIP bad.pdf" in capsys.readouterr().err

    def test_pdf_with_no_extractable_text_fails_with_reason(self, tmp_path, store):
        blank = write_pdf(tmp_path, "blank.pdf", "   ")
        result = ingest.ingest_pdfs([blank], "c")
        assert result.failed == ["blank.pdf: produced zero chunks after splitting"]
        assert store.docs == []

    def test_exception_without_message_reports_its_type(self, tmp_path, store):
        pdf = write_pdf(tmp_path, "a.pdf")
        with patch.object(ingest, "_chunk_pdf", side_effect=KeyError()):
            assert ingest.ingest_pdfs([pdf], "c").failed == ["a.pdf: KeyError"]


    def test_upstream_error_text_is_not_exposed_but_is_logged(self, tmp_path, store, capsys):
        pdf = write_pdf(tmp_path, "a.pdf")
        boom = RuntimeError("Incorrect API key provided: sk-secret-1234")
        with patch.object(ingest, "_chunk_pdf", side_effect=boom):
            result = ingest.ingest_pdfs([pdf], "c")
        assert result.failed == ["a.pdf: RuntimeError"]
        assert "sk-secret" not in " ".join(result.failed)
        assert "sk-secret-1234" in capsys.readouterr().err


class TestChunking:
    def test_long_text_is_split_with_overlap_inside_limits(self, tmp_path):
        text = " ".join(f"word{i}" for i in range(1200))  # ~9k chars
        pdf = write_pdf(tmp_path, "long.pdf", text)
        docs = ingest._chunk_pdf(pdf, "h")

        assert len(docs) > 1
        assert all(len(d.page_content) <= CHUNK_SIZE for d in docs)
        assert docs[0].page_content.split()[-1] in docs[1].page_content  # overlap
        assert CHUNK_OVERLAP < CHUNK_SIZE

    def test_blank_pages_are_skipped_and_pages_are_zero_based(self, tmp_path):
        pages = [MagicMock(), MagicMock()]
        pages[0].extract_text.return_value = "   "
        pages[1].extract_text.return_value = "real text"
        with patch.object(ingest, "PdfReader", return_value=MagicMock(pages=pages)):
            docs = ingest._chunk_pdf(tmp_path / "x.pdf", "h")
        assert [d.metadata["page"] for d in docs] == [1]

    def test_pages_without_text_layer_are_treated_as_blank(self, tmp_path):
        page = MagicMock()
        page.extract_text.return_value = None
        with patch.object(ingest, "PdfReader", return_value=MagicMock(pages=[page])):
            assert ingest._chunk_pdf(tmp_path / "x.pdf", "h") == []


class TestHelpers:
    def test_is_already_ingested(self):
        store = MagicMock()
        store.get.return_value = {"ids": ["1"]}
        assert ingest._is_already_ingested(store, "h") is True
        store.get.return_value = {"ids": []}
        assert ingest._is_already_ingested(store, "h") is False

    def test_is_already_ingested_treats_chroma_errors_as_not_ingested(self):
        store = MagicMock()
        store.get.side_effect = RuntimeError("empty collection")
        assert ingest._is_already_ingested(store, "h") is False

    def test_get_vectorstore_uses_collection_model_and_persist_dir(self, monkeypatch, tmp_path):
        monkeypatch.setenv("CHROMA_PERSIST_DIR", str(tmp_path / "db"))
        with patch.object(ingest, "OpenAIEmbeddings") as emb, patch.object(ingest, "Chroma") as chroma:
            result = ingest._get_vectorstore("crag_alice")

        emb.assert_called_once_with(model=EMBEDDING_MODEL)
        assert chroma.call_args.kwargs["collection_name"] == "crag_alice"
        assert chroma.call_args.kwargs["persist_directory"] == str(tmp_path / "db")
        assert result is chroma.return_value

    def test_get_vectorstore_uses_local_embeddings_when_embedding_provider_is_local(self, monkeypatch):
        # langchain-huggingface is optional (requirements-groq.txt, not installed
        # here), so inject a fake module instead of patching the real import path.
        monkeypatch.setenv("EMBEDDING_PROVIDER", "local")
        hf_embeddings = MagicMock()
        fake_module = types.ModuleType("langchain_huggingface")
        fake_module.HuggingFaceEmbeddings = hf_embeddings
        monkeypatch.setitem(sys.modules, "langchain_huggingface", fake_module)
        with patch.object(ingest, "Chroma") as chroma:
            ingest._get_vectorstore("crag_alice")

        hf_embeddings.assert_called_once_with(model_name=LOCAL_EMBEDDING_MODEL)
        assert chroma.call_args.kwargs["embedding_function"] is hf_embeddings.return_value

    def test_get_vectorstore_stays_on_openai_embeddings_when_llm_provider_is_groq(self, monkeypatch):
        monkeypatch.setenv("LLM_PROVIDER", "groq")  # embeddings unaffected: EMBEDDING_PROVIDER defaults to "openai"
        with patch.object(ingest, "OpenAIEmbeddings") as emb, patch.object(ingest, "Chroma") as chroma:
            ingest._get_vectorstore("crag_alice")

        emb.assert_called_once_with(model=EMBEDDING_MODEL)
        assert chroma.call_args.kwargs["embedding_function"] is emb.return_value

    def test_get_vectorstore_uses_gemini_embeddings_when_embedding_provider_is_gemini(self, monkeypatch):
        # langchain-google-genai is optional (requirements-gemini.txt, not
        # installed here), so inject a fake module rather than patch the real path.
        monkeypatch.setenv("EMBEDDING_PROVIDER", "gemini")
        gemini_embeddings = MagicMock()
        fake_module = types.ModuleType("langchain_google_genai")
        fake_module.GoogleGenerativeAIEmbeddings = gemini_embeddings
        monkeypatch.setitem(sys.modules, "langchain_google_genai", fake_module)
        with patch.object(ingest, "Chroma") as chroma:
            ingest._get_vectorstore("crag_alice")

        gemini_embeddings.assert_called_once_with(model=GEMINI_EMBEDDING_MODEL)
        assert chroma.call_args.kwargs["embedding_function"] is gemini_embeddings.return_value
