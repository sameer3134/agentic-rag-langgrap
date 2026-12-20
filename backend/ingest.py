"""PDF ingestion pipeline with per-user Chroma collection isolation.

Public API:
    ingest_pdfs(file_paths: list[Path], collection_name: str) -> IngestResult
"""
from __future__ import annotations

import hashlib
import sys
from dataclasses import dataclass, field
from pathlib import Path

from langchain_chroma import Chroma
from langchain_core.documents import Document
from langchain_openai import OpenAIEmbeddings
from langchain_text_splitters import RecursiveCharacterTextSplitter
from pypdf import PdfReader

from config import (
    CHUNK_OVERLAP,
    CHUNK_SIZE,
    EMBEDDING_MODEL,
    GEMINI_EMBEDDING_MODEL,
    LOCAL_EMBEDDING_MODEL,
    get_settings,
)


@dataclass
class IngestResult:
    ingested: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)


def _compute_sha256(file_path: Path) -> str:
    return hashlib.sha256(file_path.read_bytes()).hexdigest()


def _is_already_ingested(vectorstore: Chroma, sha256_hex: str) -> bool:
    try:
        results = vectorstore.get(where={"doc_hash": sha256_hex}, limit=1)
        return len(results["ids"]) > 0
    except Exception:
        return False


def _chunk_pdf(file_path: Path, sha256_hex: str) -> list[Document]:
    reader = PdfReader(str(file_path))
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=CHUNK_SIZE,
        chunk_overlap=CHUNK_OVERLAP,
        separators=["\n\n", "\n", " ", ""],
    )
    all_docs: list[Document] = []
    for page_num, page in enumerate(reader.pages):
        page_text = page.extract_text() or ""
        if not page_text.strip():
            continue
        chunks = splitter.create_documents(
            texts=[page_text],
            metadatas=[{"source": file_path.name, "doc_hash": sha256_hex, "page": page_num}],
        )
        all_docs.extend(chunks)
    return all_docs


def _get_vectorstore(collection_name: str) -> Chroma:
    settings = get_settings()
    # Must match graph/nodes.py's _vs(): a query embedded with a different
    # model/provider than its stored chunks is meaningless.
    if settings.embedding_provider == "local":
        from langchain_huggingface import HuggingFaceEmbeddings
        embedding_function = HuggingFaceEmbeddings(model_name=LOCAL_EMBEDDING_MODEL)
    elif settings.embedding_provider == "gemini":
        from langchain_google_genai import GoogleGenerativeAIEmbeddings
        embedding_function = GoogleGenerativeAIEmbeddings(model=GEMINI_EMBEDDING_MODEL)
    else:
        embedding_function = OpenAIEmbeddings(model=EMBEDDING_MODEL)
    return Chroma(
        collection_name=collection_name,
        embedding_function=embedding_function,
        persist_directory=settings.chroma_persist_dir,
    )


def ingest_pdfs(file_paths: list[Path], collection_name: str) -> IngestResult:
    """Chunk, embed, and store PDFs into the given user-scoped Chroma collection."""
    result = IngestResult()
    vectorstore = _get_vectorstore(collection_name)

    for file_path in file_paths:
        file_path = Path(file_path)
        try:
            sha256_hex = _compute_sha256(file_path)

            if _is_already_ingested(vectorstore, sha256_hex):
                result.skipped.append(file_path.name)
                continue

            docs = _chunk_pdf(file_path, sha256_hex)
            if not docs:
                raise ValueError("produced zero chunks after splitting")

            vectorstore.add_documents(docs)
            result.ingested.append(file_path.name)

        except Exception as exc:
            detail = str(exc) or type(exc).__name__
            # Only our own ValueError reasons are safe to show; upstream errors
            # (OpenAI, Chroma, pypdf) can echo keys or internals, so the caller
            # sees the exception type only. The full text goes to the log.
            reason = detail if isinstance(exc, ValueError) else type(exc).__name__
            result.failed.append(f"{file_path.name}: {reason}")
            print(f"[ingest] SKIP {file_path.name}: {detail}", file=sys.stderr)

    return result
