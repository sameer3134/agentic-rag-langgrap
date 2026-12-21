"""Tests for graph/nodes.py (make_nodes factory), graph/graph.py and graph/state.py.

No OPENAI_API_KEY needed: Chroma, embeddings and chat models are replaced by fakes.
"""
from __future__ import annotations

import sys
import types
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from langchain_core.documents import Document

import config
import graph.nodes as nodes_mod
from graph.graph import build_graph
from graph.nodes import _DocGrade, make_nodes


def make_state(**overrides) -> dict:
    base = {
        "query": "What is CRAG?",
        "reformulated_query": None,
        "retrieved_docs": [],
        "grade_results": [],
        "final_answer": None,
        "iteration_count": 0,
        "user_id": "alice",
    }
    base.update(overrides)
    return base


def doc(text="chunk", source="a.pdf", page=0) -> Document:
    return Document(page_content=text, metadata={"source": source, "page": page})


def grade(score, reason="why", doc_id="a.pdf"):
    return {"doc_id": doc_id, "score": score, "relevant": score >= 0.7, "reason": reason}


class FakeLLMs:
    """Stands in for graph.nodes._chat: records constructions, serves canned replies."""

    def __init__(self):
        self.grader = MagicMock(name="grader")
        self.reformulator = MagicMock(name="reformulator")
        self.generator = MagicMock(name="generator")
        self.built: list[tuple[str, float]] = []

    def __call__(self, model, temperature):
        self.built.append((model, temperature))
        if model == config.GENERATOR_MODEL:
            return self.generator
        if temperature == 0:
            return SimpleNamespace(with_structured_output=lambda schema: self.grader)
        return self.reformulator


@pytest.fixture
def llms(monkeypatch):
    fake = FakeLLMs()
    monkeypatch.setattr(nodes_mod, "_chat", fake)
    return fake


@pytest.fixture
def chroma(monkeypatch):
    """Patch the lazily imported Chroma + embeddings; return (Chroma class mock, store mock)."""
    store = MagicMock(name="store")
    store.similarity_search.return_value = [doc("one"), doc("two")]
    chroma_cls = MagicMock(return_value=store)
    monkeypatch.setattr("langchain_chroma.Chroma", chroma_cls)
    monkeypatch.setattr("langchain_openai.OpenAIEmbeddings", MagicMock())
    return chroma_cls, store


# --------------------------------------------------------------------------- #
# route_after_grading (pure)
# --------------------------------------------------------------------------- #
class TestRouting:
    @pytest.fixture
    def route(self):
        return make_nodes("crag_t")["route_after_grading"]

    def test_generate_when_any_chunk_passes(self, route):
        assert route(make_state(grade_results=[grade(0.8), grade(0.1)])) == "generate"

    def test_generate_at_exact_threshold(self, route):
        assert route(make_state(grade_results=[grade(0.7)])) == "generate"

    def test_reformulate_while_attempts_remain(self, route):
        for i in range(config.MAX_ITERATIONS):
            assert route(make_state(grade_results=[grade(0.3)], iteration_count=i)) == "reformulate_query"

    def test_not_found_once_attempts_exhausted(self, route):
        for i in (config.MAX_ITERATIONS, config.MAX_ITERATIONS + 1):
            assert route(make_state(grade_results=[grade(0.69)], iteration_count=i)) == "not_found"

    def test_reformulate_when_retrieval_returned_zero_documents(self, route):
        # Empty collection / nothing retrieved -> grade_results is empty too,
        # not just all-failing. Must not crash and must still loop/stop normally.
        assert route(make_state(grade_results=[], iteration_count=0)) == "reformulate_query"
        assert route(make_state(grade_results=[], iteration_count=config.MAX_ITERATIONS)) == "not_found"


# --------------------------------------------------------------------------- #
# retrieve
# --------------------------------------------------------------------------- #
class TestRetrieve:
    def test_searches_user_collection_with_top_k(self, chroma):
        chroma_cls, store = chroma
        out = make_nodes("crag_alice")["retrieve"](make_state())

        assert out == {"retrieved_docs": store.similarity_search.return_value}
        store.similarity_search.assert_called_once_with("What is CRAG?", k=config.RETRIEVAL_TOP_K)
        kwargs = chroma_cls.call_args.kwargs
        assert kwargs["collection_name"] == "crag_alice"
        assert kwargs["persist_directory"] == config.get_settings().chroma_persist_dir

    def test_prefers_reformulated_query(self, chroma):
        _, store = chroma
        make_nodes("crag_alice")["retrieve"](make_state(reformulated_query="rewritten"))
        assert store.similarity_search.call_args.args[0] == "rewritten"

    def test_vectorstore_is_created_lazily_and_once(self, chroma):
        chroma_cls, _ = chroma
        nodes = make_nodes("crag_alice")
        chroma_cls.assert_not_called()  # compiling a graph must not touch external services
        nodes["retrieve"](make_state())
        nodes["retrieve"](make_state())
        chroma_cls.assert_called_once()

    def test_collections_are_isolated_per_factory_call(self, chroma):
        chroma_cls, _ = chroma
        make_nodes("crag_alice")["retrieve"](make_state())
        make_nodes("crag_bob")["retrieve"](make_state())
        assert [c.kwargs["collection_name"] for c in chroma_cls.call_args_list] == ["crag_alice", "crag_bob"]


# --------------------------------------------------------------------------- #
# grade_documents
# --------------------------------------------------------------------------- #
class TestGradeDocuments:
    def test_one_grade_per_doc_with_python_computed_relevance(self, llms):
        llms.grader.invoke.side_effect = [_DocGrade(score=0.9, reason="good"), _DocGrade(score=0.69, reason="meh")]
        out = make_nodes("c")["grade_documents"](
            make_state(retrieved_docs=[doc(source="a.pdf"), doc(source="b.pdf")])
        )

        assert out["grade_results"] == [
            {"doc_id": "a.pdf", "score": 0.9, "relevant": True, "reason": "good"},
            {"doc_id": "b.pdf", "score": 0.69, "relevant": False, "reason": "meh"},
        ]

    def test_uses_active_query_and_unknown_source_fallback(self, llms):
        llms.grader.invoke.return_value = _DocGrade(score=0.5, reason="r")
        nodes = make_nodes("c")
        out = nodes["grade_documents"](
            make_state(reformulated_query="better", retrieved_docs=[Document(page_content="x", metadata={})])
        )

        assert out["grade_results"][0]["doc_id"] == "unknown"
        prompt = llms.grader.invoke.call_args.args[0][1].content
        assert "better" in prompt and "What is CRAG?" not in prompt

    def test_grader_is_deterministic_and_built_once(self, llms):
        llms.grader.invoke.return_value = _DocGrade(score=0.5, reason="r")
        nodes = make_nodes("c")
        nodes["grade_documents"](make_state(retrieved_docs=[doc(), doc()]))
        nodes["grade_documents"](make_state(retrieved_docs=[doc()]))
        assert llms.built == [(config.GRADER_MODEL, 0)]


# --------------------------------------------------------------------------- #
# reformulate_query
# --------------------------------------------------------------------------- #
class TestReformulate:
    def test_uses_best_failed_reason_and_increments(self, llms):
        llms.reformulator.invoke.return_value = MagicMock(content="  better question  ")
        out = make_nodes("c")["reformulate_query"](
            make_state(grade_results=[grade(0.2, "worst"), grade(0.6, "closest")], iteration_count=1)
        )

        assert out == {"reformulated_query": "better question", "iteration_count": 2}
        prompt = llms.reformulator.invoke.call_args.args[0][1].content
        assert "closest" in prompt and "worst" not in prompt and "What is CRAG?" in prompt
        assert llms.built == [(config.GRADER_MODEL, 0.3)]

    def test_reformulator_is_built_once(self, llms):
        llms.reformulator.invoke.return_value = MagicMock(content="q")
        nodes = make_nodes("c")
        state = make_state(grade_results=[grade(0.2)])
        nodes["reformulate_query"](state)
        nodes["reformulate_query"](state)
        assert llms.built == [(config.GRADER_MODEL, 0.3)]

    def test_does_not_crash_when_retrieval_returned_zero_documents(self, llms):
        """Regression: a real production 500 — ValueError: max() arg is an empty
        sequence — when grade_results is empty (nothing was retrieved to grade),
        not just all-failing. route_after_grading can still send this state here."""
        llms.reformulator.invoke.return_value = MagicMock(content="  broader question  ")

        out = make_nodes("c")["reformulate_query"](make_state(grade_results=[], iteration_count=0))

        assert out == {"reformulated_query": "broader question", "iteration_count": 1}
        prompt = llms.reformulator.invoke.call_args.args[0][1].content
        assert "no documents were retrieved" in prompt


# --------------------------------------------------------------------------- #
# generate / not_found
# --------------------------------------------------------------------------- #
class TestGenerate:
    def test_only_passing_chunks_reach_the_prompt_with_citations(self, llms):
        llms.generator.invoke.return_value = MagicMock(content="the answer")
        out = make_nodes("c")["generate"](make_state(
            retrieved_docs=[doc("GOOD", "a.pdf", 2), doc("BAD", "b.pdf", 0), doc("OK", "c.pdf", 5)],
            grade_results=[grade(0.9), grade(0.2), grade(0.7)],
        ))

        assert out == {"final_answer": "the answer"}
        human = llms.generator.invoke.call_args.args[0][1].content
        assert "GOOD" in human and "OK" in human and "BAD" not in human
        assert "[a.pdf p.2]" in human and "[c.pdf p.5]" in human
        assert llms.built == [(config.GENERATOR_MODEL, 0.1)]

    def test_generator_is_built_once(self, llms):
        llms.generator.invoke.return_value = MagicMock(content="x")
        nodes = make_nodes("c")
        state = make_state(retrieved_docs=[doc()], grade_results=[grade(0.9)])
        nodes["generate"](state)
        nodes["generate"](state)
        assert llms.built == [(config.GENERATOR_MODEL, 0.1)]

    def test_answers_the_reformulated_query_when_present(self, llms):
        llms.generator.invoke.return_value = MagicMock(content="x")
        make_nodes("c")["generate"](make_state(
            reformulated_query="rewritten", retrieved_docs=[doc()], grade_results=[grade(0.9)],
        ))
        assert "rewritten" in llms.generator.invoke.call_args.args[0][1].content


class TestNotFound:
    def test_refusal_contains_best_score_and_reason_verbatim(self):
        out = make_nodes("c")["not_found"](make_state(grade_results=[grade(0.3, "low"), grade(0.55, "closest one")]))
        assert out == {"final_answer": (
            "I couldn't find relevant information in your documents. "
            "(Best relevance score: 0.55 — reason: 'closest one')"
        )}

    def test_without_grades_returns_plain_refusal(self):
        out = make_nodes("c")["not_found"](make_state(grade_results=[]))
        assert out == {"final_answer": "I couldn't find relevant information in your documents."}


# --------------------------------------------------------------------------- #
# model factory
# --------------------------------------------------------------------------- #
def test_chat_models_are_bounded_by_timeout_and_retries():
    with patch("langchain_openai.ChatOpenAI") as chat:
        result = nodes_mod._chat("gpt-4o", 0.1)

    chat.assert_called_once_with(
        model="gpt-4o", temperature=0.1,
        timeout=config.LLM_TIMEOUT_SECONDS, max_retries=config.LLM_MAX_RETRIES,
    )
    assert result is chat.return_value


def _fake_module(name: str, **attrs):
    """A fake module for sys.modules, standing in for an optional package
    (langchain-groq / langchain-huggingface) that isn't installed in tests."""
    mod = types.ModuleType(name)
    mod.__dict__.update(attrs)
    return mod


class TestGroqProvider:
    """LLM_PROVIDER=groq swaps chat models; EMBEDDING_PROVIDER=local swaps
    embeddings (independently — EMBEDDING_PROVIDER defaults to "openai" even
    when LLM_PROVIDER=groq, since local embeddings need real memory: OOM'd a
    512 MB Render instance in practice). Both default to OpenAI.

    langchain-groq / langchain-huggingface are optional (requirements-groq.txt,
    not installed here), so fakes are injected via sys.modules rather than
    patching the real import path.
    """

    def test_chat_maps_openai_model_name_to_groq_equivalent(self, monkeypatch):
        monkeypatch.setenv("LLM_PROVIDER", "groq")
        chat = MagicMock()
        monkeypatch.setitem(sys.modules, "langchain_groq", _fake_module("langchain_groq", ChatGroq=chat))

        result = nodes_mod._chat(config.GENERATOR_MODEL, 0.1)

        chat.assert_called_once_with(
            model=config.GROQ_MODEL_MAP[config.GENERATOR_MODEL], temperature=0.1,
            timeout=config.LLM_TIMEOUT_SECONDS, max_retries=config.LLM_MAX_RETRIES,
        )
        assert result is chat.return_value

    def test_vectorstore_uses_local_embeddings_when_embedding_provider_is_local(self, monkeypatch):
        monkeypatch.setenv("EMBEDDING_PROVIDER", "local")
        store = MagicMock(name="store")
        chroma_cls = MagicMock(return_value=store)
        hf_embeddings = MagicMock()
        monkeypatch.setattr("langchain_chroma.Chroma", chroma_cls)
        monkeypatch.setitem(
            sys.modules,
            "langchain_huggingface",
            _fake_module("langchain_huggingface", HuggingFaceEmbeddings=hf_embeddings),
        )

        nodes = make_nodes("crag_t")
        nodes["retrieve"](make_state())

        hf_embeddings.assert_called_once_with(model_name=config.LOCAL_EMBEDDING_MODEL)
        assert chroma_cls.call_args.kwargs["embedding_function"] is hf_embeddings.return_value

    def test_vectorstore_stays_on_openai_embeddings_when_llm_provider_is_groq(self, monkeypatch):
        monkeypatch.setenv("LLM_PROVIDER", "groq")  # embeddings unaffected: EMBEDDING_PROVIDER defaults to "openai"
        store = MagicMock(name="store")
        chroma_cls = MagicMock(return_value=store)
        openai_embeddings = MagicMock()
        monkeypatch.setattr("langchain_chroma.Chroma", chroma_cls)
        monkeypatch.setattr("langchain_openai.OpenAIEmbeddings", openai_embeddings)

        nodes = make_nodes("crag_t")
        nodes["retrieve"](make_state())

        openai_embeddings.assert_called_once_with(model=config.EMBEDDING_MODEL)
        assert chroma_cls.call_args.kwargs["embedding_function"] is openai_embeddings.return_value

    def test_vectorstore_uses_gemini_embeddings_when_embedding_provider_is_gemini(self, monkeypatch):
        monkeypatch.setenv("EMBEDDING_PROVIDER", "gemini")
        store = MagicMock(name="store")
        chroma_cls = MagicMock(return_value=store)
        gemini_embeddings = MagicMock()
        monkeypatch.setattr("langchain_chroma.Chroma", chroma_cls)
        monkeypatch.setitem(
            sys.modules,
            "langchain_google_genai",
            _fake_module("langchain_google_genai", GoogleGenerativeAIEmbeddings=gemini_embeddings),
        )

        nodes = make_nodes("crag_t")
        nodes["retrieve"](make_state())

        gemini_embeddings.assert_called_once_with(model=config.GEMINI_EMBEDDING_MODEL)
        assert chroma_cls.call_args.kwargs["embedding_function"] is gemini_embeddings.return_value


# --------------------------------------------------------------------------- #
# graph assembly (end to end through the real state machine, fake LLMs)
# --------------------------------------------------------------------------- #
class TestBuildGraph:
    def run(self, llms, chroma, scores_per_attempt, final="ANSWER"):
        llms.grader.invoke.side_effect = [
            _DocGrade(score=s, reason=f"r{s}") for scores in scores_per_attempt for s in scores
        ]
        llms.reformulator.invoke.return_value = MagicMock(content="reworded")
        llms.generator.invoke.return_value = MagicMock(content=final)
        return build_graph("crag_alice").invoke(make_state())

    def test_compiling_touches_no_external_service(self, llms, chroma):
        build_graph("crag_alice")
        chroma[0].assert_not_called()
        assert llms.built == []

    def test_generates_on_first_pass_when_a_chunk_passes(self, llms, chroma):
        state = self.run(llms, chroma, [[0.9, 0.2]])
        assert state["final_answer"] == "ANSWER"
        assert state["iteration_count"] == 0 and state["reformulated_query"] is None

    def test_reformulates_then_generates(self, llms, chroma):
        state = self.run(llms, chroma, [[0.2, 0.3], [0.8, 0.1]])
        assert state["final_answer"] == "ANSWER"
        assert state["iteration_count"] == 1 and state["reformulated_query"] == "reworded"

    def test_gives_up_after_the_iteration_cap(self, llms, chroma):
        state = self.run(llms, chroma, [[0.2, 0.3]] * 3)
        assert state["final_answer"].startswith("I couldn't find relevant information")
        assert state["iteration_count"] == config.MAX_ITERATIONS
        llms.generator.invoke.assert_not_called()
        assert chroma[1].similarity_search.call_count == config.MAX_ITERATIONS + 1
