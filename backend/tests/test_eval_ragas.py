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

import pytest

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
def fake_openai(monkeypatch):
    class ChatOpenAI:
        def __init__(self, model):
            self.model = model

    class OpenAIEmbeddings:
        def __init__(self, model):
            self.model = model

    monkeypatch.setitem(
        sys.modules, "langchain_openai", _module("langchain_openai", ChatOpenAI=ChatOpenAI, OpenAIEmbeddings=OpenAIEmbeddings)
    )


class TestGoldenDatasetGeneration:
    def test_uses_ragas_02_signatures_and_maps_rows(self, tmp_path, monkeypatch, fake_openai):
        calls = {}

        class Testset:
            def to_list(self):
                return [{"user_input": "Q1?", "reference": "A1"}, {"user_input": "Q2?", "reference": "A2"}]

        class TestsetGenerator:
            @classmethod
            def from_langchain(cls, llm, embedding_model, knowledge_graph=None):
                calls["llm"], calls["emb"] = llm.model, embedding_model.model
                return cls()

            def generate_with_langchain_docs(self, documents, testset_size, **kwargs):
                calls["docs"], calls["size"] = documents, testset_size
                return Testset()

        monkeypatch.setitem(sys.modules, "ragas", _module("ragas"))
        monkeypatch.setitem(
            sys.modules, "ragas.testset", _module("ragas.testset", TestsetGenerator=TestsetGenerator)
        )
        path = tmp_path / "data" / "golden.json"
        monkeypatch.setattr(ev, "GOLDEN_DATASET_PATH", path)
        monkeypatch.setattr(ev, "_load_documents_from_chroma", lambda: ["doc"])

        rows = ev.load_or_generate_golden_dataset()

        assert rows == [
            {"question": "Q1?", "ground_truth": "A1"},
            {"question": "Q2?", "ground_truth": "A2"},
        ]
        assert json.loads(path.read_text()) == rows
        assert calls == {
            "llm": "gpt-4o",
            "emb": "text-embedding-3-small",
            "docs": ["doc"],
            "size": ev.GOLDEN_DATASET_SIZE,
        }

    def test_no_documents_raises(self, tmp_path, monkeypatch):
        monkeypatch.setattr(ev, "GOLDEN_DATASET_PATH", tmp_path / "none.json")
        monkeypatch.setattr(ev, "_load_documents_from_chroma", lambda: [])
        with pytest.raises(RuntimeError, match="No documents"):
            ev.load_or_generate_golden_dataset()


class TestRunEvaluation:
    def _install(self, monkeypatch, scores, seen):
        def evaluate(dataset, metrics):
            seen["dataset"], seen["metrics"] = dataset, metrics
            return FakeResult(scores)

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

    def test_averages_per_sample_scores_and_ignores_nan(self, monkeypatch):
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
        first = seen["dataset"].samples[0]
        assert (first.user_input, first.response, first.retrieved_contexts, first.reference) == (
            "q", "a", ["c"], "g",
        )

    def test_metric_with_only_nan_scores_fails_loudly(self, monkeypatch):
        scores = {k: [math.nan] for k in ("faithfulness", "context_recall", "answer_relevancy", "context_precision")}
        self._install(monkeypatch, scores, {})
        with pytest.raises(RuntimeError, match="no valid scores"):
            ev.run_evaluation([{"question": "q", "answer": "a", "contexts": [], "ground_truth": "g"}])


def test_mean_score_plain_average():
    assert ev._mean_score([0.0, 1.0]) == 0.5
