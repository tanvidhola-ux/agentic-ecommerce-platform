import json
import requests
from statistics import mean
from pathlib import Path
from evaluation.metrics import (
    precision_at_k,
    recall_at_k,
    reciprocal_rank_at_k,
    hit_at_k,
    ndcg_at_k
)

BASE_URL = "http://localhost:8000/api/v1/catalog"
K = 5


def search(endpoint, query, filters, limit):
    response = requests.get(
        f"{BASE_URL}/{endpoint}",
        params={
            "q": query,
            "limit": limit,
            **filters
        },
        timeout=60
    )

    response.raise_for_status()
    return response.json()


def semantic_search(query, filters):
    products = search(
        "semantic-search", query, filters, K
    )

    return [p["id"] for p in products]


def hybrid_search(query, filters):

    candidate_limit = min(50, max(20, K * 4))

    products = search(
        "hybrid-search",
        query,
        filters,
        candidate_limit
    )

    return [p["id"] for p in products[:K]]


def bm25_search(query, filters):
    products = search(
        "hybrid-search", query, filters, 50
    )

    ranked = sorted(
        [
            p for p in products
            if p["keyword_rank"] is not None
        ],
        key=lambda p: p["keyword_rank"]
    )

    ids = [p["id"] for p in ranked[:K]]
    ranks = [p["keyword_rank"] for p in ranked[:K]]

    if ranks != list(range(1, len(ids) + 1)):
        raise ValueError("Incomplete BM25 ranking")

    if len(products) == 50 and len(ids) < K:
        raise ValueError("BM25 ranking may be truncated")

    return ids

def reranked_search(query, filters):

    products = search(
        "reranked-search",
        query,
        filters,
        K
    )

    return [p["id"] for p in products]

def evaluate(retrieved, grades):

    relevant = {
        product_id
        for product_id, grade in grades.items()
        if grade > 0
    }

    return {
        "Precision": precision_at_k(
            retrieved, relevant, K
        ),
        "Recall": recall_at_k(
            retrieved, relevant, K
        ),
        "MRR": reciprocal_rank_at_k(
            retrieved, relevant, K
        ),
        "Hit Rate": hit_at_k(
            retrieved, relevant, K
        ),
        "NDCG": ndcg_at_k(
            retrieved, grades, K
        )
    }

dataset_path = Path(__file__).with_name(
    "search_eval_data.json"
)

with dataset_path.open(encoding="utf-8") as file:
    dataset = json.load(file)


methods = {
    "Semantic": semantic_search,
    "BM25": bm25_search,
    "Hybrid": hybrid_search,
    "Reranked": reranked_search
}

results = {
    method: []
    for method in methods
}


for sample in dataset:

    query = sample["query"]
    filters = sample["filters"]

    grades = {
        int(product_id): grade
        for product_id, grade
        in sample["relevant_products"].items()
    }

    print(f"\nQuery: {query}")

    for name, search_function in methods.items():

        retrieved = search_function(query, filters)

        metrics = evaluate(retrieved, grades)

        results[name].append(metrics)

        print(f"{name}: {retrieved}")

        print({
            key: round(value, 4)
            for key, value in metrics.items()
        })

print("\n========== FINAL REPORT ==========")

for method, scores in results.items():

    print(f"\n{method}")

    for metric in scores[0]:

        average = mean(
            score[metric]
            for score in scores
        )

        print(f"{metric}@{K}: {average:.4f}")