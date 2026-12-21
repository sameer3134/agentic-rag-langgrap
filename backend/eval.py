"""Ragas evaluation script for the CRAG pipeline.

Usage:
    EVAL_USER="Alice" python eval.py     # evaluates Alice's workspace

Generates a ~50-question golden dataset from the ingested Chroma corpus on
first run for a given EVAL_USER (saved to data/golden_dataset_<slug>.json,
one file per workspace). Subsequent runs for that same EVAL_USER load the
saved dataset. Invokes the CRAG graph for each question, evaluates with
Ragas, and prints a pass/fail table.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

# ---------------------------------------------------------------------------
# Threshold constants — change here to update both eval logic and unit tests
# ---------------------------------------------------------------------------

THRESHOLD_FAITHFULNESS: float = 0.85
THRESHOLD_CONTEXT_RECALL: float = 0.80
THRESHOLD_ANSWER_RELEVANCY: float = 0.80
THRESHOLD_CONTEXT_PRECISION: float = 0.75

GOLDEN_DATASET_DIR = Path("data")
GOLDEN_DATASET_SIZE = 50

# Ragas defaults to up to 16 concurrent LLM calls (ragas.run_config.RunConfig).
# On a free-tier provider (e.g. Groq) that triggers per-minute/concurrency
# throttling, which surfaces as silent TimeoutErrors — samples get dropped as
# NaN instead of failing loudly, quietly skewing results on top of whatever
# the pipeline actually did. Lower concurrency trades speed for a clean run;
# it does nothing for a *daily* request cap, only for this throttling noise.
RAGAS_MAX_WORKERS = 2

EVAL_USER = os.getenv("EVAL_USER", "").strip()  # workspace whose documents are evaluated

THRESHOLDS: dict[str, float] = {
    "Faithfulness": THRESHOLD_FAITHFULNESS,
    "Context Recall": THRESHOLD_CONTEXT_RECALL,
    "Answer Relevancy": THRESHOLD_ANSWER_RELEVANCY,
    "Context Precision": THRESHOLD_CONTEXT_PRECISION,
}


# ---------------------------------------------------------------------------
# Table rendering
# ---------------------------------------------------------------------------

def print_results_table(scores: dict[str, float]) -> None:
    """
    Print a pass/fail table to stdout.

    Args:
        scores: dict mapping metric name to float score.
                Keys must match those in THRESHOLDS.
    """
    header = f"{'Metric':<22} {'Score':<8} {'Threshold':<10} {'Result':<6}"
    separator = "-" * len(header)
    print(separator)
    print(header)
    print(separator)

    passing = 0
    for metric, threshold in THRESHOLDS.items():
        score = scores.get(metric, float("nan"))
        result = "PASS" if score >= threshold else "FAIL"
        if result == "PASS":
            passing += 1
        print(f"{metric:<22} {score:<8.2f} {threshold:<10.2f} {result:<6}")

    print(separator)
    print(f"Overall: {passing}/{len(THRESHOLDS)} metrics passing")


# ---------------------------------------------------------------------------
# Provider-aware model factories (mirrors ingest.py / graph/nodes.py so eval
# runs on the same LLM_PROVIDER / EMBEDDING_PROVIDER as the app itself —
# otherwise this script always needed an OpenAI account to run at all).
# ---------------------------------------------------------------------------

def _chat_model(temperature: float = 0.0):
    """A chat model for test-generation and Ragas judging, routed the same way
    as the app's own generator (graph.nodes._chat with GENERATOR_MODEL)."""
    from config import GENERATOR_MODEL
    from graph.nodes import _chat

    return _chat(GENERATOR_MODEL, temperature)


def _embedding_model():
    """Must match ingest.py's _get_vectorstore() / graph/nodes.py's _vs() for
    the configured EMBEDDING_PROVIDER, or this reads a collection embedded
    with a different model than it queries against."""
    from config import EMBEDDING_MODEL, GEMINI_EMBEDDING_MODEL, LOCAL_EMBEDDING_MODEL, get_settings

    provider = get_settings().embedding_provider
    if provider == "local":
        from langchain_huggingface import HuggingFaceEmbeddings
        return HuggingFaceEmbeddings(model_name=LOCAL_EMBEDDING_MODEL)
    if provider == "gemini":
        from langchain_google_genai import GoogleGenerativeAIEmbeddings
        return GoogleGenerativeAIEmbeddings(model=GEMINI_EMBEDDING_MODEL)
    from langchain_openai import OpenAIEmbeddings
    return OpenAIEmbeddings(model=EMBEDDING_MODEL)


# ---------------------------------------------------------------------------
# Document loading
# ---------------------------------------------------------------------------

def _load_documents_from_chroma() -> list:
    """Load all Document objects from the persisted Chroma collection."""
    from langchain_chroma import Chroma
    from langchain_core.documents import Document

    from config import get_settings
    from workspace import collection_name_for

    vectorstore = Chroma(
        collection_name=collection_name_for(EVAL_USER),
        embedding_function=_embedding_model(),
        persist_directory=get_settings().chroma_persist_dir,
    )
    raw = vectorstore.get(include=["documents", "metadatas"])
    docs = [
        Document(page_content=text, metadata=meta)
        for text, meta in zip(raw["documents"], raw["metadatas"])
    ]
    return docs


# ---------------------------------------------------------------------------
# Golden dataset
# ---------------------------------------------------------------------------

def _golden_dataset_path() -> Path:
    """Per-user path for the cached golden dataset.

    Scoped by EVAL_USER (and validated by workspace_slug as a side effect:
    an empty/invalid EVAL_USER fails here, before ever touching a cached
    file) so switching EVAL_USER can't silently reuse another workspace's
    cached test questions against the wrong documents.
    """
    from workspace import workspace_slug

    return GOLDEN_DATASET_DIR / f"golden_dataset_{workspace_slug(EVAL_USER)}.json"


def load_or_generate_golden_dataset() -> list[dict]:
    """
    Return the golden dataset as a list of dicts with keys: question, ground_truth.

    On first call for this EVAL_USER: generates via Ragas TestsetGenerator and
    saves to _golden_dataset_path(). On subsequent calls: loads from there
    without regenerating.
    """
    path = _golden_dataset_path()
    if path.exists():
        print(f"[eval] Loading golden dataset from {path}")
        with path.open() as f:
            return json.load(f)

    print(f"[eval] Generating golden dataset ({GOLDEN_DATASET_SIZE} questions) ...")
    docs = _load_documents_from_chroma()
    if not docs:
        raise RuntimeError(
            "No documents found in Chroma. Ingest PDFs before running eval."
        )

    from ragas.run_config import RunConfig
    from ragas.testset import TestsetGenerator

    # Ragas 0.2 API: one LLM + one embedding model (0.1 used generator/critic LLMs).
    generator = TestsetGenerator.from_langchain(
        llm=_chat_model(0),
        embedding_model=_embedding_model(),
    )
    testset = generator.generate_with_langchain_docs(
        docs, testset_size=GOLDEN_DATASET_SIZE, run_config=RunConfig(max_workers=RAGAS_MAX_WORKERS)
    )
    dataset_rows = [
        {"question": row["user_input"], "ground_truth": row["reference"]}
        for row in testset.to_list()
    ]

    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w") as f:
        json.dump(dataset_rows, f, indent=2)
    print(f"[eval] Golden dataset saved to {path}")

    return dataset_rows


# ---------------------------------------------------------------------------
# Pipeline invocation
# ---------------------------------------------------------------------------

def run_pipeline_on_dataset(dataset: list[dict]) -> list[dict]:
    """
    Invoke the CRAG graph for each question in the dataset.

    Returns a list of dicts compatible with ragas.EvaluationDataset:
        [{"question": str, "answer": str, "contexts": list[str], "ground_truth": str}, ...]
    """
    from config import GRADE_THRESHOLD
    from graph.graph import build_graph
    from workspace import collection_name_for

    graph = build_graph(collection_name_for(EVAL_USER))
    rows = []
    total = len(dataset)

    for i, item in enumerate(dataset):
        question = item["question"]
        ground_truth = item["ground_truth"]
        print(f"[eval] {i + 1}/{total}: {question[:60]}")

        initial_state = {
            "query": question,
            "reformulated_query": None,
            "retrieved_docs": [],
            "grade_results": [],
            "final_answer": None,
            "iteration_count": 0,
            "user_id": EVAL_USER,
        }
        final_state = graph.invoke(initial_state)

        final_answer = final_state.get("final_answer") or ""
        retrieved_docs = final_state.get("retrieved_docs", [])
        grade_results = final_state.get("grade_results", [])

        # Extract only passing docs for the context field (mirrors generate node filtering)
        passing_docs = [
            doc
            for doc, grade in zip(retrieved_docs, grade_results)
            if grade["score"] >= GRADE_THRESHOLD
        ]

        # "not found" responses -> empty contexts per spec
        if not passing_docs or final_answer.startswith(
            "I couldn't find relevant information"
        ):
            contexts: list[str] = []
        else:
            contexts = [doc.page_content for doc in passing_docs]

        rows.append(
            {
                "question": question,
                "answer": final_answer,
                "contexts": contexts,
                "ground_truth": ground_truth,
            }
        )

    return rows


# ---------------------------------------------------------------------------
# Ragas evaluation
# ---------------------------------------------------------------------------

def run_evaluation(rows: list[dict]) -> dict[str, float]:
    """
    Run Ragas evaluation on the collected pipeline outputs.

    Returns dict mapping friendly metric name to float score.
    Keys: "Faithfulness", "Context Recall", "Answer Relevancy", "Context Precision"
    """
    from ragas import evaluate
    from ragas.metrics import (
        faithfulness,
        context_recall,
        answer_relevancy,
        context_precision,
    )
    from ragas.dataset_schema import EvaluationDataset, SingleTurnSample
    from ragas.run_config import RunConfig

    samples = [
        SingleTurnSample(
            user_input=row["question"],
            response=row["answer"],
            retrieved_contexts=row["contexts"],
            reference=row["ground_truth"],
        )
        for row in rows
    ]
    dataset = EvaluationDataset(samples=samples)

    result = evaluate(
        dataset=dataset,
        metrics=[faithfulness, context_recall, answer_relevancy, context_precision],
        llm=_chat_model(0),
        embeddings=_embedding_model(),
        run_config=RunConfig(max_workers=RAGAS_MAX_WORKERS),
    )

    return {
        "Faithfulness": _mean_score(result["faithfulness"]),
        "Context Recall": _mean_score(result["context_recall"]),
        "Answer Relevancy": _mean_score(result["answer_relevancy"]),
        "Context Precision": _mean_score(result["context_precision"]),
    }


def _mean_score(values: list[float]) -> float:
    """Average per-question scores, ignoring NaN (Ragas yields NaN for failed samples)."""
    valid = [v for v in values if v == v]  # NaN != NaN
    if not valid:
        raise RuntimeError("Ragas returned no valid scores for a metric")
    return sum(valid) / len(valid)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main() -> None:
    """Orchestrate the full evaluation pipeline."""
    try:
        dataset = load_or_generate_golden_dataset()
    except ValueError as exc:  # EVAL_USER missing/invalid (workspace_slug)
        print(f"[eval] ERROR: {exc} (set EVAL_USER to the workspace name)", file=sys.stderr)
        sys.exit(0)
    except RuntimeError as exc:  # e.g. no documents in Chroma, or Ragas's own errors
        print(f"[eval] ERROR: {exc}", file=sys.stderr)
        sys.exit(0)

    print(f"[eval] Running pipeline on {len(dataset)} questions ...")
    rows = run_pipeline_on_dataset(dataset)

    print("[eval] Running Ragas evaluation ...")
    scores = run_evaluation(rows)

    print()
    print_results_table(scores)


if __name__ == "__main__":
    main()
