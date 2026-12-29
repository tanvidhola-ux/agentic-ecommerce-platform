from types import SimpleNamespace

import pytest

from app.ai.retrieval.products.keyword import tokenize, keyword_search
from app.ai.ranking.fusion import reciprocal_rank_fusion

from evaluation.metrics import (
    precision_at_k,
    recall_at_k,
    reciprocal_rank_at_k,
    hit_at_k,
    ndcg_at_k
)


@pytest.fixture
def products():
    return [
        SimpleNamespace(
            id=5,
            name="HP Victus RTX 4050",
            brand="HP",
            description="Gaming laptop",
            attributes={"GPU": "RTX 4050"}
        ),
        SimpleNamespace(
            id=3,
            name="ASUS ROG RTX 4070",
            brand="ASUS",
            description="Gaming laptop",
            attributes={"GPU": "RTX 4070"}
        ),
        SimpleNamespace(
            id=6,
            name="Dell Inspiron",
            brand="Dell",
            description="Office laptop",
            attributes={"RAM": "8GB"}
        ),
        SimpleNamespace(
            id=4,
            name="Lenovo IdeaPad",
            brand="Lenovo",
            description="Student laptop",
            attributes={"RAM": "16GB"}
        ),
        SimpleNamespace(
            id=21,
            name="Samsung Odyssey",
            brand="Samsung",
            description="Gaming monitor",
            attributes={"Size": "32 inch"}
        )
    ]


def test_tokenization():
    assert tokenize("RTX-4050, Laptop!") == [
        "rtx", "4050", "laptop"
    ]


def test_bm25_exact_match(products):
    results = keyword_search("RTX 4050", products)
    assert results[0] == 5


def test_bm25_no_match(products):
    assert keyword_search("refrigerator", products) == []


def test_bm25_empty_catalog():
    assert keyword_search("laptop", []) == []


def test_bm25_limit(products):
    assert len(keyword_search("laptop", products, limit=2)) == 2


def test_rrf_agreement():
    rankings = [
        [5, 6, 4],
        [5, 4, 6]
    ]

    results = reciprocal_rank_fusion(rankings)

    assert results[0][0] == 5

    scores = dict(results)

    assert scores[5] == pytest.approx(2 / 61)
    assert scores[6] == pytest.approx(scores[4])


def test_rrf_missing_product():
    results = dict(
        reciprocal_rank_fusion([
            [5],
            [3]
        ])
    )

    assert results[5] == pytest.approx(1 / 61)
    assert results[3] == pytest.approx(1 / 61)


def test_rrf_empty_rankings():
    assert reciprocal_rank_fusion([[], []]) == []


def test_evaluation_metrics():
    retrieved = [6, 4, 5]
    relevant = {5}

    assert precision_at_k(
        retrieved, relevant, 3
    ) == pytest.approx(1 / 3)

    assert recall_at_k(retrieved, relevant, 3) == 1

    assert reciprocal_rank_at_k(
        retrieved, relevant, 3
    ) == pytest.approx(1 / 3)

    assert hit_at_k(retrieved, relevant, 3) == 1


def test_ndcg_ranking_quality():

    grades = {5: 3, 4: 2, 6: 1}

    ideal = ndcg_at_k([5, 4, 6], grades, 3)
    reversed_order = ndcg_at_k([6, 4, 5], grades, 3)

    assert ideal == pytest.approx(1.0)
    assert reversed_order < ideal