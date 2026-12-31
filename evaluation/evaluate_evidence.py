"""Test the real evidence evaluator with fixed human-labeled policy excerpts."""
import argparse
import asyncio
import json
from pathlib import Path
import random

import httpx

from app.ai.evaluation.evidence_evaluator import EvidenceEvaluator
from app.ai.llm.client import OllamaClient
from app.core.config import settings

LABELS = ("sufficient", "partial", "insufficient")


def build_context(sample, excerpts):
    """Match the context shape used by DocumentRAGService."""
    return [
        {"citation_id": f"S{i}", **excerpts[key]}
        for i, key in enumerate(sample["evidence"], start=1)
    ]


def summarize(rows):
    # Count schema/HTTP failures separately, not as an invented prediction.
    matrix = {actual: {predicted: 0 for predicted in LABELS} for actual in LABELS}
    completed = [row for row in rows if row["predicted_status"] is not None]
    for row in completed:
        matrix[row["expected_status"]][row["predicted_status"]] += 1

    def ratio(numerator, denominator):
        return round(numerator / denominator, 4) if denominator else None

    correct = sum(matrix[label][label] for label in LABELS)
    per_class = {}
    for label in LABELS:
        tp = matrix[label][label]
        actual_count = sum(matrix[label].values())
        predicted_count = sum(matrix[actual][label] for actual in LABELS)
        # F1 = 2TP / (2TP + FP + FN), equivalent to the harmonic mean.
        per_class[label] = {
            "precision": ratio(tp, predicted_count),
            "recall": ratio(tp, actual_count),
            "f1": ratio(2 * tp, actual_count + predicted_count),
            "evaluated": actual_count,
        }

    return {
        "total_cases": len(rows),
        "completed": len(completed),
        "errors": len(rows) - len(completed),
        "correct": correct,
        "accuracy": ratio(correct, len(completed)),
        "correct_fraction_of_all_cases": ratio(correct, len(rows)),
        "per_class": per_class,
        "confusion_matrix": matrix,
    }


async def evaluate(cases, excerpts, evaluator):
    rows = []
    for sample in cases:
        row = {
            "id": sample["id"],
            "question": sample["question"],
            "expected_status": sample["expected_status"],
            "reason": sample["reason"],
            "predicted_status": None,
        }
        try:
            # Expected labels and reasons must never be sent to the LLM.
            assessment = await evaluator.evaluate(
                sample["question"], build_context(sample, excerpts)
            )
            row["predicted_status"] = assessment.status
            row["missing_queries"] = assessment.missing_queries
            row["correct"] = assessment.status == sample["expected_status"]
            print(
                f'{sample["id"]}: expected={sample["expected_status"]}; '
                f'predicted={assessment.status}; {"PASS" if row["correct"] else "WRONG"}',
                flush=True,
            )
            if assessment.missing_queries:
                print(f"  Missing queries: {assessment.missing_queries}", flush=True)
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
            row["error_type"] = type(exc).__name__
            row["correct"] = False
            print(f'{sample["id"]}: ERROR ({type(exc).__name__})', flush=True)
        rows.append(row)
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=Path(__file__).with_name("evidence_eval_data.json"))
    parser.add_argument("--model", default=None, help="Override the configured judge model")
    parser.add_argument("--case", default=None, help="Run only one case by ID")
    parser.add_argument("--output", type=Path, default=Path("evidence_eval_report.json"))
    args = parser.parse_args()

    if args.output.resolve() == args.dataset.resolve():
        parser.error("The report must not overwrite the labeled dataset.")
    data = json.loads(args.dataset.read_text(encoding="utf-8"))
    cases = list(data["cases"])
    random.Random(42).shuffle(cases)
    if args.case:
        cases = [sample for sample in cases if sample["id"] == args.case]
    if not cases:
        parser.error("No matching evaluation cases.")
    llm = OllamaClient(model=args.model or settings.JUDGE_MODEL)
    rows = asyncio.run(evaluate(cases, data["excerpts"], EvidenceEvaluator(llm)))
    report = {"model": llm.model, "summary": summarize(rows), "cases": rows}
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(report["summary"], indent=2))
    print(f"Report: {args.output}")
    raise SystemExit(int(bool(report["summary"]["errors"])))


if __name__ == "__main__":
    main()
