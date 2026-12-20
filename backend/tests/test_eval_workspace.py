"""eval.py targets one user's workspace (EVAL_USER) now that collections are per-user."""
from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

import eval as eval_script


def test_pipeline_runs_against_the_eval_users_collection(monkeypatch):
    monkeypatch.setattr(eval_script, "EVAL_USER", "Alice B")
    graph = MagicMock()
    graph.invoke.return_value = {"final_answer": "ans", "retrieved_docs": [], "grade_results": []}

    with patch("graph.graph.build_graph", return_value=graph) as build:
        rows = eval_script.run_pipeline_on_dataset([{"question": "q?", "ground_truth": "gt"}])

    build.assert_called_once_with("crag_alice_b")
    assert graph.invoke.call_args.args[0]["user_id"] == "Alice B"
    assert rows == [{"question": "q?", "answer": "ans", "contexts": [], "ground_truth": "gt"}]


def test_only_passing_chunks_become_contexts(monkeypatch):
    from langchain_core.documents import Document

    monkeypatch.setattr(eval_script, "EVAL_USER", "alice")
    graph = MagicMock()
    graph.invoke.return_value = {
        "final_answer": "grounded answer",
        "retrieved_docs": [Document(page_content="keep"), Document(page_content="drop")],
        "grade_results": [{"score": 0.9}, {"score": 0.1}],
    }
    with patch("graph.graph.build_graph", return_value=graph):
        rows = eval_script.run_pipeline_on_dataset([{"question": "q", "ground_truth": "g"}])

    assert rows[0]["contexts"] == ["keep"]


def test_documents_are_loaded_from_the_users_collection(monkeypatch):
    monkeypatch.setattr(eval_script, "EVAL_USER", "alice")
    store = MagicMock()
    store.get.return_value = {"documents": ["t1", "t2"], "metadatas": [{"a": 1}, {"a": 2}]}
    with patch("langchain_chroma.Chroma", return_value=store) as chroma, patch("langchain_openai.OpenAIEmbeddings"):
        docs = eval_script._load_documents_from_chroma()

    assert chroma.call_args.kwargs["collection_name"] == "crag_alice"
    assert [d.page_content for d in docs] == ["t1", "t2"]


def test_main_explains_missing_eval_user(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(eval_script, "EVAL_USER", "")
    monkeypatch.setattr(eval_script, "GOLDEN_DATASET_PATH", tmp_path / "missing.json")

    with pytest.raises(SystemExit):
        eval_script.main()

    assert "set EVAL_USER" in capsys.readouterr().err
