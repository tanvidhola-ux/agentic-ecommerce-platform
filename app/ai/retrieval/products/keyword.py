import re
from rank_bm25 import BM25Okapi


def tokenize(text):
    return re.findall(r"[a-z0-9]+", text.lower())


def keyword_search(query, products, limit=20):

    if not products:
        return []

    documents = [
        f"{p.name} "
        f"{p.brand or ''} "
        f"{p.description or ''} "
        f"{p.attributes or {}}"
        for p in products
    ]

    corpus = [tokenize(doc) for doc in documents]

    bm25 = BM25Okapi(corpus)

    query_tokens = tokenize(query)

    scores = bm25.get_scores(query_tokens)

    candidates = [
        i for i, tokens in enumerate(corpus)
        if set(query_tokens).intersection(tokens)
    ]

    ranked_indices = sorted(
        candidates,
        key=lambda i: scores[i],
        reverse=True
    )[:limit]

    return [
        products[i].id
        for i in ranked_indices
    ]
