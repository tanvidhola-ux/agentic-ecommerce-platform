import json
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest

from app.ai.evaluation.evidence_evaluator import EvidenceEvaluator
from evaluation.evaluate_evidence import LABELS, build_context, evaluate, summarize


DATA = json.loads(
    (Path(__file__).resolve().parents[1] / "evaluation" / "evidence_eval_data.json")
    .read_text(encoding="utf-8")
)


def test_balanced_dataset_and_actual_context_shape():
    assert len(DATA["cases"]) == 15
    assert len({case["id"] for case in DATA["cases"]}) == 15
    for label in LABELS:
        assert sum(case["expected_status"] == label for case in DATA["cases"]) == 5
    for case in DATA["cases"]:
        context = build_context(case, DATA["excerpts"])
        assert [item["citation_id"] for item in context] == [
            f"S{i}" for i in range(1, len(context) + 1)
        ]
        assert all(set(item) == {"citation_id", "source", "section", "text"} for item in context)


@pytest.mark.asyncio
async def test_evaluates_actual_evidence_class_without_leaking_labels():
    sample = DATA["cases"][0]
    llm = Mock(chat=AsyncMock(return_value=json.dumps({
        "status": "insufficient", "missing_queries": ["Packaging policy?"]
    })))
    rows = await evaluate([sample], DATA["excerpts"], EvidenceEvaluator(llm))
    assert rows[0]["expected_status"] == "sufficient"
    assert rows[0]["predicted_status"] == "insufficient"
    assert rows[0]["correct"] is False
    payload = json.loads(llm.chat.await_args.args[0][1]["content"])
    assert payload == {
        "question": sample["question"],
        "context": build_context(sample, DATA["excerpts"]),
    }
    assert summarize(rows)["confusion_matrix"]["sufficient"]["insufficient"] == 1


@pytest.mark.asyncio
async def test_invalid_judge_output_reports_error_not_fake_label():
    llm = Mock(chat=AsyncMock(return_value="not JSON"))
    rows = await evaluate(DATA["cases"][:1], DATA["excerpts"], EvidenceEvaluator(llm))
    summary = summarize(rows)
    assert rows[0]["predicted_status"] is None
    assert summary["completed"] == 0
    assert summary["errors"] == 1
    assert summary["accuracy"] is None
    assert summary["correct_fraction_of_all_cases"] == 0


def test_confusion_matrix_and_class_metrics():
    rows = [
        {"expected_status": actual, "predicted_status": predicted}
        for actual, predicted in [
            ("sufficient", "sufficient"),
            ("sufficient", "insufficient"),
            ("partial", "partial"),
            ("insufficient", "insufficient"),
            ("insufficient", None),
        ]
    ]
    summary = summarize(rows)
    assert summary["completed"] == 4
    assert summary["errors"] == 1
    assert summary["accuracy"] == 0.75
    assert summary["correct_fraction_of_all_cases"] == 0.6
    assert summary["per_class"]["sufficient"] == {
        "precision": 1.0, "recall": 0.5, "f1": 0.6667, "evaluated": 2,
    }
    assert summary["per_class"]["insufficient"]["precision"] == 0.5
    assert summary["per_class"]["insufficient"]["recall"] == 1.0
