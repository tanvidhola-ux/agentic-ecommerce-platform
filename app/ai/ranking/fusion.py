from collections import defaultdict


def reciprocal_rank_fusion(rankings, k=60):

    scores = defaultdict(float)

    for ranking in rankings:

        for rank, product_id in enumerate(
            ranking, start=1
        ):
            scores[product_id] += 1 / (k + rank)

    return sorted(
        scores.items(),
        key=lambda item: item[1],
        reverse=True
    )


def fuse_document_rankings(
    searches: list[tuple[str, list[dict]]], limit: int
) -> list[dict]:
    """RRF combines ranks, not non-comparable similarity scores."""
    rankings = []
    chunks_by_id = {}
    for query, chunks in searches:
        ranking = []
        seen = set()
        for chunk in chunks:
            chunk_id = chunk["chunk_id"]
            if chunk_id in seen:
                continue
            seen.add(chunk_id)
            ranking.append(chunk_id)
            # Score belongs to the first search that returned this chunk.
            chunks_by_id.setdefault(chunk_id, {**chunk, "retrieval_query": query})
        rankings.append(ranking)

    return [
        {**chunks_by_id[chunk_id], "rrf_score": round(score, 6)}
        for chunk_id, score in reciprocal_rank_fusion(rankings)[:limit]
    ]
