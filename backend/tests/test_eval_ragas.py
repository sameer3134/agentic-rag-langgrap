"""Pins the Ragas 0.2 call shapes used by eval.py.

Ragas is not installed in the test environment, so these tests inject fakes
whose signatures mirror ragas 0.2.15 (checked against the real package). A wrong
keyword (e.g. the 0.1 names ``generator_llm`` / ``test_size``) raises TypeError
here instead of on a paid real run. No API key or network needed.
"""
from __future__ import annotations

import json
import math
import sys
import types
from dataclasses import dataclass
from unittest.mock import MagicMock

import pytest

import config
import eval as ev


@dataclass
class FakeSample:
    user_input: str
    response: str
    retrieved_contexts: list
    reference: str


class FakeDataset:
    def __init__(self, samples):
        self.samples = samples


class FakeResult:
    def __init__(self, scores):
        self._scores = scores

    def __getitem__(self, key):  # ragas 0.2: returns the per-sample list
        return self._scores[key]


def _module(name, **attrs):
    mod = types.ModuleType(name)
    mod.__dict__.update(attrs)
    return mod


@pytest.fixture
def fake_models(monkeypatch):
    """Stands in for eval.py's provider-aware _chat_model / _embedding_model,
    which are tested on their own in TestProviderFactories below."""
    llm, embeddings = object(), object()
    monkeypatch.setattr(ev, "_chat_model", lambda temperature=0: llm)
    monkeypatch.setattr(ev, "_embedding_model", lambda: embeddings)
    return llm, embeddings


class TestGoldenDatasetGeneration:
    def test_uses_ragas_02_signatures_and_maps_rows(self, tmp_path, monkeypatch, fake_models):
        llm, embeddings = fake_models
        calls = {}

        class Testset:
            def to_list(self):
                return [{"user_input": "Q1?", "reference": "A1"}, {"user_input": "Q2?", "reference": "A2"}]

        class TestsetGenerator:
            @classmethod
            def from_langchain(cls, llm, embedding_model, knowledge_graph=None):
                calls["llm"], calls["emb"] = llm, embedding_model
                return cls()

            def generate_with_langchain_docs(self, documents, testset_size, run_config=None, **kwargs):
                calls["docs"], calls["size"], calls["run_config"] = documents, testset_size, run_config
                return Testset()

        class FakeRunConfig:
            def __init__(self, max_workers):
                self.max_workers = max_workers

        monkeypatch.setitem(sys.modules, "ragas", _module("ragas"))
        monkeypatch.setitem(
            sys.modules, "ragas.testset", _module("ragas.testset", TestsetGenerator=TestsetGenerator)
        )
        monkeypatch.setitem(
            sys.modules, "ragas.run_config", _module("ragas.run_config", RunConfig=FakeRunConfig)
        )
        path = tmp_path / "data" / "golden.json"
        monkeypatch.setattr(ev, "_golden_dataset_path", lambda: path)
        monkeypatch.setattr(ev, "_load_documents_from_chroma", lambda: ["doc"])

        rows = ev.load_or_generate_golden_dataset()

        assert rows == [
            {"question": "Q1?", "ground_truth": "A1"},
            {"question": "Q2?", "ground_truth": "A2"},
        ]
        assert json.loads(path.read_text()) == rows
        assert (calls["llm"], calls["emb"], calls["docs"], calls["size"]) == (llm, embeddings, ["doc"], ev.GOLDEN_DATASET_SIZE)
        # low concurrency: Groq's free tier throttles concurrent requests, which
        # otherwise surfaces as silently-dropped TimeoutErrors (see run below)
        assert calls["run_config"].max_workers == ev.RAGAS_MAX_WORKERS

    def test_no_documents_raises(self, tmp_path, monkeypatch):
        monkeypatch.setattr(ev, "_golden_dataset_path", lambda: tmp_path / "none.json")
        monkeypatch.setattr(ev, "_load_documents_from_chroma", lambda: [])
        with pytest.raises(RuntimeError, match="No documents"):
            ev.load_or_generate_golden_dataset()


class TestRunEvaluation:
    def _install(self, monkeypatch, scores, seen):
        def evaluate(dataset, metrics, llm, embeddings, run_config=None):
            seen["dataset"], seen["metrics"] = dataset, metrics
            seen["llm"], seen["embeddings"], seen["run_config"] = llm, embeddings, run_config
            return FakeResult(scores)

        class FakeRunConfig:
            def __init__(self, max_workers):
                self.max_workers = max_workers

        monkeypatch.setitem(sys.modules, "ragas", _module("ragas", evaluate=evaluate))
        monkeypatch.setitem(
            sys.modules,
            "ragas.metrics",
            _module(
                "ragas.metrics",
                faithfulness="f",
                context_recall="cr",
                answer_relevancy="ar",
                context_precision="cp",
            ),
        )
        monkeypatch.setitem(
            sys.modules,
            "ragas.dataset_schema",
            _module("ragas.dataset_schema", EvaluationDataset=FakeDataset, SingleTurnSample=FakeSample),
        )
        monkeypatch.setitem(
            sys.modules, "ragas.run_config", _module("ragas.run_config", RunConfig=FakeRunConfig)
        )

    def test_averages_per_sample_scores_and_ignores_nan(self, monkeypatch, fake_models):
        llm, embeddings = fake_models
        seen: dict = {}
        scores = {
            "faithfulness": [1.0, 0.5, math.nan],
            "context_recall": [0.8, 0.8],
            "answer_relevancy": [0.9, 0.7],
            "context_precision": [0.6, 1.0],
        }
        self._install(monkeypatch, scores, seen)
        rows = [
            {"question": "q", "answer": "a", "contexts": ["c"], "ground_truth": "g"},
            {"question": "q2", "answer": "a2", "contexts": [], "ground_truth": "g2"},
        ]

        result = ev.run_evaluation(rows)

        assert result == {
            "Faithfulness": pytest.approx(0.75),
            "Context Recall": pytest.approx(0.8),
            "Answer Relevancy": pytest.approx(0.8),
            "Context Precision": pytest.approx(0.8),
        }
        assert list(result) == list(ev.THRESHOLDS)  # keys line up with the pass/fail table
        assert seen["metrics"] == ["f", "cr", "ar", "cp"]
        assert (seen["llm"], seen["embeddings"]) == (llm, embeddings)  # same provider as the app
        assert seen["run_config"].max_workers == ev.RAGAS_MAX_WORKERS  # avoids free-tier throttling noise
        first = seen["dataset"].samples[0]
        assert (first.user_input, first.response, first.retrieved_contexts, first.reference) == (
            "q", "a", ["c"], "g",
        )

    def test_metric_with_only_nan_scores_fails_loudly(self, monkeypatch, fake_models):
        scores = {k: [math.nan] for k in ("faithfulness", "context_recall", "answer_relevancy", "context_precision")}
        self._install(monkeypatch, scores, {})
        with pytest.raises(RuntimeError, match="no valid scores"):
            ev.run_evaluation([{"question": "q", "answer": "a", "contexts": [], "ground_truth": "g"}])


def test_mean_score_plain_average():
    assert ev._mean_score([0.0, 1.0]) == 0.5


class TestProviderFactories:
    """_chat_model / _embedding_model route eval.py onto the same
    LLM_PROVIDER / EMBEDDING_PROVIDER as the rest of the app, so eval doesn't
    always need an OpenAI account to run."""

    def test_chat_model_delegates_to_graph_nodes_chat_with_generator_model(self, monkeypatch):
        import graph.nodes as nodes_mod

        fake_chat = MagicMock()
        monkeypatch.setattr(nodes_mod, "_chat", fake_chat)

        result = ev._chat_model(0.2)

        fake_chat.assert_called_once_with(config.GENERATOR_MODEL, 0.2)
        assert result is fake_chat.return_value

    def test_embedding_model_defaults_to_openai(self, monkeypatch):
        monkeypatch.delenv("EMBEDDING_PROVIDER", raising=False)
        openai_embeddings = MagicMock()
        monkeypatch.setattr("langchain_openai.OpenAIEmbeddings", openai_embeddings)

        result = ev._embedding_model()

        openai_embeddings.assert_called_once_with(model=config.EMBEDDING_MODEL)
        assert result is openai_embeddings.return_value

    def test_embedding_model_uses_local_when_configured(self, monkeypatch):
        monkeypatch.setenv("EMBEDDING_PROVIDER", "local")
        hf_embeddings = MagicMock()
        monkeypatch.setitem(
            sys.modules, "langchain_huggingface", _module("langchain_huggingface", HuggingFaceEmbeddings=hf_embeddings)
        )

        result = ev._embedding_model()

        hf_embeddings.assert_called_once_with(model_name=config.LOCAL_EMBEDDING_MODEL)
        assert result is hf_embeddings.return_value

    def test_embedding_model_uses_gemini_when_configured(self, monkeypatch):
        monkeypatch.setenv("EMBEDDING_PROVIDER", "gemini")
        gemini_embeddings = MagicMock()
        monkeypatch.setitem(
            sys.modules,
            "langchain_google_genai",
            _module("langchain_google_genai", GoogleGenerativeAIEmbeddings=gemini_embeddings),
        )

        result = ev._embedding_model()

        gemini_embeddings.assert_called_once_with(model=config.GEMINI_EMBEDDING_MODEL)
        assert result is gemini_embeddings.return_value
