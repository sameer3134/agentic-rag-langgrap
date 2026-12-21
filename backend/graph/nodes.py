"""LangGraph node functions — built via make_nodes() factory for per-user collection isolation."""
from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, Field

from config import (
    EMBEDDING_MODEL,
    GEMINI_EMBEDDING_MODEL,
    GENERATOR_MODEL,
    GRADE_THRESHOLD,
    GRADER_MODEL,
    GROQ_MODEL_MAP,
    LLM_MAX_RETRIES,
    LLM_TIMEOUT_SECONDS,
    LOCAL_EMBEDDING_MODEL,
    MAX_ITERATIONS,
    RETRIEVAL_TOP_K,
    get_settings,
)
from graph.state import CRAGState, GradeResult


class _DocGrade(BaseModel):
    score: float = Field(description="Relevance score 0.0-1.0")
    reason: str = Field(description="One sentence explanation of the score")


def _chat(model: str, temperature: float) -> Any:
    """Chat model with bounded latency: a hung call must not hang a request.

    `model` is always one of the OpenAI model constants (GRADER_MODEL /
    GENERATOR_MODEL). When LLM_PROVIDER=groq it is mapped to the matching
    Groq model via GROQ_MODEL_MAP instead.
    """
    if get_settings().llm_provider == "groq":
        from langchain_groq import ChatGroq

        return ChatGroq(
            model=GROQ_MODEL_MAP[model],
            temperature=temperature,
            timeout=LLM_TIMEOUT_SECONDS,
            max_retries=LLM_MAX_RETRIES,
        )

    from langchain_openai import ChatOpenAI

    return ChatOpenAI(
        model=model,
        temperature=temperature,
        timeout=LLM_TIMEOUT_SECONDS,
        max_retries=LLM_MAX_RETRIES,
    )


def make_nodes(collection_name: str) -> dict[str, Any]:
    """Return node callables scoped to the given Chroma collection.

    Resources (Chroma, LLMs) are initialised lazily on first node call so that
    graph compilation never touches external services and any version-mismatch
    errors surface at query time with a meaningful message.
    """
    persist_dir = get_settings().chroma_persist_dir

    # Lazy singletons — initialised on first access, then reused.
    _vectorstore: Optional[Any] = None
    _grader: Optional[Any] = None
    _reformulator: Optional[Any] = None
    _generator: Optional[Any] = None

    def _vs():
        nonlocal _vectorstore
        if _vectorstore is None:
            from langchain_chroma import Chroma

            # Must match ingest.py's _get_vectorstore(): a query embedded with
            # a different model/provider than its stored chunks is meaningless.
            provider = get_settings().embedding_provider
            if provider == "local":
                from langchain_huggingface import HuggingFaceEmbeddings
                embedding_function = HuggingFaceEmbeddings(model_name=LOCAL_EMBEDDING_MODEL)
            elif provider == "gemini":
                from langchain_google_genai import GoogleGenerativeAIEmbeddings
                embedding_function = GoogleGenerativeAIEmbeddings(model=GEMINI_EMBEDDING_MODEL)
            else:
                from langchain_openai import OpenAIEmbeddings
                embedding_function = OpenAIEmbeddings(model=EMBEDDING_MODEL)

            _vectorstore = Chroma(
                collection_name=collection_name,
                embedding_function=embedding_function,
                persist_directory=persist_dir,
            )
        return _vectorstore

    def _grade_llm():
        nonlocal _grader
        if _grader is None:
            _grader = _chat(GRADER_MODEL, 0).with_structured_output(_DocGrade)
        return _grader

    def _reform_llm():
        nonlocal _reformulator
        if _reformulator is None:
            _reformulator = _chat(GRADER_MODEL, 0.3)
        return _reformulator

    def _gen_llm():
        nonlocal _generator
        if _generator is None:
            _generator = _chat(GENERATOR_MODEL, 0.1)
        return _generator

    # ------------------------------------------------------------------
    # Node implementations
    # ------------------------------------------------------------------

    def retrieve(state: CRAGState) -> dict:
        query = state.get("reformulated_query") or state["query"]
        docs = _vs().similarity_search(query, k=RETRIEVAL_TOP_K)
        return {"retrieved_docs": docs}

    def grade_documents(state: CRAGState) -> dict:
        from langchain_core.messages import HumanMessage, SystemMessage
        query = state.get("reformulated_query") or state["query"]
        results: list[GradeResult] = []
        for doc in state["retrieved_docs"]:
            grade: _DocGrade = _grade_llm().invoke([
                SystemMessage(content=(
                    "You are a relevance grader. Score how relevant the document chunk is to "
                    "answering the question. 0.0 = completely irrelevant, 1.0 = directly answers it."
                )),
                HumanMessage(content=f"Question: {query}\n\nDocument:\n{doc.page_content}"),
            ])
            results.append(GradeResult(
                doc_id=doc.metadata.get("source", "unknown"),
                score=grade.score,
                relevant=grade.score >= GRADE_THRESHOLD,
                reason=grade.reason,
            ))
        return {"grade_results": results}

    def route_after_grading(state: CRAGState) -> str:
        passing = [r for r in state["grade_results"] if r["score"] >= GRADE_THRESHOLD]
        if passing:
            return "generate"
        if state["iteration_count"] < MAX_ITERATIONS:
            return "reformulate_query"
        return "not_found"

    def reformulate_query(state: CRAGState) -> dict:
        from langchain_core.messages import HumanMessage, SystemMessage
        # default=None: retrieval can legitimately return zero documents (e.g.
        # an empty or not-yet-ingested collection), leaving grade_results empty.
        best_fail = max(state["grade_results"], key=lambda r: r["score"], default=None)
        closest_match_reason = best_fail["reason"] if best_fail else "no documents were retrieved"
        response = _reform_llm().invoke([
            SystemMessage(content=(
                "You are a query reformulator. The user's question failed to retrieve relevant documents. "
                "Rewrite it using different terminology that may better match the document content. "
                "Return only the reformulated question."
            )),
            HumanMessage(content=(
                f"Original question: {state['query']}\n"
                f"Closest match reason: {closest_match_reason}\n"
                "Reformulated question:"
            )),
        ])
        return {
            "reformulated_query": response.content.strip(),
            "iteration_count": state["iteration_count"] + 1,
        }

    def generate(state: CRAGState) -> dict:
        from langchain_core.messages import HumanMessage, SystemMessage
        passing = [
            (doc, grade)
            for doc, grade in zip(state["retrieved_docs"], state["grade_results"])
            if grade["score"] >= GRADE_THRESHOLD
        ]
        context = "\n\n---\n\n".join(
            f"[{doc.metadata.get('source', '?')} p.{doc.metadata.get('page', '?')}]\n{doc.page_content}"
            for doc, _ in passing
        )
        query = state.get("reformulated_query") or state["query"]
        response = _gen_llm().invoke([
            SystemMessage(content=(
                "Answer the user's question using only the provided document excerpts. "
                "Cite sources by filename and page number. Be concise and accurate."
            )),
            HumanMessage(content=f"Question: {query}\n\nDocuments:\n{context}"),
        ])
        return {"final_answer": response.content}

    def not_found(state: CRAGState) -> dict:
        best = max(state["grade_results"], key=lambda r: r["score"], default=None)
        if best:
            msg = (
                f"I couldn't find relevant information in your documents. "
                f"(Best relevance score: {best['score']:.2f} — reason: '{best['reason']}')"
            )
        else:
            msg = "I couldn't find relevant information in your documents."
        return {"final_answer": msg}

    return {
        "retrieve": retrieve,
        "grade_documents": grade_documents,
        "route_after_grading": route_after_grading,
        "reformulate_query": reformulate_query,
        "generate": generate,
        "not_found": not_found,
    }
