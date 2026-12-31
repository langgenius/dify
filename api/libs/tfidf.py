"""TF-IDF cosine scoring shared by keyword retrieval and weighted reranking."""

import math
from collections import Counter
from collections.abc import Collection, Sequence


def tfidf_cosine_scores(
    query_terms: Collection[str], document_terms: Sequence[Collection[str]], *, corpus_size: int
) -> list[float]:
    """Return one cosine score per keyword collection in input order.

    The caller supplies the full corpus size, including documents skipped during
    keyword extraction. Terms absent from the corpus and zero vectors score zero.
    """
    document_frequency: Counter[str] = Counter()
    for terms in document_terms:
        document_frequency.update(set(terms))

    idf = {term: math.log((1 + corpus_size) / (1 + count)) + 1 for term, count in document_frequency.items()}

    def tfidf(terms: Collection[str]) -> dict[str, float]:
        return {term: count * idf.get(term, 0.0) for term, count in Counter(terms).items()}

    query = tfidf(query_terms)
    query_norm = math.sqrt(sum(weight**2 for weight in query.values()))
    query_keys = set(query.keys())
    scores = []
    for terms in document_terms:
        document = tfidf(terms)
        shared = query_keys & set(document.keys())
        numerator = sum(query[term] * document[term] for term in shared)
        denominator = query_norm * math.sqrt(sum(weight**2 for weight in document.values()))
        scores.append(numerator / denominator if denominator else 0.0)
    return scores
