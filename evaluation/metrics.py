def precision_at_k(retrieved, relevant, k):
    retrieved = retrieved[:k]

    correct = sum(
        product_id in relevant
        for product_id in retrieved
    )

    return correct / k

def recall_at_k(retrieved, relevant, k):
    retrieved = retrieved[:k]

    correct = sum(
        product_id in relevant
        for product_id in retrieved
    )

    return correct / len(relevant) if relevant else 0

def reciprocal_rank_at_k(retrieved, relevant, k):
    for rank, product_id in enumerate(
        retrieved[:k], start=1
    ):
        if product_id in relevant:
            return 1 / rank

    return 0

def hit_at_k(retrieved, relevant, k):
    return int(
        any(
            product_id in relevant
            for product_id in retrieved[:k]
        )
    )

import math


def dcg(grades):
    return sum(
        (2 ** grade - 1) / math.log2(rank + 1)
        for rank, grade in enumerate(grades, start=1)
    )


def ndcg_at_k(retrieved, relevance_grades, k):
    actual_grades = [
        relevance_grades.get(product_id, 0)
        for product_id in retrieved[:k]
    ]

    ideal_grades = sorted(
        relevance_grades.values(),
        reverse=True
    )[:k]

    actual_dcg = dcg(actual_grades)
    ideal_dcg = dcg(ideal_grades)

    return actual_dcg / ideal_dcg if ideal_dcg else 0

if __name__ == "__main__":

    retrieved = [6, 4, 5]

    relevance_grades = {
        5: 3,
        4: 2,
        6: 1
    }

    relevant = set(relevance_grades)

    k = 3

    print("Precision:", precision_at_k(retrieved, relevant, k))
    print("Recall:", recall_at_k(retrieved, relevant, k))
    print("RR:", reciprocal_rank_at_k(retrieved, relevant, k))
    print("Hit:", hit_at_k(retrieved, relevant, k))
    print("NDCG:", ndcg_at_k(retrieved, relevance_grades, k))