"""Module 9: evaluation.

1. Retrieval metrics (no LLM needed): hit rate and MRR against expected source files.
2. Answer correctness with an LLM judge.
3. RAGAS (optional, `pip install ragas`): faithfulness, answer relevancy,
   context precision, context recall.
Every run appends a row to eval/scorecard.csv so you can compare techniques over the weeks.
"""
from __future__ import annotations

import csv
import json
import time
from datetime import datetime
from pathlib import Path
from statistics import mean

from rag.pipeline import RagApp
from rag.providers import to_text

JUDGE_PROMPT = """Compare a generated answer with the expected answer.
Question: {question}
Expected answer: {expected}
Generated answer: {answer}

Does the generated answer contain the key facts of the expected answer without contradicting it?
Answer yes or no."""


def load_questions(path: str = "samples/company-docs-eval.json") -> list[dict]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def evaluate_retrieval(app: RagApp, kind: str, questions: list[dict]) -> dict:
    hits, reciprocal_ranks, latencies = [], [], []
    for q in questions:
        start = time.perf_counter()
        docs = app.search(q["question"], kind)
        latencies.append(time.perf_counter() - start)
        names = [d.metadata.get("file_name", "") for d in docs]
        rank = next((i + 1 for i, n in enumerate(names) if n == q["expected_source"]), None)
        hits.append(rank is not None)
        reciprocal_ranks.append(1 / rank if rank else 0.0)
    return {"retriever": kind, "hit_rate": round(mean(hits), 3), "mrr": round(mean(reciprocal_ranks), 3),
            "avg_seconds": round(mean(latencies), 3), "questions": len(questions)}


def evaluate_answers(app: RagApp, kind: str, mode: str, questions: list[dict]) -> dict:
    correct, latencies, rows = [], [], []
    for q in questions:
        result = app.ask(q["question"], kind, mode)
        verdict = to_text(app.llm.invoke(JUDGE_PROMPT.format(
            question=q["question"], expected=q["expected_answer"], answer=result["answer"])))
        ok = verdict.lower().startswith("yes")
        correct.append(ok)
        latencies.append(result["seconds"])
        rows.append({"question": q["question"], "answer": result["answer"], "correct": ok})
    return {"retriever": kind, "mode": mode, "answer_accuracy": round(mean(correct), 3),
            "avg_seconds": round(mean(latencies), 2), "questions": len(questions), "details": rows}


def evaluate_ragas(app: RagApp, kind: str, mode: str, questions: list[dict]) -> dict:
    """Needs `pip install ragas` and a real LLM + embeddings (uses them as the judge)."""
    from ragas import EvaluationDataset, evaluate
    from ragas.embeddings import LangchainEmbeddingsWrapper
    from ragas.llms import LangchainLLMWrapper
    from ragas.metrics import answer_relevancy, context_precision, context_recall, faithfulness

    samples = []
    for q in questions:
        result = app.ask(q["question"], kind, mode)
        samples.append({
            "user_input": q["question"],
            "response": result["answer"],
            "retrieved_contexts": [s["text"] for s in result["sources"]],
            "reference": q["expected_answer"],
        })
    scores = evaluate(
        dataset=EvaluationDataset.from_list(samples),
        metrics=[faithfulness, answer_relevancy, context_precision, context_recall],
        llm=LangchainLLMWrapper(app.llm),
        embeddings=LangchainEmbeddingsWrapper(app.embeddings),
    )
    df = scores.to_pandas()
    metric_cols = [c for c in ["faithfulness", "answer_relevancy", "context_precision", "context_recall"] if c in df]
    return {"retriever": kind, "mode": mode, **{c: round(float(df[c].mean()), 3) for c in metric_cols}}


def save_scorecard(row: dict, path: str = "eval/scorecard.csv") -> None:
    row = {"date": datetime.now().strftime("%Y-%m-%d %H:%M"), **{k: v for k, v in row.items() if k != "details"}}
    file = Path(path)
    existing = list(csv.DictReader(file.open(encoding="utf-8"))) if file.exists() else []
    fields = list(dict.fromkeys([f for r in existing for f in r] + list(row)))
    with file.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(existing + [row])
